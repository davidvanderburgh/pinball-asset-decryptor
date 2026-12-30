"""PAD-2670 screenshots, GIFs and checks: the phone page during a game, from a recorded one.

    python scripts/shot_pad2670.py <repo> <out-dir> <before|after> [stills] [motion] [game] [still-motion] [speed] [others] [tab]

The game is PAD-2657's (tests/data/pad2657_game.json, a Godzilla LE in the emulator, two players), posted to the app as the
machine did. stills: the page at four moments. motion: a GIF of each. game: a GIF of the whole game with the long waits cut.
still-motion: the same with reduced motion, where nothing may move. speed: the frame times at a sixth of the processor.
others: four players, a machine that only reports finished games, a page opened late, typing, a narrow phone, German."""
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import shot_pad2657 as M  # noqa: E402
import webui_shot  # noqa: E402

PHONE = dict(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
PICTURE = ".ticker, .over-panel, .crown-moment, .moment, .flight, .gone"
#: a cut letter, something wider than the phone, or a leftover
FITS = """() => ({wide: document.documentElement.scrollWidth > innerWidth, cut: [...document.querySelectorAll('.player, .who, .score, .mark, .by, .pts, h1, h2')]
  .filter((e) => e.offsetParent && e.scrollWidth > e.clientWidth + 1 && e.clientWidth).map((e) => e.className + ' ' + e.textContent.slice(0, 40)),
  hidden: [...document.querySelectorAll('.mark')].filter((e) => e.style.visibility).length,
  left: document.querySelectorAll('canvas, .flight, .gone, .crown-moment, .over-panel, .ticker, .rise, .glow').length,
  moving: document.getAnimations().length})"""
WATCH = """() => { window.moved = new Set(); const look = () => { for (const a of document.getAnimations()) moved.add(a.constructor.name);
  if (document.querySelector('canvas, %s')) moved.add('picture');
  for (const e of document.querySelectorAll('#scores .score')) if (e.style.minWidth) moved.add('counting');
  requestAnimationFrame(look); }; look(); }""" % PICTURE
#: which moments were seen, in their order
SEEN = """() => { window.seen = []; let on = new Set(); const look = () => {
  const now = new Set(); for (const e of document.querySelectorAll('%s')) { const k = e.className.split(' ')[0] + ': ' + e.textContent.trim(); now.add(k); if (!on.has(k)) seen.push(k); }
  on = now; if (now.size > 1 && [...now].filter((k) => !/^(flight|gone)/.test(k)).length > 1) seen.push('TWO AT ONCE ' + [...now].join(' | '));
  requestAnimationFrame(look); }; look(); }""" % PICTURE


class App:
    def __init__(self, p, repo, scratch):
        self.p = p
        self.proc, self.url, self.api = S.serve(repo, scratch)
        self.api("network.phone_set", True)
        for _ in range(200):
            link = webui_shot.state(self.url)["network"]["phone"].get("link")
            if link:
                break
            time.sleep(0.1)
        self.port, self.key = int(re.search(r":(\d+)/", link).group(1)), link.split("#k=")[1]
        self.feed = S.Feed(self.port)

    def fresh(self, low=True):
        self.api("network.live_do", "clear")
        time.sleep(0.3)
        posts = [d for _t, d in M.Replay(self.feed).posts if d.get("scores")]
        best, k = max(max(d["scores"]) for d in posts), 0.8 if low else 1.6
        self.feed.over(5, posts[0]["game"], [int(best * k), int(best * k * 0.41)], names=["Alex", "Billie"])
        self.feed.over(5, posts[0]["game"], [int(best * 0.7)], names=["Casey"])

    def page(self, dpr=3, **more):
        b = self.p.chromium.launch(channel="msedge")
        page = b.new_context(**dict(PHONE, device_scale_factor=dpr, **more)).new_page()
        page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
        page.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
        page.goto("http://127.0.0.1:%d/p#k=%s" % (self.port, self.key))
        page.wait_for_selector("#main:not([hidden])")
        page.wait_for_timeout(1300)
        return page

    def at(self, i, low=True, **kw):
        """The recorded game up to post *i*, and a phone that has the page open."""
        self.fresh(low)
        r = M.Replay(self.feed)
        r.to(i)
        return r, self.page(**kw)


#: name, the post before it, how many come, a lower champion, what to wait for and how long after it, ms of the GIF
MOMENTS = [("phone-player-change", 43, 2, False, ".ticker", 950, 5200), ("phone-mode-start", 59, 1, False, ".ticker", 950, 4600),
           ("phone-game-over", 62, 2, False, ".over-panel", 1700, 7500), ("phone-new-high-score", 62, 2, True, ".crown-moment", 2300, 14000)]


def stills(app, out, prefix):
    only = os.environ.get("ONLY", "").split()
    for name, i, n, low, wait_for, ms, _ in MOMENTS:
        if only and name not in only:
            continue
        r, page = app.at(i, low)
        for _ in range(n):
            r.post()
        if prefix == "after":
            page.wait_for_selector(wait_for, timeout=12000)
            page.wait_for_timeout(ms)
        else:
            page.wait_for_timeout(2200)
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)), animations="allow")
        page.wait_for_timeout(6000 if prefix == "after" else 0)
        print(name, page.evaluate(FITS), flush=True)
        page.context.browser.close()


def motion(app, out, prefix):
    only = os.environ.get("ONLY", "").split()
    for name, i, n, low, _w, _ms, long in MOMENTS:
        if only and name not in only:
            continue
        r, page = app.at(i, low, dpr=2)
        page.evaluate(SEEN)
        times = [900 + 250 * k for k in range(n)]
        S.film(page, long, M.actor(times, r.post), os.path.join(out, "%s_%s-motion.gif" % (prefix, name)), 0.42 if long > 9000 else 0.55)
        print(name, page.evaluate("seen"), page.evaluate(FITS), flush=True)
        page.context.browser.close()


def game(app, out, prefix):
    """All of it, no wait longer than 1.2 s, but time for the turns and the end."""
    r, page = app.at(0, dpr=2)
    page.evaluate(SEEN)
    times, at = [], 700
    for k, (t, d) in enumerate(r.posts):
        if k:
            at += min(500, (t - r.posts[k - 1][0]) * 1000)
            if r.posts[k - 1][1].get("event") in ("ball_start", "mode_start"):
                at += 1500
        times.append(at)
    S.film(page, times[-1] + 13000, M.actor(times, r.post), os.path.join(out, prefix + "_phone-whole-game-motion.gif"), 0.34)
    print("game", page.evaluate("seen"), page.evaluate(FITS), flush=True)
    page.context.browser.close()


def still_motion(app):
    r, page = app.at(2, reduced_motion="reduce")
    page.evaluate(WATCH)
    while r.i < len(r.posts):
        r.post()
        page.wait_for_timeout(1100 if r.i in (11, 25, 44, 60) else 80)
    page.wait_for_timeout(4000)
    print("reduced motion, moved:", page.evaluate("[...moved]"), page.evaluate(FITS), page.inner_text("#scores"), page.inner_text("#best"), flush=True)
    page.context.browser.close()


def speed(app, rate=6):
    for name, i, n, low, _w, _ms, long in MOMENTS:
        r, page = app.at(i, low)
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
        page.evaluate("""() => { window.gaps = {}; let was = performance.now(), on = ""; const look = (t) => {
            const now = [".crown-moment", ".over-panel", ".ticker", ".flight", ".rise"].find((q) => document.querySelector(q)) || "";
            if (now && on === now) (gaps[now] ||= []).push(t - was); on = now; was = t; requestAnimationFrame(look); }; requestAnimationFrame(look); }""")
        for _ in range(n):
            r.post()
        page.wait_for_timeout(long)
        for what, g in page.evaluate("gaps").items():
            g.sort()
            print("speed 1/%d" % rate, name, what, len(g), "frames: median %.1f ms, 95%% under %.1f, longest %.1f" % (
                g[len(g) // 2], g[int(len(g) * 0.95)], g[-1]), flush=True)
        page.context.browser.close()


def others(app, out):
    """ONLY picks from: four, report, late, typing, narrow, sideways, german."""
    feed, to, only = app.feed, lambda n: os.path.join(out, "check_%s.png" % n), os.environ.get("ONLY", "").split()
    part = lambda n: not only or n in only                                                               # noqa: E731
    if part("four"):
        four = ["Alexandra Whitfield", "Іван", "Casey", "Drew"]
        app.fresh()
        page = app.page()
        page.evaluate(SEEN)
        s = [1182406770, 2096300700, 41250300, 9250000]
        for up in (1, 2, 3, 4):
            feed.live(5, "Queen 2.1G", "ball_start", s, up, 2, four)
            page.wait_for_timeout(1900)
            page.screenshot(path=to("four_up%d" % up))
            page.wait_for_timeout(1200)
            print("four", up, [e.split("\n")[0] for e in page.locator("#scores .who").all_inner_texts()], flush=True)
        feed.live(5, "Queen 2.1G", "mode_start", s, 4, 2, four, mode="We Will Rock You Super Jackpot Multiball", kind="mode")
        page.wait_for_timeout(1900)
        page.screenshot(path=to("long_mode"))
        feed.over(5, "Queen 2.1G", s, names=four)
        page.wait_for_selector(".over-panel", timeout=9000)
        page.wait_for_timeout(1300)
        page.screenshot(path=to("over_no_dots"))
        page.wait_for_timeout(8000)
        print("four", page.evaluate("seen.splice(0)"), page.evaluate(FITS), flush=True)
        page.screenshot(path=to("four_done"))
        page.context.browser.close()
    if part("report"):                                  # a machine that only sends each game's report
        app.fresh()
        page = app.page()
        page.evaluate(SEEN)
        for k, sc in enumerate(([500, 900], [7000, 800])):
            feed.post(5, "Deadpool LE 1.14", sc, game_type="standard", names=["Kat", "Dav"])
            feed.numbers[5] += 1
            page.wait_for_timeout(11000)
            print("report only", k, page.evaluate("seen.splice(0)"), page.inner_text("#scores").split("\n"), page.evaluate(FITS), flush=True)
        page.context.browser.close()
    if part("late"):                                    # opened in mid-game, then locked while the turn changes
        r, page = app.at(30)
        page.evaluate(SEEN)
        page.wait_for_timeout(1500)
        print("opened late", page.evaluate("seen.splice(0)"), flush=True)
        page.evaluate("Object.defineProperty(document, 'hidden', {configurable: true, get: () => true})")
        r.to(45)
        page.wait_for_timeout(16500)
        page.evaluate("delete document.hidden")
        page.wait_for_timeout(2500)
        print("unlocked", page.evaluate("seen.splice(0)"), flush=True)
        page.context.browser.close()
    if part("typing"):                                  # a name as the game ends: the page stays in reach
        r, page = app.at(62)
        page.evaluate(SEEN)
        page.locator("#names-boxes input").nth(1).tap()
        page.keyboard.type("Ma")
        r.to(len(r.posts))
        page.wait_for_timeout(2500)
        page.screenshot(path=to("typing"))
        page.keyboard.type("rie")
        page.wait_for_timeout(6500)
        print("typing", page.evaluate("seen.splice(0)"), page.evaluate("document.activeElement.value"), page.evaluate(FITS), flush=True)
        page.context.browser.close()
    for name, size in (("narrow", (320, 568)), ("sideways", (844, 390)), ("german", (390, 844))):
        if not part(name):
            continue
        if name == "german":
            app.api("ui.set_language", "de")
        for what, at, wait_for in (("turn", 43, ".ticker"), ("over", 62, ".over-panel")):
            r, page = app.at(at, dpr=2, viewport={"width": size[0], "height": size[1]})
            for _ in range(2):
                r.post()
            page.wait_for_selector(wait_for, timeout=9000)
            page.wait_for_timeout(1100)
            page.screenshot(path=to("%s_%s" % (name, what)))
            if what == "over":
                page.wait_for_selector(".crown-moment", timeout=12000)
                page.wait_for_timeout(2000)
                page.screenshot(path=to("%s_high" % name))
                page.wait_for_timeout(3500)
                page.screenshot(path=to("%s_done" % name))
            print(name, what, page.evaluate(FITS), flush=True)
            page.context.browser.close()


def tab(app, out, prefix):
    """The app's TV and stream page with the pages off and scores kept."""
    app.api("network.live_do", "turn", True)
    time.sleep(3)
    app.fresh()
    app.api("network.live_do", "turn", False)
    page = S.app_page(app.p, app.url)
    app.api("ui.select_tab", "network")
    app.api("network.open_sub", "live")
    page.wait_for_selector(".goto-net-live")
    page.wait_for_timeout(1000)
    page.screenshot(path=os.path.join(out, "%s_tv-and-stream-off.png" % prefix))
    page.context.browser.close()


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["stills", "motion"]
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2670-shot-")
    from playwright.sync_api import sync_playwright
    app = None
    try:
        with sync_playwright() as p:
            app = App(p, repo, scratch)
            for name, do in (("stills", lambda: stills(app, out, prefix)), ("motion", lambda: motion(app, out, prefix)), ("game", lambda: game(app, out, prefix)),
                             ("still-motion", lambda: still_motion(app)), ("speed", lambda: speed(app)), ("others", lambda: others(app, out)),
                             ("tab", lambda: tab(app, out, prefix))):
                if name in what:
                    do()
    finally:
        if app:
            app.proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
