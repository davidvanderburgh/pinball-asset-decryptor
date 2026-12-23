"""PAD-2291 proof shots: the Write tab, the gear menu's switches and the build queue window.

    python scripts/shot_pad2291.py <out-dir> <prefix> [write-tab settings-menu build-queue ...]

Writes <out-dir>/<prefix>_<screen>.png. The projects and originals are empty stand-ins in a scratch folder, so
nothing is built. PAD_SHOT_ZOOM (1.1) and PAD_SHOT_THEME (dark) change the look.
"""

import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

PROJECTS = [("Godzilla Pro", "stern", "godzilla_pro-1_17_0.img"), ("Godzilla LE", "stern", "godzilla_le-1_17_0.img"),
            ("Alice Cooper", "spooky", "alice_cooper.img")]


def make_settings(scratch):
    """Settings naming three small projects, the first one open."""
    mfrs, recents = {}, []
    out = os.path.join(scratch, "Builds")
    os.makedirs(out, exist_ok=True)
    for name, key, original in PROJECTS:
        folder = os.path.join(scratch, "Projects", name)
        os.makedirs(folder, exist_ok=True)
        image = os.path.join(scratch, "Originals", original)
        os.makedirs(os.path.dirname(image), exist_ok=True)
        with open(image, "wb") as f:
            f.write(b"\0" * 1024)
        with open(os.path.join(folder, ".checksums.md5"), "w", encoding="utf-8") as f:
            f.write("d41d8cd98f00b204e9800998ecf8427e  audio/idx0001.wav\n")
        recents.append((folder, key, image))
        mfrs.setdefault(key, {"extract_input": image, "write_upd": image, "extract_output": folder,
                              "write_assets": folder, "write_output": out})
    s = {"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": "stern",
         "manufacturers": mfrs, "theme": os.environ.get("PAD_SHOT_THEME", "dark")}
    path = os.path.join(scratch, "settings_in.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    return path, recents, out


def main():
    out_dir, prefix = sys.argv[1], sys.argv[2]
    screens = sys.argv[3:] or ["write-tab", "settings-menu", "build-queue"]
    from playwright.sync_api import sync_playwright
    scratch = tempfile.mkdtemp(prefix="pad2291_", dir=os.environ.get("PAD_SHOT_SCRATCH") or None)
    settings, projects, builds = make_settings(scratch)
    if prefix != "before":
        sys.path.insert(0, REPO)
        make_queue(scratch, projects, builds)
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 1180})
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            page.goto(url + "&motion=0")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "shell.zoom", float(os.environ.get("PAD_SHOT_ZOOM", "1.1")))
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(2)

            def save(screen):
                path = os.path.join(out_dir, "%s_%s.png" % (prefix, screen))
                page.screenshot(path=path)
                print(path, flush=True)

            if "write-tab" in screens:
                save("write-tab")
            if "settings-menu" in screens:
                page.click(".sx-gear button")
                time.sleep(0.5)
                row = page.query_selector("text=Jobs") if prefix != "before" else None
                if row:
                    row.hover()
                    time.sleep(0.5)
                save("settings-menu")
                page.keyboard.press("Escape")
                page.keyboard.press("Escape")
            if "build-queue" in screens and prefix != "before":
                shoot_queue(page, url, save)
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


def make_queue(scratch, projects, builds):
    """The queue file the app starts with: one of each kind of row."""
    from pinball_decryptor.core import build_queue, project_file
    rows = []
    states = [("done", ""), ("needs you", "A file named:\n\n    godzilla_le-1_17_0-modified.raw\n\nalready exists in:\n"
                                          + builds + "\n\nBuilding will overwrite it.\n\nContinue?"), ("waiting", "")]
    now = time.time()
    for n, ((folder, key, image), (state, note)) in enumerate(zip(projects, states), 1):
        stem = os.path.splitext(os.path.basename(image))[0]
        project_file.save(project_file.anchor_path(folder), manufacturer_key=key, paths={}, extract_options={},
                          stock_image=image, write_filename=stem + "-modified.raw")
        rows.append({"id": n, "folder": folder, "name": os.path.basename(folder), "mfr": key, "original": image,
                     "output_dir": builds, "filename": stem + "-modified.raw",
                     "output": os.path.join(builds, stem + "-modified.raw"), "options": {}, "agreed": [], "state": state,
                     "note": note, "question": build_queue.EXISTS_TITLE if state == "needs you" else "",
                     "started": now - 1500, "finished": now if state != "waiting" else None})
    path = os.path.join(scratch, "cfg", "pinball_decryptor", "build_queue.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"rows": rows}, f)


def shoot_queue(page, url, save):
    webui_shot.api(url, "write.queue_open")
    time.sleep(1.5)
    save("build-queue")


if __name__ == "__main__":
    main()
