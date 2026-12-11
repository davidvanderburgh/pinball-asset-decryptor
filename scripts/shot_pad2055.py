"""PAD-2055 proof shot: the Network tab's Wi-Fi panel, with "Which adapter do I need for 5 GHz?" and the
5 GHz driver details opened.

    python scripts/shot_pad2055.py <out-dir> <name>

writes <out-dir>/<name>_wifi_panel.png, _wifi_adapters.png and _wifi_driver.png.  Uses a COPY of David's saved settings (Stern, his Spike 2 card and project).
"""

import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402


def main():
    out_dir, name = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2055-")
    settings = os.path.join(os.environ["APPDATA"], "pinball_decryptor", "settings.json")
    import site
    proc, url = webui_shot.start_server(
        settings, scratch,
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "network")
        time.sleep(6)
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 2400})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            card = page.locator(".net-opt", has_text="Makes the machine join your Wi-Fi").first
            card.scroll_into_view_if_needed()
            out = os.path.join(out_dir, "%s_wifi_panel.png" % name)
            card.screenshot(path=out)
            print("shot", out, flush=True)
            for title, shot in (("Which adapter do I need for 5 GHz?", "wifi_adapters"),
                                ("Exactly what it changes on the card: 5 GHz driver", "wifi_driver")):
                hit = card.get_by_text(title)
                if not hit.count():
                    print("not shown:", title, flush=True)
                    continue
                hit.first.click()
                time.sleep(1)
                box = card.locator("details", has=page.get_by_text(title)).last
                if not box.count():
                    box = hit.first.locator("xpath=..")
                out = os.path.join(out_dir, "%s_%s.png" % (name, shot))
                box.screenshot(path=out)
                print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
