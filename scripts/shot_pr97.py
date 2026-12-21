"""PR #97 (PAD-2238) proof shots: replacements whose file can't be found.

    python scripts/shot_pr97.py <repo to run> <out dir> --prefix before|after [--work <dir>] [--source <project>]

A scratch copy of an extracted project (default the acdc one on the Desktop: its own files, every image, three clips
and six sounds).  A first pass opens it with no picks and notes the first slot of the Images, Video and Audio tabs
(saved to <work>/rels.json, so the before and after runs use the same slots).  The sidecar then records a pick for
each that points at a file on a drive that is not there (the picture with Keep size on), and the project is opened
again.  Shots, each with the mouse on the first row's Replacement: <prefix>_images.png, <prefix>_video.png,
<prefix>_audio.png.  Also prints the sidecar after the tabs were shown and Show filters touched (main drops the picks).
"""
import json
import os
import shutil
import site
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

OWN = (".extract_source.json", ".pinproj", ".pad-lineage.json")
GONE = {"image": r"Z:\NAS\acdc\new_title.png", "video": r"Z:\NAS\acdc\new_intro.mp4",
        "audio": r"Z:\NAS\acdc\new_callout.wav"}
TABS = (("images", "image", ".img-rep"), ("video", "video", ".vid-rep"), ("audio", "audio", ".aud-rep"))


def scratch(source, where, staged):
    if os.path.isdir(where):
        shutil.rmtree(where)
    os.makedirs(where)
    for name in OWN:
        if os.path.isfile(os.path.join(source, name)):
            shutil.copy2(os.path.join(source, name), os.path.join(where, name))
    shutil.copytree(os.path.join(source, "images"), os.path.join(where, "images"))
    for sub, n in (("video", 3), ("audio", 6)):
        os.makedirs(os.path.join(where, sub))
        for f in sorted(os.listdir(os.path.join(source, sub)))[:n]:
            shutil.copy2(os.path.join(source, sub, f), os.path.join(where, sub, f))
    with open(os.path.join(where, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(staged, f)
    return where


def settings_for(project, out):
    src = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(src, encoding="utf-8") as f:
        s = json.load(f)
    s["projects"] = [{"folder": project, "manufacturer": "stern", "last_opened": "2099-01-01 00:00"}] + [
        p for p in s.get("projects", []) if p.get("folder") != project]
    path = os.path.join(out, "settings_pr97.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    return path


def first_rel(st, tab):
    sub = st.get(tab) or {}
    rows = sub.get("rows_0") if tab == "images" else sub.get("rows")
    for r in rows or ():
        if isinstance(r, dict) and not r.get("g"):
            return {"video": r.get("rel"), "images": r.get("r")}.get(tab, r.get("k"))
    return None


def session(repo, project, work, fn):
    scratch_dir = tempfile.mkdtemp(prefix="pr97-")
    proc, url = webui_shot.start_server(settings_for(project, work), scratch_dir,
                                        extra_env={"PYTHONPATH": repo + os.pathsep + site.getusersitepackages()})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            t = threading.Thread(target=lambda: webui_shot.api(
                url, "ui.call_back", "on_open_recent_project", project), daemon=True)
            t.start()
            t.join(120)
            fn(page, url)
            browser.close()
    finally:
        proc.terminate()


def wait_rows(url, tab, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        rel = first_rel(webui_shot.state(url), tab)
        if rel:
            return rel
        time.sleep(2)
    sub = webui_shot.state(url).get(tab) or {}
    print("no rows on", tab, {k: str(v)[:160] for k, v in sub.items()
                              if k in ("nchunks", "status", "empty", "total", "shown", "scanning", "dir")
                              or k.startswith("rows")}, flush=True)
    return None


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d: sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d  # noqa: E731
    prefix = arg("--prefix", "after")
    work = os.path.abspath(arg("--work", out))
    source = arg("--source", os.path.expandvars(r"%USERPROFILE%\OneDrive\Desktop\acdc"))
    os.makedirs(out, exist_ok=True)
    os.makedirs(work, exist_ok=True)
    webui_shot.REPO = repo
    project = os.path.join(work, "scratch_" + prefix, "acdc")
    rels_file = os.path.join(work, "rels.json")
    if not os.path.isfile(rels_file):
        scratch(source, project, {})
        rels = {}

        def find(page, url):
            for tab, kind, _sel in TABS:
                webui_shot.api(url, "ui.select_tab", tab)
                rels[kind] = wait_rows(url, tab)
        session(repo, project, work, find)
        print("slots:", rels, flush=True)
        if not all(rels.values()):
            raise SystemExit("a tab showed no rows")
        with open(rels_file, "w", encoding="utf-8") as f:
            json.dump(rels, f)
    with open(rels_file, encoding="utf-8") as f:
        rels = json.load(f)
    staged = {kind: {rels[kind]: GONE[kind]} for kind in GONE}
    staged["image_keep_size"] = [rels["image"]]
    scratch(source, project, staged)

    def shoot(page, url):
        for tab, kind, sel in TABS:
            webui_shot.api(url, "ui.select_tab", tab)
            wait_rows(url, tab)
            page.wait_for_timeout(4000)
            btn = page.locator(sel).first
            if btn.count():
                btn.hover()
                page.wait_for_timeout(1500)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, tab)))
            page.mouse.move(5, 5)
        for call in ("images.set_show", "video.set_change_filter", "audio.set_show"):
            try:
                webui_shot.api(url, call, "All")
            except Exception as e:  # noqa: BLE001
                print(call, "->", repr(e)[:120], flush=True)
        time.sleep(3)
    session(repo, project, work, shoot)
    with open(os.path.join(project, ".staged_changes.json"), encoding="utf-8") as f:
        side = json.load(f)
    print("sidecar after:", {k: side.get(k) for k in ("image", "image_keep_size", "video", "audio")}, flush=True)


if __name__ == "__main__":
    main()
