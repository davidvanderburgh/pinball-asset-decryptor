"""PAD-2711 proof shots: a block of the user's own in the Blocks page of a Stern Godzilla mode.

    python scripts/shot_pad2711.py <repo> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch Godzilla Pro 1.15 project that has two Blocks modes. "before" shoots
the page and its palette as they are. "after" makes the block "Pay" out of a stack with the page's own button (the
dialog is a shot of its own), uses it in the second mode too, and shoots the page again. Nothing real is touched.
"""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad232 as S  # noqa: E402

N = lambda v: {"k": "num", "v": v}      # noqa: E731
PAY = [{"op": "score", "points": N(250000)}, {"op": "change", "var": "paid", "by": N(1)},
       {"op": "if", "cond": {"k": "cmp", "op": ">=", "a": {"k": "var", "name": "paid"}, "b": N(3)},
        "then": [{"op": "add_time", "seconds": N(5)}], "else": None}]


def program(name, do):
    return {"name": name, "seconds": 30, "vars": [{"name": "paid", "reset": "mode"}], "timers": [], "scripts": [
        {"hat": {"kind": "shot", "shot": "Left ramp"}, "do": [{"op": "start_mode"}]},
        {"hat": {"kind": "any_shot"}, "do": do}]}


def make_and_use(page, url, out, other):
    """The way a user does it: Make a block on the first row of the stack, then the palette in the other mode."""
    box = '[data-bk-path="scripts/1/do/0"]'
    page.locator(box).hover()
    page.locator(box + ' button[aria-label="Make a block of your own"]').click()
    page.fill("#mk-name", "Pay")
    page.fill("#mk-help", "Scores, and adds 5 seconds from the third time on.")
    page.locator(".bk-make-row", has_text="250,000").locator("input[type=checkbox]").check()
    page.locator(".bk-make-row input[type=text]").fill("points")
    time.sleep(.5)
    page.screenshot(path=os.path.join(out, "after_make-a-block.png"))
    page.locator("text=Make the block").click()
    page.wait_for_selector(box + ".bk-my")
    time.sleep(2)
    webui_shot.api(url, "modes.select", other, "code")
    page.wait_for_selector('.bk-pal-mine .bk-pal:has-text("Pay")')
    time.sleep(1)
    page.locator(".bk-pal-mine .bk-pal").first.click()
    page.wait_for_selector('[data-bk-path="scripts/1/do/1"].bk-my')
    num = page.locator('[data-bk-path="scripts/1/do/1"] input')
    num.fill("750000")
    num.press("Tab")
    time.sleep(2)
    page.locator('[data-bk-path="scripts/1/do/1"] button:has-text("Edit")').click()
    page.wait_for_selector(".bk-mine .bk-in .bk")
    time.sleep(2)
    page.mouse.move(1430, 1150)
    page.evaluate("document.querySelector('[data-bk-sec=\"My blocks\"]').scrollIntoView({block: 'start'})")
    time.sleep(1)


def check(project, slug, other):
    from pinball_decryptor.core import my_blocks as MY
    from pinball_decryptor.plugins.stern import block_modes as BM, mode_project as MP
    lib = MY.load(MP.modes_dir(project))
    print("library:", [(d["name"], d["inputs"], [v["name"] for v in d["vars"]]) for d in lib])
    for s in (slug, other):
        p = BM.load(project, s)
        print(s, p["scripts"][1]["do"], [d["name"] for d in p.get("my_blocks", [])], "same as the library's:", p.get("my_blocks") == lib,
              [v["name"] for v in p["vars"]], BM.problems(p) if hasattr(BM, "problems") else "")


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import block_modes as BM
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2711-")
    project = S._project(scratch, "GZ 1.15 Pro Extract")
    slug = BM.new_blocks_mode(project, "RAMP RUSH", program=program("RAMP RUSH", PAY))[0]
    other = BM.new_blocks_mode(project, "CITY PANIC", program=program("CITY PANIC", [{"op": "score", "points": N(100000)}]))[0]
    proc, url = S._serve(repo, scratch, project)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1160})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(1)
            webui_shot.api(url, "modes.select", slug, "code")
            time.sleep(1)
            page.goto(url)
            page.wait_for_selector(".bk-pal", timeout=120000)
            time.sleep(1)
            page.evaluate("(() => { document.querySelector('.bk-palette').scrollIntoView({block: 'start'}); })()")
            time.sleep(1)
            if page.locator("text=Got it").count():
                page.locator("text=Got it").first.click()
            page.locator('button:has-text("Full screen")').first.click()
            time.sleep(1)
            page.evaluate("document.querySelector('.bk-scripts').scrollIntoView({block: 'end'})")
            if prefix == "after":
                make_and_use(page, url, out, other)
                check(project, slug, other)
            page.screenshot(path=os.path.join(out, prefix + "_my-blocks.png"))
            print("page errors:", errors)
            browser.close()
    finally:
        proc.terminate()
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
