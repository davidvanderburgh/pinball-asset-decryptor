"""PAD-2657 screenshots, GIFs and checks: the moments on the TV page and the stream overlay, from a recorded game.

    python scripts/shot_pad2657.py <repo> <out-dir> <before|after> [stills] [motion] [still-motion] [evening]

The game is tests/data/pad2657_game.json: every post a Godzilla LE in the emulator made for one game of two players
(scripts/proof_pad2657_rig.py), at its own pace. stills: both pages after the game. motion: a GIF of each moment.
still-motion: the same with reduced motion, where nothing may move. evening: a few hundred games at a quarter of the
processor, with the frame times, what is left on the page and what does not fit."""
import json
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

GAME = os.environ.get("PAD2657_GAME") or os.path.join(HERE, "..", "tests", "data", "pad2657_game.json")
NAMES = ["Kat", "Dav"]
#: everything that would show a cut letter or a leftover
FITS = """() => ({cut: [...document.querySelectorAll('.line, header, #games, #side, .score')].filter((e) => e.offsetParent &&
  (e.scrollHeight > e.clientHeight + 2 || e.scrollWidth > e.clientWidth + 1)).map((e) => e.className + ' ' + e.textContent.slice(0, 40)),
  outside: [...document.querySelectorAll('#side .line')].filter((e) => e.offsetParent && e.getBoundingClientRect().bottom > innerHeight).length,
  hidden: [...document.querySelectorAll('.line')].filter((e) => e.style.visibility).length,
  left: document.querySelectorAll('canvas, .crown-moment, .gone, .flight, .rise, .glow').length, nodes: document.querySelectorAll('*').length,
  moving: document.getAnimations().length})"""


class Replay:
    """The recorded game, posted again. ``upto(what)`` posts at the game's own pace, long waits cut to *most* seconds."""

    def __init__(self, feed, names=NAMES, host=2):
        with open(GAME, encoding="utf-8") as f:
            self.posts = [(t, d) for t, d in json.load(f)]
        self.feed, self.names, self.host, self.i = feed, names, host, 0

    def post(self):
        t, d = self.posts[self.i]
        self.i += 1
        if self.names and d.get("scores"):
            d = dict(d, names=self.names[:len(d["scores"])])
        more = {k: v for k, v in d.items() if k not in ("source", "game", "game_number", "scores", "players")}
        self.feed.post(self.host, d["game"], d.get("scores"), **more)
        return t

    def lead(self):
        """Up to the post before the one that puts player 2 ahead for good."""
        ahead = [i for i, (_t, d) in enumerate(self.posts) if d.get("scores") and len(d["scores"]) > 1 and d["scores"][1] > d["scores"][0]]
        return next(i for i in ahead if all(j in ahead for j in range(i, len(self.posts)) if self.posts[j][1].get("scores")
                                            and len(self.posts[j][1]["scores"]) > 1))

    def end(self):
        return next(i for i, (_t, d) in enumerate(self.posts) if d.get("event") == "game_end" or not d.get("event"))

    def to(self, i):
        while self.i < i:
            self.post()

    def timed(self, first, most=1.6):
        """[(ms, post)...] for what is left, the first after *first* ms."""
        out, at = [], first
        for n in range(self.i, len(self.posts)):
            if n > self.i:
                at += min(most, self.posts[n][0] - self.posts[n - 1][0]) * 1000
            out.append(at)
        return out


def actor(times, do):
    todo = list(times)

    def act(t):
        while todo and t >= todo[0]:
            todo.pop(0)
            do()
    return act


def seed(feed, low=True):
    """Champions there already: the recorded title's is beaten by the game when *low*."""
    game = Replay(feed).posts[0][1]["game"]
    best = max(max(d["scores"]) for _t, d in Replay(feed).posts if d.get("scores"))
    k = 0.8 if low else 1.6
    feed.over(3, S.DEADPOOL, [402118650, 388764100], initials="MIK")
    feed.over(4, S.JP, [1893400, 2771050], initials="ZOE")
    feed.over(5, game, [int(best * k), int(best * k * 0.41)], names=["Alex", "Billie"])
    feed.over(5, game, [int(best * 0.7)], names=["Casey"])


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    what = sys.argv[4:] or ["stills", "motion"]
    only = os.environ.get("ONLY", "").split()
    scratch = tempfile.mkdtemp(prefix="PAD-2657-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api = S.serve(repo, scratch)
    try:
        with sync_playwright() as p:
            api("network.live_do", "turn", True)
            while not (webui_shot.state(url)["network"].get("live") or {}).get("tv"):
                time.sleep(0.3)
            port = int(re.search(r":(\d+)/", webui_shot.state(url)["network"]["live"]["tv"]).group(1))
            at, feed = "http://127.0.0.1:%d" % port, S.Feed(port)

            def fresh(low=True):
                api("network.live_do", "clear")
                time.sleep(0.3)
                seed(feed, low)

            def page_of(path, w, h, **k):
                b = p.chromium.launch(channel="msedge")
                page = b.new_page(viewport={"width": w, "height": h}, **k)
                page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
                page.on("console", lambda m: print("CONSOLE", m.text, flush=True) if m.type == "error" else None)
                page.goto(at + path)
                page.wait_for_timeout(1300)
                if path == "/overlay":
                    page.evaluate(S.BEHIND)
                return page

            if "stills" in what:
                fresh()
                r = Replay(feed)
                r.to(r.lead() + 1)
                tv, over = page_of("/tv", 1920, 1080), page_of("/overlay", 1280, 300)
                tv.screenshot(path=os.path.join(out, prefix + "_tv-lead.png"))
                over.screenshot(path=os.path.join(out, prefix + "_overlay-lead.png"))
                r.to(len(r.posts))
                over.wait_for_timeout(1900 if prefix == "after" else 400)
                over.wait_for_timeout(1500)
                over.screenshot(path=os.path.join(out, prefix + "_overlay-champion.png"))
                tv.wait_for_timeout(200)
                tv.screenshot(path=os.path.join(out, prefix + "_tv-champion.png"))
                tv.wait_for_timeout(5000)
                tv.screenshot(path=os.path.join(out, prefix + "_tv-after-the-game.png"))
                print("after the game:", tv.evaluate(FITS))
                for pg in (tv, over):
                    pg.context.browser.close()
            moments = [("tv-lead-change", "/tv", 1280, 720, 0.6, False, "lead"), ("overlay-lead-change", "/overlay", 1280, 300, 0.7, False, "lead"),
                       ("tv-game-over", "/tv", 1280, 720, 0.7, False, "end"), ("tv-new-champion", "/tv", 1280, 720, 0.6, True, "end"),
                       ("overlay-new-champion", "/overlay", 1280, 300, 0.7, True, "end")]
            for name, path, w, h, scale, low, where in moments if "motion" in what else ():
                if only and name not in only:
                    continue
                fresh(low)
                r = Replay(feed)
                r.to(r.lead() - 1 if where == "lead" else r.end())
                page = page_of(path, w, h)
                times = r.timed(900)
                ms = 5000 if where == "lead" else 11500 if low else 5000
                S.film(page, ms, actor(times[:4] if where == "lead" else times, r.post),
                       os.path.join(out, "%s_%s-motion.gif" % (prefix, name)), scale)
                page.wait_for_timeout(1500)
                print(name, page.evaluate(FITS), flush=True)
                page.context.browser.close()
            if "still-motion" in what:
                for path in ("/tv", "/overlay"):
                    fresh()
                    r = Replay(feed)
                    r.to(2)
                    page = page_of(path, 1280, 720, reduced_motion="reduce")
                    page.evaluate("""() => { window.moved = new Set(); const look = () => { for (const a of document.getAnimations()) moved.add(a.constructor.name);
                        if (document.querySelector('canvas, .crown-moment, .gone, .flight, .rise, .glow')) moved.add('picture'); requestAnimationFrame(look); }; look(); }""")
                    while r.i < len(r.posts):
                        r.post()
                        page.wait_for_timeout(60)
                    page.wait_for_timeout(2500)
                    print("reduced motion", path, "moved:", page.evaluate("[...moved]"), page.evaluate(FITS), flush=True)
                    page.context.browser.close()
            if "evening" in what:
                evening(feed, fresh, page_of)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


def evening(feed, fresh, page_of, games=160):
    fresh()
    for w, h, path in ((1920, 1080, "/tv"), (1280, 720, "/tv"), (1280, 300, "/overlay")):
        if os.environ.get("ONLY", "%s%d" % (path, w)) != "%s%d" % (path, w):
            continue
        page = page_of(path, w, h)
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 4})
        cdp.send("Performance.enable")
        page.evaluate("""() => { new PerformanceObserver((l) => { for (const e of l.getEntries()) (window.long ||= []).push(e.duration); })
              .observe({entryTypes: ["longtask"]}); window.gaps = []; window.during = {}; let was = performance.now(), on = "";
            const look = (t) => { gaps.push(t - was);
              const now = [".crown-moment", ".flight", ".rise", "#banner:not([hidden])"].find((q) => document.querySelector(q)) || "";
              if (on && on === now) (during[on] ||= []).push(t - was);
              on = now; was = t; requestAnimationFrame(look); }; requestAnimationFrame(look); }""")

        def told():
            cdp.send("HeapProfiler.collectGarbage")
            m = {x["name"]: x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
            return {"heap MB": round(m["JSHeapUsedSize"] / 1e6, 2), "nodes": m["Nodes"], "listeners": m["JSEventListeners"]}
        best, bad, crowns = 10 ** 9, [], 0
        for n in range(games):
            host, s = 2 + n % 8, [500000 * (n % 7 + 1), 0]
            who = ["Alexandra", "Billie"]
            title = [S.GODZILLA, S.DEADPOOL, S.JP, "Queen 2.1G", "Labyrinth 2026.01.30"][n % 5]
            feed.live(host, title, "ball_start", s, 2, 1, who)
            page.wait_for_timeout(60)
            feed.live(host, title, "score", [s[0], s[0] * 2], 2, 1, who)                # the lead changes
            page.wait_for_timeout(120)
            crown = n % 32 == 31                       # the first of each title is its champion, beaten now and then
            best += 7654321 if crown else 0
            flies = n % 16 == 7                       # a score good enough for today's best three, but no champion's
            crowns += crown
            feed.over(host, title, [s[0], best if crown or n < 5 else 10 ** 8 + n * 10 ** 6 if flies else s[0] * 2 + n * 1000], names=who)
            page.wait_for_timeout(8300 if crown else 2500 if flies else 180)
            if crown:
                page.wait_for_timeout(1500)
                f = page.evaluate(FITS)
                if f["cut"] or f["outside"] or f["left"] or f["hidden"]:
                    bad.append((n, f))
            if n in (31, 95, games - 1):
                page.wait_for_timeout(2500)
                g = sorted(page.evaluate("gaps.splice(0)"))
                print(path, w, h, "after", n + 1, "games", told(), "frames: median %.1f ms, 99%% under %.1f, longest %.1f" % (
                    g[len(g) // 2], g[int(len(g) * 0.99)], g[-1]), "tasks over 50 ms:", page.evaluate("(window.long || []).splice(0).sort((a, b) => b - a).map(Math.round).slice(0, 8)"),
                    page.evaluate(FITS), flush=True)
        for what, g in page.evaluate("during").items():
            g.sort()
            print(path, w, h, "during", what, len(g), "frames: median %.1f ms, 95%% under %.1f, 99%% under %.1f, longest %.1f" % (
                g[len(g) // 2], g[int(len(g) * 0.95)], g[int(len(g) * 0.99)], g[-1]), flush=True)
        print(path, w, h, crowns, "champions, bad:", bad[:3], flush=True)
        page.context.browser.close()


if __name__ == "__main__":
    main()
