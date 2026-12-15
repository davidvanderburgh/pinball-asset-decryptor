"""PAD-2120 proof shots: the Network tab's Score feed on a Pinball Brothers game.

    python scripts/shot_pad2120.py <out-dir> <name> <PB update>

The app opened on the Pinball Brothers update with the Network tab picked when it is in the rail (before PAD-2120
it is not: the shot shows the rail without it), the Score feed ticked with an address typed in.
The server runs from THIS tree against a scratch settings folder (shot_pad2036.py's rig).
"""

import json
import os
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def shoot(out_dir, name, upd, wait):
    scratch = tempfile.mkdtemp(prefix="pad2120-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb"}, f)
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "pb")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        time.sleep(2)
        try:
            webui_shot.api(url, "ui.select_tab", "network")
            time.sleep(2)
            print(webui_shot.api(url, "modes.set_score_feed", True, "http://192.168.1.50:8080/scores"), flush=True)
            print(webui_shot.api(url, "modes.set_score_feed_live", True), flush=True)
        except Exception as e:                                  # noqa: BLE001 - no Network tab before PAD-2120
            print("no network tab:", e, flush=True)
        time.sleep(2)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            page.evaluate("""() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim().startsWith('Hide log'));
                if (b) b.click();
                const g = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === 'Got it');
                if (g) g.click(); }""")
            time.sleep(1)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, float(os.environ.get("PAD2120_WAIT", "4")))


if __name__ == "__main__":
    main()
