"""PAD-2537 proof: a number put in a block's slot can be typed over at once, and highlighted text can be seen.

    python scripts/shot_pad2537.py <repo to run> <out dir> --prefix before|after

Fills the empty side of an If's compare from its menu and by dragging, types with no click in between, and says what was
saved. Shoots the box just after the pick (dark and light) and records the pick as a GIF at real speed. Nothing is built.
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

STATE = """() => { const a = document.activeElement;
  return a && a.matches('.bk-rep input') ? a.value.slice(a.selectionStart, a.selectionEnd) : null; }"""


def program():
    p = copy.deepcopy(S.PROGRAM)
    p.update(name="DROP TARGETS", hud={"on": False}, menus=[], timers=[], vars=[{"name": "drop_target_level", "reset": "game"}])
    p["scripts"] = [{"hat": {"kind": "mode_start"}, "do": [
        {"op": "if", "cond": {"k": "cmp", "op": "=", "a": {"k": "var", "name": "drop_target_level"}, "b": None},
         "then": [{"op": "score", "points": S._num(5000)}], "else": None}]}]
    return p


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 800})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            S.open_blocks(page, api, url, program())
            drive(page, out, prefix, project)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


def drive(page, out, prefix, project):
    def side():
        time.sleep(1.2)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"][0]["do"][0]["cond"]["b"]

    def mid(loc):
        b = loc.bounding_box()
        return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2

    if not page.locator(".bk-slot").count():
        page.locator(".bk-foldx").first.click()
    hole = page.locator(".bk-line .bk-slot").first
    hole.scroll_into_view_if_needed()
    page.evaluate(CURSOR)
    ws = page.locator(".bk-ws").bounding_box()
    film = Film(page)
    b = hole.bounding_box()
    film.box = {"x": ws["x"], "y": max(ws["y"], b["y"] - 80), "width": min(820, ws["width"]), "height": 330}
    pick = page.locator(".menu").get_by_text("a number", exact=True)

    def shoot(name):
        page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)), clip=film.box)

    # from the menu, filmed
    film.move((b["x"] + 200, b["y"] + 90), mid(hole), 12)
    page.mouse.down(); page.mouse.up()                                                         # noqa: E702
    film.roll(0.5)
    film.move(mid(hole), mid(pick), 8)
    page.mouse.down(); page.mouse.up()                                                         # noqa: E702
    film.roll(1.2)
    ok("picked from the menu: focused, all of it highlighted", page.evaluate(STATE) == "1000", page.evaluate(STATE))
    shoot("number_picked")
    for k in "25":
        page.keyboard.type(k)
        film.roll(0.3)
    film.roll(0.8)
    film.save(os.path.join(out, prefix + "_number_picked-motion.gif"))
    ok("typed straight away", side() == S._num(25), side())

    # a number dropped on that number
    pal = page.locator(".bk-pal.bk-num").first
    pal.scroll_into_view_if_needed()
    box = page.locator(".bk-line .bk-rep.num").nth(1)

    def drag(to):
        page.mouse.move(*mid(pal))
        page.mouse.down()
        page.mouse.move(*mid(to), steps=14)
        page.mouse.move(mid(to)[0] + 1, mid(to)[1])
        time.sleep(0.2)
        page.mouse.up()
        time.sleep(0.6)
    drag(box)
    ok("dropped on a number: the new one highlighted", page.evaluate(STATE) == "1000", page.evaluate(STATE))
    page.keyboard.type("7")
    ok("typed over the dropped number", side() == S._num(7), side())

    # a number dropped in the hole, and other values leave the keys alone
    x = page.locator(".bk-line .bk-rep.num").nth(1).locator(".bk-x")
    x.click()
    ok("emptied", side() is None, side())
    drag(hole)
    ok("dropped in the hole: highlighted", page.evaluate(STATE) == "1000", page.evaluate(STATE))
    page.keyboard.type("42")
    ok("typed in the dropped number", side() == S._num(42), side())
    x.click()
    hole.click()
    page.locator(".menu").get_by_text("balls in play", exact=True).click()
    time.sleep(0.5)
    ok("another value takes no keys", page.evaluate(STATE) is None and side() == {"k": "balls"}, side())

    # highlighted by hand, as the reporter did, dark and light
    x.click()
    hole.click()
    pick.click()
    time.sleep(0.5)
    field = page.locator(".bk-line .bk-rep.num input").first
    for theme in ("dark", "light"):
        page.evaluate("(l) => document.documentElement.classList.toggle('light', l)", theme == "light")
        f = field.bounding_box()
        page.mouse.click(f["x"] + 60, f["y"] + f["height"] / 2)
        page.mouse.move(f["x"] + 60, f["y"] + f["height"] / 2)
        page.mouse.down()
        page.mouse.move(f["x"] - 4, f["y"] + f["height"] / 2, steps=8)
        page.mouse.up()
        time.sleep(0.3)
        ok("highlighted with the mouse, " + theme, page.evaluate(STATE) == "1000", page.evaluate(STATE))
        shoot("mouse_highlight_" + theme)


if __name__ == "__main__":
    main()
