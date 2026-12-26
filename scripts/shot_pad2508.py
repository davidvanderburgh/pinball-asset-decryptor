"""PAD-2508 proof shots: Full frame on a Spike 3 project, and a multi-boot image with custom modes.

    python scripts/shot_pad2508.py <repo> <out-dir> <before|after> video <project> <clip>
    python scripts/shot_pad2508.py <repo> <out-dir> <before|after> modes <Spike 3 .raw> [<.raw> ...]

``repo`` is the tree the server runs from, so the same script takes both shots.  ``video`` writes
<prefix>_video-<title>.png with the clip selected.  ``modes`` adds the cards to the Multi-boot tab,
waits for its real size check to read them, and writes <prefix>_multiboot-modes.png.
"""

import json
import os
import shutil
import site
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import webui_shot  # noqa: E402

HOST = r'''
import json, sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import multiboot_panel as mp
from pinball_decryptor.webui.tabs import multiboot as mbtab
from pinball_decryptor.webui import host
IMAGES = %(images)r
mbtab.multiboot_platform = lambda mfr: "s3"
_orig = mp.WebMultibootPanel.on_shown
def on_shown(self, *a, **k):
    if not getattr(self, "_pad2508_done", False):
        self._pad2508_done = True
        self.set_platform("s3")
        self._auto_plan = bool(IMAGES)          # a capture leaves the size check off; this one is about it
        for p in IMAGES:
            self.add_image(p)
        self._refresh_tree(select=len(self._rows) - 1)
    return _orig(self, *a, **k)
mp.WebMultibootPanel.on_shown = on_shown
sys.exit(host.main(sys.argv[1:]))
'''


def until(check, seconds):
    end = time.time() + seconds
    while time.time() < end:
        try:
            got = check()
        except OSError:             # a big project is still opening
            got = None
        if got:
            return got
        time.sleep(0.5)
    return None


def video(url, page, out, prefix, project, clip):
    t = threading.Thread(target=lambda: webui_shot.api(url, "ui.call_back", "on_open_recent_project", project),
                         daemon=True)
    t.start()
    t.join(60)
    webui_shot.api(url, "ui.select_tab", "video")

    def row():
        for r in webui_shot.state(url).get("video", {}).get("rows") or []:
            if clip in r["name"]:
                return r
    print("row", until(row, 60), flush=True)
    t0 = time.time()
    until(lambda: ((webui_shot.state(url).get("video") or {}).get("modes") or {}).get("ready"), 45)
    print("mode reading took %.0f s more" % (time.time() - t0), flush=True)
    time.sleep(5)                   # the clip sizes are measured after the list is up
    webui_shot.api(url, "ui.set", "video", "search", clip)
    time.sleep(3)
    page.get_by_text(clip + ".mp4").first.click(timeout=10000)
    time.sleep(3)
    page.screenshot(path=os.path.join(out, prefix + "_video-fallout.png"))


def modes(url, page, out, prefix):
    webui_shot.api(url, "ui.select_tab", "multiboot")

    def read():
        s = webui_shot.state(url).get("multiboot") or {}
        if (s.get("size") or {}).get("known"):
            return [(r.get("title"), r.get("scores"), r.get("modes")) for r in s["rows"]], s["size"].get("detail")
    time.sleep(4)
    print("rows", until(read, 60))
    page.wait_for_timeout(2000)
    page.screenshot(path=os.path.join(out, prefix + "_multiboot-modes.png"))


def main():
    repo, out, prefix, what = sys.argv[1:5]
    rest = [os.path.abspath(a) if os.path.exists(a) else a for a in sys.argv[5:]]
    repo, out = os.path.abspath(repo), os.path.abspath(out)
    scratch = tempfile.mkdtemp(prefix="pad2508-")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": repo, "images": rest if what == "modes" else []})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern"}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, host], extra_env={
        "PAD_UI_NO_RIG": "0" if what == "modes" else "1",       # the size check is the card tool itself
        "PYTHONPATH": site.getusersitepackages(), "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
        "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome")
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            if what == "video":
                webui_shot.api(url, "ui.set_era", "spike3")
            wide = what == "video"
            page = browser.new_page(viewport={"width": 1720 if wide else 1440, "height": 1300 if wide else 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            got = page.get_by_text("Got it", exact=True)
            if got.count():
                got.first.click()
            if what == "video":
                video(url, page, out, prefix, *rest)
            else:
                modes(url, page, out, prefix)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
