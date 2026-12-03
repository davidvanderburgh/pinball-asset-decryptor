r"""PAD-1865 proof: the Animal shelters window's footer, before/after.

    python scripts/shot_pad1865.py --out <dir> --tag before|after

Serves THIS tree's app against shot_pad754's seeded stand-in for the
donations service, opens the window and shoots it, with the Star on GitHub
button's tooltip showing when the tree has it.  The button is never
clicked: that would open a browser window.
"""

import argparse
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad754 import Fake  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--tag", required=True)
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)
    service = Fake().start().url
    scratch = tempfile.mkdtemp(prefix="pad1865-")
    proc, url = webui_shot.start_server("", scratch,
                                        extra_env={"PAD_DONATIONS_URL": service})
    errors = []
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1100})
            page.on("pageerror", lambda e: errors.append("pageerror: %s" % e))
            page.on("console", lambda m: errors.append("console.error: %s" % m.text)
                    if m.type == "error" else None)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            keys = [m["key"] for m in webui_shot.state(url)["shell"]["mfrs"]]
            pick = [k for k in keys if "stern" in k.lower()] or keys
            webui_shot.api(url, "ui.pick_manufacturer", pick[0])
            for _ in range(40):
                d = webui_shot.state(url).get("shellx", {}).get("donations")
                if d and d.get("known"):
                    break
                time.sleep(0.25)
            webui_shot.api(url, "ui.settings_action", "donations")
            page.wait_for_selector(".sx-don", timeout=15000)
            time.sleep(1.5)
            star = page.query_selector(".modal .ft button:has-text('Star on GitHub')")
            if star:
                star.hover()
                time.sleep(1.2)
            path = os.path.join(args.out, "%s_shelters_window.png" % args.tag)
            page.screenshot(path=path)
            print("shot", path, "star button:", bool(star), flush=True)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                               # noqa: BLE001
            proc.kill()
    for e in errors:
        print("ERROR", e)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
