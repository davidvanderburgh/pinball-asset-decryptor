"""PAD-2413 proof: the Blocks editor's "Write ... in the log" block writes text or data.

    python scripts/shot_pad2413.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with one blocks mode. Shoots <prefix>_log-block.png. The after run first drives the
feature (ok / FAIL lines): text to data and back, a value and a condition from the menu and dropped in. Nothing is built.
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

BAD = []
VAR = {"k": "var", "name": "hits"}
CMP = {"k": "cmp", "op": ">=", "a": VAR, "b": S._num(3)}


def ok(what, good, got=""):
    print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
    if not good:
        BAD.append(what)


def program(prefix):
    p = copy.deepcopy(S.PROGRAM)
    logs = [{"op": "log", "text": "Mode started"}]
    p.update(hud={"on": False}, menus=[], timers=[], vars=[{"name": "hits", "reset": "mode"}])
    p["scripts"] = [{"hat": {"kind": "mode_start"}, "do": logs},
                    {"hat": {"kind": "any_shot", "when": "running"}, "do": [
                        {"op": "change", "var": "hits", "by": S._num(1)}, {"op": "log", "text": "a shot was hit"}]}]
    return p


def main():
    repo, out = (os.path.abspath(x) for x in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, project, _settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 900})
            page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            slug = S.open_blocks(page, api, url, program(prefix))
            if prefix == "after":
                drive(page, project)
                q = program(prefix)
                q["scripts"][0]["do"].append({"op": "log", "what": "data", "text": "", "value": {"k": "running"}})
                q["scripts"][1]["do"] += [{"op": "log", "what": "data", "text": "", "value": VAR},
                                          {"op": "log", "what": "data", "text": "enough hits", "value": CMP}]
                api("modes.blocks_save", slug, q)
                page.reload()
                S.ready(page)
                page.wait_for_selector(".bk-pal", timeout=60000)
                time.sleep(2)
            for x in page.locator(".bk-foldx[aria-expanded=false]").all():
                x.click()
            page.locator(".bk-script").first.evaluate("e => e.scrollIntoView({block: 'start'})")
            time.sleep(0.5)
            S.shot(page, out, prefix, "log-block")
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


def drive(page, project):
    wait = lambda s=0.4: time.sleep(s)                                     # noqa: E731

    def block():
        wait(1.5)
        with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
            return json.load(f)["scripts"][0]["do"][0]

    def drop(piece, slot):
        a, b = piece.bounding_box(), slot.bounding_box()
        page.mouse.move(a["x"] + 20, a["y"] + a["height"] / 2)
        page.mouse.down()
        page.mouse.move(b["x"] + 10, b["y"] + b["height"] / 2, steps=8)
        page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=4)
        page.mouse.up()
        wait()
    what = page.get_by_label("Text or data").first
    slot = page.locator('.bk-script >> nth=0 >> [data-bk-kind="any"]')
    ok("the block still holds its text", block() == {"op": "log", "text": "Mode started"}, block())
    what.select_option("data"); wait()
    ok("data keeps what was typed", block().get("text") == "Mode started" and block().get("what") == "data", block())
    slot.click(); wait()
    items = page.locator(".menu [role=menuitem], .menu button").all_inner_texts()
    ok("the menu offers values and conditions", "a variable" in items and "the mode is running" in items, items)
    page.locator(".menu").get_by_text("a variable", exact=True).click()
    ok("a variable from the menu", block().get("value") == VAR, block())
    ok("a value looks like a value", "num" in slot.first.get_attribute("class").split(), slot.first.get_attribute("class"))
    slot.first.get_by_label("Empty this slot").click(); wait()
    slot.click(); wait()
    page.locator(".menu").get_by_text("the mode is running", exact=True).click()
    ok("a condition from the menu", block().get("value") == {"k": "running"}, block())
    ok("a condition looks like one", "bool" in slot.first.get_attribute("class").split(), slot.first.get_attribute("class"))
    for group, words, k in (("Conditions", "the mode is lit", "lit"), ("Values", "points so far", "total")):
        slot.first.get_by_label("Empty this slot").click(); wait()
        piece = page.locator(".bk-palette").get_by_text(words, exact=True).first
        if not piece.count() or not piece.is_visible():
            S.heading(page, group).click(); wait()
        piece.scroll_into_view_if_needed(); wait()
        drop(piece, slot.first)
        ok("%r dropped in" % words, (block().get("value") or {}).get("k") == k, block())
    what.select_option("text"); wait()
    ok("back to text, the words are there and the data is gone",
       block() == {"op": "log", "text": "Mode started"}, block())
    what.select_option("data"); wait()
    ok("data again starts empty", not block().get("value"), block())


if __name__ == "__main__":
    main()
