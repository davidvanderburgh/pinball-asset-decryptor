r"""PAD-2226 proof shot: the head of the Visual Pinball tab, where the notice
that PAD has stopped developing Visual Pinball support now shows.

    python scripts/shot_pad2226.py <emu dir> <out dir> <prefix>

<emu dir> is the tools\spike2_emu to run. Writes <prefix>_vpx_tab.png. The
app's server gets a scratch home, so the user's own settings are untouched.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402


def main():
    emu, outdir, prefix = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3])
    scratch = os.path.join(r"C:\tmp\PAD-2226", "shot_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    home = os.path.join(scratch, "home")
    os.makedirs(home)
    try:
        with open(os.path.expanduser("~/.pad-vpx.json"), encoding="utf-8") as f:
            kit = json.load(f)
    except (OSError, ValueError):
        kit = {}
    with open(os.path.join(home, ".pad-vpx.json"), "w", encoding="utf-8") as f:
        json.dump(kit, f)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "getting_started_at_launch": False}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "USERPROFILE": home, "HOME": home,
           "APPDATA": os.environ.get("APPDATA", ""),
           "PAD_EMU_DIR": emu, "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": ""}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vpx")
            page.wait_for_selector(".vpx-tables .vpx-list", timeout=90000)
            time.sleep(6)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if not got.count():
                    break
                got.first.click()
                time.sleep(0.5)
            page.evaluate("window.scrollTo(0, 0)")
            time.sleep(0.5)
            out = os.path.join(outdir, prefix + "_vpx_tab.png")
            page.screenshot(path=out)
            print("shot", out)
            notes = page.locator(".note").all_inner_texts()
            print("notes:", notes[:3])
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
