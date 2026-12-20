"""PAD-2216 proof shots: the Emulate tab for JJP with the Security key card.

    python scripts/shot_pad2216.py <out-dir> <name>

writes <out-dir>/<name>.png.  STAGED, nothing touches WSL or the network:
the key is in this PC, the Game ISO is Godfather, and David's JJP image
folder is the image library.  When the tab has "Find the key's game"
(after PAD-2216) the shot presses it, with a staged rig in which the key
opens Wonka and refuses every other title.
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

IMAGES = r"C:\Users\david\Documents\development\pinball-asset-decryptor\images\JJP"

HOST = r'''
import os, sys, threading, time
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui.tabs import emulate_jjp as ej
from pinball_decryptor.webui import host
GF = os.path.join(%(images)r, "Godfather-v02.03.iso")
ej.EmulateJJPTab._auto_attach = lambda self: None
ej.EmulateJJPTab._refuse_off = lambda self: False
ej.EmulateJJPTab._attach_dongle = lambda self, elevate=True: True
def probe(self, iso, title):
    time.sleep(0.3)
    if "wonka" in os.path.basename(iso).lower():
        return "accepted", ""
    return "refused", ""
ej.EmulateJJPTab._probe_image = probe
_orig = ej.EmulateJJPTab.on_show
def on_show(self, *a, **k):
    r = _orig(self, *a, **k)
    if not getattr(self, "_shot_done", False):
        self._shot_done = True
        self.jjp_emulate_iso_var.set(GF)
        self._info = dict(self._info or {}, dongle_present="1", wsl="1",
                          image_mounted="1")
        self._repaint_key()
        if hasattr(self, "find_key_game"):
            def go():
                time.sleep(2)
                self._log("(shot) Find the key's game pressed")
                self.find_key_game()
            threading.Thread(target=go, daemon=True).start()
    return r
ej.EmulateJJPTab.on_show = on_show
sys.exit(host.main(sys.argv[1:]))
'''


def main():
    out_dir, name = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad2216-")
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "images": IMAGES})
    settings = os.path.join(scratch, "settings.json")
    gf = os.path.join(IMAGES, "Godfather-v02.03.iso")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "jjp_remote_key": {"where": "local", "server": "",
                                      "busid": ""},
                   "path_history": {"jjp": {"jjp_emulate_iso": [gf]}}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, hostpy],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""),
                                                  "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.select_tab", "emulate_jjp")
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(14)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
