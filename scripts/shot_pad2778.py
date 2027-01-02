"""PAD-2778 shots: TIMED GAME on Play options, the Service menu tab and the start menu map, on a stock Spike 2 card.

    python scripts/shot_pad2778.py <repo to run> <out dir> --card <card image> --prefix before|after

Serves <repo> on scratch settings with a scratch project whose card is <card> (only read). With --prefix after it ticks
Timed game through the page first and sets 5 minutes.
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
from shot_pad2265 import LAUNCHER  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    arg = lambda k, d="": sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d       # noqa: E731
    card, prefix = os.path.abspath(arg("--card")), arg("--prefix", "after")
    scratch = tempfile.mkdtemp(prefix="PAD-2778-")
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(os.path.join(project, "images"))
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": arg("--version", "1.17.0")}, f)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_output": project, "write_assets": project,
                                               "write_original": card, "extract_input": "", "era": "spike2"}}}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, launcher],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1440, "height": 1100})
            page.set_default_timeout(20000)
            page.on("pageerror", lambda e: print("FAIL page error", e, flush=True))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.set_era", "spike2")

            def tips():
                for _ in range(4):
                    got = page.get_by_role("button", name="Got it")
                    if got.count() and got.first.is_visible():
                        got.first.click()
                        time.sleep(0.3)
                page.mouse.move(2, 2)
                time.sleep(0.8)

            def shoot(name, at=None):
                tips()
                if at and page.locator(at).count():
                    page.locator(at).first.evaluate("e => e.scrollIntoView({block: 'center'})")
                    time.sleep(0.5)
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)

            api("ui.select_tab", "playopts")
            page.wait_for_selector(".goto-prolonged_comp", state="attached", timeout=60000)
            tips()
            if prefix != "before":
                if not page.locator(".goto-timed_game").count():
                    print({k: v for k, v in webui_shot.state(url)["modes"].items() if k.startswith(("timed", "comp_"))})
                    print(page.locator(".po-opt").evaluate_all("e => e.map(x => x.className)"))
                page.locator(".goto-timed_game input[type=checkbox]").first.click()
                page.wait_for_selector(".goto-timed_game select", timeout=20000)
                page.locator(".goto-timed_game select").first.select_option("5")
                time.sleep(2)
            shoot("play-options", ".goto-timed_game" if prefix != "before" else ".goto-prolonged_comp")
            api("ui.select_tab", "svcmenu")
            page.wait_for_selector(".sm-board-card", timeout=30000)
            time.sleep(3)
            shoot("service-menu", ".sm-key-timed_game" if prefix != "before" else ".mm-pool-hd")
            api("ui.select_tab", "attractmenu")
            page.wait_for_selector(".mm-node", timeout=30000)
            time.sleep(3)
            shoot("start-menu-map", ".mm-node")
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
