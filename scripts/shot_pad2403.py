"""PAD-2403 proof: the else tick box of an If block, pressed in the real page.

    python scripts/shot_pad2403.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with the reporter's If (an empty "then"), presses else as a person does, and says
what the page and the saved file then hold (ok / FAIL lines). Shoots <prefix>_else.png. Nothing is built.
"""
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2268 as S  # noqa: E402
import shot_pad2306 as D  # noqa: E402
import webui_shot  # noqa: E402

ok = D.ok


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
            prog = D.program({"op": "log", "text": "x"})
            prog["scripts"][0]["do"][0]["then"] = []
            S.open_blocks(page, api, url, prog)
            drive(page, out, prefix, project)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if D.BAD else 0)


def drive(page, out, prefix, project):
    def saved():
        time.sleep(1.5)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"][0]["do"][0]
    box = page.locator(".bk-flow .chk").first
    tick = box.locator("input")
    box.scroll_into_view_if_needed()
    for what, el in (("the box", tick), ("the word", box.locator("span"))):
        b = el.bounding_box()
        x, y = b["x"] + b["width"] / 2, b["y"] + b["height"] / 2
        print("under the pointer:", page.evaluate("([x,y]) => document.elementFromPoint(x,y).outerHTML.slice(0,160)", [x, y]))
        page.mouse.click(x, y)
        time.sleep(0.4)
        ok(f"a press on {what} opens else", page.locator(".bk-else").count() == 1 and tick.is_checked(),
           (page.locator(".bk-else").count(), tick.is_checked()))
        got = saved()
        ok(f"else is saved ({what})", got.get("else") == [], got)
        ok("still open once saved", page.locator(".bk-else").count() == 1 and tick.is_checked())
        if what == "the box":
            S.shot(page, out, prefix, "else")
            page.mouse.click(x, y)
            time.sleep(0.4)
            ok("a second press takes else away", page.locator(".bk-else").count() == 0 and not tick.is_checked())


if __name__ == "__main__":
    main()
