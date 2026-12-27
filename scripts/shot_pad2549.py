"""PAD-2549: a knockout and a night of pin-golf scored by real score feed posts, as the app, a TV and a phone show them.

    python scripts/shot_pad2549.py <out-dir> <prefix> <setup|night|golf|tv|tvgolf|film|big|phone>

One screen a run, so that all can run at once. The app runs on settings of its own. In older code, without the two formats,
"pairs" and "best" stand in for them (prefix before).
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

sys.path.insert(0, S.REPO)
from pinball_decryptor.core import league  # noqa: E402

S.HOST = os.path.join(S.REPO, "scripts", "shot_pad2473_host.py")
PLAYERS = ["Alex", "Billie", "Casey", "Drew", "Emery", "Frankie", "Gray", "Harper"]
MORE = ["Indigo", "Jules", "Kai", "Lee", "Morgan", "Nico", "Oakley", "Parker", "Quinn", "Riley", "Sage", "Taylor", "Uma", "Val",
        "Wren", "Xen", "Yael", "Zion", "Arden", "Blake", "Cameron", "Dakota", "Ellis", "Finley"]
TARGETS = {"Godzilla": "75000000", "Deadpool": "50000000", "Foo Fighters": "60000000"}
ON = "main:not([hidden])"


class Night:
    def __init__(self, url, kind, players=PLAYERS, start=True):
        self.url, self.number = url, 1
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        self.do("add_players", players)
        for name in TARGETS:
            self.do("add_machine", name)
        for want in ({"knockout": ("pairs", "knockout"), "golf": ("best", "golf")}[kind]):
            if want in league.FORMATS:      # the before shots run on the code of before
                self.do("set_format", want)
        self.format = self.league()["format"]
        if self.format == "golf":
            for m in self.league()["machines"]:
                self.do("set_target", m["id"], TARGETS[m["name"]])
        if not start:
            return
        self.do("start")
        webui_shot.api(url, "network.phone_set", True)
        end = time.time() + 30
        while not self.league()["link"]:
            if time.time() > end:
                raise SystemExit("no link")
            time.sleep(0.3)
        self.link = self.league()["link"]

    def do(self, what, *args):
        webui_shot.api(self.url, "network.league_do", what, *args)

    def league(self):
        return webui_shot.state(self.url)["network"]["league"]

    def post(self, game, scores, **more):
        doc = dict({"source": "PAD score feed", "game": game + " LE 1.00", "game_number": self.number, "players": len(scores),
                    "scores": scores}, **more)
        req = urllib.request.Request(self.link.replace("/night", "/scores"), json.dumps(doc).encode(),
                                     {"Content-Type": "application/json"})
        assert urllib.request.urlopen(req, timeout=10).status == 204
        self.number += "event" not in more

    def landed(self, m):
        """The page's state comes a moment after the post."""
        end = time.time() + 10
        while any(x["id"] == m["id"] and x["state"] in ("up", "playing") for x in self.league()["matches"]):
            if time.time() > end:
                raise SystemExit("the result did not land")
            time.sleep(0.05)

    def up(self):
        """The matches that can be played now, one a machine."""
        out = {}
        for m in self.league()["matches"]:
            if m["state"] in ("up", "playing"):
                out.setdefault(m["machine"], m)
        return list(out.values())

    def win(self, m):
        """The name that comes first in the alphabet wins."""
        who = [p["name"] for p in m["players"]]
        self.post(m["machine"], [152880640 - 7131170 * i if w == min(who) else 41250300 + 9731170 * i + 1370 * self.number
                                 for i, w in enumerate(who)])
        self.landed(m)

    def playing(self, m, ball=2):
        self.post(m["machine"], [41250300, 38700450, 26300700, 22000100][:len(m["players"])], event="ball_start", player=2, ball=ball)

    def golf(self, m, results, balls=3):
        """A game of golf through its live events: *results* is the ball each player reaches the target on, 0 for never."""
        target, n = int(TARGETS[m["machine"]]), len(m["players"])
        scores = [0] * n
        for ball in range(1, balls + 1):
            for i in range(n):
                self.post(m["machine"], list(scores), event="ball_start", player=i + 1, ball=ball)
                hit = results[i] and ball >= results[i]
                scores[i] = target + 1310470 * ball + 730110 * i if hit else target * (ball + i % 2) // (balls + 3) + 10
                self.post(m["machine"], list(scores), event="score", player=i + 1, ball=ball)
        self.post(m["machine"], scores)
        self.landed(m)


def tv(p, night, size=(1280, 720), scale=1):
    page = p.chromium.launch(channel="msedge").new_page(viewport={"width": size[0], "height": size[1]}, device_scale_factor=scale)
    page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    page.goto(night.link)
    page.wait_for_selector(ON)
    return page


def app(p, url):
    page = S.open_page(p, url)
    webui_shot.api(url, "ui.select_tab", "network")
    webui_shot.api(url, "network.open_sub", "league")
    page.wait_for_selector(".net-stack")
    time.sleep(1)
    return page


def film(p, night, path):
    """A win moves a name on; then the final and the champion's moment."""
    seen = "document.querySelector('main').innerText"

    def part(quick, then):
        page = tv(p, night)
        f = M.Film(page, {"x": 0, "y": 0, "width": 1280, "height": 720}, 0.6)
        page.set_default_timeout(8000)
        f.start()
        f.still(1200)
        was = page.evaluate(seen)
        then()
        f.until("%s !== %s" % (seen, json.dumps(was)))
        f.run(1400, 40)
        f.run(quick, 40)
        f.still(1500)
        page.context.browser.close()
        return f

    first = part(0, lambda: night.win(night.up()[0]))
    while len(night.league()["matches"]) > 1 or night.league()["round"] < 3:
        night.win(night.up()[0])
    last = part(9000, lambda: night.win(night.up()[0]))
    first.frames += last.frames
    first.save(path, False)


def main():
    out_dir, prefix, name = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2549-%s-" % name)
    proc, url = S.serve(scratch)
    file = {"setup": "league_setup", "night": "league_night", "golf": "app_golf", "tv": "tv_bracket", "tvgolf": "tv_golf",
            "film": "tv_bracket-motion", "big": "tv_32", "phone": "phone_bracket"}[name]
    path = os.path.join(out_dir, "%s_%s.png" % (prefix, file))
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            golf = name in ("setup", "golf", "tvgolf")
            night = Night(url, "golf" if golf else "knockout", PLAYERS + MORE if name == "big" else PLAYERS, name != "setup")
            if name == "film":
                return film(p, night, path[:-4] + ".gif")
            if name in ("golf", "tvgolf"):
                for results in ([2, 0, 1, 3], [1, 2, 0, 2], [3, 1, 2, 1]):
                    m = night.up()[0]
                    if night.format == "golf":
                        night.golf(m, results)
                    else:
                        night.win(m)
                night.playing(night.up()[0])
            elif name != "setup":
                for _ in range(20 if name == "big" else 5):
                    night.win(night.up()[0])
                night.playing(night.up()[0])
            time.sleep(1.5)
            if name in ("setup", "night", "golf"):
                page = app(p, url)
                page.set_viewport_size({"width": 1280, "height": 1240 if name == "setup" else 1000})
                time.sleep(0.5)
            else:
                page = tv(p, night, (390, 844) if name == "phone" else (1280, 720), 2 if name == "phone" else 1)
                time.sleep(1)
            page.screenshot(path=path)
            page.context.browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
