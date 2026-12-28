"""PAD-2571 proof shots: the Pinball 2000 tabs with a zip that has something wrong with it.

    python scripts/shot_pad2571.py <out dir> <before|after> <half-dump zip> <zip whose sounds say they are longer>

<prefix>_emulate-half-dumps.png is Start on the Emulate tab with the first zip; <prefix>_extract-long-sounds.png is a
finished Extract of the second.  Nothing is emulated.  Scratch settings and project, deleted at the end.
"""
import json
import os
import shutil
import site
import sys
import tempfile
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

EMU = "emulate_pinball2000"


def main():
    from playwright.sync_api import sync_playwright
    out, prefix, half, long = sys.argv[1:5]
    scratch = tempfile.mkdtemp(prefix="PAD-2571-shot-")
    project = os.path.join(scratch, "swe1")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pinball2000", "theme": "dark",
                   "manufacturers": {"pinball2000": {
                       "extract_input": os.path.abspath(long), "extract_output": project}}}, f)
    _proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_SPACE_KEEPER": "0", "PAD_SLOT": "7",
        "PAD_HIDDEN": "1"})
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page.goto(url)
            page.wait_for_selector(".app", timeout=60000)
            time.sleep(2)

            def shot(name):
                page.screenshot(path=os.path.join(out, "%s_%s.png" % (prefix, name)))
                print("shot", name, flush=True)
            webui_shot.api(url, "ui.select_tab", EMU)
            time.sleep(2)
            webui_shot.api(url, "ui.set", EMU, "file", os.path.abspath(half))
            tip = page.get_by_role("button", name="Got it")
            if tip.count():
                tip.first.click()
            # the call only comes back once the message is answered
            pressed = threading.Thread(target=webui_shot.api, args=(url, EMU + ".toggle"), daemon=True)
            pressed.start()
            page.get_by_role("button", name="OK").first.wait_for(timeout=30000)
            time.sleep(0.5)
            shot("emulate-half-dumps")
            page.get_by_role("button", name="OK").first.click()
            pressed.join(30)
            webui_shot.api(url, "ui.select_tab", "extract")
            time.sleep(1)
            webui_shot.api(url, "extract.start")
            t0 = time.time()
            while time.time() - t0 < 240:
                time.sleep(2)
                if os.path.isfile(os.path.join(project, ".checksums.md5")):
                    break
            time.sleep(4)
            shot("extract-long-sounds")
            browser.close()
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
