r"""PAD-1943 proof shots: the Key Server tab's "Set up a JJP machine" card.

    python scripts/shot_pad1943.py <app tree> <out_dir> <prefix>

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").  One USB
stick is plugged in, as far as the app can tell: a scratch folder shown as "E:  JJP KEYS (7.8 GB, FAT32)".

Writes <prefix>key_server.png (the tab, scrolled to the card).  Where the card has the stick picker, it also
presses Write the setup stick and checks the hot fix and its text file land on the stick (PASS/FAIL lines).
"""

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
try:
    from pinball_decryptor.core import usb_sticks

    class Shown(usb_sticks.Stick):
        @property
        def label(self):
            return "E:  JJP KEYS (7.8 GB, FAT32)"
    usb_sticks.list_sticks = lambda: [Shown(%(stick)r, "JJP KEYS", 7800000000, "FAT32")]
    from pinball_decryptor.plugins.jjp import keysetup     # the scratch settings have no PAD key of their own
    keysetup._public_keys = lambda: ("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIPadShotKeyPadShotKeyPadShotKeyPadShot00 "
                                     "pad@shot")
except ImportError:
    pass                                    # before PAD-1943: a folder is picked
sys.argv = ["host"] + sys.argv[1:]
runpy.run_module("pinball_decryptor.webui.host", run_name="__main__", alter_sys=True)
'''


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1943", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    stick = os.path.join(scratch, "usb")
    os.makedirs(stick)
    launcher = os.path.join(scratch, "launch1943.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "stick": stick})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "getting_started_at_launch": False}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher])
    checks = []

    def check(name, ok, got=""):
        checks.append(bool(ok))
        print("PASS" if ok else "FAIL", name, got)

    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 1150})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "jjp")
            webui_shot.api(url, "ui.select_tab", "key_server")
            time.sleep(3.0)
            card = page.locator(".card", has_text="Set up a JJP machine").first
            card.scroll_into_view_if_needed()
            time.sleep(0.5)
            path = os.path.join(out_dir, prefix + "key_server.png")
            page.screenshot(path=path)
            print("shot", path)
            write = page.locator("button", has_text="Write the setup stick")
            if write.count():
                text = card.inner_text()
                check("the card names the stick", "JJP KEYS" in page.locator("select").last.inner_text())
                check("the card shows the steps", "Plus, Minus, Plus, Minus" in text and "Afterwards" in text,
                      text.replace("\n", " | ")[:200])
                write.click()
                time.sleep(3.0)
                msg = webui_shot.state(url)["key_server"]["msg"]
                check("the stick is written", os.path.isfile(os.path.join(stick, "hotfix", "runme.sh"))
                      and os.path.isfile(os.path.join(stick, "PADSETUP_README.txt")), msg)
                check("the message says where", "Written to E:  JJP KEYS" in msg, msg)
                page.screenshot(path=os.path.join(scratch, "written.png"))
            print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
