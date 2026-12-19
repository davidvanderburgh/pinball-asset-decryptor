"""PAD-2211 screenshots: the Images tab on one frame of D&D Pro's Owlbear_Hit, picked at 2400x1350.

    python scripts/shot_pad2211.py <repo> <out dir> --prefix before|after --project DIR [--frames DIR]

Copies the mini project DIR (the real D&D Pro 1.11 scene with its pictures) to a fresh scratch
folder beside <out dir>, stages a 2400x1350 pick for radimg_356x384_c78b5c24 kept at its own size
(what Franken Pinball had), serves the app from <repo> on scratch settings and shoots the Images
tab with that picture selected (<prefix>_images_hint.png).  With --frames (after code only) it
presses Replace animation with the folder picker answering DIR, shoots the confirm dialog
(after_replace_animation.png), says Yes and shoots the tab again (after_animation_done.png).
"""
import json
import os
import shutil
import site
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

W, H = 1500, 950
REL = "images/scene_textures/radimg_356x384_c78b5c24.png"

WRAPPER = r'''
import os, runpy, sys
sys.path.insert(0, os.environ["PAD2211_REPO"])
from pinball_decryptor.webui import window
window.WebWindow.ask_folder = lambda self, key, title, initialdir=None: os.environ.get("PAD2211_FOLDER", "")
sys.argv = [os.path.join(os.environ["PAD2211_REPO"], "Pinball Asset Decryptor.pyw")] + sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
'''


def _pick_picture(path):
    from PIL import Image, ImageDraw
    im = Image.new("RGBA", (2400, 1350), (40, 120, 200, 255))
    d = ImageDraw.Draw(im)
    d.ellipse((700, 200, 1700, 1200), fill=(240, 240, 240, 255))
    d.rectangle((0, 0, 2399, 1349), outline=(255, 200, 0, 255), width=24)
    im.save(path)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    src = sys.argv[sys.argv.index("--project") + 1]
    frames = sys.argv[sys.argv.index("--frames") + 1] if "--frames" in sys.argv else ""
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "shot_%s" % prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    project = os.path.join(scratch, "project")
    shutil.copytree(src, project)
    pick = os.path.join(scratch, "bunny_2400x1350.png")
    _pick_picture(pick)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"image": {REL: pick}, "image_keep_size": [REL], "image_place_own": [REL]}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    wrapper = os.path.join(scratch, "wrap.py")
    with open(wrapper, "w", encoding="utf-8") as f:
        f.write(WRAPPER)
    userbase = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, wrapper],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": userbase,
                   "PAD2211_REPO": repo, "PAD2211_FOLDER": frames})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    shot = lambda page, name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))  # noqa: E731
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": W, "height": H})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            api("ui.select_tab", "images")
            time.sleep(4)
            for _ in range(60):
                st = webui_shot.state(url).get("images", {})
                if not st.get("scanning"):
                    break
                time.sleep(1)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if got.count() and got.first.is_visible():
                    got.first.click()
                    time.sleep(0.5)
            print("select:", api("images.select", REL), flush=True)
            time.sleep(4)
            pv = webui_shot.state(url).get("images", {}).get("preview") or {}
            print("keep:", (pv.get("keep") or {}).get("text"), flush=True)
            print("anim:", pv.get("anim"), flush=True)
            shot(page, "images_hint")
            if frames:
                res = {}
                t = threading.Thread(target=lambda: res.update(n=api("images.from_animation", REL)), daemon=True)
                t.start()
                dlg = page.get_by_role("button", name="Yes")
                dlg.first.wait_for(state="visible", timeout=30000)
                time.sleep(1)
                shot(page, "replace_animation")
                dlg.first.click()
                t.join(120)
                print("replaced:", res, flush=True)
                time.sleep(4)
                api("images.select", REL)
                time.sleep(4)
                pv = webui_shot.state(url).get("images", {}).get("preview") or {}
                print("after keep:", pv.get("keep"), "rep:", pv.get("rep"), flush=True)
                page.mouse.move(5, 5)
                time.sleep(1)
                shot(page, "animation_done")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
