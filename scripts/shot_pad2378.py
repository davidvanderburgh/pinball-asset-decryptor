"""PAD-2378 pictures: an AC/DC Remastered (Spike 3) project's Start Menu and Modes tabs.

    python scripts/shot_pad2378.py <repo> <out dir> --prefix before|after

Serves <repo> on scratch settings with a scratch project that carries the card's name only. No card is read, nothing is
built and no machine is used."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(1, os.path.dirname(HERE))
import webui_shot                                              # noqa: E402
from shot_pad2371 import got_it, open_page, opt, serve, shot   # noqa: E402

CARD = "ac_dc_remastered-0_87_0_spike3.Release.64G.sdcard-secure.raw"


def main():
    from playwright.sync_api import sync_playwright
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), opt("--prefix", "after")
    scratch = tempfile.mkdtemp(prefix="pad2378-")
    project = os.path.join(scratch, "ac_dc_remastered")
    os.makedirs(os.path.join(project, "images"))
    card = os.path.join(scratch, CARD)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": CARD}, f)
    proc, url = serve(repo, scratch, {"last_manufacturer": "stern", "manufacturers": {
        "stern": {"extract_output": project, "write_assets": project, "extract_input": card}}},
        PAD_TITLE_CACHE=os.path.join(scratch, "titles"))
    try:
        with sync_playwright() as pw:
            browser, page = open_page(pw, url)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1)
            webui_shot.api(url, "ui.set_era", "spike3")
            time.sleep(1)
            for tab, name in (("attractmenu", "start_menu"), ("modes", "modes")):
                webui_shot.api(url, "ui.select_tab", tab)
                time.sleep(9)
                got_it(page)
                shot(page, out, "%s_%s" % (prefix, name))
                for line in page.locator("body").inner_text().splitlines():
                    if "not offered" in line or "Co-op" in line or "andicap" in line:
                        print(tab + ":", line[:200], flush=True)
            print("page errors:", page.errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
