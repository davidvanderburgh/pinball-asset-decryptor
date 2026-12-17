"""PAD-2130 screenshots: JJP Modes > Every mode of this game, and the Service menu tab, on Godfather 02.03.

    python scripts/shot_pad2130.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings (JJP) with Godfather's settings demo modes in a scratch mode folder.
After: title.cfg gets ``handicap = 0 1`` and ``difficulty = easy`` through the editor's own set call, so the title
settings show the two pickers and the Service menu tab the HANDICAP rows. Shoots:

* <prefix>_title_settings.png - the Modes tab's Every mode of this game, at the coil holds row;
* <prefix>_service_menu.png - the Service menu tab's CUSTOM CODE page.

Nothing is written to a card.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

ISO = r"D:\Pinball\images\JJP\Godfather-v02.03.iso"
LABEL = "Godfather-v02.03"
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(HERE, "tools", "jjp_emu", "modes", "settings_examples", LABEL)


def main():
    sys.stdout.reconfigure(errors="replace")
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2130-")
    modes = os.path.join(scratch, "jjp_modes", LABEL)
    shutil.copytree(DEMO, modes)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_JJP_MODES_DIR": os.path.join(scratch, "jjp_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    if os.environ.get("PAD_PWLIB"):
        sys.path.insert(0, os.environ["PAD_PWLIB"])
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "jjp")
        api("ui.set", "extract", "input", ISO)
        api("ui.select_tab", "modes")
        time.sleep(6)
        if prefix == "after":
            print(bool(api("modes.jjp_set", "title:handicap", "0 1")), flush=True)
            print(bool(api("modes.jjp_set", "title:difficulty", "easy")), flush=True)
            time.sleep(1)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); localStorage.setItem('pad.hint.mymachines', '1');"
                                 " } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.locator("span.h2", has_text="Every mode of this game").first.click()
            time.sleep(2)
            page.evaluate("""() => { const e = document.querySelector('.jjpm-row[data-key="coil_holds"]');
                if (e) e.scrollIntoView({block: 'center'}); }""")
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_title_settings.png" % prefix))
            for k in ("coil_holds", "handicap", "difficulty"):
                row = page.locator('.jjpm-row[data-key="%s"]' % k)
                print("row", k, row.count() and row.first.inner_text().replace("\n", " | ")[:200], flush=True)
            api("ui.select_tab", "jjpmenu")
            time.sleep(4)
            page.screenshot(path=os.path.join(out, "%s_service_menu.png" % prefix))
            for line in page.locator("body").inner_text().splitlines():
                if any(w in line.lower() for w in ("handicap", "difficulty", "stock game", "rows")):
                    print("svc:", line[:200], flush=True)
            print("page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()
    print("shots in", out, "server log", os.path.join(scratch, "server.log"), flush=True)


if __name__ == "__main__":
    main()
