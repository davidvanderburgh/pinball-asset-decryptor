"""PAD-2407 proof: the Share reel window and the Replace Video list on a maker other than Stern Spike 2.

    python scripts/shot_pad2407.py <out-dir> <maker key> <project copy> <title> <name> [--reel] [--prefix before]

Give it a COPY of a project: the app writes its caches there.  Run the same file from an older checkout for the
"before" pictures.
"""

import argparse
import json
import os
import shutil
import site
import sys
import tempfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402
from shot_pad2273 import HINT  # noqa: E402
from shot_pad2288 import wait  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    for n in ("out", "maker", "project", "title", "name"):
        ap.add_argument(n)
    ap.add_argument("--reel", action="store_true")
    ap.add_argument("--prefix", default="after")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2407-")
    src = os.path.join(scratch, "settings.json")
    with open(src, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "dark", "last_manufacturer": a.maker, "manufacturers": {
            a.maker: {"extract_output": a.project, "write_assets": a.project}}}, f)
    _proc, url = webui_shot.start_server(src, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = webui_shot.api
    name = lambda s: os.path.join(a.out, "%s_%s-%s.png" % (a.prefix, s, a.name))  # noqa: E731
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="chrome")
            api(url, "ui.pick_manufacturer", a.maker)
            page = b.new_page(viewport={"width": 1440, "height": 900})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if not a.reel:
                api(url, "ui.select_tab", "video")
                page.locator(".vid-rowplay").first.wait_for(timeout=120000)
                page.wait_for_timeout(6000)
                page.screenshot(path=name("video-origin"))
                print("page errors:", errors)
                return
            api(url, "ui.select_tab", "retheme")
            wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"))
            page.get_by_role("button", name="Share reel…").click()
            wait(url, "shellx", lambda s: s.get("reel") and not s["reel"]["finding"])
            page.locator(".sx-reel input").first.fill(a.title)
            page.wait_for_timeout(600)
            page.screenshot(path=name("share-reel"))
            out = os.path.join(os.path.dirname(os.path.normpath(a.project)), "%s reel.mp4" % a.title)
            if os.path.exists(out):
                os.remove(out)
            page.get_by_role("button", name="Make video…").click()
            page.get_by_role("button", name="Save", exact=True).click()
            page.get_by_text("The video is saved").wait_for(timeout=300000)
            page.screenshot(path=name("saved"))
            print("saved:", out, os.path.getsize(out), "page errors:", errors)
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
