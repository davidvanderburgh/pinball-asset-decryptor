"""PAD-2410 shots: the look of the captions on the Play options tab and the Service menu tab.

    python scripts/shot_pad2410.py <repo to run> <out dir> <project to copy> --card <card image> --prefix before|after

Serves <repo> on scratch settings with a copy of <project> (an extract with callouts.csv and sound_keys.tsv) and captions
switched on. With --prefix after it also picks a look, prints ok / FAIL a line per check, and shoots the pick.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad2265 import LAUNCHER  # noqa: E402

# the stock Godzilla LE 1.17.0 card image
NAME = sys.argv[sys.argv.index("--name") + 1] if "--name" in sys.argv else "Godzilla Extract"
VERSION = sys.argv[sys.argv.index("--version") + 1] if "--version" in sys.argv else "1.17.0"
CARD = os.path.abspath(sys.argv[sys.argv.index("--card") + 1]) if "--card" in sys.argv else ""


def main():
    repo, out, src = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2410-")
    project = os.path.join(scratch, NAME)
    shutil.copytree(src, project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": VERSION}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": CARD, "extract_input": "", "era": "spike2"}}}, f)
    _proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    bad = []

    def ok(what, good, got=""):
        print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
        if not good:
            bad.append(what)

    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1000})
        page.set_default_timeout(20000)
        page.on("pageerror", lambda e: ok("no page error", False, str(e)))
        page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                             " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
        page.goto(url)
        page.wait_for_function("window.__padReady === true", timeout=60000)
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike2")
        api("ui.select_tab", "playopts")
        page.wait_for_selector(".goto-captions", state="attached", timeout=40000)
        ok("captions switched on", api("modes.set_captions", True) is True)
        time.sleep(1.5)

        for _ in range(4):
            got = page.get_by_role("button", name="Got it")
            if got.count():
                got.first.click()
                time.sleep(0.3)

        def shoot(name):
            page.locator(".goto-captions").first.scroll_into_view_if_needed()
            time.sleep(0.6)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))

        shoot("playopts")
        if prefix == "after":
            for key, value in (("size", 2), ("place", 1), ("color", 1), ("back", 2)):
                page.locator('.cap-look [data-look="%s"][data-value="%d"]' % (key, value)).first.click()
                time.sleep(0.4)
            until = time.time() + 20                    # a busy PC serves the clicks late, one after the other
            while True:
                with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
                    kept = json.load(f).get("caption_look")
                if kept and len(kept) == 4 or time.time() > until:
                    break
                time.sleep(0.3)
            ok("the look is kept", kept == {"size": 2, "place": 1, "color": 1, "back": 2}, kept)
            shoot("playopts_look")
        api("ui.select_tab", "svcmenu")
        page.wait_for_function("() => document.body.innerText.includes('Spoken Scores') &&"
                               " !document.body.innerText.includes('Reading the game')", timeout=90000)
        time.sleep(1.5)
        row = page.get_by_text("Captions", exact=True)
        if row.count():
            row.first.scroll_into_view_if_needed()
        time.sleep(0.6)
        page.screenshot(path=os.path.join(out, "%s_svcmenu.png" % prefix))
    os._exit(1 if bad else 0)


if __name__ == "__main__":
    main()
