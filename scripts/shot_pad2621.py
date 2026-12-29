"""PAD-2621 screenshots: Play options of Alice's Adventures in Wonderland, and its Co-op characters window.

    python scripts/shot_pad2621.py <out dir> --prefix before|after

Scratch settings and scratch mode folders; the image is only looked at, nothing is written to a card."""
import json
import os
import site
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(HERE, "scripts"))
import webui_shot  # noqa: E402

IMAGES = os.environ.get("PAD_SHOT_IMAGES") or r"E:\D-drive backup 2026-12-23\Pinball\images"
CARD = os.path.join(IMAGES, "Dutch Pinball", "AAIW_1.05_full_image.img")


def main():
    sys.stdout.reconfigure(errors="replace")
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[sys.argv.index("--prefix") + 1]
    scratch = tempfile.mkdtemp(prefix="PAD-2621-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "dp",
                   "manufacturers": {"dp": {"extract_input": CARD}}}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
           "PAD_DP_MODES_DIR": os.path.join(scratch, "dp_modes")}
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, os.path.join(HERE, "Pinball Asset Decryptor.pyw")], extra_env=env)
    from playwright.sync_api import sync_playwright
    try:
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(5)
        print("made", webui_shot.api(url, "modes.dpm_new", "Tea Party", "form"), flush=True)
        webui_shot.api(url, "ui.select_tab", "titleopts")
        time.sleep(1)
        now = (("handicap", "1 0 -1 0"), ("coop", "on"), ("awards", "on"))
        for k, v in now + ((("characters", "on"),) if prefix == "after" else ()):
            print(k, webui_shot.api(url, "titleopts.set_option", k, v), flush=True)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.on("pageerror", lambda e: print("page error", e))
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0');"
                                 " localStorage.setItem('pad.hint.mymachines', '1'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            page.screenshot(path=os.path.join(out, prefix + "_alice-play-options.png"))
            more = page.get_by_text("Characters...", exact=True)
            print("characters button", more.count(), flush=True)
            if more.count():
                more.first.click()
                time.sleep(1.5)
                page.screenshot(path=os.path.join(out, prefix + "_alice-characters-window.png"))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
