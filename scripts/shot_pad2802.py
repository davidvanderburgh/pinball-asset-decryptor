"""PAD-2802's pictures: the Network tab's Speaker page with the tick on, on a made-up Godzilla project.

    python scripts/shot_pad2802.py <out-dir> <before|after>"""
import json
import os
import pathlib
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(REPO, "scripts"), REPO]
import webui_shot                                              # noqa: E402


def main():
    out, prefix = sys.argv[1], sys.argv[2]
    from tests.test_webui_modes import _card_project
    scratch = tempfile.mkdtemp(prefix="PAD-2802-")
    proj = str(_card_project(pathlib.Path(scratch) / "Godzilla", "godzilla_le-1_16_0.raw"))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(REPO, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", "stern")
        api("ui.set", "extract", "output", proj)
        api("ui.set", "write", "assets", proj)
        time.sleep(2)
        api("network.open_sub", "speaker")
        api("network.speaker_on", True)
        if prefix == "after":
            api("network.speaker_option", "bluetooth", True)
        time.sleep(1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1360, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.get_by_text("Name on the phone").wait_for(timeout=20000)
            time.sleep(1)
            page.screenshot(path=os.path.join(out, "%s_speaker.png" % prefix))
            browser.close()
    finally:
        proc.kill()


main()
