"""PAD-2655: the Players list in the app and on the phone page, in the real app on scratch settings.

    python scripts/shot_pad2655.py <out-dir> before|after

The machine's part is played by posts to the page's /scores. The games the suggested levels come from are made up, written
as recordings and counted the way an owner's are.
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
import shot_pad2466                                          # noqa: E402
import shot_pad2548                                          # noqa: E402
import webui_shot                                            # noqa: E402

PLAYERS = [("Dav", -1), ("Mia", 0), ("Bob", 2), ("Zoe", 0), ("Grandma Rose", 3)]


def post(port, path, doc, key=""):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), json.dumps(doc).encode(),
                                 {"Content-Type": "application/json", "X-PAD-Key": key, "X-PAD-Names": "1", "X-PAD-Levels": "1"})
    return urllib.request.urlopen(req, timeout=10).read()


def feed(port, event, player=0, ball=1, scores=(0, 0, 0, 0)):
    post(port, "/scores", dict(source="PAD score feed", v=1, game="Godzilla LE", game_number=7, players=len(scores), player=player,
                               ball=ball, scores=list(scores), event=event))


def main():
    from playwright.sync_api import sync_playwright
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    after = prefix == "after"
    scratch = tempfile.mkdtemp(prefix="PAD-2655-")
    history = os.path.join(scratch, "history")
    os.makedirs(history)
    shot_pad2548.write_year(history, evenings=20)
    faces = []
    for i, (who, name, score, shirt) in enumerate((("DAV", "Dav", 2_345_678_900, (196, 72, 52)), ("MIA", "Mia", 1_204_500_120, (52, 110, 196)))):
        faces.append((os.path.join(scratch, "face%d.jpg" % i), who, name, score))
        shot_pad2466.drawing(faces[-1][0], shirt=shirt)
    settings = os.path.join(scratch, "in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2655_host.py")],
        extra_env={"PAD2655": json.dumps({"repo": REPO, "photos": os.path.join(scratch, "photos"), "history": history, "faces": faces}),
                   "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    ask = lambda m, *args: webui_shot.api(url, m, *args)                                                # noqa: E731
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            app = browser.new_page(viewport={"width": 1280, "height": 1900})
            app.on("pageerror", lambda e: print("APP ERROR", e, flush=True))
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
            if after:
                for name, level in PLAYERS:
                    ask("network.player_add", name)
                for one in webui_shot.state(url)["network"]["players"]:
                    ask("network.player_level", one["id"], dict(PLAYERS)[one["name"]])
            feed(port, "game_start", 1, scores=(0, 0, 0))
            post(port, "/p/names", {"names": ["Dav", "Bob", "Mia"]}, key)
            feed(port, "player_change", 2, 1, (412_345_670, 84_200_310, 0))
            if app.get_by_text("Hide log").count():
                app.get_by_text("Hide log").first.click()
            if after:                                                       # the suggestions are counted on a worker
                app.wait_for_selector(".pl-suggest", timeout=90000)
            time.sleep(1.5)
            app.screenshot(path=os.path.join(out, prefix + "_phone_page_in_app.png"))
            phone = browser.new_page(viewport={"width": 390, "height": 1000}, device_scale_factor=2)
            phone.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            phone.goto("http://127.0.0.1:%d/p#k=%s" % (port, key))
            phone.wait_for_selector(".player.up")
            time.sleep(1.2)
            phone.locator("#names").scroll_into_view_if_needed()
            phone.screenshot(path=os.path.join(out, prefix + "_phone.png"), full_page=True)
    finally:
        proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
