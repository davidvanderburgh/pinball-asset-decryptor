"""PAD-2605 screenshots: "Test this card" in the Flash dialog, and a GIF of a test running.

    python scripts/shot_pad2605.py <good|fake|slow> <outdir>

The real dialog and the real test run against a card that exists only in memory (every raw-disk call is replaced, so no
drive of this computer can be touched).  One card per run, so several can run at once."""
import io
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

LAUNCHER = r'''
import contextlib, sys, time
sys.path.insert(0, %(tree)r)
from pinball_decryptor.core import drives, elevated_flash, rawdevice as rd
CLAIMED, REAL, RATE = %(card)r
drives.list_physical_drives = lambda *a, **k: [drives.PhysicalDrive(
    "\\\\.\\PHYSICALDRIVE99", "Generic STORAGE DEVICE", CLAIMED, "USB")]
PAGE, store = 4096, {}


class Card:
    def __init__(self, path, writable):
        self.pos = 0

    def seek(self, pos):
        self.pos = pos

    def read(self, n):
        time.sleep(n / (RATE * 1.4))
        out = b"".join(store.get(p %% REAL, bytes(PAGE)) for p in range(self.pos // PAGE * PAGE, self.pos + n, PAGE))
        self.pos += n
        return out[:n]

    def write(self, data):
        time.sleep(len(data) / RATE)
        data = bytes(data)
        for i in range(0, len(data), PAGE):
            store[(self.pos + i) %% REAL] = data[i:i + PAGE]
        self.pos += len(data)
        return len(data)

    def size(self):
        return CLAIMED

    def fsync(self):
        pass

    def fileno(self):
        return -1

    def close(self):
        pass


rd._open_backend = Card
rd.device_size = lambda p: CLAIMED
rd.system_disk_refusal = lambda p: ""
rd._disk_offline_for_write = rd._locked_volumes = lambda *a, **k: contextlib.nullcontext()
rd._card_record_path = lambda: %(scratch)r + "/records.json"
elevated_flash.is_admin = lambda: True
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''
IMAGE = 15_634_268_160
CARDS = {"good": (31914983424, 31914983424, 62e6), "fake": (128043712512, 7861174272, 90e6),
         "slow": (15931539456, 15931539456, 6.2e6)}


def _gif(page, box, api, url, done, path):
    from PIL import Image
    frames, stamps = [], []
    while not done():
        stamps.append(time.time())
        frames.append(Image.open(io.BytesIO(page.screenshot(clip=box))).convert("RGB"))
        time.sleep(0.05)
    time.sleep(0.4)
    stamps.append(time.time())
    frames.append(Image.open(io.BytesIO(page.screenshot(clip=box))).convert("RGB"))
    ms = [max(20, int((b - a) * 100) * 10) for a, b in zip(stamps, stamps[1:])] + [2500]
    pal = frames[len(frames) // 2].quantize(128)
    frames = [f.quantize(palette=pal, dither=0) for f in frames]
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=ms, loop=0, optimize=True)
    print("gif", len(frames), "frames", sum(ms) / 1000, "s", os.path.getsize(path) // 1024, "KB")


def main():
    kind, out = sys.argv[1], os.path.abspath(sys.argv[2])
    scratch = os.path.join(r"C:\tmp\PAD-2605\shots", kind)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(os.path.join(scratch, "tmp"))
    os.makedirs(out, exist_ok=True)
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": os.path.dirname(HERE), "card": CARDS[kind], "scratch": scratch.replace("\\", "/")})
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "donations": {"prompted": True}, "last_manufacturer": "stern"}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": os.path.join(scratch, "tmp"),
           "TMP": os.path.join(scratch, "tmp"), "PAD_UI_NO_PREREQS": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    api, state = webui_shot.api, webui_shot.state

    def dlg():
        return state(url).get("write", {}).get("flash_dlg") or {}
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            page = p.chromium.launch(channel="msedge").new_page(viewport={"width": 1100, "height": 900})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            image = os.path.join(scratch, "godzilla_le-1_17_0.my-build.raw")
            open(image, "wb").close()
            subprocess.run(["fsutil", "sparse", "setflag", image], check=True)
            with open(image, "r+b") as f:
                f.truncate(IMAGE)  # sparse: takes no room
            api(url, "ui.select_tab", "write")
            time.sleep(3)
            threading.Thread(target=lambda: api(url, "write.primary"), daemon=True).start()
            t0 = time.time()
            while not dlg().get("drives") and time.time() - t0 < 20:
                time.sleep(0.3)
            for k, v in (("build", False), ("write", True), ("image_path", image), ("drive", 0)):
                api(url, "write.flash_set", k, v)
            time.sleep(1)

            def shot(name):
                page.screenshot(path=os.path.join(out, "after_%s.png" % name))
            if kind == "good":
                shot("flash-dialog")
            page.get_by_role("button", name="Test this card").click()
            page.get_by_text("Testing erases everything").wait_for(timeout=10000)
            time.sleep(0.5)
            if kind == "good":
                shot("flash-test-confirm")
            page.get_by_role("button", name="Yes").click()
            t0 = time.time()
            while not dlg()["test"]["running"] and time.time() - t0 < 10:
                time.sleep(0.05)
            if kind == "good":
                b = page.locator(".wr-flash").bounding_box()
                box = {"x": b["x"], "y": b["y"] - 40, "width": b["width"], "height": b["height"] + 80}
                _gif(page, box, api, url, lambda: not dlg()["test"]["running"],
                     os.path.join(out, "after_flash-test-motion.gif"))
            while dlg()["test"]["running"]:
                time.sleep(0.3)
            time.sleep(0.6)
            shot("flash-test-" + kind)
            print(kind, dlg()["test"]["text"])
    finally:
        proc.kill()


if __name__ == "__main__":
    main()
