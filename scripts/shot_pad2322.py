"""PAD-2322 proof: a block dragged over the scripts lands on the lit line wherever the button is let go.

    python scripts/shot_pad2322.py <repo to run> <out dir> --prefix before|after [--part strip | --part strip-more | --part others | --part jjp --jjp <image>]

Drags with a real mouse in Edge, lets go in the places people do (the middle of a block, the strip at the bottom, the
script's margin, its + button) and says what each drop did, as saved. Shoots the drags half way and records one as a
GIF at real speed. The parts are separate runs, so they can go side by side. Nothing is built.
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


def program():
    p = copy.deepcopy(S.PROGRAM)
    p.update(name="FAB DROPS", hud={"on": False}, menus=[], timers=[], vars=[{"name": "drop_fab_state", "reset": "game"}])
    p["scripts"] = [
        {"hat": {"kind": "mode_start"}, "do": [
            {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": "drop_fab_state"}, "b": S._num(1)},
             "then": [{"op": "score", "points": S._num(1000)}], "else": None},
            {"op": "score", "points": S._num(7500)}, {"op": "add_time", "seconds": S._num(5)}]},
        {"hat": {"kind": "any_shot", "when": "running"}, "do": [{"op": "score", "points": S._num(5000000)}]}]
    return p


def ops(do):
    """The blocks of a stack in short: score7500, if(score1000)."""
    out = []
    for b in do:
        v = b.get("points") or b.get("seconds")
        out.append(b["op"] + (str(v["v"]) if isinstance(v, dict) and "v" in v else "")
                   + ("(" + " ".join(ops(b["then"])) + ")" if b["op"] == "if" else ""))
    return out


class Hand:
    def __init__(self, page, saved):
        self.page, self.saved = page, saved

    def box(self, loc):
        return loc.bounding_box()

    def mid(self, loc):
        b = loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    def drag(self, a, b, shoot=None, film=None, hold=0.0, quick=False):
        """Drags from a to b, stopping there; shoot() while held; what is lit then."""
        self.page.mouse.move(*a)
        self.page.mouse.down()
        if film:
            film.move(a, b, 26)
            film.roll(0.7)
        else:
            self.page.mouse.move(*b, steps=5 if quick else 14)
            time.sleep(0 if quick else 0.3)
        time.sleep(hold)
        for dx in (1,) if quick else (1, 0):                       # a held mouse goes on sending dragover; this one only does when moved
            self.page.mouse.move(b[0] + dx, b[1])
            time.sleep(0.1)
        lit = self.page.locator(".bk-gap.on, .bk-slot.over, .bk-rep.over, .bk-shut.over, .bk-newscript.over").count()
        if shoot:
            shoot()
        self.page.mouse.up()
        if film:
            film.roll(1.3)
        time.sleep(0.4)
        return lit

    def undo(self):
        self.page.get_by_role("button", name="Undo").first.click()
        time.sleep(1.2)


def stern(page, out, prefix, project):
    def saved():
        time.sleep(0.9)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"]
    page.locator(".bk-ws").get_by_role("button", name="Collapse all").click()
    time.sleep(0.4)
    for x in page.locator(".bk-foldx").all():
        x.click()
        time.sleep(0.2)
    page.locator(".bk-newscript").scroll_into_view_if_needed()
    page.evaluate(CURSOR)
    h = Hand(page, saved)
    script = lambda i: page.locator(".bk-script").nth(i)                                      # noqa: E731
    row = lambda i, k: script(i).locator(".bk-body > .bk-stack > div > .bk").nth(k)           # noqa: E731
    pal = lambda name: page.locator(".bk-pal", has_text=name).first                           # noqa: E731
    take = lambda name: (pal(name).scroll_into_view_if_needed(), h.mid(pal(name)))[1]         # noqa: E731
    snap = lambda name: lambda: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))   # noqa: E731
    base = [ops(s["do"]) for s in saved()]
    print("start", base, flush=True)

    def case(what, a, b, want, **kw):
        lit = h.drag(a, b, **kw)
        got = [ops(s["do"]) for s in saved()]
        ok(what, want(got) and lit <= 1, "lit %d, now %s" % (lit, got))
        if got != base or len(got) != len(base):
            h.undo()

    b = h.box(row(0, 1))
    film = Film(page)
    film.box = {"x": h.box(page.locator(".bk-pal").first)["x"] - 12, "y": film.box["y"], "width": 0, "height": film.box["height"]}
    film.box["width"] = page.locator(".bk-ws").bounding_box()["x"] + 760 - film.box["x"]
    case("If let go on a block's upper half goes above it", take("If"), (b["x"] + 300, b["y"] + 12),
         lambda g: g[0][1:3] == ["if()", "score7500"], shoot=snap("drag_on_block"), film=film)
    film.save(os.path.join(out, prefix + "_drag_on_block-motion.gif"))
    case("If let go on its lower half goes below it", take("If"), (b["x"] + 300, b["y"] + b["height"] - 6),
         lambda g: g[0][1:3] == ["score7500", "if()"])
    case("If let go on the + button goes at the end of that script", take("If"), h.mid(script(0).locator(".bk-body > .bk-stack > .bk-add")),
         lambda g: g[0][-1] == "if()")
    case("If let go in the left margin lands", take("If"), (h.box(script(0))["x"] + 4, b["y"] + 3), lambda g: g[0][1] == "if()")
    c = h.box(row(0, 0).locator(".bk-in .bk"))
    case("a block let go on one inside an If goes in the If", take("Show words"), (c["x"] + 250, c["y"] + c["height"] - 5),
         lambda g: g[0][0].startswith("if(score1000 "))
    case("a block moved by its grip onto another", h.mid(row(0, 2).locator(".bk-grip")), (b["x"] + 300, b["y"] + 6),
         lambda g: g[0][1:] == ["add_time5", "score7500"])
    i = h.box(row(0, 0))
    case("an If moved onto its own inside stays whole", h.mid(row(0, 0).locator(".bk-grip").first), (c["x"] + 200, c["y"] + 15),
         lambda g: g == base)
    f = h.box(row(0, 1).locator("input").first)
    case("a block let go on a number box does not type in it", take("If"), (f["x"] + 20, f["y"] + 10),
         lambda g: len(g[0]) == 4 and "score7500" in g[0])
    hats = page.locator(".bk-pal.bk-hat")
    hats.nth(0).scroll_into_view_if_needed()
    case("a When block starts a new script", h.mid(hats.nth(0)), (b["x"] + 300, b["y"] + 12), lambda g: len(g) == 3)
    v = page.locator(".bk-pal.bk-num").first
    v.scroll_into_view_if_needed()
    lit = h.drag(h.mid(v), (b["x"] + b["width"] - 160, b["y"] + b["height"] / 2), shoot=snap("drag_value"))
    got = saved()
    ok("a value let go on the row fills its slot", lit == 1 and got[0]["do"][1]["points"] != S._num(7500), got[0]["do"][1])
    if got[0]["do"][1]["points"] != S._num(7500):
        h.undo()
    # leaving the scripts puts the line out, and letting go there does nothing
    page.mouse.move(*take("If"))
    page.mouse.down()
    page.mouse.move(b["x"] + 300, b["y"] + 2, steps=8)
    page.mouse.move(*h.mid(page.locator(".bk-pal-h").first), steps=8)
    time.sleep(0.3)
    ok("no line stays lit off the scripts", page.locator(".bk-gap.on").count() == 0)
    page.mouse.up()
    ok("and nothing lands", [ops(s["do"]) for s in saved()] == base)
    # a folded script
    page.locator(".bk-foldx").nth(0).click()
    time.sleep(0.3)
    shut = h.mid(page.locator(".bk-shut").first)
    case("a folded script takes it at its end", take("If"), shut, lambda g: g[0][-1] == "if()", quick=True)
    if page.locator(".bk-shut").count() == 0:
        page.locator(".bk-foldx").nth(0).click()
        time.sleep(0.3)
    case("a folded script opens when held over, and takes it on the lit line", take("If"), shut,
         lambda g: len(g[0]) == 4 or g[0][0] != base[0][0], hold=0.8)
    # the rule cards, which have only the grips
    page.get_by_text("Rule cards", exact=True).first.click()
    time.sleep(1.5)
    rows = page.locator(".rc-card").nth(0).locator(".rc-then > .bk-stack > div > .bk")
    r = h.box(rows.nth(1))
    case("a rule card's block moved onto another", h.mid(rows.nth(2).locator(".bk-grip")), (r["x"] + 200, r["y"] + 8),
         lambda g: g[0][1:] == ["add_time5", "score7500"])


def strip(page, api, url, out, prefix, project, more):
    """The strip under the scripts: a block let go there starts a script of its own, and Change on its When picks another."""
    S.open_blocks(page, api, url, program())

    def saved():
        time.sleep(1.2)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"]
    page.locator(".bk-ws").get_by_role("button", name="Collapse all").click()
    time.sleep(0.4)
    for x in page.locator(".bk-foldx").all():
        x.click()
        time.sleep(0.2)
    page.evaluate(CURSOR)
    h = Hand(page, saved)
    bar, pal = page.locator(".bk-newscript"), page.locator(".bk-pal", has_text="If").first
    menu = page.locator(".menu")
    snap = lambda name: page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))   # noqa: E731
    base = saved()
    says = lambda x: [(s["hat"]["kind"], ops(s["do"])) for s in x]                              # noqa: E731

    def carry(a, film=None, key=None):
        """Drags to the strip as a hand does: on towards it for as long as it is not under the pointer."""
        page.mouse.move(*a)
        page.mouse.down()
        for k in range(4):
            to = h.mid(bar)
            to = (min(to[0], h.box(bar)["x"] + 260), to[1])
            film.move(a, to, 22 if k == 0 else 5) if film else page.mouse.move(*to, steps=12)
            time.sleep(0.25)
            a = to
        if key:
            page.keyboard.down(key)
        page.mouse.move(a[0] + 1, a[1])
        time.sleep(0.2)
        return page.locator(".bk-gap.on, .bk-shut.over").count(), page.locator(".bk-newscript.over").count()

    def pick(name):
        item = menu.get_by_text(name, exact=True)
        if not item.count():
            ok("the list of When blocks opens", False, says(saved()))
            return False
        item.first.click()
        time.sleep(0.4)
        return True

    def start():
        bar.scroll_into_view_if_needed()
        pal.scroll_into_view_if_needed()

    for high in () if more else (1200, 760):                    # the small window has the strip at its bottom edge
        page.set_viewport_size({"width": 1400, "height": high})
        start()
        film = Film(page) if high == 1200 else None
        if film:
            left = h.box(page.locator(".bk-pal").first)["x"] - 12
            film.box = {"x": left, "y": film.box["y"], "width": h.box(page.locator(".bk-ws"))["x"] + 760 - left, "height": film.box["height"]}
        lit = carry(h.mid(pal), film)
        ok("the strip is lit, and no line, window %d high" % high, lit == (0, 1), lit)
        if film:
            snap("block_on_strip")
        page.mouse.up()
        time.sleep(0.4)
        if film:
            film.roll(1.2)
            snap("block_let_go")
        ok("no list opens", menu.count() == 0)
        got = saved()
        ok("an If let go on the strip is a new script at once", says(got) == says(base) + [("mode_start", ["if()"])], says(got))
        change = page.locator(".bk-script").last.get_by_role("button", name="Change what starts this script")
        if change.count():
            film.move((h.box(bar)["x"] + 260, h.mid(bar)[1]), h.mid(change), 16) if film else None
            change.click()
            time.sleep(0.4)
            ok("the list's heading is in view", page.locator(".menu .mh").first.is_visible() and h.box(page.locator(".menu .mh").first)["y"] >= 0)
            if film:
                film.roll(1.2)
                snap("change_when")
        if pick("When a shot is made"):
            if film:
                film.roll(1.4)
                snap("new_script")
            got = saved()
            foot, pane = h.box(page.locator(".bk-script").nth(2)), h.box(page.locator(".modes-blocks, .bk-ws").first)
            print("new script", foot, "in", pane, flush=True)
            ok("Change swaps its When and keeps the If", says(got[:2]) == says(base) and says(got[2:]) == [("shot", ["if()"])], says(got))
        if film:
            film.save(os.path.join(out, prefix + "_block_on_strip-motion.gif"))
        if saved() != base:
            h.undo()
            ok("Undo takes the change back, then the script", says(saved())[2:] == [("mode_start", ["if()"])], says(saved()))
            h.undo()
        ok("a second Undo takes the script out", saved() == base, says(saved()))
    if not more:
        return
    page.set_viewport_size({"width": 1400, "height": 1200})
    start()
    grip = page.locator(".bk-script").nth(0).locator(".bk-body > .bk-stack > div > .bk").nth(0).locator(".bk-grip").first
    whole = base[0]["do"][0]
    for key in (None, "Control"):
        carry(h.mid(grip), key=key)
        page.mouse.up()
        if key:
            page.keyboard.up(key)
        time.sleep(0.4)
        if menu.count() == 0:
            got = saved()
            left_over = base[0]["do"] if key else base[0]["do"][1:]
            ok("a block %s to the strip by its grip, with all it holds" % ("copied" if key else "moved"),
               got[2:] == [{"hat": {"kind": "mode_start"}, "do": [whole]}] and got[0]["do"] == left_over, says(got))
        if saved() != base:
            h.undo()
    page.locator(".bk-script").nth(1).get_by_role("button", name="Change what starts this script").click()
    time.sleep(0.4)
    page.keyboard.press("Escape")
    time.sleep(0.3)
    ok("Escape in the Change list alters nothing", menu.count() == 0 and saved() == base, says(saved()))
    # the line at the end of the last script is still there for the taking, just above the strip
    b = h.box(page.locator(".bk-script").nth(1).locator(".bk-body > .bk-stack > .bk-add"))
    start()
    h.drag(h.mid(pal), (b["x"] + 200, b["y"] + 4))
    ok("a block let go beside the last + goes at the end of that script", says(saved())[1:] == [("any_shot", ["score5000000", "if()"])], says(saved()))
    if saved() != base:
        h.undo()
    hat = page.locator(".bk-pal.bk-hat").first
    hat.scroll_into_view_if_needed()
    carry(h.mid(hat))
    page.mouse.up()
    time.sleep(0.4)
    ok("a When let go on the strip starts its script at once", menu.count() == 0 and len(saved()) == 3, says(saved()))
    h.undo()
    plus = bar.get_by_role("button")
    ok("the strip has a +", plus.count() == 1)
    if plus.count():
        plus.click()
        time.sleep(0.3)
        pick("When the mode ends")
        ok("the + starts a script with the When picked", says(saved())[2:] == [("mode_end", [])], says(saved()))


def others(page, api, url, out, prefix, project):
    """A mode with no script yet, and the Story view's open rule (blocks outside the Blocks view)."""
    with_none = program()
    with_none["scripts"] = []
    S.open_blocks(page, api, url, with_none)

    def saved():
        time.sleep(1.2)
        return json.load(open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8"))["scripts"]
    h = Hand(page, saved)
    strip, pal = page.locator(".bk-newscript"), page.locator(".bk-pal", has_text="If").first
    strip.scroll_into_view_if_needed()
    pal.scroll_into_view_if_needed()
    lit = h.drag(h.mid(pal), h.mid(strip))
    got = saved()
    ok("with no script yet a block makes one", lit == 1 and [ops(s["do"]) for s in got] == [["if()"]], got)
    score = page.locator(".bk-pal.bk-score").first
    score.click()
    page.get_by_text("Story", exact=True).first.click()
    time.sleep(1.2)
    page.locator(".rv-rule").first.click()
    time.sleep(0.6)
    rows = page.locator(".bk-script .bk-body > .bk-stack > div > .bk")
    r = h.box(rows.nth(0))
    first = ops(saved()[0]["do"])
    h.drag(h.mid(rows.nth(1).locator(".bk-grip").first), (r["x"] + r["width"] / 2, r["y"] + 6))
    got = ops(saved()[0]["do"])
    ok("the Story view's open rule moves a block", len(first) == 2 and got == first[::-1], (first, got))


def jjp(page, api, url, image, out, prefix):
    page.goto(url)
    S.ready(page)
    S.jjp(page, api, url, image, out, prefix)
    page.get_by_role("button", name="Expand all").first.click()
    page.get_by_role("button", name="Expand all").last.click()
    time.sleep(0.5)
    for g in page.get_by_role("button", name="Got it").all():
        g.click()
    page.evaluate(CURSOR)
    h = Hand(page, None)
    count = lambda: (page.locator(".bk-script").count(), page.locator(".bk-ws .bk-grip").count())      # noqa: E731
    start = count()
    row = page.locator(".bk-script .bk-body > .bk-stack > div > .bk").first
    row.scroll_into_view_if_needed()
    pal = page.locator(".bk-pal", has_text="If").first
    pal.scroll_into_view_if_needed()
    b = h.box(row)
    lit = h.drag(h.mid(pal), (b["x"] + 250, b["y"] + 10),
                 shoot=lambda: page.screenshot(path=os.path.join(out, prefix + "_jjp_drag.png")))
    ok("JJP: the palette stays beside the first script", h.mid(pal)[1] > 0 and b["y"] > 0, (h.mid(pal), b))
    ok("JJP: a block let go on another lands", lit == 1 and count() == (start[0], start[1] + 1), (lit, start, count()))
    # the strip under the last script, as it comes into view: the palette is still there, and its When reaches it
    strip = page.locator(".jjpm-blocks .bk-newscript").first
    hat = page.locator(".bk-pal.bk-hat").first
    size = page.viewport_size
    for high in (size["height"], 800):
        page.set_viewport_size({"width": size["width"], "height": high})
        strip.evaluate("(el) => el.scrollIntoView({ block: 'end' })")
        page.evaluate("() => { document.querySelector('.jjpm-blocks .bk-palette').scrollTop = 0; }")
        time.sleep(0.3)
        was = count()[0]
        at = (h.mid(hat), h.mid(strip))
        h.drag(*at)
        ok("JJP: a When let go on the strip starts a new script, window %d high" % high, count()[0] == was + 1, (at, was, count()))
        was = count()
        strip.evaluate("(el) => el.scrollIntoView({ block: 'end' })")
        pal.evaluate("(el) => { const p = el.closest('.bk-palette'); p.scrollTop += el.getBoundingClientRect().top - p.getBoundingClientRect().top - 120; }")
        time.sleep(0.4)
        page.mouse.move(*h.mid(pal))
        page.mouse.down()
        for _ in range(4):                                       # after it, as the line above opens and pushes it down
            page.mouse.move(*h.mid(strip), steps=8)
            time.sleep(0.2)
        print("If", h.mid(pal), "strip", h.box(strip), "lit", page.locator(".bk-newscript.over").count(), flush=True)
        page.mouse.up()
        time.sleep(0.4)
        ok("JJP: an If let go on the strip starts a new script at once, window %d high" % high,
           page.locator(".menu").count() == 0 and count() == (was[0] + 1, was[1] + 1), (was, count()))
        last = page.locator(".bk-script").last
        last.get_by_role("button", name="Change what starts this script").click()
        page.locator(".menu").get_by_text("When the ball ends", exact=True).click()
        time.sleep(0.6)
        ok("JJP: Change swaps its When and keeps the If", "When the ball ends" in last.inner_text() and count() == (was[0] + 1, was[1] + 1), count())
    page.set_viewport_size(size)
    start = count()
    hat.scroll_into_view_if_needed()
    row.scroll_into_view_if_needed()
    b = h.box(row)
    lit = h.drag(h.mid(hat), (b["x"] + 250, b["y"] + 10))       # anywhere on the scripts will do
    ok("JJP: a When block starts a new script", lit == 1 and count()[0] == start[0] + 1, (lit, start, count()))


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1200})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            part = sys.argv[sys.argv.index("--part") + 1] if "--part" in sys.argv else "stern"
            if part == "jjp":
                jjp(page, api, url, sys.argv[sys.argv.index("--jjp") + 1], out, prefix)
            elif part.startswith("strip"):
                strip(page, api, url, out, prefix, project, part == "strip-more")
            elif part == "others":
                others(page, api, url, out, prefix, project)
            else:
                S.open_blocks(page, api, url, program())
                stern(page, out, prefix, project)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
