"""PAD-2301 proof shots: the end of an Extract, a Build and a Flash.

    python scripts/shot_pad2301.py <out-dir> <prefix> [--at SECONDS] [--theme light] [--only extract,build,flash]

writes <out-dir>/<prefix>_extract.png, _build.png and _flash.png.  The app runs
from THIS tree on a scratch settings folder and a scratch project, and each shot
calls the app's own end-of-run handler (App._on_done) as that run does, so no
card is read and no drive is touched.  --at is how long after the finish the
picture is taken: 0.4 catches the dots half way, 1.6 (the default) the message.
"""

import argparse
import json
import os
import shutil
import site
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import os, sys, threading, time
sys.path.insert(0, %(repo)r)
import pinball_decryptor.app as app_mod
from pinball_decryptor.webui import host
GO = %(go)r
WORDS = {"extract": "Extracted 4,812 files to Godzilla.",
         "build": "Card image built: godzilla_le-modified.raw (7.4 GB).",
         "flash": "Card written and checked: 7.4 GB to the SD card."}
_init = app_mod.App.__init__
def init(self, *a, **k):
    _init(self, *a, **k)
    self.window.note_card_written = lambda: None
    def finish(kind):
        mode = "extract" if kind == "extract" else "write"
        self._active_mode = mode
        self._cancel_requested = False
        self._flash_run_active = kind == "flash"
        self.window.set_running(True, mode=mode)
        self.window._start_time = time.time() - 754
        self._on_done(True, WORDS[kind])
    def watch():
        while True:
            if os.path.isfile(GO):
                kind = open(GO).read().strip()
                os.remove(GO)
                self.root.after(0, lambda: finish(kind))
            time.sleep(0.02)
    threading.Thread(target=watch, daemon=True).start()
app_mod.App.__init__ = init
sys.exit(host.main(sys.argv[1:]))
'''


def make_settings(scratch, theme):
    project = os.path.join(scratch, "Godzilla")
    os.makedirs(project)
    name = "godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
    card = os.path.join(scratch, name)
    open(card, "wb").close()
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": name, "card_version": "1.16.0"}, f)
    path = os.path.join(scratch, "settings_in.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "getting_started_at_launch": False, "theme": theme,
                   "last_manufacturer": "stern", "manufacturers": {"stern": {
                       "extract_input": card, "extract_output": project,
                       "write_assets": project, "write_upd": card}}}, f)
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out_dir")
    ap.add_argument("prefix")
    ap.add_argument("--at", type=float, default=1.6)
    ap.add_argument("--theme", default="dark")
    ap.add_argument("--only", default="extract,build,flash")
    ap.add_argument("--width", type=int, default=1440)
    a = ap.parse_args()
    out_dir = os.path.abspath(a.out_dir)
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2301-")
    go = os.path.join(scratch, "go.txt")
    host = os.path.join(scratch, "host.py")
    with open(host, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "go": go})
    proc, url = webui_shot.start_server(
        make_settings(scratch, a.theme), scratch, app_cmd=[sys.executable, host],
        extra_env={"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1",
                   "PAD_TITLE_CACHE": os.path.join(scratch, "titles"),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": a.width, "height": 900})
            page.add_init_script("localStorage.setItem('pad.hint.mymachines', '1')")
            page.on("pageerror", lambda e: print("PAGE ERROR", e, flush=True))
            webui_shot.api(url, "ui.pick_manufacturer", "stern")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            for kind in a.only.split(","):
                webui_shot.api(url, "ui.select_tab", "extract" if kind == "extract" else "write")
                time.sleep(2.5)
                with open(go + ".tmp", "w") as f:
                    f.write(kind)
                os.replace(go + ".tmp", go)
                if kind == "extract":
                    page.wait_for_function("document.querySelector('.statusbar .status, .statusbar .dmd')"
                                           " && /Completed/.test(document.querySelector('.statusbar').innerHTML)",
                                           timeout=20000)
                else:
                    page.wait_for_selector(".modal", timeout=20000)
                time.sleep(a.at)
                page.screenshot(path=os.path.join(out_dir, "%s_%s.png" % (a.prefix, kind)))
                print("shot", kind, flush=True)
                if kind != "extract":
                    page.keyboard.press("Enter")
                    time.sleep(0.6)
            browser.close()
    finally:
        proc.terminate()
        time.sleep(1)
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    main()
