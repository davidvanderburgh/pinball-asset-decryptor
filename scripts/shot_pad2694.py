"""PAD-2694 screenshots: a JJP install stick made on the Write tab, with its administrator prompt answered or not.

    python scripts/shot_pad2694.py <tag> <outdir> [tree]

Serves *tree* (default: this checkout) headless from a scratch settings folder and runs the real dialog and stick
maker.  The stick is a folder with a drive letter and the administrator prompt is played by the launcher: no prompt
is ever raised and no drive is touched."""
import json
import os
import shutil
import site
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

WORK = r"C:\tmp\PAD-2694\shots"

LAUNCHER = r'''
import os, sys, time
sys.path.insert(0, %(tree)r)
from pinball_decryptor.core import drives
drives.list_physical_drives = lambda *a, **k: [drives.PhysicalDrive(
    "\\\\.\\PHYSICALDRIVE9", "Generic STORAGE DEVICE", 15931539456, "USB")]
from pinball_decryptor.plugins.jjp import usbstick
STICK, ISO, ANSWERED = %(stick)r, %(iso)r, %(answered)r
CLOSED = ("Start-Process : This command cannot be run due to the error: "
          "The operation was canceled by the user.")
steps = []

def elevated(script, timeout=300):
    steps.append(1)
    time.sleep(1.5)
    # unanswered: the prompt that waits for someone who has walked away
    late = "Clear-Disk" not in script or "syslinux" in script
    if late and not ANSWERED:
        return 1, getattr(usbstick, "_UAC_WHY", "") and usbstick._UAC_DECLINED or CLOSED
    if "syslinux" in script:
        os.makedirs(os.path.join(STICK, "syslinux"), exist_ok=True)
        for name in ("ldlinux.sys", "ldlinux.c32"):
            open(os.path.join(STICK, "syslinux", name), "wb").write(b"x")
    return 0, "LETTER=%(letter)s\nSYSLINUX_RC=0"

def ps(script, timeout=180):
    if "IsActive" in script:
        return 0, str(os.path.exists(os.path.join(STICK, "syslinux", "ldlinux.sys")))
    if "Eject" in script:
        return 0, "EJECTED=1"
    return 0, ""

usbstick._ps_elevated, usbstick._ps = elevated, ps
usbstick.is_admin = lambda: False
usbstick.mount_iso_windows = lambda iso, log: (ISO, lambda: None)
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def shoot(tag, out, tree, name, answered, letter):
    scratch = os.path.join(WORK, tag + "-" + name)
    shutil.rmtree(scratch, ignore_errors=True)
    stick, iso = os.path.join(scratch, "stick"), os.path.join(scratch, "iso")
    for d in (os.path.join(scratch, "tmp"), stick):
        os.makedirs(d)
    for rel, size in (("syslinux/syslinux.cfg", 900), ("syslinux/ldlinux.c32", 116552), ("live/vmlinuz", 8 << 20),
                      ("utils/win64/syslinux64.exe", 245760), ("home/partimag/img/sda3.aa", 300 << 20)):
        path = os.path.join(iso, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"\1" * size)
    image = os.path.join(scratch, "GunsNRoses-v03.03-modified.iso")
    with open(image, "wb") as f:
        f.write(b"\0" * 4096)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "stick": stick, "iso": iso, "answered": answered, "letter": letter})
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "donations": {"prompted": True}, "last_manufacturer": "jjp"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": os.path.join(scratch, "tmp"),
           "TMP": os.path.join(scratch, "tmp"), "PAD_UI_NO_PREREQS": "1", "PAD_AUDIO": "0"}
    subprocess.run(["subst", letter + ":", stick], check=True)
    proc = None
    try:
        proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
        api, state = webui_shot.api, webui_shot.state
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1280, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api(url, "ui.pick_manufacturer", "jjp")
            api(url, "ui.select_tab", "write")
            time.sleep(3)
            threading.Thread(target=lambda: api(url, "write.primary"), daemon=True).start()
            t0 = time.time()
            while not state(url).get("write", {}).get("flash_dlg") and time.time() - t0 < 20:
                time.sleep(0.3)
            for k, v in (("build", False), ("write", True), ("image_path", image), ("drive", 0)):
                api(url, "write.flash_set", k, v)
            time.sleep(1)
            threading.Thread(target=lambda: api(url, "write.flash_start"), daemon=True).start()
            t0, ended = time.time(), False
            while not ended and time.time() - t0 < 40:
                time.sleep(0.4)
                for m in (state(url).get("modals") or {}).get("open") or []:
                    if len(m.get("buttons") or []) > 1:      # "nothing modified", then "erase the stick"
                        page.locator(".modal button, [role=dialog] button").filter(
                            has_text=m["buttons"][0]["label"]).last.click()
                        time.sleep(0.6)
                    else:
                        print(name, "|", m.get("title"), "|", m.get("message"))
                        ended = True
            time.sleep(1)
            if answered:                    # the log says how many prompts there were, and when
                page.get_by_role("button", name="OK", exact=True).last.click()
                page.get_by_text("Preparing a JJP install stick").last.evaluate(
                    "e => e.scrollIntoView({block: 'start'})")
                time.sleep(0.5)
            page.screenshot(path=os.path.join(out, "%s_%s.png" % (tag, name)))
    finally:
        if proc:
            proc.kill()
        subprocess.run(["subst", letter + ":", "/d"])


def main():
    tag, out = sys.argv[1], os.path.abspath(sys.argv[2])
    tree = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.dirname(HERE)
    # side by side, each with a drive letter of its own
    free = [c for c in "QRSTUVW" if not os.path.exists(c + ":\\")]
    if tag == "before":
        free.reverse()
    jobs = [threading.Thread(target=shoot, args=(tag, out, tree, name, answered, letter)) for (name, answered), letter
            in zip((("stick-prompt-unanswered", False), ("stick-ready", True)), free)]
    for j in jobs:
        j.start()
    for j in jobs:
        j.join()


if __name__ == "__main__":
    main()
