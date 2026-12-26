"""PAD-2503 proof shots: the Machine screen page and the phone page, in the real app on scratch settings.

    python scripts/shot_pad2503.py <out-dir> <prefix> <maker> <picture.png> [spike3] [--repo DIR]
"""
import argparse
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("maker")
    ap.add_argument("picture")
    ap.add_argument("era", nargs="?", default="")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    a = ap.parse_args()
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2503_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    spec = {"repo": a.repo, "branch": os.path.dirname(HERE), "picture": a.picture, "spike3": a.era == "spike3"}
    proc, url = webui_shot.start_server(settings, scratch,
                                        app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2503_host.py")],
                                        extra_env={"PAD2503": json.dumps(spec), "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    name = a.prefix + "_%s_" + (a.era or a.maker) + ".png"
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            app = browser.new_page(viewport={"width": 1280, "height": 1000})
            app.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", a.maker)
            if a.era:
                ask("ui.set_era", a.era)
            time.sleep(1)
            ask("ui.select_tab", "network")
            ask("network.set_address", "192.168.1.40")
            print([s["key"] for s in webui_shot.state(url)["network"]["subs"]])
            ask("network.open_sub", "screen")
            if webui_shot.state(url)["network"]["sub"] == "screen":
                ask("network.start_live")
                time.sleep(5)
            else:
                time.sleep(2)
            for label in ("Got it", "Hide log"):
                b = app.get_by_role("button", name=label)
                if b.count():
                    b.first.click()
            time.sleep(0.7)
            app.screenshot(path=os.path.join(a.out, name % "machine-screen"))
            if webui_shot.state(url)["network"].get("screen_live"):
                ask("network.stop_live")
                time.sleep(1.5)
                print(webui_shot.state(url)["network"]["screen_note"])
            ask("network.open_sub", "phone")
            ask("network.phone_set", True)
            link = ""
            for _ in range(100):
                link = webui_shot.state(url)["network"]["phone"]["link"]
                if link:
                    break
                time.sleep(0.1)
            port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
            phone = browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            phone.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
            time.sleep(2)
            b = phone.locator("#screen-button")
            if b.is_visible():
                b.click()
                time.sleep(5)
                phone.locator("#screen").scroll_into_view_if_needed()
            phone.screenshot(path=os.path.join(a.out, name % "phone-page"))
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
