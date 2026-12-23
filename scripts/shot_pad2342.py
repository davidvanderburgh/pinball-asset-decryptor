"""PAD-2342 proof: the Share reel window makes a video, and Chrome plays it.

    python scripts/shot_pad2342.py <out-dir> <project copy> <folder of card images> <title> [--light]

Give it a COPY of a project: the app writes its caches there.  Every step is a click in the page; the video is saved
beside the project.
"""

import argparse
import json
import os
import pathlib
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


def main():
    ap = argparse.ArgumentParser()
    for n in ("out", "project", "cards", "title"):
        ap.add_argument(n)
    ap.add_argument("--light", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2342-")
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
    name = lambda s: os.path.join(a.out, "after_%s%s.png" % (s, "-light" if a.light else ""))  # noqa: E731
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome")
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "ui.set_theme", theme)
            page = b.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.select_tab", "retheme")
            wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"))
            page.wait_for_timeout(1500)
            page.screenshot(path=name("retheme-map"))
            page.get_by_role("button", name="Share reel…").click()
            card = wait(url, "shellx", lambda s: s.get("reel") and not s["reel"]["finding"])["reel"]["card"]
            print("card found:", card)
            page.locator(".sx-reel input").first.fill(a.title)
            page.wait_for_timeout(600)
            page.screenshot(path=name("share-reel"))
            if a.light:
                return
            out = os.path.join(os.path.dirname(os.path.normpath(a.project)), "%s reel.mp4" % a.title)
            if os.path.exists(out):
                os.remove(out)
            page.get_by_role("button", name="Make video…").click()
            page.get_by_role("button", name="Save", exact=True).click()
            t = time.time()
            wait(url, "shellx", lambda s: (s.get("job") or {}).get("frac", 0) > 0.6)
            page.screenshot(path=name("making"))
            page.get_by_text("The video is saved").wait_for(timeout=300000)
            print("made in %.1f s: %s" % (time.time() - t, out))
            page.screenshot(path=name("saved"))
            page.get_by_role("button", name="No", exact=True).click()
            page.wait_for_timeout(300)
            print("page errors:", errors)
            page.goto(pathlib.Path(out).as_uri())
            page.wait_for_timeout(4000)
            print("in Chrome:", page.evaluate("""() => { const v = document.querySelector('video');
                return [v.readyState, v.currentTime, v.duration, v.videoWidth, v.videoHeight, v.error && v.error.message,
                        v.webkitAudioDecodedByteCount, v.getVideoPlaybackQuality().totalVideoFrames] }"""))
    finally:
        proc.kill()
        proc.wait(10)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
