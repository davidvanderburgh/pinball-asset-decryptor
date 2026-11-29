"""PAD-1677 proof shots: the Multi-boot tab on Barrels of Fun, its size strip and (on this branch) the Video mode row.

    python scripts/shot_pad1677_multiboot.py <repo> <out.png> [<video mode folder>]

Serves <repo> headless with Barrels of Fun as the app's manufacturer, opens the Multi-boot tab, sets the Video mode
to <folder> when given (the tab's own field), and shoots the strip's card.
"""
import json
import os
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1677 import LAUNCHER  # noqa: E402


def main():
    repo, out = (os.path.abspath(a) for a in sys.argv[1:3])
    vm = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else ""
    scratch = tempfile.mkdtemp(prefix="pad1677mb-")
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % repo)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "bof"}, f)
    import site
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1"})
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge")
            pg = b.new_page(viewport={"width": 1500, "height": 1000})
            pg.goto(url)
            pg.wait_for_function("window.__padReady === true", timeout=90000)
            webui_shot.api(url, "ui.select_tab", "multiboot")
            time.sleep(3)
            if vm:
                webui_shot.api(url, "ui.set", "multiboot", "video_mode", vm)
                time.sleep(1.5)
            st = webui_shot.state(url).get("multiboot") or {}
            print("video_mode in the store:", repr(st.get("video_mode")))
            strip = pg.locator(".mb-size").first
            strip.scroll_into_view_if_needed()
            time.sleep(0.8)
            card = strip.locator("xpath=..")
            card.screenshot(path=out)
            print("shot", out, "row shown:", pg.locator(".mb-vmode").count())
            b.close()
    finally:
        proc.terminate()
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
