"""PAD-2760 screenshots, GIFs and measurements: the TV page's attract show between games.

    python scripts/shot_pad2760.py <repo> <out-dir> <before|after> [idle] [pages] [sizes] [motion] [still] [stands] [starts] [recorded]
                                                                        [evening] [slow]

The app runs on scratch settings; the scores are posted to its own server as machines post them. The champions' photos are
drawn faces, nobody's. idle: the page 70 s after the last game. pages: one still of each page of the show. sizes: a tall phone, a
4K and a small screen, German. motion: the GIFs. still: reduced motion. stands: how long a page stands. starts: how fast a game ends the show.
recorded: a real machine's posts over it. evening: what 15 shows leave behind. slow: the frame times of a slow TV (run it alone).
They do not depend on each other, so several can run side by side; ONLY names some of the sizes or GIFs."""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import shot_pad2718 as T  # noqa: E402

REPLAY = os.path.join(HERE, "..", "tests", "data", "pad2657_game.json")
#: the page's clock can be put forward, so a minute without a game need not be waited for each time
CLOCK = """(() => { const now = performance.now.bind(performance); let more = 0;
  performance.now = () => now() + more; window.__later = (ms) => { more += ms; }; })()"""
SHOW = "document.querySelector('.attract')"


def face(path, skin, hair, back, glasses=False, beard=False, long=False):
    """A drawn head and shoulders with some light on it."""
    from PIL import Image, ImageDraw, ImageFilter
    im = Image.new("RGB", (1000, 1000), back)
    d = ImageDraw.Draw(im)
    dark = tuple(int(c * .72) for c in skin)
    if long:
        d.rounded_rectangle((230, 180, 770, 860), 240, fill=hair)
    d.ellipse((120, 800, 880, 1400), fill=(60, 84, 120))
    d.rectangle((420, 680, 580, 860), fill=dark)
    d.ellipse((280, 200, 720, 780), fill=skin)
    d.pieslice((262, 150, 738, 660), 180, 360, fill=hair)
    d.ellipse((310, 330, 690, 560), fill=skin)
    if beard:
        d.pieslice((290, 400, 710, 800), 10, 170, fill=hair)
        d.ellipse((400, 590, 600, 690), fill=skin)
    for x in (400, 600):
        d.ellipse((x - 42, 430, x + 42, 490), fill=(245, 245, 245))
        d.ellipse((x - 20, 436, x + 20, 484), fill=(30, 26, 24))
        d.rectangle((x - 52, 386, x + 52, 402), fill=hair)
        if glasses:
            d.ellipse((x - 78, 386, x + 78, 536), outline=(20, 20, 20), width=16)
    d.polygon([(500, 470), (468, 590), (532, 590)], fill=dark)
    d.chord((410, 590, 590, 700), 10, 170, fill=(150, 50, 50))
    im.filter(ImageFilter.GaussianBlur(5)).save(path, "JPEG", quality=90)


def photos(scratch):
    """Photos as the phone page keeps them: of the champion's own score, and of a player by their initials."""
    folder = os.path.join(scratch, "cfg", "pinball_decryptor", "champion_photos")
    os.makedirs(folder)
    kept = []
    for i, (who, game, score, look) in enumerate([
            ("DAV", "Godzilla LE", 1204877310, dict(skin=(226, 180, 150), hair=(70, 44, 30), back=(70, 110, 120), beard=True)),
            ("MIK", "Foo Fighters LE", 1000, dict(skin=(150, 104, 78), hair=(24, 20, 20), back=(210, 180, 90), glasses=True)),
            ("ZOE", "The Godfather", 2771050, dict(skin=(240, 204, 180), hair=(176, 120, 50), back=(50, 50, 70), long=True))]):
        one = "%012x" % (i + 1)
        face(os.path.join(folder, one + ".jpg"), **look)
        kept.append(dict(id=one, game=game, score=score, name="", initials=who, taken=1))
    with open(os.path.join(folder, "photos.json"), "w", encoding="utf-8") as f:
        json.dump({"photos": kept}, f)


def evening(app):
    """Three machines' games, and two trophies."""
    f = app.feed
    f.over(4, S.JP, [1893400, 2771050], initials="ZOE")
    f.over(3, S.DEADPOOL, [402118650, 388764100], initials="MIK")
    f.live(2, S.GODZILLA, "game_start", [0, 0, 0], 1, 1, ["Dav", "Kat", "Alexandra"])
    f.live(2, S.GODZILLA, "mode_start", [182406770, 96300700, 0], 2, 2, ["Dav", "Kat", "Alexandra"], mode=T.MODE, kind="card")
    f.live(2, S.GODZILLA, "mode_result", [182406770, 146300700, 0], 2, 2, ["Dav", "Kat", "Alexandra"], mode=T.MODE, kind="card", won=True, points=50_000_000)
    f.live(2, S.GODZILLA, "mode_end", [182406770, 146300700, 0], 2, 2, ["Dav", "Kat", "Alexandra"], mode=T.MODE, kind="card")
    f.over(2, S.GODZILLA, [1204877310, 540031200, 97250440], names=["Dav", "Kat", "Alexandra"], initials="DAV")


def page(app, w=1920, h=1080, path="/tv", **more):
    pg = app.p.chromium.launch(channel="msedge").new_context(viewport={"width": w, "height": h}, **more).new_page()
    pg.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
    pg.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
    pg.add_init_script(CLOCK)
    pg.goto("http://127.0.0.1:%d%s" % (app.port, path))
    pg.wait_for_timeout(1500)
    return pg


def wait(pg, what, timeout=30000):
    """The page's policy refuses playwright's own way of waiting for an expression."""
    end = time.time() + timeout / 1000
    while not pg.evaluate("!!(" + what + ")"):
        if time.time() > end:
            raise SystemExit("waited too long for " + what)
        pg.wait_for_timeout(15)


def idle(pg):
    """A minute later."""
    pg.evaluate("__later(61000)")
    wait(pg, SHOW, timeout=8000)


def until(pg, kind, n=0, formed=1500):
    """Waits for the next page of *kind* to stand."""
    for _ in range(n + 1):
        wait(pg, "%s?.dataset.kind !== '%s'" % (SHOW, kind), timeout=40000)
        wait(pg, "%s?.dataset.kind === '%s'" % (SHOW, kind), timeout=120000)
    pg.wait_for_timeout(formed)


def close(pg):
    pg.context.browser.close()


def idle_stills(app, to, prefix):
    tv, phone = page(app), page(app, 390, 844)
    tv.wait_for_timeout(70000)                              # the real minute
    tv.screenshot(path=to("tv-between-games"))
    phone.screenshot(path=to("tv-phone"))
    close(tv), close(phone)


def page_stills(app, to):
    tv = page(app)
    idle(tv)
    for kind, name in (("start", "tv-start"), ("champion", "tv-champion"), ("today", "tv-today"), ("trophy", "tv-trophy")):
        if tv.evaluate(SHOW + "?.dataset.kind") != kind:
            until(tv, kind)
        else:
            tv.wait_for_timeout(2700)               # its words are on again
        tv.screenshot(path=to(name))
        print(name, flush=True)
    close(tv)


def sizes(app, to):
    only = os.environ.get("ONLY", "").split()
    for name, w, h, more in (("small", 1280, 720, {}), ("4k", 3840, 2160, {}), ("phone", 390, 844, {"device_scale_factor": 3}), ("flat", 1024, 300, {})):
        if only and name not in only:
            continue
        pg = page(app, w, h, **more)
        idle(pg)
        for kind in ("start", "champion", "today", "trophy"):
            if pg.evaluate(SHOW + "?.dataset.kind") != kind:
                until(pg, kind)
            else:
                pg.wait_for_timeout(1800)
            pg.screenshot(path=to("check-%s-%s" % (name, kind)))
        print(name, pg.evaluate("[...document.querySelectorAll('.attract canvas')].map((c) => [c.width, c.height])"), flush=True)
        close(pg)


def motion(app, out):
    gif = lambda name: os.path.join(out, "after_%s-motion.gif" % name)      # noqa: E731
    only = os.environ.get("ONLY", "").split()
    if not only or "tv-show" in only:
        pg = page(app, 1280, 720)
        pg.wait_for_timeout(500)
        S.film(pg, 33500, T_once(400, lambda: pg.evaluate("__later(61000)")), gif("tv-show"), 0.5, gap=70, colours=32)
        close(pg)
    if not only or "tv-game-starts" in only:
        pg = page(app, 1280, 720)
        idle(pg)
        until(pg, "champion", formed=300)
        posts = [(2400, lambda: app.feed.live(2, S.GODZILLA, "game_start", [0, 0], 1, 1, ["Dav", "Kat"])),
                 (4300, lambda: app.feed.live(2, S.GODZILLA, "score", [3250400, 0], 1, 1, ["Dav", "Kat"])),
                 (5300, lambda: app.feed.live(2, S.GODZILLA, "score", [9114800, 0], 1, 1, ["Dav", "Kat"]))]

        def act(t):
            while posts and t >= posts[0][0]:
                posts.pop(0)[1]()
        S.film(pg, 7000, act, gif("tv-game-starts"), 0.6, gap=40, colours=48)
        close(pg)
        app.feed.live(2, S.GODZILLA, "game_end", [9114800, 0], 0, 0, ["Dav", "Kat"])
    if not only or "tv-trophy-over-show" in only:
        pg = page(app, 1280, 720)
        idle(pg)
        until(pg, "start", formed=300)
        # a machine that only sends its finished games: a better score than the champion's, and its trophy
        S.film(pg, 19000, T_once(1800, lambda: app.feed.post(3, S.DEADPOOL, [1502118650, 1000], game_type="standard", names=["Mik", "Bo"])),
               gif("tv-trophy-over-show"), 0.5, gap=70, colours=32)
        close(pg)


def T_once(at, do):
    todo = [do]

    def act(t):
        if todo and t >= at:
            todo.pop()()
    return act


TURNS = ("""() => { window.seen = []; let was = null; setInterval(() => { const now = document.querySelector('.attract')?.dataset.turn || null;
      if (now !== was) { seen.push([Math.round(Date.now()), now]); was = now; } }, 20); }""")


def stands(app):
    pg = page(app)
    pg.evaluate(TURNS)
    idle(pg)
    pg.wait_for_timeout(38000)
    at = [a for a, n in pg.evaluate("seen") if n]
    print("pages in 38 seconds:", len(at), "longest stand:", max(b - a for a, b in zip(at, at[1:])), "ms", flush=True)
    close(pg)


def starts(app):
    pg = page(app)
    pg.evaluate(TURNS)
    idle(pg)
    took = []
    for i in range(8):
        if i:
            idle(pg)
        pg.wait_for_timeout(300 + 450 * i)                  # in the middle of a page that forms, too
        pg.evaluate("seen.length = 0")
        posted = time.time() * 1000
        app.feed.live(2, S.GODZILLA, "game_start", [0], 1, 1, ["Dav"])
        wait(pg, "seen.some((x) => !x[1])", timeout=5000)
        took.append(round(pg.evaluate("seen.findLast((x) => !x[1])[0]") - posted))
        app.feed.live(2, S.GODZILLA, "game_end", [10], 0, 0, ["Dav"])
        pg.wait_for_timeout(400)
    print("a game starts, the show is gone after ms:", took, flush=True)
    close(pg)


def recorded(app):
    """A game recorded from a machine, over the show."""
    with open(REPLAY, encoding="utf-8") as f:
        posts = json.load(f)
    pg = page(app)
    idle(pg)
    for _t, d in posts:
        app.feed.post(5, d["game"], d.get("scores"), **{k: v for k, v in d.items() if k not in ("source", "game", "scores", "players", "game_number")})
        if d.get("event") == "game_start":
            pg.wait_for_timeout(1000)
            print("the recorded game started, the show is", "there" if pg.evaluate("!!" + SHOW) else "gone", flush=True)
    pg.wait_for_timeout(9000)
    print("after it:", pg.evaluate("!!" + SHOW), pg.evaluate("document.querySelectorAll('canvas').length"), flush=True)
    close(pg)


def evening_long(app):
    """The show comes and goes."""
    pg = page(app, 1280, 720)
    count = """() => ({canvas: document.querySelectorAll('canvas').length, nodes: document.querySelectorAll('*').length, heap: Math.round(performance.memory.usedJSHeapSize / 1e6)})"""
    cdp = pg.context.new_cdp_session(pg)
    print("before the evening:", pg.evaluate(count), flush=True)
    for i in range(15):
        idle(pg)
        pg.wait_for_timeout(300 + 60 * (i % 20))
        pg.keyboard.press("a")
        wait(pg, "!" + SHOW, timeout=3000)
    cdp.send("HeapProfiler.collectGarbage")
    print("after 15 shows:", pg.evaluate(count), flush=True)
    close(pg)


def slow(app):
    """A slow TV. Run it alone."""
    pg = page(app, 1280, 720)
    cdp = pg.context.new_cdp_session(pg)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
    idle(pg)
    gaps = pg.evaluate("""() => new Promise((done) => { const out = []; let was = 0; const end = Date.now() + 14000;
      const f = (t) => { if (was) out.push(t - was); was = t; if (Date.now() < end) requestAnimationFrame(f); else done(out); }; requestAnimationFrame(f); })""")
    gaps.sort()
    print("frame times at a quarter of the processor: middle %.0f, 99%% %.0f, longest %.0f ms" % (gaps[len(gaps) // 2], gaps[int(len(gaps) * .99)], gaps[-1]), flush=True)
    close(pg)


def still(app, to):
    pg = page(app, 1280, 720, reduced_motion="reduce")
    idle(pg)
    hashes = """() => { const c = document.querySelector('.attract canvas'); const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
      let h = 0; for (let i = 0; i < d.length; i += 4) h = (h * 31 + d[i]) | 0; return [document.querySelector('.attract').dataset.turn, h]; }"""
    seen = {}
    end = time.time() + 32
    while time.time() < end:
        turn, h = pg.evaluate(hashes)
        seen.setdefault(turn, set()).add(h)
        pg.wait_for_timeout(40)
    print("reduced motion, pictures in each turn (1 = it never moves):", {k: len(v) for k, v in seen.items()}, "animations:",
          pg.evaluate("document.getAnimations().length"), flush=True)
    pg.screenshot(path=to("check-reduced"))
    app.feed.live(2, S.GODZILLA, "game_start", [0], 1, 1, ["Dav"])
    wait(pg, "!" + SHOW, timeout=1000)
    app.feed.live(2, S.GODZILLA, "game_end", [10], 0, 0, ["Dav"])
    close(pg)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["idle", "pages"]
    to = lambda name: os.path.join(out, "%s_%s.png" % (prefix, name))       # noqa: E731
    checks = os.environ.get("CHECKS", tempfile.gettempdir())
    look = lambda name: os.path.join(checks, name + ".png")                 # noqa: E731
    scratch = tempfile.mkdtemp(prefix="PAD-2760-shot-")
    from playwright.sync_api import sync_playwright
    photos(scratch)
    with sync_playwright() as p:
        app = T.App(p, repo, scratch)
        try:
            evening(app)
            time.sleep(1)
            if "idle" in what:
                idle_stills(app, to, prefix)
            if "pages" in what:
                page_stills(app, to)
            if "sizes" in what:
                sizes(app, look)
            if "still" in what:
                still(app, look)
            for name, go in (("stands", stands), ("starts", starts), ("recorded", recorded), ("evening", evening_long), ("slow", slow)):
                if name in what:
                    go(app)
            if "motion" in what:
                motion(app, out)
        finally:
            app.proc.terminate()
            app.proc.wait(timeout=20)
            shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
