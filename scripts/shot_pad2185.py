"""PAD-2185 proof shots: the Network tab for a project made from a Godzilla 1.17 card.

    python scripts/shot_pad2185.py <out-dir> <shot-name> [wait-seconds] [--feed URL]

PAD_SHOT_PROJECT names the project (default: the saved one). Uses a COPY of David's saved settings pointed at that
project and an empty scratch title cache, so nothing the app worked out on this PC before is used. Writes
<out-dir>/<shot-name>.png: the first card of the Network tab's "Network settings" group (Score feed), <wait-seconds> after the tab opened
(default 8), with the Score feed ticked at URL when --feed is given.
"""

import json
import os
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def main():
    args = sys.argv[1:]
    feed = ""
    if "--feed" in args:
        i = args.index("--feed")
        feed = args[i + 1]
        del args[i:i + 2]
    out_dir, name = os.path.abspath(args[0]), args[1]
    wait = float(args[2]) if len(args) > 2 else 8.0
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2185-")
    settings = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json")
    project = os.environ.get("PAD_SHOT_PROJECT", "")
    if project:
        with open(settings, encoding="utf-8") as f:
            s = json.load(f)
        s.setdefault("manufacturers", {}).setdefault("stern", {}).update(
            extract_output=project, write_assets=project, write_output=os.path.join(project, "build"))
        settings = os.path.join(scratch, "settings_in.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump(s, f)
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_TITLE_CACHE": os.environ.get("PAD_SHOT_TITLE_CACHE") or os.path.join(scratch, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "network")
        if feed:
            time.sleep(3)
            print(webui_shot.api(url, "modes.set_score_feed", True, feed), flush=True)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1600})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            card = page.locator("section.net-group[aria-label='Network settings'] .net-opt").first
            card.scroll_into_view_if_needed()
            out = os.path.join(out_dir, "%s.png" % name)
            card.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
