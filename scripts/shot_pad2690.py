"""PAD-2690: the Players list with a Jersey Jack machine picked, in the real app on scratch settings, and the phone page.

    python scripts/shot_pad2690.py <out-dir> before|after

The machine's part is played by posts to the page's /scores, with the headers its score feed sends.
"""
import json
import os
import re
import shutil
import site
import sys
import tempfile
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path[:0] = [HERE, os.path.join(REPO, "tests"), REPO]
import webui_shot                                            # noqa: E402

PLAYERS = [("Ann", 2), ("Bob", -2), ("Mia", 0), ("Grandma Rose", 3)]


def post(port, path, doc, key="", levels=False):
    head = {"Content-Type": "application/json", "X-PAD-Key": key, "X-PAD-Names": "plain"}
    if levels:
        head["X-PAD-Levels"] = "1"
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(doc).encode(), head)
    return urllib.request.urlopen(req, timeout=10).read()


def main():
    from playwright.sync_api import sync_playwright
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    scratch = tempfile.mkdtemp(prefix="PAD-2690-")
    history = os.path.join(scratch, "history")
    os.makedirs(history)
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2655_host.py")],
        extra_env={"PAD2655": json.dumps({"repo": REPO, "photos": os.path.join(scratch, "photos"), "history": history, "faces": []}),
                   "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    ask = lambda m, *args: webui_shot.api(url, m, *args)                                                # noqa: E731

    def feed(event, player=0, ball=1, scores=(0, 0), levels=False):
        post(port, "/scores", dict(source="PAD score feed", v=1, game="Guns N' Roses", game_number=7, players=len(scores),
                                   player=player, ball=ball, scores=list(scores), event=event), levels=levels)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            app = browser.new_page(viewport={"width": 1280, "height": 1500})
            app.on("pageerror", lambda e: print("APP ERROR", e, flush=True))
            app.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            app.goto(url)
            app.wait_for_function("window.__padReady === true", timeout=60000)
            ask("ui.pick_manufacturer", "jjp")
            ask("ui.select_tab", "network")
            ask("network.open_sub", "phone")
            ask("network.phone_set", True)
            for _ in range(100):
                link = webui_shot.state(url)["network"]["phone"]["link"]
                if link:
                    break
                time.sleep(0.1)
            port, key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
            for name, level in PLAYERS:
                ask("network.player_add", name)
            for one in webui_shot.state(url)["network"]["players"]:
                ask("network.player_level", one["id"], dict(PLAYERS)[one["name"]])
            if app.get_by_text("Hide log").count():
                app.get_by_text("Hide log").first.click()
            for shot, levels in (("phone_jjp_no_option", False), ("phone_jjp", prefix == "after")):
                feed("game_start", 1, levels=levels)
                post(port, "/p/names", {"names": ["Ann", "Bob"]}, key)
                feed("player_change", 2, 1, (1_345_670, 84_200), levels=levels)
                time.sleep(1.5)
                if levels or prefix == "before":
                    app.screenshot(path=os.path.join(out, prefix + "_players_jjp.png"))
                phone = browser.new_page(viewport={"width": 390, "height": 1000}, device_scale_factor=2)
                phone.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
                phone.wait_for_selector(".player.up")
                time.sleep(1.2)
                phone.screenshot(path=os.path.join(out, prefix + "_" + shot + ".png"), full_page=True)
                phone.close()
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
