r"""PAD-2787 proof shots: the Key Server tab's "Where does the key stay?" choice.

    python scripts/shot_pad2787.py <app tree> <out_dir> <prefix>

One USB stick is plugged in as far as the app can tell (a scratch folder).  Writes <prefix>key_server.png (the
card), and where the choice exists also <prefix>key_server-in-the-machine.png and <prefix>emulate-from-machine.png
after pressing its buttons, with PASS/FAIL lines for what they did.
"""

import json
import os
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402
from shot_pad1943 import LAUNCHER  # noqa: E402


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-2787", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    stick = os.path.join(scratch, "usb")
    os.makedirs(stick)
    launcher = os.path.join(scratch, "launch.py")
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
            page = browser.new_page(viewport={"width": 1300, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.pick_manufacturer", "jjp")
            webui_shot.api(url, "ui.select_tab", "key_server")
            time.sleep(3.0)
            tour = page.locator("button", has_text="Got it")
            if tour.count():
                tour.first.click()

            def shot(name):
                time.sleep(0.6)
                path = os.path.join(out_dir, prefix + name + ".png")
                page.screenshot(path=path)
                print("shot", path)

            def bottom():
                page.locator(".card", has_text="Set up a JJP machine").first.evaluate(
                    "e => e.scrollIntoView({block: 'end'})")

            bottom()
            shot("key_server")
            choice = page.locator("button[role=radio]", has_text="In the machine")
            if choice.count():
                page.locator("input[placeholder='Machine address']").fill("192.168.4.77")
                choice.click()
                time.sleep(1.0)
                bottom()
                shot("key_server-in-the-machine")
                page.locator("button", has_text="Write the setup stick").click()
                time.sleep(3.0)
                msg = webui_shot.state(url)["key_server"]["msg"]
                check("the lend stick is written", os.path.isfile(os.path.join(
                    stick, "hotfix", "keyshare", "padkeyshare", "padkeyshare.py")), msg)
                check("with remote access", os.path.isfile(os.path.join(stick, "hotfix", "remote", "dropbear")))
                page.locator("button", has_text="in Emulate").click()
                time.sleep(2.0)
                st = webui_shot.state(url)
                e = st["emulate_jjp"]
                check("Emulate borrows from the machine", (st["shell"]["tab"], e["key_where"], e["key_server"],
                      e["key_busid"]) == ("emulate_jjp", "usbip", "192.168.4.77", ""), e["key_msg"])
                shot("emulate-from-machine")
            print("CHECKS %d/%d" % (sum(checks), len(checks)))
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
