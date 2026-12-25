"""PAD-2457 screenshots: the Flash dialog of the three makers whose cards and sticks the quick check covers.

    python scripts/shot_pad2457.py <tag> <outdir> [tree]

Serves *tree* (default: this checkout) headless from a scratch settings folder with one made-up 16 GB card in the
drive list, and nothing is ever written: the dialog is opened, shot and closed."""
import json
import os
import shutil
import site
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %r)
from pinball_decryptor.core import drives
drives.list_physical_drives = lambda *a, **k: [drives.PhysicalDrive(
    "\\\\.\\PHYSICALDRIVE9", "Generic STORAGE DEVICE", 15931539456, "USB")]
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tag, out = sys.argv[1], os.path.abspath(sys.argv[2])
    tree = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.dirname(HERE)
    scratch = os.path.join(r"C:\tmp\PAD-2457\shots", tag)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(os.path.join(scratch, "tmp"))
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % tree)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "donations": {"prompted": True}, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": os.path.join(scratch, "tmp"),
           "TMP": os.path.join(scratch, "tmp"), "PAD_UI_NO_PREREQS": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = webui_shot.api, webui_shot.state
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1100, "height": 860})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for key, name in (("stern", "godzilla_le-1_17_0.my-build.raw"), ("cgc", "MMr_my-build.img"),
                              ("jjp", "wonka_my-build.iso")):
                image = os.path.join(scratch, name)
                open(image, "wb").write(b"\0" * 4096)
                api(url, "ui.pick_manufacturer", key)
                api(url, "ui.select_tab", "write")
                time.sleep(3)
                threading.Thread(target=lambda: api(url, "write.primary"), daemon=True).start()
                dlg, t0 = None, time.time()
                while not dlg and time.time() - t0 < 20:
                    dlg = state(url).get("write", {}).get("flash_dlg")
                    time.sleep(0.3)
                if not dlg:
                    print(key, "no dialog", [(m.get("title"), m.get("message")) for m in
                                             (state(url).get("modals") or {}).get("open") or []])
                    page.screenshot(path=os.path.join(scratch, key + "-nodialog.png"))
                    continue
                for k, v in (("build", False), ("write", True), ("image_path", image), ("drive", 0)):
                    api(url, "write.flash_set", k, v)
                time.sleep(1)
                if len(sys.argv) > 4:
                    api(url, "write.flash_set", sys.argv[4], True)
                    time.sleep(1)
                page.screenshot(path=os.path.join(out, "%s_%s-flash-dialog.png" % (tag, key)))
                print(key, "shot")
                api(url, "write.flash_close")
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
