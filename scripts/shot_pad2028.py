r"""PAD-2028 proof shot: the JJP Modes tab's attract game type menu editor on Godfather 02.03.

    python scripts/shot_pad2028.py <app tree> <out dir> <prefix>

Serves <app tree> on scratch settings: a stand-in card named like Godfather 02.03 (an empty file, so
the tab picks the title by its name) and a scratch modes folder.  Makes one form mode with the game
type KISS THE RING, opens "Every mode of this game" and shoots the menu editor and the hint line's
row: <prefix>_menu.png.  Nothing is built and nothing real is touched.
"""
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(os.path.join(scratch, "modes"))
    card = os.path.join(scratch, "Godfather-v02.03.iso")
    open(card, "wb").close()
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_JJP_MODES_DIR": os.path.join(scratch, "modes"), "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "jjp")
            api("ui.set", "extract", "input", card)
            api("ui.select_tab", "modes")
            time.sleep(2)
            api("modes.jjp_new", "Kiss Demo", "form")
            time.sleep(1)
            api("modes.jjp_set", "game_type", "KISS THE RING")
            time.sleep(2)
            page.locator(".jjpm-title-card .hd").first.click()
            head = page.get_by_text("The attract game type menu").first
            head.wait_for(timeout=30000)
            time.sleep(4)
            head.evaluate("e => { e.scrollIntoView({block: 'start'}); let p = e.parentElement; while (p && p.scrollHeight <= p.clientHeight) p = p.parentElement; if (p) p.scrollTop -= 40; }")
            time.sleep(1.5)
            path = os.path.join(out, "%s_menu.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            hint = page.locator('.jjpm-row[data-key="game_type_hint"]').first
            if hint.count():
                print("HINT ROW:", hint.inner_text().replace("\n", " | "))
                ph = hint.locator("input").first
                if ph.count():
                    print("HINT PLACEHOLDER:", ph.get_attribute("placeholder"))
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
