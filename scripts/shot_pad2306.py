"""PAD-2306 proof: Duplicate on blocks, scripts and rule cards, and a Ctrl+drag that copies.

    python scripts/shot_pad2306.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with one blocks mode whose first script is the reporter's (If a bit is set, light a
drop). Shoots <prefix>_duplicate.png (after: the If duplicated once) and <prefix>_rulecards.png. The after run also
drives the feature (ok / FAIL lines) and records after_duplicate-motion.gif. Nothing is built.
"""
import copy
import glob
import io
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
import webui_shot  # noqa: E402

BAD = []


def ok(what, good, got=""):
    print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
    if not good:
        BAD.append(what)


def program(lamp):
    bit = {"k": "op", "op": "&", "a": {"k": "var", "name": "drop_fab_state"}, "b": S._num(1)}
    p = copy.deepcopy(S.PROGRAM)
    p.update(name="FAB DROPS", hud={"on": False}, menus=[], timers=[], vars=[{"name": "drop_fab_state", "reset": "game"}])
    p["scripts"] = [
        {"hat": {"kind": "mode_start"}, "do": [
            {"op": "if", "cond": {"k": "cmp", "op": "=", "a": bit, "b": S._num(1)},
             "then": [dict(lamp)], "else": None}]},
        {"hat": {"kind": "any_shot", "when": "running"}, "do": [{"op": "score", "points": S._num(5000000)}]}]
    return p


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1000})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            S.open_blocks(page, api, url, program({"op": "light_shot", "shot": "Left ramp", "color": "#000000", "pattern": "solid", "rate": None}))
            run(page, out, prefix, project)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


def run(page, out, prefix, project):
    wait = lambda s=0.4: time.sleep(s)                                     # noqa: E731
    page.locator(".bk-ws").get_by_role("button", name="Collapse all").click(); wait()
    for x in page.locator(".bk-foldx").all():
        x.click(); wait(0.2)
    if prefix == "after":
        drive(page, out, project, wait)
    S.shot(page, out, prefix, "duplicate")
    page.get_by_text("Rule cards", exact=True).first.click(); wait(1.5)
    if prefix == "after":
        cards = page.locator(".rc-card")
        n = cards.count()
        cards.nth(0).get_by_label("Duplicate this rule").click(); wait()
        ok("a rule card duplicates below itself", cards.count() == n + 1
           and cards.nth(0).locator(".bk").count() == cards.nth(1).locator(".bk").count(), cards.count())
        wait(2)
    S.shot(page, out, prefix, "rulecards")


CURSOR = """() => { const c = document.createElement('div'); c.id = 'pad-cur';
    c.style.cssText = 'position:fixed;z-index:99999;width:14px;height:14px;border-radius:50%;background:#fff;border:2px solid #000;pointer-events:none;left:-30px;top:0';
    document.body.appendChild(c);
    for (const n of ['mousemove', 'dragover']) window.addEventListener(n, (e) => { c.style.left = (e.clientX - 9) + 'px'; c.style.top = (e.clientY - 9) + 'px'; }, true); }"""


class Film:
    """Screenshots of the editor with the time each was taken, kept as a GIF at real speed."""
    def __init__(self, page):
        self.page, self.box, self.frames = page, page.locator(".bk-ws").bounding_box(), []

    def snap(self):
        self.frames.append((time.time(), self.page.screenshot(clip=self.box, type="png")))

    def roll(self, secs):
        end = time.time() + secs
        while time.time() < end:
            self.snap()

    def move(self, a, b, steps=14):
        for k in range(1, steps + 1):
            self.page.mouse.move(a[0] + (b[0] - a[0]) * k / steps, a[1] + (b[1] - a[1]) * k / steps)
            self.snap()

    def save(self, path):
        from PIL import Image
        ims = [Image.open(io.BytesIO(x)).convert("RGB").quantize(128) for _t, x in self.frames]
        ts = [t for t, _x in self.frames]
        ms = [max(20, int((q - p) * 1000)) for p, q in zip(ts, ts[1:])] + [1200]
        ims[0].save(path, save_all=True, append_images=ims[1:], duration=ms, loop=0)
        print("gif", path, len(ims), "frames", os.path.getsize(path) // 1024, "KB", sum(ms), "ms", flush=True)


def drive(page, out, project, wait):
    def saved():
        wait(1.5)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"]

    def mid(loc):
        b = loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
    script = lambda i: page.locator(".bk-script").nth(i)                   # noqa: E731
    undo = lambda: (page.get_by_role("button", name="Undo").click(), wait())  # noqa: E731
    first = saved()
    page.set_viewport_size({"width": 1400, "height": 1500}); wait()        # both scripts in sight, for the drags
    page.locator(".bk-newscript").scroll_into_view_if_needed()
    page.evaluate(CURSOR)
    film = Film(page)
    # the reporter's If, duplicated with the Light inside it
    start, dup = (900, 1050), mid(script(0).get_by_label("Duplicate this block").first)
    page.mouse.move(*start); film.roll(0.5); film.move(start, dup); film.roll(0.3)
    page.mouse.click(*dup); film.roll(2)
    got = saved()
    ok("Duplicate puts a whole copy right under the block", len(got[0]["do"]) == 2 and got[0]["do"][0] == got[0]["do"][1] == first[0]["do"][0], got[0])
    # its Light, copied into the other script with Ctrl held
    grip, gap = mid(script(0).locator(".bk-in .bk-grip").last), mid(script(1).locator(".bk-gap").last)
    page.mouse.move(*grip); page.mouse.down(); page.keyboard.down("Control")
    film.move(grip, gap); film.roll(0.6)
    page.mouse.up(); page.keyboard.up("Control"); film.roll(1.5)
    film.save(os.path.join(out, "after_duplicate-motion.gif"))
    got = saved()
    light = first[0]["do"][0]["then"][0]
    ok("Ctrl+drag copies into another script and leaves the first", got[1]["do"][1:] == [light] and got[0]["do"][1]["then"] == [light], got)
    undo()
    grip, gap = mid(script(0).locator(".bk-in .bk-grip").last), mid(script(1).locator(".bk-gap").last)
    page.mouse.move(*grip); page.mouse.down(); page.mouse.move(gap[0], gap[1] - 3, steps=5); page.mouse.move(*gap, steps=5); page.mouse.up()
    got = saved()
    ok("a plain drag still moves", got[1]["do"][1:] == [light] and got[0]["do"][1]["then"] == [], got)
    undo()
    # changing the copy leaves the first alone
    script(0).locator(".bk-c").nth(1).get_by_label("Take this block out").last.click(); got = saved()
    ok("the copy is its own", got[0]["do"][0]["then"] == [light] and got[0]["do"][1]["then"] == [], got[0])
    undo()
    # a folded script: its copy opens
    page.locator(".bk-foldx").nth(0).click(); wait()
    script(0).get_by_label("Duplicate this script").click(); got = saved()
    ok("a script duplicates with its blocks, open", got[0] == got[1] and len(got) == 3 and script(0).locator(".bk-shut").count() == 1
       and script(1).locator(".bk-shut").count() == 0, got)
    undo(); undo()
    page.locator(".bk-foldx").nth(0).click(); wait()
    ok("Undo takes the copies back", saved() == first)
    # Playfield: the rules open there follow a copy
    page.get_by_text("Playfield", exact=True).first.click(); wait(1.5)
    # (a rule can be listed in two groups there, so the open ones are told apart by their place)
    opened = lambda: sorted(set(page.locator(".pf-rule.open .bk-hat").evaluate_all("(l) => l.map((e) => e.dataset.bkPath)")))  # noqa: E731
    page.locator(".pf-rule-h", has_text="any shot").last.click(); wait()
    ok("a rule opens on the Playfield", opened() == ["scripts/1/hat"], opened())
    page.locator(".pf-rule.open").last.get_by_label("Move this script up").click(); wait()
    ok("moved, it stays the one open", opened() == ["scripts/0/hat"], opened())
    page.locator(".pf-rule.open").last.get_by_label("Duplicate this script").click(); wait()
    ok("its copy opens beside it", opened() == ["scripts/0/hat", "scripts/1/hat"], opened())
    page.locator('.pf-rule.open:has([data-bk-path="scripts/0/hat"])').last.get_by_label("Take this script out").click(); wait()
    ok("one taken out leaves the other open", opened() == ["scripts/0/hat"], opened())
    undo(); undo(); undo()
    ok("Undo from there", saved() == first)
    page.get_by_role("tab", name="Blocks", exact=True).first.click(); wait(1)
    page.set_viewport_size({"width": 1400, "height": 1000}); wait()
    page.locator("#pad-cur").evaluate("(e) => e.remove()")
    page.locator(".bk-newscript").scroll_into_view_if_needed()
    script(0).get_by_label("Duplicate this block").first.click(); wait(2)


if __name__ == "__main__":
    main()
