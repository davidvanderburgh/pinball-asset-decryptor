r"""PAD-2102 proof shots: the Visual Pinball tab's row for Msaint30's TMNT LE
with Glider, which linked to a personal Google Drive folder.

    python scripts/shot_pad2102.py <emu dir> <out dir> <prefix>

Writes <out dir>/<prefix>_vpx_glider_row.png. Only the app's server gets a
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
    emu, outdir, prefix = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3])
    scratch = os.path.join(r"C:\tmp\PAD-2102", "shot_" + prefix)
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
            page = browser.new_page(viewport={"width": 1400, "height": 1700})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.select_tab", "vpx")
            page.wait_for_selector(".vpx-tables .vpx-list", timeout=90000)
            time.sleep(8)
            for _ in range(3):
                got = page.get_by_role("button", name="Got it")
                if not got.count():
                    break
                got.first.click()
                time.sleep(0.5)
            row = page.locator(".vpx-table", has_text="LE with Glider").first
            row.evaluate("e => e.scrollIntoView({block: 'center'})")
            time.sleep(0.5)
            b = row.bounding_box()
            sy = page.evaluate("window.scrollY")
            out = os.path.join(outdir, prefix + "_vpx_glider_row.png")
            page.screenshot(path=out, full_page=True,
                            clip={"x": b["x"], "y": b["y"] + sy - 70, "width": b["width"], "height": b["height"] + 140})
            print("shot", out)
            print("row:", " | ".join(row.inner_text().split("\n"))[:300])
            print("links:", row.evaluate("e => [...e.querySelectorAll('a')].map(a => a.href)"))
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
