"""PR #104 (PAD-2308) proof shots: the battle's tournament on the Start menu tab.

    python scripts/shot_pr104.py <repo to run> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch Godzilla Premium/LE 1.17 project whose Split Flipper Battle has its
tournament on, and shoots <prefix>_<screen>.png: tournament_not_used (nothing placed) and tournament_on_the_map (after:
dragged from Not used onto the map; before: there is none to drag). Nothing is built and nothing talks to a machine.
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
from shot_pr101 import CARD, LAUNCHER  # noqa: E402
from shot_pr103 import NAMES  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pr104-")
    project = os.path.join(scratch, "Godzilla LE 1.17")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": CARD, "input_name": os.path.basename(CARD), "card_version": "1.17"}, f)
    from pinball_decryptor.plugins.stern import battle_build as BB, split_battle as SB
    SB.set_on(project, True)
    d = SB.load(project, *BB.game_and_port(project))
    d["tournament"] = True
    SB.save(project, d)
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
    sys.path.insert(0, os.environ.get("PAD_PWLIB", r"C:\tmp\pwlib"))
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
            api("ui.select_tab", "attractmenu")
            time.sleep(4)
            for _ in range(8):
                tip = page.get_by_text("Got it", exact=True)
                if not tip.count() or not tip.first.is_visible():
                    break
                tip.first.click()
                time.sleep(0.4)
            page.wait_for_function("!/Reading the game.s menu/.test(document.body.innerText)", timeout=120000)

            def shot(name):
                page.locator(".pm-board").first.evaluate("e => e.scrollIntoView({block: 'start'})")
                page.mouse.move(2, 2)
                time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print(name, json.dumps(page.evaluate(NAMES)), flush=True)
            shot("tournament_not_used")
            tour = page.locator(".mm-pool .mm-tile", has_text="BATTLE TOURNAMENT")
            print("in Not used:", tour.count(), flush=True)
            if tour.count():
                tour.first.drag_to(page.locator(".pm-board .mm-tile:not(.in-off)", has_text="COMPETITION").first)
                time.sleep(2)
            shot("tournament_on_the_map")
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
