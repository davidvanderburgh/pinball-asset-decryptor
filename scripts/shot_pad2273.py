"""PAD-2273 proof shots: the Network tab and its pages, with the left menu in view.

    python scripts/shot_pad2273.py <out-dir> <prefix> <stern|jjp>

Uses a scratch settings file and a scratch project recorded as made from the Godzilla LE 1.16 card, so nothing of a real
project or a real machine shows. Writes <out-dir>/<prefix>_<screen>.png: network (the tab as the menu opens it),
network_feed, network_wifi, network_remote, network_screen, network_care, and network_jjp (a Jersey Jack game's). Run from code older
than the pages, every shot is the whole tab. PAD_SHOT_CARD names the Spike 2 card image, PAD_SHOT_ISO the JJP one.
"""

import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

CARD = os.environ.get("PAD_SHOT_CARD") or "D:/Pinball/images/Stern/spike2/godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw"
ISO = os.environ.get("PAD_SHOT_ISO") or "D:/Pinball/images/JJP/Godfather-v02.03.iso"

HINT = "pad.hint.mymachines"                                     # the My machines hint's "seen" mark
SHOTS = {"stern": (("network", ""), ("network_feed", "feed"), ("network_wifi", "wifi"), ("network_remote", "remote"),
                   ("network_screen", "screen"), ("network_care", "care")),
         "jjp": (("network_jjp", ""),)}


def make_settings(scratch):
    project, jjp = os.path.join(scratch, "Godzilla"), os.path.join(scratch, "Godfather")
    for d in (project, jjp):
        os.makedirs(d, exist_ok=True)
    name = "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": name, "input_name": name, "card_version": "1.16.0"}, f)
    s = {"disclaimer_accepted": True, "getting_started_at_launch": False, "manufacturers": {
        "stern": {"extract_input": CARD, "extract_output": project, "write_assets": project, "write_upd": CARD},
        "jjp": {"extract_input": ISO, "extract_output": jjp, "write_assets": jjp, "write_upd": ISO}}}
    path = os.path.join(scratch, "settings_in.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(s, f)
    return path


def serve(scratch):
    return webui_shot.start_server(make_settings(scratch), scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})


def open_page(url, key):
    try:
        webui_shot.api(url, "network.open_sub", key)
    except Exception:                                       # noqa: BLE001 - code without the pages: the tab
        webui_shot.api(url, "ui.select_tab", "network")


def main():
    out_dir, prefix, mfr = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2273-")
    proc, url = serve(scratch)
    try:
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1500})
            page.add_init_script("localStorage.setItem('%s', '1')" % HINT)
            webui_shot.api(url, "ui.pick_manufacturer", mfr)
            open_page(url, "")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            page.wait_for_selector(".net-page", timeout=30000)
            if mfr == "stern":                              # something on, for the menu's dots
                webui_shot.api(url, "modes.set_score_feed", True, "http://192.168.1.20:8080/scores")
            for name, key in SHOTS[mfr]:
                open_page(url, key)
                time.sleep(1.2)
                page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
