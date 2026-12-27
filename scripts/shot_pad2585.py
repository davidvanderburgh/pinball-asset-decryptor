"""PAD-2585 proof: a When block's comment as a line above it, in the real page.

    python scripts/shot_pad2585.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with scripts that have comments, folded and open. "after" also drives the line: writing
a first comment with the pen, changing it from the line, emptying it, deleting it and undoing it (ok / FAIL lines).
Shoots <prefix>_blocks.png, _folded.png and _rulecards.png. Nothing is built.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
import shot_pad2306 as D  # noqa: E402
import shot_pad2404 as C  # noqa: E402
import webui_shot  # noqa: E402

ok = D.ok
FIRST = "Set up: light the ramp when the mode starts"
LONG = "Every shot pays while the mode runs. " * 8 + "\nA second line"


def program():
    p = D.program({"op": "light_shot", "shot": "Left ramp", "color": "#00ff00", "pattern": "solid", "rate": None})
    p["scripts"][0]["hat"]["comment"] = FIRST
    p["scripts"][1]["hat"]["comment"] = LONG
    p["scripts"].append({"hat": {"kind": "mode_end"}, "do": [{"op": "score", "points": S._num(1000)}]})
    return p


def drive(page, project):
    line = lambda n: page.locator(f'.bk-script:has(> [data-bk-path="scripts/{n}/hat"]) > .bk-says')  # noqa: E731
    pen = page.locator('[data-bk-path="scripts/2/hat"] .bk-pen')
    box = page.locator(".bk-comment textarea")
    comment = lambda: C.saved(project)[2]["hat"].get("comment")  # noqa: E731
    ok("no comment, no line", line(2).count() == 0)
    ok("the line is the comment", line(0).inner_text().strip() == FIRST, line(0).inner_text())
    ok("a long one stays one line high", line(1).bounding_box()["height"] == line(0).bounding_box()["height"])
    line(1).hover()
    time.sleep(1)
    ok("hovering shows all of it", "A second line" in page.locator(".tip").first.inner_text())
    pen.click()
    page.keyboard.type("Bank the bonus")
    time.sleep(0.6)
    ok("typing shows the line", line(2).inner_text().strip() == "Bank the bonus")
    b, h = page.locator(".bk-comment").bounding_box(), page.locator('[data-bk-path="scripts/2/hat"]').bounding_box()
    ok("the box does not cover the When block", b["y"] >= h["y"] + h["height"] - 8 or b["y"] + b["height"] <= h["y"] + 8, (b, h))
    page.keyboard.press("Escape")
    ok("it is saved", comment() == "Bank the bonus")
    line(2).click()
    box.wait_for()
    page.keyboard.press("Control+A")
    page.keyboard.press("Delete")
    time.sleep(0.6)
    ok("emptied, the line goes and the box stays", line(2).count() == 0 and box.count() == 1)
    ok("and stays where it was", page.locator(".bk-comment").bounding_box()["x"] > 20)
    page.keyboard.type("Pays the bonus")
    page.keyboard.press("Escape")
    ok("the line changes the comment", comment() == "Pays the bonus")
    line(2).click()
    page.locator(".bk-comment").get_by_role("button", name="Delete").click()
    ok("Delete takes the line away", comment() is None and line(2).count() == 0)
    page.get_by_role("button", name="Undo").first.click()
    ok("Undo brings it back", comment() == "Pays the bonus" and line(2).count() == 1)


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
            S.open_blocks(page, api, url, program())
            see = lambda: page.locator(".bk-scripts").evaluate("(e) => e.scrollIntoView({block: 'end'})")  # noqa: E731
            see()
            if prefix == "after":
                drive(page, project)
                see()
            S.shot(page, out, prefix, "blocks")
            for i in range(3):
                page.locator(f'[data-bk-path="scripts/{i}/hat"] .bk-foldx').click()
            time.sleep(0.5)
            see()
            S.shot(page, out, prefix, "folded")
            page.get_by_role("tab", name="Rule cards").or_(
                page.get_by_role("button", name="Rule cards", exact=True)).first.click()
            page.locator(".rc-card").first.wait_for()
            if prefix == "after":
                ok("the rule cards show the lines", page.locator(".rc-card > .bk-says").count() == 3)
            S.shot(page, out, prefix, "rulecards")
    finally:
        webui_shot.stop_all()
    sys.exit(1 if D.BAD else 0)


if __name__ == "__main__":
    main()
