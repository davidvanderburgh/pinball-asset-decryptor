"""PAD-2154 proof shots: Default Settings on a Spike 3 card (Pokemon LE 0.88).

    python scripts/shot_pad2154.py <repo root to serve> <card.raw> <out dir> <prefix>

Writes <prefix>_master_volume.png (the Master Volume row), <prefix>_all_settings.png (the All settings card with its "Show hidden
settings in the machine's menu" button) and <prefix>_hidden_settings.png (that
button clicked: the dialog, or nothing where the button is off).  The repo root
is this tree for the after shots and an unpacked copy of main for the before
ones.  The settings are a copy of David's pointed at a scratch project.
"""

import json
import os
import shutil
import sys
import tempfile
import time


def main():
    repo, card, outdir = (os.path.abspath(a) for a in sys.argv[1:4])
    prefix = sys.argv[4]
    sys.path.insert(0, os.path.join(repo, "scripts"))
    import webui_shot as W

    appdata = os.environ["APPDATA"]
    with open(os.path.join(appdata, "pinball_decryptor", "settings.json"), encoding="utf-8") as f:
        settings = json.load(f)
    scratch = tempfile.mkdtemp(prefix="pad2154-", dir=r"C:\tmp")
    proj = os.path.join(scratch, "Pokemon")
    os.makedirs(proj)
    settings.pop("preview_codes", None)
    settings["disclaimer_accepted"] = True
    settings["last_manufacturer"] = "stern"
    stern = settings.setdefault("manufacturers", {}).setdefault("stern", {})
    stern.update(extract_output=proj, write_assets=proj, extract_input="", write_original=card,
                 era="spike3")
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
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            W.api(url, "ui.pick_manufacturer", "stern")
            if (W.state(url)["shell"]["mfr"] or {}).get("era") != "spike3":
                W.api(url, "ui.set_era", "spike3")
            W.api(url, "ui.select_tab", "defaults")
            btn = page.get_by_role("button", name="Show hidden settings in the machine's menu")
            for _ in range(120):                     # the card's program is read off the loop
                st = W.state(url)
                d = (st.get("tabs") or {}).get("defaults") or st.get("defaults") or {}
                if d.get("all_total"):
                    break
                time.sleep(2)
            time.sleep(3)
            print("all_total", d.get("all_total"), "menu_enabled", d.get("menu_enabled"))
            got = page.get_by_role("button", name="Got it")
            if got.count():
                got.first.click()
            vol = page.get_by_text("Master volume", exact=False)
            if vol.count():
                vol.first.scroll_into_view_if_needed()
                page.mouse.wheel(0, 200)
                time.sleep(1)
                page.screenshot(path=os.path.join(outdir, prefix + "_master_volume.png"))
            btn.first.scroll_into_view_if_needed()
            page.mouse.wheel(0, -250)
            time.sleep(1)
            page.screenshot(path=os.path.join(outdir, prefix + "_all_settings.png"))
            if d.get("menu_enabled"):
                btn.first.click()
                time.sleep(3)
            page.screenshot(path=os.path.join(outdir, prefix + "_hidden_settings.png"))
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
