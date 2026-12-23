"""PAD-2404 proof: a comment on a block, written with the pen in the real page.

    python scripts/shot_pad2404.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with the reporter's If over a Light block. "before" only shoots the blocks and the
Script view; "after" writes comments as a person does, and says what the page and the saved file then hold (ok / FAIL
lines). Shoots <prefix>_blocks.png, _script.png and, after, _editing.png and _hover.png. Nothing is built.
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
IF_WORDS = "State 2: the A drop is down.\nLight it dark so the player goes for B and C."
LIGHT_WORDS = "Black = off"
HAT_WORDS = "Puts the lights right when the mode starts"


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
            S.open_blocks(page, api, url, D.program(
                {"op": "light_shot", "shot": "Left ramp", "color": "#000000", "pattern": "solid", "rate": None}))
            page.locator(".bk-flow").first.scroll_into_view_if_needed()
            if prefix == "after":
                drive(page, out, prefix, project)
            S.shot(page, out, prefix, "blocks")
            page.get_by_role("tab", name="Script").or_(page.get_by_role("button", name="Script", exact=True)).first.click()
            time.sleep(1.5)
            S.shot(page, out, prefix, "script")
            if prefix == "after":
                script(page, project)
                rule_card(page, out, prefix, project)
    finally:
        webui_shot.stop_all()
    sys.exit(1 if D.BAD else 0)


def saved(project):
    time.sleep(1.8)
    with open(glob.glob(os.path.join(project, "modes", "*", "blocks.json"))[0], encoding="utf-8") as f:
        return json.load(f)["scripts"]


def made(project):
    src = [f for f in glob.glob(os.path.join(project, "modes", "*", "*.c")) if not os.path.basename(f).startswith("kit")]
    return {f: open(f, encoding="utf-8").read() for f in src}


def drive(page, out, prefix, project):
    saved(project)
    was = made(project)
    pen = lambda path: page.locator(f'[data-bk-path="{path}"] > .bk-line .bk-pen').first  # noqa: E731
    box = page.locator(".bk-comment textarea")

    def write(path, words, close):
        pen(path).click()
        box.wait_for()
        ok("the box takes the keyboard", page.evaluate("document.activeElement.tagName") == "TEXTAREA")
        page.keyboard.type(words)
        if close == "shoot":
            time.sleep(0.5)
            page.screenshot(path=os.path.join(out, prefix + "_editing.png"))
            page.locator(".bk-comment").get_by_role("button", name="Done").click()
        elif close == "press away":
            page.mouse.click(700, 985)
        else:
            page.keyboard.press(close)
        time.sleep(0.4)
        ok(f"{close} closes the box", box.count() == 0)
    iff = "scripts/0/do/0"
    write(iff, IF_WORDS, "shoot")
    write(iff + "/then/0", LIGHT_WORDS, "Escape")
    write("scripts/0/hat", HAT_WORDS, "press away")
    got = saved(project)
    b = got[0]["do"][0]
    ok("the three comments are saved", (b.get("comment"), b["then"][0].get("comment"), got[0]["hat"].get("comment"))
       == (IF_WORDS, LIGHT_WORDS, HAT_WORDS), got)
    ok("what the game builds is the same", made(project) == was and bool(was))
    pen(iff).hover()
    time.sleep(1)
    ok("hovering shows the comment", "Light it dark so" in page.locator(".tip").first.inner_text())
    page.screenshot(path=os.path.join(out, prefix + "_hover.png"))
    # taken away again, and undone
    pen(iff + "/then/0").click()
    page.locator(".bk-comment").get_by_role("button", name="Delete").click()
    ok("Delete takes it away", "comment" not in saved(project)[0]["do"][0]["then"][0])
    page.get_by_role("button", name="Undo").first.click()
    ok("Undo brings it back", saved(project)[0]["do"][0]["then"][0].get("comment") == LIGHT_WORDS)
    page.reload()
    S.ready(page)
    page.wait_for_selector(".bk-flow", timeout=180000)
    time.sleep(2)
    ok("still there when the page is opened again", page.locator(".bk-pen.on").count() == 3, page.locator(".bk-pen.on").count())
    page.locator(".bk-flow").first.scroll_into_view_if_needed()


def script(page, project):
    text = page.locator("textarea").first
    words = text.input_value()
    ok("the script shows them as # lines", "    # State 2: the A drop is down.\n    # Light it dark" in words, words)
    text.fill(words.replace("# Black = off", "# Typed in the script"))
    ok("a # line typed in the script is the block's comment",
       saved(project)[0]["do"][0]["then"][0].get("comment") == "Typed in the script")


def rule_card(page, out, prefix, project):
    page.get_by_role("tab", name="Rule cards").or_(page.get_by_role("button", name="Rule cards", exact=True)).first.click()
    card = page.locator('.rc-card[data-bk-path="scripts/1/hat"]')
    card.wait_for()
    ok("the first card's pen shows its comment is there", page.locator('.rc-card[data-bk-path="scripts/0/hat"] .bk-pen.on').count() >= 1)
    card.locator(".bk-pen").first.click()
    page.locator(".bk-comment textarea").wait_for()
    page.keyboard.type("Any shot scores while it runs")
    time.sleep(0.5)
    page.screenshot(path=os.path.join(out, prefix + "_rulecard.png"))
    page.keyboard.press("Escape")
    ok("a rule card's comment is saved on its script",
       saved(project)[1]["hat"].get("comment") == "Any shot scores while it runs")


if __name__ == "__main__":
    main()
