"""PAD-2467: the names of the players on the phone page and League night, in the real app on scratch settings.

    python scripts/shot_pad2467.py <out-dir> <prefix> [phone league] [--repo DIR]

The machine's part is played by posts to the page's /scores, as a card's score feed sends them.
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
import urllib.error
import urllib.request

import webui_shot

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES = ["Ann", "Bob", "Maximilian", "Zoë"]


def post(port, path, doc, key=""):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(doc).encode(),
                                 {"Content-Type": "application/json", "X-PAD-Key": key, "X-PAD-Names": "1"})
    return urllib.request.urlopen(req, timeout=10).read()


def feed(port, event, player=0, ball=1, scores=(0, 0, 0, 0), number=7, **more):
    doc = dict(source="PAD score feed", v=1, game="Godzilla LE", game_number=number, players=4, player=player, ball=ball,
               scores=list(scores), **more)
    if event:
        doc["event"] = event
    post(port, "/scores", doc)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("prefix")
    ap.add_argument("what", nargs="*", default=["phone", "league"])
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    a = ap.parse_args()
    what = a.what or ["phone", "league"]
    from playwright.sync_api import sync_playwright
    webui_shot.REPO = a.repo
    scratch = tempfile.mkdtemp(prefix="pad2467_")
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2467_host.py")],
                                        extra_env={"PAD2467": json.dumps({"repo": a.repo}),
                                                   "PYTHONPATH": site.getusersitepackages(),
                                                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        ask = lambda m, *args: webui_shot.api(url, m, *args)                                            # noqa: E731
        with sync_playwright() as p:
            app = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 900})
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", "stern")
            ask("ui.select_tab", "network")
            ask("network.open_sub", "phone")
            ask("network.phone_set", True)
            for _ in range(100):
                link = webui_shot.state(url)["network"]["phone"]["link"]
                if link:
                    break
                time.sleep(0.1)
            port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
            try:
                post(port, "/p/names", {"names": NAMES}, key)
            except urllib.error.HTTPError as e:
                print("no names on this one:", e.code)
            if "phone" in what:
                phone = p.chromium.launch(channel="msedge").new_page(viewport={"width": 390, "height": 844},
                                                                     device_scale_factor=2)
                phone.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                feed(port, "game_start", 1)
                feed(port, "player_change", 2, 1, (12_345_670, 4_200_310, 0, 0))
                phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
                phone.wait_for_selector(".player.up")
                time.sleep(1.2)
                phone.screenshot(path=os.path.join(a.out, a.prefix + "_phone.png"))
            if "league" in what:
                ask("network.open_sub", "league")
                time.sleep(2)
                app.screenshot(path=os.path.join(a.out, a.prefix + "_league.png"))
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
