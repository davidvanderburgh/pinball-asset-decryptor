"""PAD-2317 proof: Text tab replacements in the boxes the game fills, on Godzilla's battle title cards.

    python scripts/shot_pad2317.py <repo> <out dir> --prefix before|after --project DIR

Serves the app from <repo> on scratch settings.  DIR is a scratch copy of a Godzilla project (it is written in):
TITANOSAURUS and EBIRAH are replaced in every row, and theme 2 gets its own version of both cards.
"""
import argparse
import json
import os
import shutil
import site
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

NEW = {"TITANOSAURUS": "DESTROYAH", "Titanosaurus": "Destroyah", "EBIRAH": "BIOLLANTE", "Ebirah": "Biollante"}
SCENES = {"titanosaurus": "a96b24080d4456f7a381d9918ba8ac1fa033780d", "ebirah": "723628da0d4bdf6e95f1647dcfd6b04c9df52654"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--project", required=True)
    a = ap.parse_args()
    repo, out, project = (os.path.abspath(x) for x in (a.repo, a.out, a.project))
    os.makedirs(out, exist_ok=True)
    sys.path.insert(0, repo)
    from pinball_decryptor.core import text_manifest
    from pinball_decryptor.plugins.stern import scene_edit, scene_variants
    rows, cards = text_manifest.load(project), {}
    for r in rows:
        r["replacement"] = NEW.get(r["original"], r["replacement"])
        for name, key in SCENES.items():
            if key in r["path"]:
                cards[name] = r["path"]
    text_manifest.save(project, rows)
    if len(scene_variants.set_names(project)) < 2:
        scene_variants.set_themes_on(project, True)
        scene_variants.add_set(project, "70th Anniversary")
    for card in cards.values():
        scene_edit.own_copy(scene_edit.theme_dir(project, 2), card)
    scratch = project.rstrip("/\\") + "_serve"
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *x: webui_shot.api(url, m, *x)                  # noqa: E731
    state = lambda: webui_shot.state(url).get("text_scenes") or {}  # noqa: E731

    def until(what, ok, secs=60):
        end = time.time() + secs
        while time.time() < end:
            if ok():
                return
            time.sleep(0.3)
        raise SystemExit("timed out: " + what)

    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1500, "height": 950})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            api("ui.select_tab", "scenes")
            until("scenes listed", lambda: not state().get("scanning") and state().get("scenes"))
            for name, card in cards.items():
                api("text_scenes.select", card.rsplit("/", 1)[0])
                time.sleep(1)
                api("text_scenes.set_preview_theme", 2)
                until("drawn", lambda: state().get("frames") and not (state().get("tree_view") or {}).get("tree_busy"))
                time.sleep(2)
                hit = next(x for x in state()["tree_view"]["layers"] if x["name"].startswith("Title3_Inst"))
                api("text_scenes.tree_select", hit["id"])
                time.sleep(2.5)
                for _ in range(3):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.4)
                print(a.prefix, name, (state()["tree_view"].get("props") or {}).get("try"), "theme", state().get("preview_theme"), flush=True)
                page.screenshot(path=os.path.join(out, "%s_scenes_%s.png" % (a.prefix, name)))
                if name == "ebirah" and a.prefix == "after":
                    b = page.locator(".wipe-switch button:visible", has_text="Wipe").first
                    if b.count() and not b.is_disabled():
                        b.click()
                        time.sleep(2.5)
                        page.screenshot(path=os.path.join(project + "_serve", "wipe.png"))
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
