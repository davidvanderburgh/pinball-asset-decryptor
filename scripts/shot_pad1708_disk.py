r"""PAD-1708 proof shots: Settings > Manage disk space, and the app as C: runs low.

    python scripts/shot_pad1708_disk.py <app tree> <out_dir> <prefix>

<app tree> is a checkout or a `git archive` export (main for "before", the ticket branch for "after").  WSL is
stood in with David's own numbers from the 2026-11-29 audit (C: at 3 GB free of 1,846 GB; the app's Linux 140 GB
holding 120 GB, the card store 354 GB holding 246 GB, the work disk 94 GB holding 68 GB).  Nothing runs in WSL.
Writes <prefix>disk_space.png (the window) and <prefix>low_drive.png (the app with the window closed).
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
import sys, tempfile
sys.path.insert(0, %(tree)r)
tempfile.tempdir = %(temp)r
GB = 10 ** 9
from pinball_decryptor.core import host_temp, wsl_disk
host_temp.usage = lambda: {"total": 1846 * GB, "used": 1843 * GB, "free": 3 * GB, "pct": 99, "drive": "C:"}
host_temp.scan = lambda: []
wsl_disk.available = lambda: (True, "")
wsl_disk.is_running = lambda: True
wsl_disk.usage = lambda: {"total": 196 * GB, "used": 120 * GB, "free": 67 * GB, "pct": 61}
wsl_disk.scan_staging = lambda: []
wsl_disk.scan_rigs = lambda: []
wsl_disk.vhdx_info = lambda: {"distro": "PAD-Runtime", "path": r"C:\x\ext4.vhdx", "size": 140 * GB,
                              "reclaimable": 20 * GB}
DISKS = [("distro", "PAD-Runtime", 140, 120), ("data", "", 94, 68), ("cards", "", 354, 246)]
if hasattr(wsl_disk, "disks_info"):
    wsl_disk.disks_info = lambda: [{"kind": k, "name": n, "drive": "C:", "size": s * GB, "used": u * GB,
                                    "back": (s - u) * GB} for k, n, s, u in DISKS]
try:
    from pinball_decryptor.core import disk_giveback
    if hasattr(disk_giveback, "low_drives"):
        disk_giveback.low_drives = lambda disk_list=None: [("C:", 3 * GB)]
except ImportError:
    pass
from pinball_decryptor.core import wsl_place
wsl_place.items = lambda: []
from pinball_decryptor.webui import shellx_disk, emu_cache
shellx_disk._probes_allowed = lambda: True
emu_cache.scan_emu_cache = lambda: ([], None)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def main():
    tree, out_dir, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = os.path.join(r"C:\tmp\PAD-1708", "shot_" + prefix.strip("_"))
    shutil.rmtree(scratch, ignore_errors=True)
    temp = os.path.join(scratch, "Temp")
    os.makedirs(temp)
    launcher = os.path.join(scratch, "launch1708.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "temp": temp})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "", "PAD_UI_NO_PREREQS": "",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0",
           "PAD_SPACE_STATE": os.path.join(scratch, "keeper.json")}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    print("tree", tree)
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1300, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            # the start-up disk check (badge, warning): its toast, then the
            # gear menu with the badge
            for _ in range(60):
                if page.locator(".toast").count():
                    break
                time.sleep(0.5)
            dots = (webui_shot.state(url).get("shell") or {}).get("gear_dots")
            print("gear_dots", dots, "toasts", page.locator(".toast").count())
            time.sleep(0.5)
            shot = os.path.join(out_dir, prefix + "low_drive.png")
            page.screenshot(path=shot)
            print("shot", shot)
            page.get_by_label("Settings").first.click()
            time.sleep(1)
            shot = os.path.join(out_dir, prefix + "gear_menu.png")
            page.screenshot(path=shot)
            print("shot", shot)
            page.keyboard.press("Escape")
            page.set_viewport_size({"width": 1300, "height": 1400})
            webui_shot.api(url, "ui.settings_action", "disk_space")
            for _ in range(60):
                d = (webui_shot.state(url).get("shellx") or {}).get("disk") or {}
                if d and not d.get("busy") and d.get("status"):
                    break
                time.sleep(0.5)
            time.sleep(1.5)
            shot = os.path.join(out_dir, prefix + "disk_space.png")
            page.locator(".modal").last.screenshot(path=shot)
            print("shot", shot)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
