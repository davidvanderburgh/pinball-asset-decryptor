"""PR #113 (PAD-2444) proof shots: what Start plays on each folder, the Action button's setting, and the preview.

    python scripts/shot_pr113.py <repo to run> <out dir> --prefix before|after [--card image.raw]

Serves <repo> on scratch settings with a scratch Godzilla Premium/LE 1.17 project (co-op play and co-op characters on,
GAME MODES shown as a List) and shoots <prefix>_start_menu.png, <prefix>_buttons.png and, walked with the keyboard as the
machine's buttons, <prefix>_action_opens.png, <prefix>_action_chose.png and <prefix>_list_help.png.
Nothing is built and nothing talks to a machine.
"""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pr101 import CARD, LAUNCHER  # noqa: E402

if "--card" in sys.argv:
    CARD = sys.argv[sys.argv.index("--card") + 1]

NAMES = """() => ({map: [...document.querySelectorAll('.pm-board .mm-node.mm-page, .pm-board .mm-tile:not(.in-off)')]
  .map(e => (e.querySelector('.mm-name') || e).innerText.trim() + (e.classList.contains('pm-unlisted') ? ' (dimmed)' : '')),
  off: [...document.querySelectorAll('.mm-pool .mm-tile.in-off .mm-name')].map(e => e.innerText.trim()),
  narrow: [...document.querySelectorAll('.pm-board .mm-name')].filter(e => e.scrollWidth > e.clientWidth + 1).map(e => e.innerText)})"""


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr113-")
    project = os.path.join(scratch, "Godzilla LE 1.17")
    os.makedirs(os.path.join(project, "images"))
    side = os.path.join(project, ".staged_changes.json")

    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    with open(side, "w", encoding="utf-8") as f:
        json.dump({"service_menu": {"on": ["mode_select"], "values": {}}}, f)
    sys.path.insert(0, repo)
    from pinball_decryptor.plugins.stern import coop_play
    from pinball_decryptor.plugins.stern import practice_menu
    coop_play.save(project, True)
    coop_play.save_characters(project, {"pick": True, "list": [{"name": "ALPHA", "ability": "longer_save"}]})
    tree = practice_menu.load(project)
    next(n for n in tree if n["name"] == "GAME MODES")["style"] = "list"
    practice_menu.save(project, tree, from_map=True)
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
            page = browser.new_page(viewport={"width": 1500, "height": 1650})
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

            def show():
                api("ui.select_tab", "svcmenu")
                time.sleep(2)
                api("ui.select_tab", "attractmenu")
                time.sleep(4)
                for _ in range(8):
                    tip = page.get_by_text("Got it", exact=True)
                    if not tip.count() or not tip.first.is_visible():
                        break
                    tip.first.click()
                    time.sleep(0.4)
                page.wait_for_function("!/Reading the game.s menu/.test(document.body.innerText)", timeout=120000)
                time.sleep(1)

            def shot(name):
                page.locator(".pm-board").first.evaluate("e => e.scrollIntoView({block: 'start'})")
                page.mouse.move(2, 2)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print(name, json.dumps(page.evaluate(NAMES)), flush=True)
            show()
            shot("start_menu")
            panel = page.locator(".pm-gp").first               # the Buttons box
            panel.evaluate("e => e.scrollIntoView({block: 'center'})")
            time.sleep(1)
            panel.screenshot(path=os.path.join(out, prefix + "_buttons.png"))

            def keys(name, *presses):
                page.locator(".pm-screen-wrap").first.scroll_into_view_if_needed()
                time.sleep(1.5)
                tip = page.get_by_text("Got it", exact=True)      # the preview's own tour covers the picture
                if tip.count() and tip.first.is_visible():
                    tip.first.click()
                    time.sleep(0.5)
                page.locator(".pm-screen").first.focus()
                for k in presses:
                    page.keyboard.press(k)
                    time.sleep(0.4)
                time.sleep(0.6)
                page.locator(".pm-screen-wrap").first.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print(name, page.locator(".pm-screen-wrap").first.inner_text().replace("\n", " | ")[:300], flush=True)
            keys("action_opens", "ArrowRight", "ArrowRight", "ArrowRight", "ArrowUp")
            keys("action_chose", "ArrowRight", "ArrowUp")
            keys("list_help", "ArrowDown", "ArrowRight", "ArrowRight", "ArrowUp")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, flush=True)


if __name__ == "__main__":
    main()
