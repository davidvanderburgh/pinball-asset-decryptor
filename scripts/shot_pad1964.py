r"""PAD-1964 proof shots: the Visual Pinball row on the Visual Pinball tab
with a 10.9 folder chosen (its BGFX build only, as 10.9 is downloaded).

    python scripts/shot_pad1964.py <emu dir> <10.9 folder> <out.png>

<emu dir> is the tools\spike2_emu to run (a `git archive` of main for
"before", the worktree's for "after"). Only the app's server gets the
scratch home, so the user's own ~/.pad-vpx.json is never touched.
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
    emu, vpx, out = (os.path.abspath(a) for a in sys.argv[1:4])
    scratch = os.path.join(r"C:\tmp\PAD-1964", "shot_" + os.path.splitext(os.path.basename(out))[0])
    shutil.rmtree(scratch, ignore_errors=True)
    home = os.path.join(scratch, "home")
    os.makedirs(home)
    try:
        with open(os.path.expanduser("~/.pad-vpx.json"), encoding="utf-8") as f:
            kit = json.load(f)
    except (OSError, ValueError):
        kit = {}
    kit["vpx"] = vpx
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
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vpx")
            time.sleep(25)
            det = page.get_by_role("button", name="Details")
            if det.count():
                det.first.click()
                time.sleep(1)
            row = page.locator(".row, div", has_text="Visual Pinball").filter(has_text="version").last
            if row.count():
                row.evaluate("e => e.scrollIntoView({block: 'center'})")
                print("row:", " | ".join(row.inner_text().split("\n"))[:300])
            time.sleep(1)
            page.screenshot(path=out)
            print("shot", out)
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
