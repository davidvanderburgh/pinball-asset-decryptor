"""PAD-2329 proof: the question asked before a multi-boot card's first image moves to a new release.

    python scripts/shot_pad2329.py <repo> <out dir> --prefix before|after --work DIR
"""
import argparse
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "tests"), os.path.dirname(HERE)]
import webui_shot  # noqa: E402
from test_game_update_multiboot import _image  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("repo")
    ap.add_argument("out")
    ap.add_argument("--prefix", required=True)
    ap.add_argument("--work", required=True)
    a = ap.parse_args()
    repo, out, work = (os.path.abspath(x) for x in (a.repo, a.out, a.work))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    card, new = _image(os.path.join(work, "King Kong.multi.raw")), _image(os.path.join(work, "king_kong_le-1_01_0.raw"))
    flag, settings = os.path.join(work, "ask"), os.path.join(work, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    proc, url = webui_shot.start_server(
        settings, work, app_cmd=[sys.executable, os.path.join(HERE, "shot_pad2329_host.py"), repo, flag, card, new],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python"),
                   "PAD_TITLE_CACHE": os.path.join(work, "titles")})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1100, "height": 720})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            time.sleep(1.5)
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(1.5)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if got.count() and got.first.is_visible():
                    got.first.click()
                    time.sleep(0.4)
            open(flag, "w").close()
            page.get_by_text("Update the card to King Kong LE 1.01?").first.wait_for(timeout=30000)
            time.sleep(0.8)
            page.screenshot(path=os.path.join(out, "%s_card-update-question.png" % a.prefix))
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
