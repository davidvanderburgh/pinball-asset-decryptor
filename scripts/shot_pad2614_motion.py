"""PAD-2614: a winner's name travels along its line to the next round, in the app and on the TV page.

    python scripts/shot_pad2614_motion.py <out-dir> <prefix> <tv|app>       a still and a film
    python scripts/shot_pad2614_motion.py <out-dir> <prefix> <night|still|odd|big>   a night replayed, every trip measured

The night is a knockout, scored by real score feed posts.  night: eight players, every match on both pages.  still: the same
with reduced motion.  odd: five players on a phone, a corrected result, two results between two polls.  big: 32 players.
"""
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time

import shot_pad2294 as S
import shot_pad2294_motion as M
import shot_pad2549 as N

SEEN = {"tv": "document.querySelector('#bracket').innerText", "app": "document.querySelector('.lg-tree').innerText"}
CLIP = {"tv": {"x": 0, "y": 0, "width": 1280, "height": 720}, "app": None}


def open_app(p, url):
    page = N.app(p, url)
    page.set_viewport_size({"width": 1280, "height": 1000})
    time.sleep(0.5)
    page.evaluate("document.querySelector('.lg-tree').scrollIntoView({block: 'center'})")
    time.sleep(0.3)
    return page


def card(page):
    return page.evaluate("""() => { const b = document.querySelector('.lg-tree').closest('.card').getBoundingClientRect();
      return { x: Math.max(0, b.x - 10), y: Math.max(0, b.y - 10), width: b.width + 20, height: b.height + 60 }; }""")


def film(p, night, which, out_dir, prefix):
    name = {"tv": "tv_bracket", "app": "league_night"}[which]
    path = os.path.join(out_dir, "%s_%s" % (prefix, name))
    frames = []

    def part(wins, after):
        page = N.tv(p, night) if which == "tv" else open_app(p, night.url)
        f = M.Film(page, CLIP[which] or card(page), 0.6 if which == "tv" else 1)
        page.set_default_timeout(8000)
        f.start()
        f.still(900)
        for _ in range(wins):
            was = page.evaluate(SEEN[which])
            night.win(night.up()[0])
            f.until("%s !== %s" % (SEEN[which], json.dumps(was)))
            f.run(after, 40)
            f.still(900)
        frames.extend(f.frames)
        page.context.browser.close()
        return f

    part(2, 1500)                               # two quarter-finals, into the same semi-final
    while night.league()["round"] < 2 or len([m for m in night.up() if m["round"] == 2]) < 2:
        night.win(night.up()[0])
    night.playing(night.up()[0])
    time.sleep(1.5)
    page = N.tv(p, night) if which == "tv" else open_app(p, night.url)
    if prefix == "after":                       # the still is of a name on its way
        page.evaluate("""() => { const look = () => { if (!document.querySelector('.trip')) return requestAnimationFrame(look);
          for (const a of document.getAnimations()) { a.pause(); a.currentTime = 560; } window.__held = true; }; look(); }""")
        night.win(night.up()[0])
        page.wait_for_function("() => window.__held")
    page.screenshot(path=path + ".png", animations="allow")
    page.context.browser.close()
    if prefix != "after":
        night.win(night.up()[0])
    last = part(2, 1600 if which == "app" else 5200)      # the second semi-final, then the final
    last.frames = frames
    last.save(path + "-motion.gif", False)


# Every frame: where each travelling name is, how far that is from the drawn line, and whether the name at its end is hidden.
WATCH = """([box, level, tie]) => {
  const seen = window.__seen = new Map(), ids = new WeakMap(); let n = 0;
  const mid = (r) => [(r.left + r.right) / 2, (r.top + r.bottom) / 2];
  const away = ([x, y], pts) => Math.min(...pts.slice(1).map(([bx, by], k) => { const [ax, ay] = pts[k];
    const l = (bx - ax) ** 2 + (by - ay) ** 2, t = l ? Math.max(0, Math.min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / l)) : 0;
    return Math.hypot(x - ax - t * (bx - ax), y - ay - t * (by - ay)); }));
  const look = () => {
    const root = document.querySelector(box), trips = root ? [...root.querySelectorAll('.trip-name')] : [];
    const ties = root && trips.length ? [...root.querySelectorAll(level)].map((l) => [...l.querySelectorAll(tie)]) : [];
    for (const c of trips) {
      if (getComputedStyle(c).opacity === '0') continue;
      if (!ids.has(c)) { ids.set(c, ++n); seen.set(n, { text: c.textContent, frames: 0, off: 0, shown: 0, moved: 0, from: null, to: null }); }
      const s = seen.get(ids.get(c)), at = mid(c.getBoundingClientRect());
      let best = null;                       // the match it left and the one it goes to
      ties.slice(0, -1).forEach((ts, r) => ts.forEach((t, i) => {
        const a = t.getBoundingClientRect(), next = ties[r + 1][i >> 1], b = next.getBoundingClientRect();
        const name = (el, k) => el.children[k].firstElementChild, end = name(next, i & 1), start = [...t.children].find((l) => l.classList.contains('won'));
        if (end.textContent !== c.textContent || !start || start.firstElementChild.textContent !== c.textContent) return;
        const x = (a.right + b.left) / 2, line = [[a.left, mid(a)[1]], [a.right, mid(a)[1]], [x, mid(a)[1]], [x, mid(b)[1]], [b.left, mid(b)[1]]];
        const gap = at[0] > a.right && at[0] < b.left, d = away(at, line);
        if (!best || d < best.d) best = { d, gap, r, i, out: Math.max(a.left - at[0], 0, at[0] - b.right), hidden: getComputedStyle(end).opacity === '0' };
      }));
      if (!best) continue;
      s.frames++; s.r = best.r; s.i = best.i; s.last = at;
      if (best.gap) { s.moved++; s.off = Math.max(s.off, best.d); }
      if (!best.hidden) s.shown++;
    }
    requestAnimationFrame(look);
  };
  look(); }"""
TREE = {"tv": ["#bracket", ".level", ".tie"], "app": [".lg-tree", ".lg-level", ".lg-tie"]}
BOARD = """([box, level, tie]) => [...document.querySelectorAll(box + ' ' + level)].map((l) => [...l.querySelectorAll(tie)]
  .map((t) => [...t.children].map((p) => p.firstElementChild.textContent.trim())))"""


class Check:
    def __init__(self, p, night, which, **kw):
        self.night, self.which, self.bad, self.trips = night, which, [], 0
        if which == "tv":
            self.page = p.chromium.launch(channel="msedge").new_page(**kw)
            self.hold = None
            self.page.route("**/night/state", self.state)
            self.page.goto(night.link)
            self.page.wait_for_selector(N.ON)
        else:
            self.page = S.open_page(p, night.url, **kw)
            N.webui_shot.api(night.url, "ui.select_tab", "network")
            N.webui_shot.api(night.url, "network.open_sub", "league")
            self.page.wait_for_selector(".lg-tree")
            time.sleep(1)
        self.page.on("pageerror", lambda e: self.bad.append("page error %s" % e))
        self.page.evaluate(WATCH, TREE[which])

    def state(self, route):
        """The TV's poll; while held it gets the answer of before, so several results come in one."""
        if self.hold is None:
            self.last = route.fetch().body()
        route.fulfill(body=self.hold or self.last, content_type="application/json")

    def board(self):
        return self.page.evaluate(BOARD, TREE[self.which])

    def drawn(self, want):
        """Wait for the page to show *want*."""
        end = time.time() + 12
        while self.board() != want:
            if time.time() > end:
                self.bad.append("never drawn: %s, there is %s" % (want, self.board()))
                break
            self.page.wait_for_timeout(50)

    def settle(self):
        """Once the trips are over: the trips seen since the last time."""
        left = self.page.evaluate("() => document.querySelectorAll('.trip').length")
        if left:
            self.bad.append("%d trips left behind" % left)
        dim = self.page.evaluate("(b) => [...document.querySelectorAll(b + ' .who, ' + b + ' .ellip')].filter((e) => getComputedStyle(e).opacity !== '1').length",
                                 TREE[self.which][0])
        if dim:
            self.bad.append("%d names still hidden" % dim)
        got = self.page.evaluate("() => { const l = [...__seen.values()]; __seen.clear(); return l; }")
        self.trips += len(got)
        for t in got:
            if t["off"] > 1.5 or t["moved"] < 4 or t["shown"]:
                self.bad.append("trip %s" % t)
        return got


def want(night):
    return [[[p["name"] or ("Bye" if t["bye"] else "") for p in t["players"]] for t in ties] for ties in night.league()["bracket"]]


def going(was, now):
    """Who has to travel: (name, round, match) of each name new in a later round."""
    return sorted((n, r - 1, 2 * i + j) for r, ties in enumerate(now) if r for i, t in enumerate(ties) for j, n in enumerate(t)
                  if n and was[r][i][j] != n)


def replay(p, url, what):
    players = {"odd": N.PLAYERS[:5], "big": N.PLAYERS + N.MORE}.get(what, N.PLAYERS)
    night, still = N.Night(url, "knockout", players), what == "still"
    kw = {"reduced_motion": "reduce"} if still else {}
    tv = Check(p, night, "tv", viewport={"width": 390, "height": 844} if what == "odd" else {"width": 1280, "height": 720}, **kw)
    pages = [tv, Check(p, night, "app", **kw)]

    def step(word, act):
        was = want(night)
        act()
        now = want(night)
        due = [] if still else going(was, now)
        for c in pages:
            c.drawn(now)
        for c in pages:
            c.page.wait_for_timeout(200 if still else 1700 if c is tv else 100)
        for c in pages:
            got = c.settle()
            if sorted((t["text"], t["r"], t["i"]) for t in got) != due:
                c.bad.append("%s: travelled %s, due %s" % (word, [(t["text"], t["r"], t["i"]) for t in got], due))
        if word == "corrected" and not due:
            raise SystemExit("the correction changed nothing")
        print(what, word, due, "ok" if not any(c.bad for c in pages) else "BAD", flush=True)

    def both(count):
        """*count* results in one poll of the TV."""
        tv.hold = tv.last
        for _ in range(count):
            night.win(night.up()[0])
        time.sleep(0.2)
        tv.hold = None

    if what == "odd":
        step("two at once", lambda: both(2))
        first = next(m for m in night.league()["all_rounds"][0] if m["state"] == "done" and len(m["players"]) == 2)
        step("corrected", lambda: night.do("type_scores", first["id"],
             [5 if q["won"] else 9 for q in first["players"]]))
    while night.league()["state"] == "on":
        left = len(night.up())
        step("win", (lambda: both(min(left, 6))) if what == "big" else lambda: night.win(night.up()[0]))
    champion = night.league()["winners"][0]
    for c, js in ((tv, "document.querySelector('#winner').innerText"), (pages[1], "document.querySelector('.lg-winner').innerText")):
        c.page.wait_for_function("(n) => %s.includes(n)" % js, arg=champion, timeout=20000)
    if what == "night":                            # another night: nobody travels
        for c in pages:
            c.page.evaluate("() => __seen.clear()")
        ask = threading.Thread(target=night.do, args=("new",))       # the app asks first
        ask.start()
        pages[1].page.wait_for_selector(".dialog, [role=dialog], [role=alertdialog]", timeout=8000)
        pages[1].page.locator("[role=dialog] button, [role=alertdialog] button, .dialog button").filter(has_text=re.compile("New night|Yes|OK|Start")).first.click()
        ask.join(10)
        night.do("start")
        step("another night", lambda: None)
    for c in pages:
        print(what, c.which, c.trips, "trips", "FAIL" if c.bad else "PASS", *c.bad[:6], sep="\n   " if c.bad else " ", flush=True)
        c.page.context.browser.close()
    return not any(c.bad for c in pages)


def main():
    out_dir, prefix, what = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2614-%s-" % what)
    proc, url = S.serve(scratch)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            if what in ("tv", "app"):
                film(p, N.Night(url, "knockout"), what, out_dir, prefix)
            elif not replay(p, url, what):
                raise SystemExit(1)
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
