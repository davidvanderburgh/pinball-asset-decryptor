"""PAD-2522 proof: the scripts folded in one mode are still folded after another mode was opened, and after a restart.

    python scripts/shot_pad2522.py <repo to run> <out dir> --prefix before|after [--jjp <JJP image> | --delete]

Two blocks modes on scratch settings (Godzilla LE 1.16): the first two scripts of one are folded, the other mode is
opened, then the first again; <prefix>_mode_reopened.png is what it shows then. With --jjp the same in a JJP game's
editor instead (no picture); with --delete, that a deleted mode's folds go too. Prints ok / FAIL a line per check; exit 1 when one fails. Nothing is built.
"""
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


def shut(page):
    return [bool(x.locator(".bk-shut").count()) for x in page.locator(".bk-script").all()]


def fold(page, *which):
    for i in which:
        page.locator(".bk-foldx").nth(i).click()
        time.sleep(0.4)


def opened(page, n=4):
    page.wait_for_function("n => document.querySelectorAll('.bk-script').length === n", arg=n, timeout=60000)
    time.sleep(0.6)


def stern(page, api, url, settings, repo, out, prefix):
    one = S.open_blocks(page, api, url, S.PROGRAM)
    two = api("modes.new_blocks_mode", "CITY PANIC")
    time.sleep(1.5)
    api("modes.blocks_save", two, dict(S.PROGRAM, name="CITY PANIC"))
    page.reload()
    S.ready(page)
    opened(page)

    def go(slug):
        api("modes.select", slug, "code")
        time.sleep(1.2)
    go(one)
    fold(page, 0, 1)
    ok("two scripts fold", shut(page) == [True, True, False, False], shut(page))
    go(two)
    ok("the other mode has its own folds (none)", shut(page) == [False] * 4, shut(page))
    fold(page, 3)
    go(one)
    page.evaluate("document.querySelector('.bk-script').scrollIntoView({ block: 'start' })")
    S.shot(page, out, prefix, "mode_reopened")
    ok("back on the first mode they are still folded", shut(page) == [True, True, False, False], shut(page))
    go(two)
    ok("the other mode kept its own", shut(page) == [False, False, False, True], shut(page))
    go(one)
    page.locator(".bk-script").nth(1).get_by_label("Move this script down").click()
    time.sleep(1.5)
    go(two)
    go(one)
    ok("a moved script is folded in its new place", shut(page) == [True, False, True, False], shut(page))
    fold(page, 0)
    go(two)
    go(one)
    ok("one opened again stays open", shut(page) == [False, False, True, False], shut(page))
    page.get_by_role("tab", name="Script", exact=True).first.click()
    time.sleep(2)
    text = page.locator(".modes-editor textarea").first
    was = text.input_value()
    text.fill(was.replace("too slow", "far too slow").replace("not yet", "no, not yet"))
    text_changed = text.input_value() != was
    time.sleep(2)
    page.get_by_role("tab", name="Blocks", exact=True).first.click()
    time.sleep(1.5)
    ok("an edit in the Script view keeps them", text_changed and shut(page) == [False, False, True, False], shut(page))
    page.reload()
    S.ready(page)
    opened(page)
    ok("a reload keeps them", shut(page) == [False, False, True, False], shut(page))
    webui_shot.stop_all()
    api, url = S.start(repo, settings, os.path.dirname(settings))
    page.goto(url)
    S.ready(page)
    api("ui.select_tab", "modes")
    opened(page)
    for slug, want in ((two, [False, False, False, True]), (one, [False, False, True, False])):
        api("modes.select", slug, "code")
        time.sleep(1.2)
        ok("a restart keeps them", shut(page) == want, shut(page))


def delete(page, api, url):
    """A deleted mode's folds go with it: a new mode of the same name opens unfolded."""
    one = S.open_blocks(page, api, url, S.PROGRAM)
    kept = lambda: page.evaluate("localStorage.getItem('pad.blocks.scripts_shut') || ''")  # noqa: E731
    fold(page, 0)
    ok("the fold is kept under the mode", one in kept(), kept())
    page.get_by_role("button", name="Delete", exact=True).first.click() if page.get_by_role(
        "button", name="Delete", exact=True).count() else page.locator('button:has(svg)[aria-label="Delete the open mode."]').first.click()
    time.sleep(1)
    page.locator(".scrim button.primary, .scrim button", has_text="Yes").first.click()
    time.sleep(2)
    ok("deleting the mode forgets it", one not in kept(), kept())


def jjp(page, api, url, image):
    api("ui.pick_manufacturer", "jjp")
    time.sleep(1)
    api("ui.set", "extract", "input", image)
    api("ui.select_tab", "modes")
    time.sleep(6)
    names = []
    for name in ("Monster Rush", "City Panic"):
        fn = api("modes.jjp_new", name, "blocks")
        fn = fn.get("fn") if isinstance(fn, dict) else fn
        time.sleep(2)
        api("modes.jjp_blocks_save", fn, S.JJP_PROGRAM)
        time.sleep(2)
        names.append(fn)
    page.goto(url)
    S.ready(page)
    opened(page)

    def go(fn):
        api("modes.jjp_open", fn)
        time.sleep(1.2)
    go(names[0])
    fold(page, 0, 2)
    go(names[1])
    ok("JJP: the other mode has its own folds (none)", shut(page) == [False] * 4, shut(page))
    go(names[0])
    ok("JJP: back on the first mode they are still folded", shut(page) == [True, False, True, False], shut(page))


def main():
    a = sys.argv[1:]
    prefix = a[a.index("--prefix") + 1] if "--prefix" in a else "after"
    repo, out = (os.path.abspath(x) for x in a[:2])
    os.makedirs(out, exist_ok=True)
    from playwright.sync_api import sync_playwright
    api, url, _project, settings = S.serve(repo)
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": S.W, "height": S.H})
            page.set_default_timeout(15000)
            page.on("pageerror", lambda e: ok("no page error", False, str(e)))
            if "--jjp" in a:
                jjp(page, api, url, a[a.index("--jjp") + 1])
            elif "--delete" in a:
                delete(page, api, url)
            else:
                stern(page, api, url, settings, repo, out, prefix)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if BAD else 0)


if __name__ == "__main__":
    main()
