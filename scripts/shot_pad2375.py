"""PAD-2375 screenshot: the Modes tab with Hot Wheels' update picked.

    python scripts/shot_pad2375.py <repo> <out dir> [--prefix before|after]

Serves the app from <repo> on scratch settings and scratch mode folders, with an empty file named as the update is and
the two starter modes in the title's folder. Shoots <prefix>_modes-hotwheels.png. Nothing is written to a card.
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

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "hot_wheels-21.10.24"


def main():
    repo, out = sys.argv[1], sys.argv[2]
    prefix = sys.argv[sys.argv.index("--prefix") + 1] if "--prefix" in sys.argv else "after"
    from playwright.sync_api import sync_playwright
    scratch = tempfile.mkdtemp(prefix="pad2375-")
    project = os.path.join(scratch, "Hot Wheels")
    os.makedirs(project)
    card = os.path.join(scratch, "hotwheels-gamecode_21.10.24.pkg")
    open(card, "w").close()
    modes = os.path.join(scratch, "ap_modes")
    shutil.copytree(os.path.join(HERE, "tools", "proc_modes", "examples", LABEL), os.path.join(modes, LABEL))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "ap",
                   "manufacturers": {"ap": {"extract_input": card, "extract_output": project, "write_assets": project}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_AP_MODES_DIR": modes, "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")], extra_env=env)
    errors = []
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "ap")
            webui_shot.api(url, "ui.set", "extract", "input", card)
            webui_shot.api(url, "ui.set", "write", "assets", project)
            time.sleep(2)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(4)
            row = page.get_by_text("Turbo Pops")
            if row.count():
                row.first.click()
                time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_modes-hotwheels.png"))
            browser.close()
    finally:
        proc.terminate()
    print(prefix, "page errors:", errors)


if __name__ == "__main__":
    main()
