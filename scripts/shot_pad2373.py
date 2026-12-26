"""PAD-2373 screenshots: remote buttons on Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American and Dutch.

    python scripts/shot_pad2373.py <out dir> [--prefix before|after] [--repo DIR] [--only <name>]

The real app on scratch settings with stand-in games (shot_pad2467_host.py keeps the phone page on this computer).
Nothing is written to a machine: the address is a documentation one.
"""
import argparse
import json
import os
import re
import shutil
import site
import subprocess
import sys
import tempfile
import time

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))
#: name -> (maker, the Network page, a phone's view of it)
SHOTS = {"remote-buttons-jjp": ("jjp", "screen", False), "remote-buttons-spooky": ("spooky", "screen", False),
         "remote-buttons-question": ("spooky", "screen", False),
         "phone-page-jjp": ("jjp", "phone", True), "phone-page-spooky": ("spooky", "phone", True)}


def shoot(a, name, pw):
    maker, sub, on_phone = SHOTS[name]
    scratch = tempfile.mkdtemp(prefix="pad2373_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "last_manufacturer": maker}, f)
    project = stand_in(maker, scratch)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2373_host.py" if "question" in name
                                                   else "shot_pad2467_host.py")],
        extra_env={"PAD2467": json.dumps({"repo": a.repo}), "PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1", "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    ask = lambda m, *args: webui_shot.api(url, m, *args)                                                # noqa: E731
    try:
        ask("ui.pick_manufacturer", maker)
        ask("ui.set", "extract", "output", project)
        ask("ui.select_tab", "network")
        ask("network.set_address", "192.0.2.10")
        ask("network.open_sub", sub)
        browser = pw.chromium.launch(channel="msedge")
        page = (browser.new_page(viewport={"width": 390, "height": 844}, device_scale_factor=2) if on_phone
                else browser.new_page(viewport={"width": 1440, "height": 1500}))
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        if on_phone:
            ask("network.phone_set", True)
            link = ""
            for _ in range(100):
                link = webui_shot.state(url)["network"]["phone"]["link"]
                if link:
                    break
                time.sleep(0.1)
            port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
            page.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
            page.wait_for_selector("#main:not([hidden])")
        else:
            page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1');"
                                 "localStorage.setItem('pad.log.open', '0');"
                                 "localStorage.setItem('pad.colorbar.open', '0')")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
        time.sleep(3)
        if "question" in name:
            page.get_by_role("button", name="Start", exact=True).click()
            page.get_by_text("let me press the buttons").wait_for()
        page.screenshot(full_page=on_phone, path=os.path.join(a.out, "%s_%s.png" % (a.prefix, name)))
        print("shot", name, flush=True)
        browser.close()
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


def stand_in(maker, scratch):
    """An empty project folder."""
    path = os.path.join(scratch, "game")
    os.makedirs(path)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--prefix", default="after")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    webui_shot.REPO = a.repo
    if a.only:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            return shoot(a, a.only, pw)
    # each shot has an app and scratch settings of its own, so they are taken side by side
    runs = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.out, "--prefix", a.prefix, "--repo", a.repo,
                              "--only", name]) for name in SHOTS]
    sys.exit(max(r.wait() for r in runs))


if __name__ == "__main__":
    main()
