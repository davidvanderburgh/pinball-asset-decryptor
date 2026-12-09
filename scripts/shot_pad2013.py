"""PR #79 (PAD-2013) proof shot: the Write tab's SD card size for a Stern
Spike 2 32 GB original, with every size it offers shown as a list.

    python scripts/shot_pad2013.py <repo root to serve> <card.raw> <out.png>

The repo root is this tree for the after shot and an unpacked copy of main
for the before one (its own scripts/webui_shot.py serves its own code).  The
settings are a copy of David's with the Write tab's original set to *card*,
an empty scratch project and SD card size 64G asked for (main drops it), so
nothing of his is written to.
"""

import json
import os
import shutil
import sys
import tempfile
import time


def main():
    repo, card, out = (os.path.abspath(a) for a in sys.argv[1:4])
    sys.path.insert(0, os.path.join(repo, "scripts"))
    import webui_shot as W

    appdata = os.environ["APPDATA"]
    with open(os.path.join(appdata, "pinball_decryptor", "settings.json"),
              encoding="utf-8") as f:
        settings = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2013-")
    proj = os.path.join(scratch, "project")
    os.makedirs(proj)
    settings.pop("preview_codes", None)
    settings["disclaimer_accepted"] = True
    settings["last_manufacturer"] = "stern"
    settings["card_size"] = "64G"
    stern = settings.setdefault("manufacturers", {}).setdefault("stern", {})
    stern.update(extract_output=proj, write_assets=proj, extract_input="",
                 write_original=card, era="spike2")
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
            page.add_init_script(
                "try { localStorage.setItem('pad.log.open', '0'); }"
                " catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true",
                                   timeout=60000)
            W.api(url, "ui.pick_manufacturer", "stern")
            if (W.state(url)["shell"]["mfr"] or {}).get("era") != "spike2":
                W.api(url, "ui.set_era", "spike2")
            W.api(url, "ui.select_tab", "write")
            time.sleep(12)          # the card size probe runs off the loop
            st = W.state(url)
            w = st.get("write") or st.get("tabs", {}).get("write") or {}
            print("card_size_cap", w.get("card_size_cap"),
                  "options", [o.get("value") for o in
                              w.get("card_size_options") or []],
                  "note", w.get("card_size_note"))
            # every option on show: the native list a click would drop down
            page.evaluate("""() => {
                const s = document.getElementById('wr-cardsize');
                if (!s) return;
                s.size = s.options.length;
                s.style.height = 'auto';
                s.parentElement.style.height = 'auto';
                s.scrollIntoView({block: 'center'});
            }""")
            time.sleep(1)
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
