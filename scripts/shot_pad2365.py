r"""PAD-2365 proof shots: "Copy to USB stick" on the Write tab.

    python scripts/shot_pad2365.py <app tree> <out_dir> <prefix>

<app tree> is a checkout (or a `git archive` export of main, for "before").  A Labyrinth project with a finished build,
and one USB stick as far as the app can tell: a scratch folder shown as "E:  UPDATES (30.9 GB, FAT32)".

Writes <prefix>write-usb.png.  Where the button is there, it also opens the window, takes <prefix>usb-window.png, copies,
takes <prefix>usb-copied.png and checks the file on the stick (PASS/FAIL lines).
"""

import hashlib
import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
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


def md5(path):
    with open(path, "rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-2365", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    stick, proj, build = (os.path.join(scratch, d) for d in ("usb", "Labyrinth", "Labyrinth build"))
    for d in (stick, os.path.join(proj, "audio"), build):
        os.makedirs(d)
    original = os.path.join(scratch, "lab.fun")
    with open(original, "wb") as f:
        f.write(b"\x1f\x8b" + os.urandom(1 << 20))
    song = os.path.join(proj, "audio", "main_theme.wav")
    with open(song, "wb") as f:
        f.write(b"RIFF-original")
    with open(os.path.join(proj, ".checksums.md5"), "w", encoding="utf-8") as f:
        f.write("%s  audio/main_theme.wav\n" % md5(song))
    with open(song, "wb") as f:
        f.write(b"RIFF-changed")
    launcher = os.path.join(scratch, "launch2365.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "stick": stick})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "bof", "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher])
    checks = []

    def check(name, ok, got=""):
        checks.append(bool(ok))
        print("PASS" if ok else "FAIL", name, got)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 1000})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "bof")
            webui_shot.api(url, "ui.set", "extract", "input", original)
            webui_shot.api(url, "ui.set", "extract", "output", proj)
            webui_shot.api(url, "ui.set", "write", "output", build)
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(1.5)
            built = webui_shot.state(url)["write"]["build_path"]
            print("build path", built)
            with open(built, "wb") as f:
                for _ in range(300):
                    f.write(os.urandom(1 << 20))
            webui_shot.api(url, "ui.select_tab", "extract")
            webui_shot.api(url, "ui.select_tab", "write")
            time.sleep(4)
            tip = page.locator("button.sx-hint-x")
            if tip.count():
                tip.first.click()
                page.wait_for_timeout(400)
            page.screenshot(path=os.path.join(out_dir, prefix + "write-usb.png"))
            button = page.locator("button", has_text="Copy to USB stick")
            if button.count():
                button.click()
                time.sleep(3.5)
                page.screenshot(path=os.path.join(out_dir, prefix + "usb-window.png"))
                page.locator(".modal button", has_text="Copy to stick").click()
                for _ in range(120):
                    time.sleep(0.5)
                    d = webui_shot.state(url)["write"]["usb_dlg"]
                    if d["phase"] in ("done", "failed"):
                        break
                time.sleep(0.7)
                page.screenshot(path=os.path.join(out_dir, prefix + "usb-copied.png"))
                there = os.path.join(stick, "lab.fun")
                check("copied under the machine's name", os.path.isfile(there), os.listdir(stick))
                check("the same bytes", os.path.isfile(there) and md5(there) == md5(built))
                check("the window says so", d["phase"] == "done", d.get("message"))
                print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
