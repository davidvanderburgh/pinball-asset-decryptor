"""PAD-2113 proof shots: a JJP multi-boot build that runs out of disk.

    python scripts/shot_pad2113.py <out-dir> <before|after> <JJP .iso> <JJP .iso>

writes <out-dir>/<before|after>_multiboot_build_failed.png: the Multi-boot tab on JJP with
the two ISOs, and the status line a failed Build leaves, through the tab's own
failure_why + _error.  "before" feeds it the tool output from the reporter's log (the run
died half way: "partclone.ext4 ... failed (rc=1)"); "after" feeds it what the fixed tool
prints for the same Mac (8.7 GB free), before it writes a byte.  The server runs from
THIS tree against a scratch settings folder (the shot_pad2088.py rig).
"""
import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

TOOL_OUTPUT = {
    "before": (
        "[card] copying the cached root /var/tmp/jjp_Sonic-v00.970-modified/sda3.raw -> "
        "/var/tmp/pad_jjpmulti_work/sda3.raw\n"
        "[card] staged 13 file(s) into sda3.raw (e2fsck rc 0)\n"
        "split: /var/tmp/pad_jjpmulti_work/chunks/sda3.ext4-ptcl-img.gz.ae: Read-only file system\n"
        "[card] error: partclone.ext4 of /var/tmp/pad_jjpmulti_work/sda3.raw failed (rc=1)\n"
        "build: exit 2\n"),
    "after": (
        "[card] workdir /var/tmp/pad_jjpmulti_work\n"
        "[card] error: There isn't enough free space to build this multi-boot ISO. Docker keeps its "
        "work files on this Mac's startup disk, and together with the new ISO they need about 48.9 GB "
        "there. That drive has 8.7 GB free. Free up at least 40.2 GB on it, then try again.\n"
        "build: exit 2\n"),
}

HOST = r'''
import json, sys, threading
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import multiboot_panel as mp
from pinball_decryptor.webui import multiboot_core as mt
from pinball_decryptor.webui import host
SPEC = json.load(open(%(spec)r))
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    r = _orig(self, *a, **k)
    if not getattr(self, "_pad2113_done", False):
        self._pad2113_done = True
        self.set_platform("jjp")
        for p in SPEC["images"]:
            self.add_image(p)
        self._refresh_tree(select=0)
        def fail():
            why = mt.failure_why(SPEC["text"], SPEC["out"])
            self._error("%%s failed (exit %%d) - %%s" %% ("build", 2, why or "see the tool output."))
        threading.Timer(4.0, fail).start()
    return r
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''


def shoot(out_dir, which, images, wait):
    scratch = tempfile.mkdtemp(prefix="pad2113-")
    spec = os.path.join(scratch, "spec.json")
    with open(spec, "w", encoding="utf-8") as f:
        json.dump({"images": images, "text": TOOL_OUTPUT[which],
                   "out": "/Volumes/Mac SSD/sonichedgehogcode/multi/sonichedgehogcode.multi.iso"}, f)
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "spec": spec})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp"}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, host],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.select_tab", "multiboot")
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(wait)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
                time.sleep(1)
            page.wait_for_selector("text=failed (exit 2)", timeout=30000)
            time.sleep(1)
            out = os.path.join(out_dir, "%s_multiboot_build_failed.png" % which)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


def main():
    out_dir, which = os.path.abspath(sys.argv[1]), sys.argv[2]
    images = [os.path.abspath(p) for p in sys.argv[3:]]
    os.makedirs(out_dir, exist_ok=True)
    shoot(out_dir, which, images, float(os.environ.get("PAD2113_WAIT", "6")))


if __name__ == "__main__":
    main()
