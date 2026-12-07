"""PAD-1960 proof shot: Start on the JJP Emulate tab with the key set to be
on another PC but no key server typed.

    python scripts/shot_pad1960.py <out-dir> <name>

writes <out-dir>/<name>.png.  The settings say "key on another PC" with the
server and bus ID empty.  The first showing of the tab runs Start's key step
(_attach_dongle) once; the key check in WSL is stubbed to "a key is there",
as it was on David's PC with the GnR key plugged in.  Before PAD-1960 the
step takes that key ("already present in WSL"); after it, Start refuses and
the headline says the key server is not filled in.
"""

import json
import os
import sys
import tempfile
import time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import webui_shot  # noqa: E402

HOST = r'''
import sys, threading
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui.tabs import emulate_jjp as ej
from pinball_decryptor.webui import host
ej.EmulateJJPTab._key_visible_in_wsl = lambda self: True
ej.EmulateJJPTab._auto_attach = lambda self: None
_orig = ej.EmulateJJPTab.on_show
def on_show(self, *a, **k):
    r = _orig(self, *a, **k)
    if not getattr(self, "_pad1960_done", False):
        self._pad1960_done = True
        def go():
            ok = self._attach_dongle()
            self._log("(shot) Start's key step returned %%s" %% ok)
        threading.Thread(target=go, daemon=True).start()
    return r
ej.EmulateJJPTab.on_show = on_show
sys.exit(host.main(sys.argv[1:]))
'''


def main():
    out_dir, name = os.path.abspath(sys.argv[1]), sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1960-")
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "jjp_remote_key": {"where": "usbip", "server": "",
                                      "busid": ""}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, hostpy],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PAD_UI_NO_RIG": "1",
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.select_tab", "emulate_jjp")
        time.sleep(6)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(3)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
