"""PAD-2473: a League night scored by real score feed posts, as the TV, a phone, the phone page and the app show it.

    python scripts/shot_pad2473_motion.py <out-dir> <prefix> <tv|night|phone|phonepage|app>

One film a run, so that all can run at once; "night" is the TV at the end of the night.  The app runs on settings of its own; the page's clock is stepped by hand
(shot_pad2294_motion.py), so the GIF has the real speed.  The same script takes the still of older code (prefix before).
"""
import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request

import shot_pad2294 as S
import shot_pad2294_motion as M
import webui_shot

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2473_host.py")
PLAYERS = ["Alex", "Billie", "Casey", "Drew", "Emery", "Frankie", "Gray", "Harper"]
SEEN = "document.querySelector('main, .lg-table').innerText"


class Night:
    def __init__(self, url):
        self.url, self.number = url, 1
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        self.do("add_players", PLAYERS)
        for name in ("Godzilla", "Deadpool"):
            self.do("add_machine", name)
        self.do("set_rounds", 2)
        self.do("start")
        webui_shot.api(url, "network.phone_set", True)
        end = time.time() + 30
        while not (self.state()["league"]["link"] and self.phone_link()):
            if time.time() > end:
                raise SystemExit("no link")
            time.sleep(0.3)
        self.link = self.state()["league"]["link"]

    def do(self, what, *args):
        webui_shot.api(self.url, "network.league_do", what, *args)

    def state(self):
        return webui_shot.state(self.url)["network"]

    def phone_link(self):
        return self.state()["phone"]["link"]

    def post(self, game, scores, **more):
        doc = dict({"source": "PAD score feed", "game": game + " LE 1.00", "game_number": self.number, "players": len(scores),
                    "scores": scores}, **more)
        req = urllib.request.Request(self.link.replace("/night", "/scores"), json.dumps(doc).encode(),
                                     {"Content-Type": "application/json"})
        assert urllib.request.urlopen(req, timeout=10).status == 204
        self.number += "event" not in more                      # a game's report has the number of its live posts

    def live(self, game, scores, player):
        self.post(game, scores, event="ball_start", player=player, ball=3)


def film(page, night, clip, scale, quick):
    """Round 1 while it is played, its last score, and on to round 2."""
    f = M.Film(page, clip, scale)

    def came(do, js=SEEN):
        was = page.evaluate(js)
        do()
        f.until("%s !== %s" % (js, json.dumps(was)))

    night.post("Deadpool", [88400210, 131250780, 40310990, 67200450])
    night.live("Godzilla", [41250300, 18700450, 9250000, 22000100], 3)
    time.sleep(1)
    f.start()
    f.until("%s.includes('41')" % SEEN)
    f.run(1300, 100)
    f.still(700)
    came(lambda: night.live("Godzilla", [41250300, 18700450, 96300700, 22000100], 4))
    f.run(1280, 40)
    f.still(700)
    came(lambda: night.post("Godzilla", [41250300, 18700450, 96300700, 152880640]))
    f.run(1280, 40)
    at = len(f.frames)
    f.run(quick, 40)
    f.still(1200)
    return f, at


def film_end(page, night, clip, scale):
    """The last score of the night: round 2's winners, then the night's.  Round 1 was over before the page was opened."""
    f = M.Film(page, clip, scale)
    league = night.state()["league"]
    first = [r["name"] for r in league["standings"][:2]]
    scored = []
    for m in league["matches"]:
        who = [x if isinstance(x, str) else x["name"] for x in m["players"]]
        # the one in front wins once more, so that the night has one winner
        best = first[0] if first[0] in who else [w for w in who if w not in first][0]
        scored.append((m["machine"], [152880640 if w == best else 41250300 + 9731170 * i for i, w in enumerate(who)]))
    night.post(*scored[0])
    time.sleep(1)
    page.reload()
    page.wait_for_selector("main:not([hidden])")
    f.start()
    f.still(900)
    was = page.evaluate(SEEN)
    night.post(*scored[1])
    f.until("%s !== %s" % (SEEN, json.dumps(was)))
    f.run(1280, 40)
    at = len(f.frames)
    f.run(9400, 40)
    f.still(1500)
    return f, at


def main():
    out_dir, prefix, name = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2473-%s-" % name)
    proc, url = S.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            night = Night(url)
            phone = name.startswith("phone")
            if name == "app":
                page = S.open_page(p, url)
                webui_shot.api(url, "ui.select_tab", "network")
                webui_shot.api(url, "network.open_sub", "league")
                page.wait_for_selector(".lg-table")
                page.locator(".lg-table").scroll_into_view_if_needed()
            else:
                size = {"width": 390, "height": 844} if phone else {"width": 1280, "height": 720}
                page = p.chromium.launch(channel="msedge").new_page(viewport=size, device_scale_factor=2 if phone else 1)
                if name == "night":
                    night.post("Deadpool", [88400210, 131250780, 40310990, 67200450])
                    night.post("Godzilla", [41250300, 18700450, 96300700, 152880640])
                page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                page.goto(night.phone_link() if name == "phonepage" else night.link)
                page.wait_for_selector("main:not([hidden])")
            view = page.viewport_size
            clip = {"x": 0, "y": 0, "width": view["width"], "height": view["height"]}
            page.set_default_timeout(8000)
            if name == "night":
                f, at = film_end(page, night, clip, 0.5)
            else:
                f, at = film(page, night, clip, {"tv": 0.6, "app": 0.7}.get(name, 0.4), 700 if name == "app" else 4800)
            moment = f.frames[min(len(f.frames) - 1, at + {"app": 4, "night": 170, "phonepage": 25}.get(name, 42))]
            page.screenshot(path=os.path.join(out_dir, "%s_%s-end.png" % (prefix, name)))
            moment[0].save(os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
            f.save(os.path.join(out_dir, "%s_%s-motion.gif" % (prefix, name)), False)
            page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
