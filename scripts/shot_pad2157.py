"""PAD-2157 proof shot: the Network tab (remote access) with another maker picked.

    python scripts/shot_pad2157.py <out-dir> <name> <maker key>...

writes <out-dir>/<name>_<maker>.png for each maker: the app's rail and the Network tab (or the tab the app shows
when it has none for that maker).  Uses a COPY of David's saved settings.
"""

import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def main():
    out_dir, name, makers = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3:]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2157-")
    settings = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json")
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1300})
            for maker in makers:
                webui_shot.api(url, "ui.pick_manufacturer", maker)
                try:
                    webui_shot.api(url, "ui.select_tab", "network")
                except Exception as e:                  # noqa: BLE001 - no Network tab for this maker
                    print(maker, "no network tab:", e, flush=True)
                time.sleep(5)
                page.goto(url)
                page.wait_for_function("window.__padReady === true", timeout=60000)
                time.sleep(4)
                out = os.path.join(out_dir, "%s_%s.png" % (name, maker))
                page.screenshot(path=out)
                print("shot", out, flush=True)
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
