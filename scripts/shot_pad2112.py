"""PAD-2112 proof shot: the Write tab of a Stern Spike 2 project whose only changes are the Defaults tab's (the
topper treated as installed, Free Play and three volumes/brightness), as the reporter had it.

    python scripts/shot_pad2112.py <repo root to serve> <card.raw> <out.png>

The repo root is this tree for the after shot and an unpacked copy of main for the before one (its own
scripts/webui_shot.py serves its own code).  The settings are a copy of David's pointed at a scratch project, so
nothing of his is written to.
"""

import json
import os
import shutil
import sys
import tempfile
import time

STAGED = {"settings": {"AD_FREE_PLAY": 1, "AD_KNOCKER_VOLUME": 0, "AD_BACKBOX_BRIGHTNESS": 50,
                       "AD_GAME_BACKBOX_BRIGHTNESS": 50},
          "topper": "unlocked"}


def main():
    repo, card, out = (os.path.abspath(a) for a in sys.argv[1:4])
    sys.path.insert(0, os.path.join(repo, "scripts"))
    import webui_shot as W

    appdata = os.environ["APPDATA"]
    with open(os.path.join(appdata, "pinball_decryptor", "settings.json"), encoding="utf-8") as f:
        settings = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2112-", dir=r"C:\tmp")
    proj = os.path.join(scratch, "GhostRider")
    os.makedirs(proj)
    with open(os.path.join(proj, ".staged_changes.json"), "w", encoding="utf-8") as f:
        json.dump(STAGED, f, indent=2)
    open(os.path.join(proj, ".checksums.md5"), "w").close()     # an Extract's baseline, nothing in it changed
    settings.pop("preview_codes", None)
    settings["disclaimer_accepted"] = True
    settings["last_manufacturer"] = "stern"
    stern = settings.setdefault("manufacturers", {}).setdefault("stern", {})
    stern.update(extract_output=proj, write_assets=proj, extract_input="", write_original=card, era="spike2")
    copy = os.path.join(scratch, "settings.json")
    with open(copy, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)
    proc, url = W.start_server(copy, scratch, extra_env={
        "PYTHONUSERBASE": os.path.join(appdata, "Python"),
        "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            W.api(url, "ui.pick_manufacturer", "stern")
            if (W.state(url)["shell"]["mfr"] or {}).get("era") != "spike2":
                W.api(url, "ui.set_era", "spike2")
            W.api(url, "ui.select_tab", "write")
            time.sleep(12)          # the change scan and the card checks run off the loop
            st = W.state(url)
            w = st.get("write") or st.get("tabs", {}).get("write") or {}
            print("rows", [r if isinstance(r, (str, list)) else r.get("name") for r in (w.get("rows") or [])][:10],
                  "empty", w.get("empty"))
            page.screenshot(path=out)
            print("shot", out)
            browser.close()
    finally:
        proc.terminate()
        try:
            proc.wait(10)
        except Exception:                               # noqa: BLE001
            proc.kill()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
