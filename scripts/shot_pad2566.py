"""PAD-2566 proof shot: the Network tab's box for your own public keys, in a project worked straight from the SD card
in the reader (no card image file).  A scratch project and a made-up drive: no real card is touched.

    python scripts/shot_pad2566.py <out-dir> <before|after>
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
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402


def main():
    from tests.test_card_extras import key
    out_dir, name = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="PAD-2566-")
    project = os.path.join(scratch, "Star Wars LE")
    os.makedirs(project)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {"stern": {
            "write_original": r"\\.\PHYSICALDRIVE99", "write_assets": project, "extract_output": project}}}, f)
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "network")
        webui_shot.api(url, "network.set_address", "192.168.1.50")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1200, "height": 2200})
            page.set_default_timeout(8000)
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            page.get_by_text("Remote access", exact=True).first.click()
            page.get_by_text("Advanced: let another computer or your own SSH program in").first.click()
            box = page.locator("#net-ssh-public-keys")
            print("disabled:", box.is_disabled(), flush=True)
            if not box.is_disabled():
                box.fill(key() + " me@my-laptop")
                time.sleep(1.5)
            card = page.locator(".net-opt", has=box).first
            out = os.path.join(out_dir, "%s_network-key-box.png" % name)
            card.screenshot(path=out)
            print("shot", out, "saved in the project:",
                  os.path.exists(os.path.join(project, ".staged_changes.json")), flush=True)
            browser.close()
    finally:
        proc.terminate()
        proc.wait(20)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
