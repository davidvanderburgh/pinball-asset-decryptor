"""PAD-2272: Play options' pages hang under it in the left menu only while Play options is the open tab.

    python scripts/shot_pad2272.py <repo> <out dir> [--prefix before|after] [--card <Spike 2 card image>]

Serves the app from <repo> on scratch settings with a scratch Godzilla LE project, clicks through the left menu, prints
what it lists after each step (OK / WRONG) and shoots <prefix>_left_menu.png with Video modes open.
"""
import json
import os
import re
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    card = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else CARD
    scratch = tempfile.mkdtemp(prefix="pad2272-")
    project = os.path.join(scratch, "project")
    os.makedirs(project)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card)}, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "extract_input": card}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    wrong = 0
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 950})
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(2)
            for _ in range(60):                             # the title probe reads the card's index off the UI thread
                api("playopts.open_sub", "")
                time.sleep(0.5)
                if page.locator(".rail-sub .item").count():
                    break
            time.sleep(1)
            hint = page.locator(".sx-hint-x")               # the "My machines" callout lies over the page
            if hint.count():
                hint.first.click()

            def tab(label):
                page.locator(".rail > .item").filter(has=page.get_by_text(label, exact=True)).first.click()

            def sub(i):
                page.locator(".rail-sub .item").nth(i).click()

            def check(step, want_open, want_on):
                nonlocal wrong
                end, ok = time.time() + 6, False
                while not ok and time.time() < end:
                    time.sleep(0.1)
                    n = page.locator(".rail-sub .item").count()
                    on = page.locator(".rail .item[aria-current=page]").evaluate_all(
                        "es => es.map(e => e.querySelector('.lbl').textContent)")
                    ok = bool(n) == want_open and on == [want_on]
                time.sleep(0.4)                             # past navhistory's settle, which records the place
                wrong += not ok
                print("%-5s %-46s %d pages listed, open: %s" % ("OK" if ok else "WRONG", step, n, on), flush=True)

            names = page.locator(".rail-sub .item .lbl").all_text_contents()
            print("pages:", names, flush=True)
            for folded in (False, True):
                if folded:
                    page.locator(".railsplit").dblclick()
                    time.sleep(0.5)
                    assert page.evaluate("document.documentElement.classList.contains('w-rail')")
                w = "folded: " if folded else ""
                tab("Play options")
                check(w + "click Play options", True, "Play options")
                sub(0)
                check(w + "click its first page", True, names[0])
                tab("Video modes")
                check(w + "click Video modes", False, "Video modes")
                page.mouse.move(900, 930)                   # no tooltip over the menu
                time.sleep(0.6)
                page.screenshot(path=os.path.join(out, "%s_left_menu%s.png" % (prefix, "_folded" if folded else "")))
                page.keyboard.press("Alt+ArrowLeft")
                check(w + "back", True, names[0])
                page.keyboard.press("Alt+ArrowRight")
                check(w + "forward", False, "Video modes")
                tab("Play options")
                check(w + "click Play options from another tab", True, "Play options")
                tab("Service menu")
                check(w + "click Service menu", False, "Service menu")
                row = page.locator(".mm-goto:not(.off)").locator("xpath=..").filter(has_text=re.compile("handicap", re.I))
                row.first.locator(".mm-goto").click()
                check(w + "the Service menu's link to Handicap", True, "Handicap")
            print("page errors:", errors, " wrong steps:", wrong, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
