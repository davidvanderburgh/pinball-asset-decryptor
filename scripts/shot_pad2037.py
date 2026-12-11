"""PAD-2037 proof shots: video modes on a Pinball Brothers game.

    python scripts/shot_pad2037.py <out-dir> <prefix> <PB update>

writes <out-dir>/<prefix>modes.png and <prefix>video.png.  The app opens the
update on Pinball Brothers and presses New video mode on the Modes tab (when
the tree has it): "modes" is the Modes tab with the new mode open, "video" the
Video modes tab it hands over to.  Before PAD-2037 there is no such button, so
"modes" is the plain Modes tab and "video" the Video modes tab as it was.  The
server runs from THIS tree against a scratch settings folder.
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def shoot(out_dir, name, upd, wait):
    scratch = tempfile.mkdtemp(prefix="pad2037-")
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "pb"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PAD_PB_MODES_DIR": os.path.join(scratch, "pb_modes"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "pb")
        webui_shot.api(url, "ui.set", "extract", "input", upd)
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        try:
            webui_shot.api(url, "modes.pb_open", "")
            webui_shot.api(url, "modes.pb_new_video_mode", "Win It", "mash")
            print("video mode made", flush=True)
        except Exception as e:                      # the before code has no such button
            print("no new video mode:", e, flush=True)
        time.sleep(3)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": int(os.environ.get("PAD2037_H", "1000"))})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for tab in ("modes", "vmodes"):
                webui_shot.api(url, "ui.select_tab", tab)
                time.sleep(wait)
                out = os.path.join(out_dir, "%s%s.png" % (name, "video" if tab == "vmodes" else tab))
                page.screenshot(path=out)
                print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, name, upd = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, name, upd, float(os.environ.get("PAD2037_WAIT", "4")))


if __name__ == "__main__":
    main()
