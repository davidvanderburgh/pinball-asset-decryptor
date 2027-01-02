"""PAD-2799's pictures: the Network tab's Speaker page on a made-up Spike 3 project and on a Jersey Jack card.

    python scripts/shot_pad2799.py <out-dir> <before|after>"""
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


def shoot(out, prefix, which):
    from tests.test_webui_modes import _card_project
    scratch = tempfile.mkdtemp(prefix="PAD-2799-")
    mfr = "jjp" if which == "jjp" else "stern"
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": mfr}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(REPO, "Pinball Asset Decryptor.pyw")], extra_env=env)
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        api("ui.pick_manufacturer", mfr)
        if which == "jjp":
            card = os.path.join(scratch, "GunsNRoses-v03.03.iso")
            open(card, "wb").close()
            api("ui.set", "extract", "input", card)
            api("ui.set", "write", "upd", card)
            proj = os.path.join(scratch, "Guns N Roses")
            os.mkdir(proj)
            api("ui.set", "extract", "output", proj)
            api("ui.set", "write", "assets", proj)
        else:
            api("ui.set_era", "spike3")
            proj = str(_card_project(pathlib.Path(scratch) / "Star Wars", "star_wars_elg-1_10_0_spike3.raw"))
            api("ui.set", "extract", "output", proj)
            api("ui.set", "write", "assets", proj)
        time.sleep(2)
        if prefix == "after":
            api("network.open_sub", "speaker")
            api("network.speaker_on", True)
            api("network.speaker_option", "bluetooth", True)
        time.sleep(1)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1360, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            if prefix == "before":
                api("ui.select_tab", "network")
            else:
                page.get_by_text("Name on the phone").wait_for(timeout=20000)
            time.sleep(2)
            page.screenshot(path=os.path.join(out, "%s_speaker-%s.png" % (prefix, which)))
            browser.close()
    finally:
        proc.kill()


for w in (sys.argv[3:] or ("spike3", "jjp")):
    shoot(sys.argv[1], sys.argv[2], w)
