"""PAD-2349 proof: the blocks part where a dragged block will go, and it settles into the gap it was let go on.

    python scripts/shot_pad2349.py <repo to run> <out dir> --prefix before|after --part cases|film|speed|still|views

Drags with a real mouse in Edge on scratch settings.  cases: every drop lands on the gap that showed, as saved, and the
gap does not flicker.  film: the pictures and the GIFs at real speed.  speed: the frame times of a drag down 200 blocks.
still: nothing moves with reduced motion on.  views: the Story view and the rule cards.  The parts are separate runs.
"""
import copy
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
import webui_shot  # noqa: E402
from shot_pad2306 import BAD, CURSOR, Film, ok  # noqa: E402

LIT = """() => { const g = document.querySelector('.bk-gap.on');
  return g ? { path: g.dataset.bkGap, i: Number(g.dataset.i), top: g.getBoundingClientRect().top, high: g.getBoundingClientRect().height } : null; }"""


def score(n):
    return {"op": "score", "points": S._num(n)}


def ifs(then, other=None):
    return {"op": "if", "cond": {"k": "cmp", "op": "=", "a": S._num(1), "b": S._num(1)}, "then": then, "else": other}


def program(scripts):
    p = copy.deepcopy(S.PROGRAM)
    p.update(name="ROOM", hud={"on": False}, menus=[], timers=[], vars=[], scripts=scripts)
    return p


def small():
    return [{"hat": {"kind": "mode_start"}, "do": [
                score(100), score(200), ifs([score(310), score(320)], []), {"op": "add_time", "seconds": S._num(4)}, score(500)]},
            {"hat": {"kind": "any_shot", "when": "running"}, "do": [score(600), ifs([score(710)]), score(800)]}]


def big():
    out, n = [], 0
    for _s in range(5):
        do = []
        for _k in range(8):
            do += [score(n + 1), score(n + 2), ifs([score(n + 3), score(n + 4)])]
            n += 5
        out.append({"hat": {"kind": "any_shot", "when": "running"}, "do": do})
    return out                                                       # 5 scripts of 40 blocks


def at(scripts, path):
    o = {"scripts": scripts}
    for k in path.split("/"):
        o = o[int(k) if k.isdigit() else k]
    return o


def landed(scripts, frm, lit, copied=False):
    """The scripts with the block at frm put on the lit line: the line is the one that showed, before anything moved."""
    d = copy.deepcopy(scripts)
    stack, i = frm.rsplit("/", 1)
    src, dst = at(d, stack), at(d, lit["path"])
    blk = src[int(i)]
    dst.insert(lit["i"], copy.deepcopy(blk))
    if not copied:
        del src[next(k for k, x in enumerate(src) if x is blk)]
    return d


class Bench:
    def __init__(self, page, project):
        self.page, self.project = page, project

    def saved(self):
        time.sleep(1.1)
        with open(glob.glob(os.path.join(self.project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"]

    def tidy(self):
        page = self.page
        page.locator(".bk-ws").get_by_role("button", name="Collapse all").click()
        time.sleep(0.4)
        for x in page.locator(".bk-foldx").all():
            x.click()
            time.sleep(0.1)
        time.sleep(0.3)

    def block(self, path):
        return self.page.locator('[data-bk-path="%s"]' % path)

    def grip(self, path):
        b = self.block(path).locator(".bk-grip").first.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def pal(self, name):
        p = self.page.locator(".bk-pal", has_text=name).first
        p.scroll_into_view_if_needed()
        b = p.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def on(self, path, part=0.25, dx=260):
        b = self.block(path).bounding_box()
        return b["x"] + min(dx, b["width"] - 10), b["y"] + b["height"] * part

    def lit(self):
        return self.page.evaluate(LIT)

    def carry(self, a, b, steps=16, wait=0.35):
        """Picks up at a and holds at b."""
        m = self.page.mouse
        m.move(*a)
        m.down()
        m.move(*b, steps=steps)
        time.sleep(wait)
        for dx in (1, 0):                                            # a held mouse goes on sending dragover; this one only when moved
            m.move(b[0] + dx, b[1])
            time.sleep(0.08)
        return self.lit()

    def drop(self):
        self.page.mouse.up()
        time.sleep(0.5)

    def undo(self):
        self.page.get_by_role("button", name="Undo").first.click()
        time.sleep(0.5)


def cases(b):
    page = b.page
    base = b.saved()

    def move(what, frm, to, copied=False, still=False):
        if copied:
            page.keyboard.down("Control")
        lit = b.carry(b.grip(frm), to)
        b.drop()
        if copied:
            page.keyboard.up("Control")
        got = b.saved()
        want = landed(base, frm, lit, copied) if lit else None
        ok(what, got == want and (got == base) == still, lit and "lit %s #%d" % (lit["path"], lit["i"]))
        if got != base:
            b.undo()

    do = "scripts/0/do"
    move("moved down a stack", do + "/0", b.on(do + "/4", 0.9))
    move("moved up a stack", do + "/4", b.on(do + "/0", 0.1))
    move("moved into an If above", do + "/4", b.on(do + "/2/then/0", 0.8))
    move("moved into an If below, from the same stack", do + "/0", b.on(do + "/2/then/1", 0.3))
    move("moved out of an If", do + "/2/then/0", b.on(do + "/0", 0.1))
    move("moved to another script", do + "/1", b.on("scripts/1/do/2", 0.2))
    move("an If moved whole", do + "/2", b.on("scripts/1/do/0", 0.2))
    move("copied with Ctrl held", do + "/0", b.on(do + "/3", 0.9), copied=True)
    move("copied with Ctrl held, right under itself", do + "/0", b.on(do + "/0", 0.95), copied=True)
    move("let go where it was", do + "/1", b.on(do + "/1", 0.8), still=True)
    e = page.locator('.bk-gap[data-bk-gap="%s/2/else"]' % do).bounding_box()
    move("moved into an empty else", do + "/0", (e["x"] + 100, e["y"] + 10))

    lit = b.carry(b.pal("Take the extra balls away"), b.on(do + "/1", 0.2))
    b.drop()
    got = b.saved()
    ok("a palette block lands on the line that showed", lit and at(got, lit["path"])[lit["i"]]["op"] == "drain_to_one", lit)
    now = b.block("%s/%d" % (lit["path"], lit["i"])).bounding_box()["y"]
    ok("and sits where the gap was, within 6 px", abs(now - lit["top"]) <= 6, (lit["top"], now))
    b.undo()

    # Esc, and leaving the scripts
    b.carry(b.grip(do + "/0"), b.on(do + "/4", 0.9))
    page.keyboard.press("Escape")
    time.sleep(0.4)
    ok("Esc closes the gap", b.lit() is None and page.locator(".bk-gap.open, .bk-moving").count() == 0)
    page.mouse.up()
    ok("and nothing lands", b.saved() == base)
    b.carry(b.pal("Take the extra balls away"), b.on(do + "/1", 0.2))
    page.mouse.move(*b.pal("Start the mode"), steps=8)
    time.sleep(0.4)
    ok("off the scripts no gap stays", b.lit() is None)
    page.mouse.up()

    # a folded script opens under a held block, and the gap that shows then is where it lands
    page.locator(".bk-foldx").nth(1).click()
    time.sleep(0.4)
    s = page.locator(".bk-shut").first.bounding_box()
    b.carry(b.grip(do + "/0"), (s["x"] + 200, s["y"] + 10), wait=0.8)
    for k in range(10):                                              # a real held mouse is told of all the time, this one when moved
        page.mouse.move(s["x"] + 200, s["y"] + 10 + k)
        time.sleep(0.1)
    lit = b.lit()
    b.drop()
    got = b.saved()
    ok("a folded script opened by the drag", lit and lit["path"].startswith("scripts/1") and got == landed(base, do + "/0", lit), lit)
    b.undo()
    b.saved()

    # creeping a pixel at a time, down and up: a line, once left, is not lit again
    a = b.on(do + "/0", 0.1)
    b.carry(b.pal("Take the extra balls away"), a)
    for sign, name in ((1, "down"), (-1, "up")):
        seen = []
        y0 = a[1] if sign > 0 else a[1] + 330
        for k in range(331):
            page.mouse.move(a[0], y0 + sign * k)
            page.evaluate("() => new Promise((r) => requestAnimationFrame(() => r()))")
            x = b.lit()
            key = x and "%s#%d" % (x["path"], x["i"])
            if not seen or seen[-1] != key:
                seen.append(key)
        ok("creeping %s 330 px never lights a line twice" % name, len(seen) == len(set(seen)) and len(seen) > 4, len(seen))
    # held still over the edge between two lines
    page.evaluate("""() => { window.__flips = 0; new MutationObserver((l) => { window.__flips += l.length; })
      .observe(document.querySelector('.bk-scripts'), { subtree: true, attributes: true, attributeFilter: ['class'] }); }""")
    worst = 0
    for y in range(int(a[1]), int(a[1]) + 120, 4):
        page.mouse.move(a[0], y)
        time.sleep(0.25)
        page.evaluate("() => { window.__flips = 0; }")
        for k in range(6):
            page.mouse.move(a[0] + 1 + k % 2, y)
            time.sleep(0.03)
        worst = max(worst, page.evaluate("() => window.__flips"))
    ok("held still, the gap stays put", worst == 0, worst)
    page.keyboard.press("Escape")
    page.mouse.up()
    ok("and the mode is as it was", b.saved() == base)


def film(b, out, prefix):
    page = b.page
    do = "scripts/0/do"
    page.evaluate(CURSOR)

    def reel():
        f = Film(page)
        x = page.locator(".bk-palette").bounding_box()["x"]
        f.box = {"x": x, "y": f.box["y"], "width": 960, "height": 620}
        return f

    def carry(f, a, z, steps=26, hold=0.6):
        page.mouse.move(*a)
        f.roll(0.2)
        page.mouse.down()
        f.move(a, z, steps)
        f.roll(hold)
    f = reel()
    a = b.pal("Take the extra balls away")
    carry(f, a, b.on(do + "/0", 0.2), hold=0.3)
    f.move(b.on(do + "/0", 0.2), b.on(do + "/2/then/1", 0.9), 40)
    f.roll(0.4)
    page.screenshot(path=os.path.join(out, prefix + "_blocks_drag.png"))
    f.move(b.on(do + "/2/then/1", 0.9), b.on(do + "/1", 0.3), 24)
    f.roll(0.4)
    page.keyboard.press("Escape")
    f.roll(0.6)
    page.mouse.up()
    f.save(os.path.join(out, prefix + "_blocks_drag-motion.gif"))
    time.sleep(1)
    f = reel()
    carry(f, b.pal("Take the extra balls away"), b.on(do + "/1", 0.2))
    page.mouse.up()
    f.roll(1.2)
    carry(f, b.grip(do + "/5"), b.on(do + "/0", 0.3))
    page.mouse.up()
    f.roll(1.2)
    carry(f, b.grip(do + "/1"), b.on(do + "/4/then/0", 0.9))
    page.mouse.up()
    f.roll(1.3)
    f.save(os.path.join(out, prefix + "_blocks_drop-motion.gif"))


def speed(b, out, prefix):
    page = b.page
    print("blocks", page.locator(".bk-ws .bk-grip").count(), flush=True)
    cdp = page.context.new_cdp_session(page)
    out_ = {}
    for rate in (1, 4):
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": rate})
        page.locator(".bk-ws").evaluate("(el) => { el.scrollTop = 0; }")
        time.sleep(0.5)
        a, z = b.pal("Take the extra balls away"), b.on("scripts/0/do/0", 0.2)
        ws = page.locator(".bk-ws").bounding_box()
        span = int(ws["y"] + ws["height"] - 12 - z[1])
        page.mouse.move(*a)
        page.mouse.down()
        page.mouse.move(*z, steps=6)
        page.evaluate("""() => { window.__t = []; let last = 0;
          const f = (t) => { if (last) window.__t.push(t - last); last = t; if (window.__t) window.__raf = requestAnimationFrame(f); };
          window.__raf = requestAnimationFrame(f);
          window.__long = 0; try { new PerformanceObserver((l) => { for (const e of l.getEntries()) window.__long = Math.max(window.__long, e.duration); }).observe({ type: 'longtask' }); } catch (e) {} }""")
        def cost():
            m = {x["name"]: x["value"] for x in cdp.send("Performance.getMetrics")["metrics"]}
            return [m[k] for k in ("LayoutDuration", "RecalcStyleDuration", "ScriptDuration", "TaskDuration", "LayoutCount")]
        cdp.send("Performance.enable")
        c0 = cost()
        for k in range(240):
            page.mouse.move(z[0], z[1] + abs((k * 3) % (2 * span) - span))           # up and down the blocks in view
            time.sleep(0.012)
        used = [round(b - a, 2) for a, b in zip(c0, cost())]
        t = sorted(page.evaluate("() => { const t = window.__t; cancelAnimationFrame(window.__raf); return t; }"))
        longest = page.evaluate("() => window.__long")
        lit = b.lit()
        page.evaluate("""() => { window.__d = []; let last = performance.now();
          const f = (t) => { window.__d.push(t - last); last = t; if (window.__d.length < 30) requestAnimationFrame(f); }; requestAnimationFrame(f); }""")
        page.mouse.up()
        time.sleep(1.5)
        d = page.evaluate("() => window.__d")
        r = {"frames": len(t), "median": round(t[len(t) // 2], 1), "p95": round(t[int(len(t) * .95)], 1), "worst": round(t[-1], 1),
             "over 20 ms": sum(x > 20 for x in t), "long task": round(longest), "drop worst": round(max(d), 1),
             "layout, style, script, all s, layouts": used}
        print("speed %s at %dx: %s, lit %s" % (prefix, rate, r, bool(lit)), flush=True)
        out_["%dx" % rate] = r
        if lit:
            b.undo()
        time.sleep(1)
    cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
    with open(os.path.join(out, prefix + "_speed.json"), "w", encoding="utf-8") as f:
        json.dump(out_, f, indent=1)


def still(b):
    page = b.page
    do = "scripts/0/do"
    where = """() => [...document.querySelectorAll('.bk-ws [data-bk-path]')].map((x) => x.getBoundingClientRect().top)"""
    moving = """() => document.getAnimations().filter((a) => a.effect && a.effect.target && a.effect.target.closest('.bk-ws')
        && a.effect.getTiming().duration > 1)          // app.css jumps every change to its end in .01 ms
      .map((a) => (a.transitionProperty || a.animationName || 'script') + ' ' + a.effect.getTiming().duration + ' ' + a.effect.target.className)"""
    base, was = b.saved(), page.evaluate(where)
    page.mouse.move(*b.grip(do + "/0"))
    page.mouse.down()
    z = b.on(do + "/4", 0.9)
    y0 = b.on(do + "/0", 0.5)[1]
    same, runs, lines = True, set(), set()
    for k in range(40):
        page.mouse.move(z[0], y0 + (z[1] - y0) * k / 39)
        time.sleep(0.03)
        same = same and page.evaluate(where) == was
        runs.update(page.evaluate(moving))
        x = b.lit()
        lines.add(x and (x["path"], x["i"]))
    ok("reduced motion: the line still lights", len(lines) > 3, len(lines))
    ok("reduced motion: no block shifts while dragging", same)
    lit = b.lit()
    page.mouse.up()
    for _k in range(8):
        runs.update(page.evaluate(moving))
        time.sleep(0.02)
    ok("reduced motion: nothing animates", not runs, sorted(runs))
    ok("reduced motion: the drop lands on the line", b.saved() == landed(base, do + "/0", lit), lit)


def views(b, out, prefix):
    page = b.page
    base = b.saved()
    page.get_by_text("Rule cards", exact=True).first.click()
    time.sleep(1.2)
    do = "scripts/0/do"
    lit = b.carry(b.grip(do + "/4"), b.on(do + "/0", 0.1))
    page.screenshot(path=os.path.join(out, prefix + "_rule_cards.png"))
    b.drop()
    ok("rule cards: lands on the gap", lit and b.saved() == landed(base, do + "/4", lit), lit)
    b.undo()
    b.saved()
    page.get_by_text("Story", exact=True).first.click()
    time.sleep(1.2)
    page.locator(".rv-rule").first.click()
    time.sleep(0.6)
    lit = b.carry(b.grip(do + "/0"), b.on(do + "/1", 0.95))
    b.drop()
    ok("Story: lands on the gap", lit and b.saved() == landed(base, do + "/0", lit), lit)


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    part = sys.argv[sys.argv.index("--part") + 1]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            ctx = p.chromium.launch(channel="msedge").new_context(viewport={"width": 1400, "height": 1700 if part == "cases" else 1200},
                                                                 reduced_motion="reduce" if part == "still" else "no-preference")
            page = ctx.new_page()
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            S.open_blocks(page, api, url + ("&" if "?" in url else "?") + "motion=1", program(big() if part == "speed" else small()))
            b = Bench(page, project)
            b.tidy()
            {"cases": lambda: cases(b), "film": lambda: film(b, out, prefix), "speed": lambda: speed(b, out, prefix),
             "still": lambda: still(b), "views": lambda: views(b, out, prefix)}[part]()
    finally:
        webui_shot.stop_all()
    print("BAD" if BAD else "all good", len(BAD), flush=True)
    return 1 if BAD else 0


if __name__ == "__main__":
    sys.exit(main())
