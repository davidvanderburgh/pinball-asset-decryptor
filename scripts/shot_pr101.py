"""PR #101 (PAD-2253) proof shots: the Start Menu tab.

    python scripts/shot_pr101.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings (Stern, Spike 2) with a scratch Godzilla Premium/LE 1.17 project and shoots
<prefix>_<screen>.png: start_menu (before: there is no such tab, so the Play Options tab), play_options and
service_menu; --light: start_menu_light alone (before: the pull request as sent). --check: a setting changed on the map
is one Undo step, and Escape drops a name being typed. Nothing is built and nothing talks to a machine.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def walk(page, project):
    """The page itself: Undo after a setting, Escape in a line being typed."""
    from pinball_decryptor.plugins.stern import practice_menu as PM
    undo = page.get_by_text("↶ Undo").first
    before = PM.options(project)
    page.get_by_role("radio", name="Left flipper", exact=True).first.click()
    time.sleep(1)
    changed = {k: v for k, v in PM.options(project).items() if v != before[k]}
    undo.click()
    time.sleep(1.5)
    print("changed", changed, "- undone:", PM.options(project) == before, flush=True)
    staged = lambda: open(os.path.join(project, ".staged_changes.json"), encoding="utf-8").read()  # noqa: E731
    saved = staged()
    page.locator(".pm-board .mm-node.mm-page").first.click(position={"x": 12, "y": 12})
    time.sleep(1)
    page.get_by_role("button", name="Edit", exact=True).first.click()
    time.sleep(0.5)
    print("typing in:", page.evaluate("document.activeElement.tagName + ' ' + document.activeElement.value"), flush=True)
    page.keyboard.type("DROPPED")
    page.keyboard.press("Escape")
    time.sleep(1)
    print("Escape kept nothing:", staged() == saved, flush=True)


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr101-")
    project = os.path.join(scratch, "Godzilla LE 1.17")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    with open(os.path.join(project, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump({"service_menu": {"on": ["mode_select"], "values": {}}}, f)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_START_MENU_SCHEMES": os.path.join(scratch, "schemes.json"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            time.sleep(1)
            api("ui.set_era", "spike2")
            time.sleep(1)
            light, check = "--light" in sys.argv, "--check" in sys.argv

            def tips_away():
                for _ in range(8):
                    tip = page.get_by_text("Got it", exact=True)
                    if not tip.count() or not tip.first.is_visible():
                        return
                    tip.first.click()
                    time.sleep(0.4)
            for tab, name in () if light or check else (("attractmenu" if prefix == "after" else "playopts", "start_menu"),
                              ("playopts", "play_options"), ("svcmenu", "service_menu")):
                api("ui.select_tab", tab)
                time.sleep(3)
                tips_away()
                page.wait_for_function("!/Reading the game.s menu/.test(document.body.innerText)", timeout=60000)
                page.set_viewport_size({"width": 1500, "height": 1650 if name == "start_menu" else 1000})
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
            if light or check:
                page.set_viewport_size({"width": 1500, "height": 1650})
                api("ui.select_tab", "attractmenu")
                time.sleep(3)
                tips_away()
            if light:
                page.evaluate("document.documentElement.classList.add('light')")
                page.locator(".pm-board").first.evaluate("e => e.scrollIntoView({block: 'center'})")
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_start_menu_light.png" % prefix))
            if check:
                walk(page, project)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
