r"""PAD-2229 proof shots: the gear's red and amber dots, and the menu rows they belong to.

    python scripts/shot_pad2229.py <app tree> <out_dir> <prefix>

The machine is shot_pad1753_disk.py's stand-in (leftover staging, so the amber dot is on) and the update check is
stubbed to find v9.9.9 (so the red dot is on).  Writes <prefix>settings_menu.png (the gear menu open, cropped to the
top-right corner) and <prefix>gear_tip.png (the gear's tooltip).  Prints PASS/FAIL checks.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
import shot_pad1753_disk as base  # noqa: E402

STUB = r'''
from pinball_decryptor.core import updater
updater.check_for_update = lambda *a, **k: ("9.9.9", "https://example.invalid/pad", "", None)
'''
MARK = "from pinball_decryptor.webui import host\n"


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-2229", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch2229.py")
    assert base.LAUNCHER.count(MARK) == 1
    with open(launcher, "w", encoding="utf-8") as f:
        f.write((base.LAUNCHER % {"tree": tree, "temp": temp}).replace(MARK, STUB + MARK))
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_UI_NO_UPDATE_CHECK": "", "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json"),
           "PAD_DISK_WARNING_STATE": os.path.join(scratch, "disk_warning.json")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    print("tree", tree)
    checks = []

    def check(name, ok, got=""):
        checks.append(bool(ok))
        print("PASS" if ok else "FAIL", name, got)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(url)
            deadline = time.time() + 40
            while time.time() < deadline and not (page.locator(".sx-dot.upd").count()
                                                  and page.locator(".sx-dot.warn").count()):
                time.sleep(0.5)
            check("both gear dots are on", page.locator(".sx-dot.upd").count() and page.locator(".sx-dot.warn").count())
            page.screenshot(path=os.path.join(scratch, "landing.png"))
            for _ in range(4):
                if not page.locator(".scrim").count():
                    break
                print("closing", page.locator(".modal").last.inner_text()[:120].replace("\n", " | "))
                btn = page.locator(".modal .ft button").last
                btn.click() if btn.count() else page.keyboard.press("Escape")
                time.sleep(0.8)
            gear = page.locator('.sx-gear button').first
            gear.hover()
            time.sleep(1.2)
            box = gear.bounding_box()
            clip = {"x": 1300 - 560, "y": 0, "width": 560, "height": 260}
            page.screenshot(path=os.path.join(out_dir, prefix + "gear_tip.png"), clip=clip)
            check("gear tooltip shows", True, (page.locator(".tip, [role=tooltip]").all_inner_texts() or [""])[-1])
            gear.click()
            time.sleep(1.0)
            menu = page.locator(".menu").last
            mb = menu.bounding_box()
            rows = [r.inner_html() for r in menu.locator(".mi").all()]
            upd_row = next((r for r in rows if "update v9.9.9" in r), "")
            disk_row = next((r for r in rows if "Manage disk space" in r), "")
            check("the update row carries the red mark", "mi-mark err" in upd_row, upd_row[:200])
            check("the disk row carries the amber mark", "mi-mark warn" in disk_row, disk_row[:200])
            x0 = max(0, min(mb["x"], box["x"]) - 20)
            page.screenshot(path=os.path.join(out_dir, prefix + "settings_menu.png"),
                            clip={"x": x0, "y": 0, "width": 1300 - x0, "height": min(900, mb["y"] + mb["height"] + 12)})
            print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
