"""PAD-2135 screenshots: the Video tab's right-click menu on a clip, JJP (Godfather), Spooky (Halloween) and Pinball
Brothers (Predator).

    python scripts/shot_pad2135.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings, one maker at a time, with a scratch project holding one short clip at
the game's own path (made with ffmpeg; nothing of the maker's is copied). Right-clicks the clip's row and, when the
menu has it, opens Random clips. Shoots <prefix>_video_<mfr>.png. Nothing is written to a card.
"""
import json
import os
import site
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

MAKERS = [
    ("jjp", "graphics/Attract Mode/Drip_quick.webm", "Drip_quick", {}),
    ("spooky", "main_Data/StreamingAssets/Video/fangclub.webm", "fangclub",
     {".spooky_meta": json.dumps({"game": "Halloween"}), "uptest/version_1.18.1.txt": "1.18.1\n"}),
    ("pb", "opt/game/media/Animations/amode/OOM_ATTRACT_HSTD_1.mp4", "OOM_ATTRACT_HSTD_1", {}),
]


def make_project(root, rel, extra):
    p = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(p), exist_ok=True)
    codec = ["-c:v", "libvpx", "-b:v", "200k"] if p.endswith(".webm") else ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=2"]
                   + codec + [p], check=True)
    for k, v in extra.items():
        q = os.path.join(root, *k.split("/"))
        os.makedirs(os.path.dirname(q), exist_ok=True)
        with open(q, "w", encoding="utf-8") as f:
            f.write(v)


def shoot(repo, out, prefix, mfr, rel, name, extra):
    scratch = tempfile.mkdtemp(prefix="pad2135-%s-" % mfr)
    project = os.path.join(scratch, "project")
    make_project(project, rel, extra)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_SPOOKY_MODES_DIR": os.path.join(scratch, "spooky_modes"),
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", mfr)
        api("ui.set", "write", "assets", project)
        api("ui.select_tab", "video")
        time.sleep(5)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            row = page.locator(".vid-tblwrap .tr", has_text=name).first
            try:
                row.wait_for(timeout=30000)
            except Exception:
                page.screenshot(path=os.path.join(out, "debug_%s_%s.png" % (prefix, mfr)))
                raise
            row.click(button="right")
            time.sleep(1)
            items = [t.strip() for t in page.locator(".menu [role=menuitem]").all_inner_texts()]
            print(mfr, "menu:", items, flush=True)
            rc = page.locator(".menu [role=menuitem]", has_text="Random clips")
            if rc.count():
                rc.first.hover()
                time.sleep(1)
                print(mfr, "submenu:", [t.strip() for t in page.locator(".menu [role=menuitem]").all_inner_texts()
                                        if "random" in t.lower() or "why" in t.lower()], flush=True)
            page.screenshot(path=os.path.join(out, "%s_video_%s.png" % (prefix, mfr)))
            print(mfr, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else ""
    for m in MAKERS:
        if not only or m[0] == only:
            shoot(repo, out, prefix, *m)


if __name__ == "__main__":
    main()
