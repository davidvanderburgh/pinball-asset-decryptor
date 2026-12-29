"""PAD-2268: drive the Blocks editor's folding in the real page and check it (Godzilla LE card, scratch settings).

    python scripts/drive_pad2268.py <repo to run>

Prints ok / FAIL a line per check; exit 1 when one fails. Nothing is built.
"""
import copy
import glob
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2268 as S  # noqa: E402
import webui_shot  # noqa: E402

BAD = []


def ok(what, good, got=""):
    print("ok  " if good else "FAIL", what, "" if good else got, flush=True)
    if not good:
        BAD.append(what)


def main():
    from playwright.sync_api import sync_playwright
    api, url, project, settings = S.serve(os.path.abspath(sys.argv[1]))
    program = copy.deepcopy(S.PROGRAM)
    program["scripts"][1]["do"].append({"op": "words", "text": "RUSH"})
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1400, "height": 1600}); page.set_default_timeout(8000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            S.open_blocks(page, api, url, program)
            wait = lambda s=0.4: time.sleep(s)                     # noqa: E731
            shut = lambda: [bool(x.locator(".bk-shut").count()) for x in page.locator(".bk-script").all()]  # noqa: E731
            pals = lambda: page.locator(".bk-pal").count()         # noqa: E731
            foldx = lambda i: (page.locator(".bk-foldx").nth(i).click(), wait())  # noqa: E731
            def shot_of(i):
                return page.locator(".bk-script").nth(i)
            files = glob.glob(os.path.join(project, "modes", "*", "blocks.json"))
            before = [open(f, "rb").read() for f in files]
            n = pals()
            ok("the palette opens whole", n > 60 and page.locator('.bk-pal-h[aria-expanded="false"]').count() == 0, n)
            S.fold(page, "Mechanisms")
            m = n - pals()
            ok("Mechanisms folds its own blocks only", 3 < m < 25 and page.get_by_text("Score points", exact=True).count() > 0, m)
            page.locator(".bk-palette").get_by_role("button", name="Collapse all").click(); wait()
            ok("the palette's Collapse all", pals() == 0 and shut() == [False] * 4, pals())
            page.locator(".bk-palette").get_by_role("button", name="Expand all").click(); wait()
            ok("the palette's Expand all", pals() == n, pals())
            S.fold(page, "Mechanisms")
            ws = page.locator(".bk-ws")
            ws.get_by_role("button", name="Collapse all").click(); wait()
            ok("the workspace's Collapse all", shut() == [True] * 4 and page.locator(".bk-sec:not(.shut)").count() == 0
               and pals() == n - m, shut())
            print("     folded lines:", [t.replace("\n", " ") for t in page.locator(".bk-sec, .bk-shut").all_inner_texts()])
            wait(2)
            ok("folding saves nothing in the mode", bool(files) and [open(f, "rb").read() for f in files] == before)
            # a note's row inside a folded script
            page.get_by_role("button", name="Show the row").first.click(); wait(1)
            ok("Show the row opens the script", shut() == [True, False, True, True] and page.locator("[data-undone]").count() == 1, shut())
            foldx(1)
            ok("a folded script shows its warning", shot_of(1).locator(".bk-shut .bk-warn-icon").count() == 1)
            # a palette press goes to the last script
            page.get_by_text("Score points", exact=True).first.click(); wait()
            ok("a palette press opens the script it adds to", shut() == [True, True, True, False], shut())
            # moves, undo, remove
            shot_of(3).get_by_label("Move this script up").click(); wait()
            ok("a moved script stays open", shut() == [True, True, False, True], shut())
            page.get_by_role("button", name="Undo").click(); wait()
            ok("undo puts it back, still open", shut() == [True, True, True, False], shut())
            shot_of(0).locator("button.bk-x").last.click(); wait()
            ok("taking one out keeps the rest", shut() == [True, True, False], shut())
            page.get_by_role("button", name="Undo").click(); wait()
            ok("undo brings it back folded", shut() == [True, True, True, False], shut())
            # drags: a quick drop, then one that waits
            count = lambda i: shot_of(i).locator(".bk-shut-n").inner_text()  # noqa: E731
            shot_of(3).locator(".bk-grip").first.drag_to(shot_of(2).locator(".bk-shut-n")); wait()
            ok("a block dropped on a folded script goes in and opens it",
               shut() == [True, True, False, False] and shot_of(2).locator(".bk-stack .bk").count() == 2, shut())
            shot_of(3).locator(".bk-grip").first.hover(); page.mouse.down()
            box = shot_of(0).locator(".bk-shut-n").bounding_box()
            for k in range(9):
                page.mouse.move(box["x"] + 10 + k % 2, box["y"] + 8); wait(0.1)
            ok("a drag that waits opens it", shut()[0] is False, shut())
            page.mouse.move(700, 5); page.mouse.up(); wait()
            page.locator(".bk-palette").get_by_text("When any shot is made").click(); wait()
            ok("a new script is open", len(shut()) == 5 and shut()[4] is False, shut())
            # the other views draw scripts as before
            foldx(1); was = shut()
            page.get_by_text("Rule cards", exact=True).first.click(); wait(1.5)
            ok("Rule cards has no folds", page.locator(".bk-foldx, .bk-shut").count() == 0)
            page.get_by_text("Blocks", exact=True).last.click(); wait(1.5)
            page.get_by_role("tab", name="Blocks", exact=True).first.click() if page.locator(".bk-foldx").count() == 0 else None
            wait(1)
            ok("back on Blocks the folds are kept", shut() == was, shut())
            # kept over a reload and a restart (a new port: ui_prefs.json)
            secs = page.locator(".bk-sec.shut").count()
            page.reload(); S.ready(page); page.wait_for_selector(".bk-pal"); wait(1)
            ok("a reload keeps them", pals() == n - m and page.locator(".bk-sec.shut").count() == secs, (pals(), secs))
            webui_shot.stop_all()
            api2, url2 = S.start(os.path.abspath(sys.argv[1]), settings, os.path.dirname(settings))
            page.goto(url2); S.ready(page); api2("ui.select_tab", "modes"); page.wait_for_selector(".bk-pal", timeout=60000); wait(1)
            ok("a restart keeps them", pals() == n - m and page.locator(".bk-sec.shut").count() == secs, (pals(), secs))
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
