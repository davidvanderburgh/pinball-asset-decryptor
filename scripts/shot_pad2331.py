"""PAD-2331 proof shot: the Modes tab a set time after a project from one official card is opened.

    python scripts/shot_pad2331.py <card.raw> <out.png> [wait-seconds]

A scratch project, scratch settings and an EMPTY title cache: what a fresh install sees. Prints how long the
card's read took (or that it was still running when the picture was taken).
"""

import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [REPO, os.path.join(REPO, "scripts")]
import webui_shot  # noqa: E402


def main():
    card, out = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    wait = float(sys.argv[3]) if len(sys.argv) > 3 else 15.0
    from pinball_decryptor.core import extract_source
    scratch = tempfile.mkdtemp(prefix="pad2331-")
    project = os.path.join(scratch, "King Kong LE")
    os.makedirs(project)
    extract_source.write_extract_source(project, card)
    settings = os.path.join(scratch, "settings_in.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "manufacturers": {"stern": {
            "extract_input": card, "extract_output": project, "write_assets": project,
            "write_output": os.path.join(project, "build")}}}, f)
    user = os.path.join(os.environ.get("APPDATA", ""), "Python")
    proc, url = webui_shot.start_server(settings, scratch, extra_env={
        "PYTHONPATH": site.getusersitepackages(), "PYTHONUSERBASE": user,
        "PAD_TITLE_CACHE": os.path.join(scratch, "titles")})
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "modes")
            time.sleep(wait)
            got_it = page.get_by_role("button", name="Got it")
            if got_it.count():
                got_it.first.click()
            page.screenshot(path=out)
            st = webui_shot.state(url)["modes"]
            print("reading:", json.dumps(st.get("reading"))[:900])
            print("game's own modes listed:", len((st.get("stock") or {}).get("rows") or []))
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
