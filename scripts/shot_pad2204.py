"""PAD-2204 proof shots: Service menu tab, Machine Settings list (Walking Dead Remastered LE 0.95).

    python scripts/shot_pad2204.py <repo root to serve> <card.raw> <out dir> <prefix>

Writes <prefix>_svcmenu_machine_settings.png.  The repo root is this tree for the after shot and an
unpacked copy of the parent commit for the before one.  The settings are a copy of David's pointed at a scratch project.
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
    scratch = tempfile.mkdtemp(prefix="pad2204-", dir=r"C:\tmp")
    proj = os.path.join(scratch, "WDR")
    os.makedirs(proj)
    with open(os.path.join(proj, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card}, f)          # the card the project was made from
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
            page = browser.new_page(viewport={"width": 1900, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            W.api(url, "ui.pick_manufacturer", "stern")
            if (W.state(url)["shell"]["mfr"] or {}).get("era") != "spike3":
                W.api(url, "ui.set_era", "spike3")
            W.api(url, "ui.select_tab", "svcmenu")
            for _ in range(150):                     # the card's menu is read off the loop
                time.sleep(2)
                if page.locator(".sm-hero").count() and not page.locator(".sm-wait").count():
                    break
            time.sleep(3)
            got = page.get_by_role("button", name="Got it")
            if got.count():
                got.first.click()
            # a Spike 3 game has no Custom Code page, so the Machine Settings pages are the "game's other pages" strip
            det = page.locator("details.sm-others")
            det.locator("summary").first.click()
            time.sleep(2)
            print("pages:", [t.strip() for t in det.locator("button").all_inner_texts()])
            det.scroll_into_view_if_needed()
            page.mouse.wheel(0, 150)
            time.sleep(1)
            page.screenshot(path=os.path.join(outdir, prefix + "_svcmenu_machine_settings.png"))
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
