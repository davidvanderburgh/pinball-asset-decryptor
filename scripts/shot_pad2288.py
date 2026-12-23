"""PAD-2288 proof: the Retheme map, and a list opened from it.

    python scripts/shot_pad2288.py <out-dir> <before|after> <project copy> [--light] [--gif]

Give it a COPY of a project: the app writes its caches there.  PAD_SHOT_REPO names other code to shoot (the code before
the change, which has no such tab: its rail and its Video tab are taken).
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
REPO = os.environ.get("PAD_SHOT_REPO") or HERE
sys.path.insert(0, os.path.join(REPO, "scripts"))
sys.path.insert(1, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402
from shot_pad2273 import HINT  # noqa: E402
from shot_pad2300 import Take  # noqa: E402

webui_shot.REPO = REPO


def wait(url, ns, ok, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        st = webui_shot.state(url).get(ns) or {}
        if ok(st):
            return st
        time.sleep(0.3)
    raise SystemExit("%s never got there" % ns)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("prefix"), ap.add_argument("project")
    ap.add_argument("--light", action="store_true"), ap.add_argument("--gif", action="store_true")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2288-")
    src = os.path.join(scratch, "settings.json")
    with open(src, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": "light" if a.light else "dark", "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": a.project, "write_assets": a.project}}}, f)
    proc, url = webui_shot.start_server(src, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    name = lambda s: os.path.join(a.out, "%s_%s%s.png" % (a.prefix, s, "-light" if a.light else ""))  # noqa: E731
    api = webui_shot.api
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            api(url, "ui.pick_manufacturer", "stern")
            api(url, "ui.set_theme", "light" if a.light else "dark")
            page = b.new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            page.goto(url + ("&" if "?" in url else "?") + "motion=1" if a.gif else url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if a.prefix == "before":
                api(url, "ui.select_tab", "video")
                wait(url, "video", lambda s: s.get("rows") and not s.get("scanning"))
                page.wait_for_timeout(2500)
                page.screenshot(path=name("retheme-map"))
                return
            if a.gif:
                api(url, "ui.select_tab", "retheme")
                wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"))
                api(url, "ui.select_tab", "color")
                page.wait_for_timeout(1200)
                take = Take(page)
                take.start()
                page.wait_for_timeout(500)
                api(url, "ui.select_tab", "retheme")
                page.wait_for_timeout(2600)
                take.save(os.path.join(a.out, "after_retheme-map-motion.gif"), time.time())
                return
            api(url, "ui.select_tab", "retheme")
            wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"))
            page.wait_for_timeout(1500)
            page.screenshot(path=name("retheme-map"))
            mode = next((m for m in webui_shot.state(url)["retheme"]["modes"] if m["needs"] and m["mode"]), None)
            api(url, "retheme.open", "clips", "total", mode and mode["mode"])
            wait(url, "video", lambda s: s.get("pick") and s.get("rows") and not s.get("scanning"))
            page.wait_for_timeout(2500)
            page.screenshot(path=name("opened-list"))
            row = page.locator(".mark-cell").first
            row.click(button="right")
            page.wait_for_timeout(500)
            page.get_by_text("Mark as", exact=True).first.hover()
            page.wait_for_timeout(700)
            page.screenshot(path=name("mark-menu"))
    finally:
        proc.kill()
        proc.wait(10)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
