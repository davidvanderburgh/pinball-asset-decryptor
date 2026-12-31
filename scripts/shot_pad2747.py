"""PAD-2747 screenshots: Practice mode ticked on Galactic Tank Force with no custom mode: Play options, the Start menu tab
and the Write tab.

    python scripts/shot_pad2747.py <repo to serve> <out dir> --prefix before|after

Scratch settings and a scratch mode folder; the project and the update file are stand-ins (the app tells the game from
their names), so nothing of the maker's is needed and nothing real is written to.
"""
import hashlib
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402
from shot_pad2438 import put  # noqa: E402

LABEL = "galactic_tank_force-26.07.27B"


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    prefix = sys.argv[sys.argv.index("--prefix") + 1]
    scratch = tempfile.mkdtemp(prefix="PAD-2747-shot-")
    project, card = os.path.join(scratch, LABEL), os.path.join(scratch, "tank-gamecode_26.07.27B.pkg")
    put(os.path.join(project, "graphics", "logo.png"), b"stand-in picture")
    put(os.path.join(project, ".checksums.md5"),
        "%s  graphics/logo.png\n" % hashlib.md5(b"stand-in picture").hexdigest())
    put(card, b"\0" * 4096)
    settings = os.path.join(scratch, "settings.json")
    put(settings, json.dumps({
        "disclaimer_accepted": True, "last_manufacturer": "ap",
        "manufacturers": {"ap": {"extract_input": card, "extract_output": project, "write_assets": project,
                                 "write_original": card}}}))
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(repo, "Pinball Asset Decryptor.pyw")],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"), "PAD_AP_MODES_DIR": os.path.join(scratch, "modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    from playwright.sync_api import sync_playwright

    def api(m, *a):
        return webui_shot.api(url, m, *a)
    try:
        api("ui.pick_manufacturer", "ap")
        api("ui.set", "extract", "input", card)
        api("ui.set", "extract", "output", project)
        api("ui.set", "write", "assets", project)
        api("ui.set", "write", "original", card)
        api("ui.select_tab", "modes")
        time.sleep(3)
        api("ui.select_tab", "titleopts")
        api("titleopts.set_option", "practice", "on")
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1240})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.get_by_text("Lets a player pick one mode").first.scroll_into_view_if_needed()
            time.sleep(.5)
            page.screenshot(path=os.path.join(out, prefix + "_playopts.png"))
            api("ui.select_tab", "titlemenu")
            time.sleep(2)
            page.screenshot(path=os.path.join(out, prefix + "_startmenu.png"))
            api("ui.select_tab", "write")
            page.wait_for_function("() => /No modified files detected|Pending \\(/.test(document.body.innerText)",
                                   timeout=20000)
            time.sleep(2)                                   # the change scan runs off the loop
            page.screenshot(path=os.path.join(out, prefix + "_write.png"))
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                                   # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
