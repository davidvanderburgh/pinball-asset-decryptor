"""PAD-2718 screenshots and GIFs: the Trophies page, and a trophy earned on the TV, the stream's overlay and the phone.

    python scripts/shot_pad2718.py <repo> <out-dir> <before|after> [app] [pages] [motion] [still-motion] [narrow]

The game is one of two players, posted to the app's own server as a machine posts it: player 2 wins the mode Kaiju Rush, player 1
passes 500 million. still-motion: reduced motion, where nothing may move. narrow: a small window, a small phone, German."""
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import webui_shot  # noqa: E402

WHO = ["Kat", "Dav"]
MODE = "Kaiju Rush"
TROPHIES = [{"name": "Half a billion", "rule": {"kind": "score", "points": 500_000_000}},
            {"name": "Kaiju tamer", "rule": {"kind": "mode", "mode": MODE, "won": True}, "game": "Godzilla"},
            {"name": "Three on the trot", "rule": {"kind": "streak", "of": "wins", "count": 3}},
            {"name": "First past a billion", "rule": {"kind": "score", "points": 1_000_000_000}, "first": True}]
PHONE = dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
FITS = """() => ({wide: document.documentElement.scrollWidth > innerWidth, below: [...document.querySelectorAll('#side .line')]
  .filter((e) => e.offsetParent && e.getBoundingClientRect().bottom > innerHeight).length,
  left: document.querySelectorAll('canvas, .crown-moment, .flight, .gone').length, moving: document.getAnimations().length})"""


def draw(path):
    """A trophy picture of our own: a mountain with three claw marks."""
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (900, 900), "#16324a")
    d = ImageDraw.Draw(im)
    d.ellipse((250, 120, 650, 520), fill="#ffb03a")
    d.polygon([(40, 860), (380, 300), (520, 480), (620, 360), (870, 860)], fill="#2f7d5b")
    for x in (300, 430, 560):
        d.polygon([(x, 420), (x + 60, 420), (x - 40, 800), (x - 70, 800)], fill="#fff3d8")
    im.save(path)


class App:
    def __init__(self, p, repo, scratch, trophies=True):
        self.wins, self.p, self.pick = 0, p, os.path.join(scratch, "pick.txt")
        draw(os.path.join(scratch, "claws.png"))
        with open(self.pick, "w", encoding="utf-8") as f:
            f.write(os.path.join(scratch, "claws.png"))
        os.environ["PAD_SHOT_PICK"] = self.pick
        self.proc, self.url, self.api = S.serve(repo, scratch)
        self.api("network.phone_set", True)
        self.api("network.live_do", "turn", True)
        self.until(lambda n: n["phone"].get("link") and n["live"].get("tv"))
        link = self.net()["phone"]["link"]
        self.port, self.key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        self.feed = S.Feed(self.port)
        if trophies:
            self.trophies()

    def net(self):
        return webui_shot.state(self.url)["network"]

    def until(self, what, most=30):
        end = time.time() + most
        while not what(self.net()):
            if time.time() > end:
                raise SystemExit("waited too long")
            time.sleep(0.2)

    def trophies(self):
        for t in TROPHIES:
            assert self.api("network.trophies_do", "save", "", t) in ("", {"ok": True, "result": ""}, None), t
        one = next(t["id"] for t in self.net()["trophies"]["items"] if t["name"] == "Kaiju tamer")
        self.api("network.trophies_do", "picture", one)
        self.until(lambda n: any(t["picture"] for t in n["trophies"]["items"]))

    def before_the_end(self):
        """The evening so far, and the game up to the mode's last seconds."""
        f = self.feed
        f.over(3, S.DEADPOOL, [402118650, 388764100], initials="MIK")
        f.over(2, S.GODZILLA, [1204877310, 540031200], initials="DAV")
        f.live(2, S.GODZILLA, "game_start", [0, 0], 1, 1, WHO)
        f.live(2, S.GODZILLA, "ball_start", [182406770, 96300700], 2, 2, WHO)
        f.live(2, S.GODZILLA, "mode_start", [182406770, 96300700], 2, 2, WHO, mode=MODE, kind="card")

    def win(self):
        s = [182406770, 146300700]
        self.wins += 1                                      # the same points again within a day would be the same run
        self.feed.live(2, S.GODZILLA, "mode_result", s, 2, 2, WHO, mode=MODE, kind="card", won=True, points=50_000_000 + self.wins)
        self.feed.live(2, S.GODZILLA, "mode_end", s, 2, 2, WHO, mode=MODE, kind="card")

    def over(self):
        self.feed.live(2, S.GODZILLA, "ball_start", [182406770, 146300700], 1, 3, WHO)
        self.feed.over(2, S.GODZILLA, [612400180, 288150020], names=WHO)

    def page(self, path, w=1920, h=1080, **more):
        page = self.p.chromium.launch(channel="msedge").new_context(**dict({"viewport": {"width": w, "height": h}}, **more)).new_page()
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
        page.goto("http://127.0.0.1:%d%s%s" % (self.port, path, "#k=" + self.key if path == "/p" else ""))
        page.wait_for_timeout(1500)
        if path == "/overlay":
            page.evaluate(S.BEHIND)
        return page


def app_stills(app, to, prefix):
    page = S.app_page(app.p, app.url, 1100)
    app.api("ui.select_tab", "network")
    page.wait_for_selector(".sub-tile")
    page.wait_for_timeout(800)
    page.screenshot(path=to("network"))
    if prefix == "before":
        return
    app.api("network.open_sub", "trophies")
    page.wait_for_selector(".goto-net-trophies")
    page.wait_for_timeout(600)
    page.screenshot(path=to("trophies-empty"))
    page.get_by_role("button", name="New trophy").click()
    page.get_by_label("What earns it").first.wait_for()
    page.mouse.move(1200, 900)
    page.wait_for_timeout(400)
    page.screenshot(path=to("trophies-new"))
    page.get_by_role("button", name="Cancel").click()
    app.trophies()
    app.before_the_end(), app.win(), app.over()
    app.until(lambda n: sum(len(t["has"]) for t in n["trophies"]["items"]) == 2)
    page.wait_for_timeout(900)
    page.screenshot(path=to("trophies"))


def pages(app, to, prefix):
    """The three pages as the trophy lands, and once it is over."""
    app.before_the_end()
    tv, over, phone = app.page("/tv"), app.page("/overlay", 1280, 300), app.page("/p", **dict(PHONE, device_scale_factor=2))
    app.win()
    time.sleep(3.6)
    phone.screenshot(path=to("phone-trophy"), animations="allow")
    over.screenshot(path=to("overlay-trophy"), animations="allow")
    tv.screenshot(path=to("tv-trophy"), animations="allow")
    tv.wait_for_timeout(6000)
    app.over()
    tv.wait_for_timeout(11000)
    tv.screenshot(path=to("tv-latest"))
    print("tv", tv.evaluate(FITS), "phone", phone.evaluate(FITS), "overlay", over.evaluate(FITS), flush=True)
    phone.evaluate("document.querySelector('#trophies')?.scrollIntoView()" if prefix == "after" else "0")
    phone.wait_for_timeout(600)
    phone.screenshot(path=to("phone-trophies"))


def motion(app, out):
    only = os.environ.get("ONLY", "").split()
    for name, path, w, h, scale, more in (("tv-trophy", "/tv", 1280, 720, 0.6, {}), ("overlay-trophy", "/overlay", 1280, 300, 0.7, {}),
                                          ("phone-trophy", "/p", 390, 844, 0.42, dict(PHONE, device_scale_factor=2))):
        if only and name not in only:
            continue
        for t in app.net()["trophies"]["items"]:
            for a in t["has"]:
                app.api("network.trophies_do", "take_back", a["id"])
        app.api("network.live_do", "clear")
        app.before_the_end()
        page, todo = app.page(path, w, h, **more), [(700, app.win)]

        def act(t):
            while todo and t >= todo[0][0]:
                todo.pop(0)[1]()
        S.film(page, 9000, act, os.path.join(out, "after_%s-motion.gif" % name), scale)
        print(name, page.evaluate(FITS), flush=True)
        page.context.browser.close()


def still_motion(app, to):
    app.before_the_end()
    tv, phone = app.page("/tv", reduced_motion="reduce"), app.page("/p", **dict(PHONE, reduced_motion="reduce"))
    app.win()
    tv.wait_for_timeout(1500)
    print("reduced: tv", tv.evaluate(FITS), "phone", phone.evaluate(FITS), flush=True)
    tv.screenshot(path=to("reduced-tv")), phone.screenshot(path=to("reduced-phone"))


def narrow(app, to):
    app.api("network.open_sub", "trophies")
    app.before_the_end(), app.win(), app.over()
    page = S.app_page(app.p, app.url, 1300)
    app.api("ui.select_tab", "network")
    page.set_viewport_size({"width": 760, "height": 1500})
    page.wait_for_timeout(700)
    page.screenshot(path=to("narrow-app"))
    app.page("/tv", 1280, 720).screenshot(path=to("narrow-tv"))
    app.api("ui.set_language", "de")
    page.wait_for_timeout(1200)
    page.set_viewport_size({"width": 1360, "height": 1100})
    page.wait_for_timeout(700)
    page.screenshot(path=to("german-app"))
    assert page.locator(".tr-what b").first.inner_text() == TROPHIES[0]["name"]      # what the owner typed stays as it is
    small = app.page("/p", **dict(PHONE, viewport={"width": 320, "height": 640}))
    small.evaluate("document.querySelector('#trophies').scrollIntoView()")
    print("small phone", small.evaluate(FITS), flush=True)
    small.screenshot(path=to("german-phone"))


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["app", "pages"]
    to = lambda name: os.path.join(out, "%s_%s.png" % (prefix, name))       # noqa: E731
    from playwright.sync_api import sync_playwright
    for one in what:
        scratch, app = tempfile.mkdtemp(prefix="PAD-2718-shot-"), None
        try:
            with sync_playwright() as p:
                app = App(p, repo, scratch, prefix == "after" and one != "app")
                if one == "app":
                    app_stills(app, to, prefix)
                elif one == "pages":
                    pages(app, to, prefix)
                elif one == "motion":
                    motion(app, out)
                elif one == "still-motion":
                    still_motion(app, to)
                elif one == "narrow":
                    narrow(app, to)
        finally:
            if app:
                app.proc.terminate()
            time.sleep(1)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
