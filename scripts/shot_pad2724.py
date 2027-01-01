"""PAD-2724 proof: the share reel comes together on a film strip, a clip is dragged off it, a playhead draws it.

    python scripts/shot_pad2724.py <out-dir> <project copy> <folder of card images> <title> [--light | --motion]

Give it a COPY of a project: the app writes its caches there.  ``--motion`` records the window at real speed (a .webm
in <out-dir>, with the times of its steps) and keeps the video; the other two take the stills.  The clip taken off is
printed, and is not in the video.
"""

import argparse
import json
import os
import shutil
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402
from shot_pad2273 import HINT  # noqa: E402
from shot_pad2288 import wait  # noqa: E402

SIZE = {"width": 1200, "height": 640}
#: a pointer for the recording, which has none of its own
POINTER = """addEventListener('DOMContentLoaded', () => { const c = document.createElement('div');
  c.style.cssText = 'position:fixed;z-index:9999;width:16px;height:16px;margin:-8px;border-radius:50%;pointer-events:none;' +
    'background:rgba(255,255,255,.75);box-shadow:0 0 0 2px #000a';
  document.body.appendChild(c);
  addEventListener('pointermove', (e) => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px'; }, true); });"""


def main():
    ap = argparse.ArgumentParser()
    for n in ("out", "project", "cards", "title"):
        ap.add_argument(n)
    ap.add_argument("--light", action="store_true")
    ap.add_argument("--motion", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2724-")
    src = os.path.join(scratch, "settings.json")
    theme = "light" if a.light else "dark"
    with open(src, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": theme, "last_manufacturer": "stern", "manufacturers": {
            "stern": {"extract_output": a.project, "write_assets": a.project}},
            "path_history": {"stern": {"extract_input": [a.cards]}}}, f)
    proc, url = webui_shot.start_server(src, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = webui_shot.api
    shot = lambda s: page.screenshot(path=os.path.join(a.out, "after_%s%s.png" % (s, "-light" if a.light else "")))  # noqa: E731
    reel = lambda s: s.get("reel") or {}  # noqa: E731
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome")
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "ui.set_theme", theme)
            size = SIZE if a.motion else {"width": 1440, "height": 1000}
            ctx = b.new_context(viewport=size, **({"record_video_dir": scratch, "record_video_size": size} if a.motion else {}))
            page = ctx.new_page()
            t0 = time.time()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            if a.motion:
                page.add_init_script(POINTER)
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.select_tab", "retheme")
            wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"))
            page.wait_for_timeout(1500)
            page.get_by_role("button", name="Share reel…").click()
            wait(url, "shellx", lambda s: s.get("reel") and not s["reel"]["finding"])
            page.locator(".sx-reel input").first.fill(a.title)
            page.wait_for_timeout(600)
            mark = lambda what: print("%6.2f %s" % (time.time() - t0, what), flush=True)  # noqa: E731
            if not a.motion:
                shot("share-reel")
            mark("choose")
            page.get_by_role("button", name="Choose clips").click()
            wait(url, "shellx", lambda s: reel(s).get("step") == "ready")
            mark("ready")
            page.wait_for_timeout(2000)
            if not a.motion:
                shot("share-reel-strip")
            tiles = page.locator(".sxr-tile.take")
            box = tiles.nth(4).bounding_box()
            gone = tiles.nth(4).get_attribute("data-key")
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(x - 160, y + 120)
            page.mouse.move(x, y, steps=20)
            page.mouse.down()
            for i in range(1, 31):
                page.mouse.move(x + i, y - i * 3.4)
                page.wait_for_timeout(25)
            page.wait_for_timeout(500)
            if not a.motion:
                shot("share-reel-drag")
            page.mouse.up()
            page.wait_for_timeout(1200)
            print("left out:", gone)
            if a.light:
                print("page errors:", errors)
                return
            mark("make")
            out = os.path.join(os.path.dirname(os.path.normpath(a.project)), "%s reel.mp4" % a.title)
            if os.path.exists(out):
                os.remove(out)
            page.get_by_role("button", name="Make video…").click()
            page.get_by_role("button", name="Save", exact=True).click()
            mark("drawing")
            wait(url, "shellx", lambda s: (s.get("job") or {}).get("frac", 0) > 0.55)
            if not a.motion:
                shot("share-reel-drawing")
            page.get_by_text("The video is saved").wait_for(timeout=300000)
            mark("saved")
            page.wait_for_timeout(1200)
            print("page errors:", errors)
            if a.motion:
                film = page.video.path()
                ctx.close()
                shutil.copy(film, os.path.join(a.out, "motion.webm"))
    finally:
        proc.kill()
        proc.wait(10)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
