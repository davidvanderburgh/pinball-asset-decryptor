"""PAD-2582 proof: the Retheme map while a project is counted for the first time.

    python scripts/shot_pad2582.py <out-dir> <before|after> <project> [--light] [--gif]

The count is held for three seconds, so the still shows the page as it waits.  The project is only read.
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
REPO = os.environ.get("PAD_SHOT_REPO") or HERE             # other code to shoot: the code before the change
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402
from shot_pad2273 import HINT  # noqa: E402
from shot_pad2288 import wait  # noqa: E402
from shot_pad2300 import Take  # noqa: E402

webui_shot.REPO = REPO

LAUNCHER = """
import sys, time
sys.path.insert(0, %r)
from pinball_decryptor.core import retheme_map as RM
gather = RM.gather
def held(*a, **k):
    time.sleep(3)
    return gather(*a, **k)
RM.gather = held
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out"), ap.add_argument("prefix"), ap.add_argument("project")
    ap.add_argument("--light", action="store_true"), ap.add_argument("--gif", action="store_true")
    ap.add_argument("--maker", default="stern")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2582-")
    src, run = os.path.join(scratch, "settings.json"), os.path.join(scratch, "run.py")
    theme = "light" if a.light else "dark"
    with open(src, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "theme": theme, "last_manufacturer": a.maker,
                   "manufacturers": {a.maker: {"extract_output": a.project, "write_assets": a.project}}}, f)
    with open(run, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    proc, url = webui_shot.start_server(src, scratch, app_cmd=[sys.executable, run], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = webui_shot.api
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            api(url, "ui.pick_manufacturer", a.maker)
            api(url, "ui.set_theme", theme)
            page = b.new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            page.goto(url + ("&" if "?" in url else "?") + "motion=1")
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_timeout(1500)
            take = Take(page)
            if a.gif:
                take.start()
                page.wait_for_timeout(500)
            api(url, "ui.select_tab", "retheme")
            name = "retheme-map-counting" + ("-light" if a.light else "")
            page.wait_for_timeout(1300)
            print("counting:", webui_shot.state(url)["retheme"]["busy"])
            if not a.gif:
                page.screenshot(path=os.path.join(a.out, "%s_%s.png" % (a.prefix, name)))
            tops = "() => [...document.querySelectorAll('.page .card, .page tbody tr')].map((e) => Math.round(e.getBoundingClientRect().top))"
            print("tops while counting:", page.evaluate(tops)[:14])
            s = wait(url, "retheme", lambda s: s.get("all") and not s.get("busy"), 90)
            page.wait_for_timeout(1600)
            print("tops when counted:  ", page.evaluate(tops)[:14], "modes", len(s["modes"]))
            if a.gif:
                take.save(os.path.join(a.out, "%s_%s-motion.gif" % (a.prefix, name)), time.time())
            else:
                page.screenshot(path=os.path.join(scratch, "done.png"))
    finally:
        proc.kill()
        proc.wait(10)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
