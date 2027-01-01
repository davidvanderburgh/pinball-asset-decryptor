"""PAD-2776 screenshots: the Network tab's overview with "Keep the phone and TV pages on when PAD
is closed", and the
TV page with PAD closed.

    python scripts/shot_pad2776.py <repo> <out-dir> <before|after>

The app runs on scratch settings and a throwaway project; nothing is written outside <out-dir>."""
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import shot_pad2608 as S  # noqa: E402
import webui_shot  # noqa: E402


def main():
    repo, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    scratch = tempfile.mkdtemp(prefix="PAD-2776-shot-")
    from playwright.sync_api import sync_playwright
    proc, url, api = S.serve(repo, scratch)
    try:
        api("network.phone_set", True)
        api("network.live_do", "turn", True)
        if prefix == "after":
            tray = os.path.join(scratch, "cfg", "pinball_decryptor", "tray_settings.json")
            print("the tick starts off:", webui_shot.state(url)["network"].get("tray"), os.path.exists(tray))
        end = time.time() + 30
        while not (webui_shot.state(url)["network"].get("live") or {}).get("tv") and time.time() < end:
            time.sleep(0.3)
        with sync_playwright() as p:
            page = S.app_page(p, url)
            api("ui.select_tab", "network")
            page.wait_for_selector(".sub-tile")
            if prefix == "after":
                api("network.pages_keep", True)
                time.sleep(4)
                print("ticked:", webui_shot.state(url)["network"].get("tray"))
            page.wait_for_timeout(1000)
            page.screenshot(path=os.path.join(out, prefix + "_network.png"))
            if prefix == "after":                           # ends the tray program again
                api("network.pages_keep", False)
                time.sleep(3)
            if prefix == "before":                          # PAD closed: what the TV shows then
                port = webui_shot.state(url)["network"]["live"]["tv"].rsplit(":", 1)[1].split("/")[0]
                proc.kill()
                proc.wait()
                tv = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1920, "height": 1080})
                try:
                    tv.goto("http://127.0.0.1:%s/tv" % port)
                except Exception as e:                      # noqa: BLE001 - that is the picture
                    print(str(e).splitlines()[0])
                tv.wait_for_timeout(800)
                tv.screenshot(path=os.path.join(out, "before_tv-app-closed.png"))
    finally:
        proc.kill()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    main()
