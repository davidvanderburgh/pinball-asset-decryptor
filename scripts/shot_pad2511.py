r"""PAD-2511 proof shots: "Copy to USB stick" on the Write tab of a Stern SAM game.

    python scripts/shot_pad2511.py <out_dir> before|after <original .bin> <project folder> <built .bin>

The project and the build are real ones made from the original.  The stick is a scratch folder shown as
"E:  UPDATES (30.9 GB, FAT32)".  Where the button is there, it also opens the window, copies, and compares the file
on the stick with the build (PASS/FAIL lines).
"""

import filecmp
import json
import os
import shutil
import site
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

LAUNCHER = r'''
import runpy, sys
sys.path.insert(0, %(tree)r)
from pinball_decryptor.core import usb_sticks

class Shown(usb_sticks.Stick):
    @property
    def label(self):
        return "E:  UPDATES (30.9 GB, FAT32)"
usb_sticks.list_sticks = lambda: [Shown(%(stick)r, "UPDATES", 30900000000, "FAT32")]
sys.argv = ["host"] + sys.argv[1:]
runpy.run_module("pinball_decryptor.webui.host", run_name="__main__", alter_sys=True)
'''


def main():
    out, prefix = os.path.abspath(sys.argv[1]), sys.argv[2]
    original, proj, made = (os.path.abspath(a) for a in sys.argv[3:6])
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2511_")
    stick, build = os.path.join(scratch, "usb"), os.path.join(scratch, "Metallica build")
    os.makedirs(stick)
    os.makedirs(build)
    launcher = os.path.join(scratch, "launch2511.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": webui_shot.REPO if hasattr(webui_shot, "REPO")
                            else os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "stick": stick})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "getting_started_at_launch": False}, f)
    webui_shot_env = {"PYTHONPATH": site.getusersitepackages(),
                      "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")}
    _proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher],
                                         extra_env=webui_shot_env)
    checks = []

    def check(name, ok, got=""):
        checks.append(bool(ok))
        print("PASS" if ok else "FAIL", name, got)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1300, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            webui_shot.api(url, "ui.set_era", "sam")
            webui_shot.api(url, "ui.set", "extract", "input", original)
            webui_shot.api(url, "ui.set", "extract", "output", proj)
            webui_shot.api(url, "ui.set", "write", "output", build)
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(3)
            built = webui_shot.state(url)["write"]["build_path"]
            print("build path", built)
            shutil.copyfile(made, built)
            webui_shot.api(url, "ui.select_tab", "extract")
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(6)
            tip = page.locator("button.sx-hint-x")
            if tip.count():
                tip.first.click()
                page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(out, prefix + "_write-usb.png"))
            button = page.locator("button", has_text="Copy to USB stick")
            print("button on the page:", button.count())
            if button.count():
                button.click()
                time.sleep(3)
                page.screenshot(path=os.path.join(out, prefix + "_usb-window.png"))
                page.locator(".modal button", has_text="Copy to stick").click()
                d = {}
                for _ in range(120):
                    time.sleep(0.5)
                    d = webui_shot.state(url)["write"]["usb_dlg"]
                    if d["phase"] in ("done", "failed"):
                        break
                time.sleep(0.7)
                page.screenshot(path=os.path.join(out, prefix + "_usb-copied.png"))
                there = os.path.join(stick, os.path.basename(original))
                check("copied under the original's name", os.path.isfile(there), os.listdir(stick))
                check("the same bytes", os.path.isfile(there) and filecmp.cmp(there, built, shallow=False))
                check("the window says so", d.get("phase") == "done", d.get("message"))
                print("CHECKS %d/%d" % (sum(checks), len(checks)))
    finally:
        webui_shot.stop_all()
        shutil.rmtree(scratch, ignore_errors=True)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
