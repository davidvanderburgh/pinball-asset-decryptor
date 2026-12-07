"""PAD-1960 proof shots: the key status follows Test, and the Key Server tab
shows the keys other PCs share.

    python scripts/shot_pad1960_keys.py <out-dir> <name> key_server|emulate_jjp

writes <out-dir>/<name>.png.  The settings borrow the key from 100.72.6.77
(chuwiwuwi on Tailscale).  STAGED: chuwiwuwi's key server is asked for its
keys and answers as an updated PAD's does (one key, The Godfather, free),
and the USB/IP probe says the key is offered; nothing goes on the network.

* key_server: the tab, scrolled whole.
* emulate_jjp: on the first showing the tab gets an old "Key not accepted"
  verdict (as after David's GnR run), then Test is pressed.  Before PAD-1960
  the headline keeps the old verdict; after it, Test's answer shows.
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
import sys, threading, time
sys.path.insert(0, %(repo)r)
from pinball_decryptor.keyserver import core as ks
from pinball_decryptor.plugins.jjp import remote_key as rk
from pinball_decryptor.webui.tabs import emulate_jjp as ej
from pinball_decryptor.webui import host
CHUWI = {"pad_keys": 1, "name": "chuwiwuwi", "port": 3240, "keys": [
    {"busid": "1-1", "game": "Godfather", "state": "free", "user": ""}]}
ks.ask_list = lambda h, **k: CHUWI if h == "100.72.6.77" else None
ks.discover = lambda **k: {}
rk.probe = lambda run, remote: "offered"
ej.EmulateJJPTab._auto_attach = lambda self: None
_orig = ej.EmulateJJPTab.on_show
def on_show(self, *a, **k):
    r = _orig(self, *a, **k)
    if not getattr(self, "_shot_done", False):
        self._shot_done = True
        def go():
            self._mark_key_failure(
                "Key not accepted", "The key is visible in WSL but the game "
                "could not open it.")
            time.sleep(2)
            self._log("(shot) Test pressed")
            self.test_key()
        threading.Thread(target=go, daemon=True).start()
    return r
ej.EmulateJJPTab.on_show = on_show
sys.exit(host.main(sys.argv[1:]))
'''


def main():
    out_dir, name, tab = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1960k-")
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "jjp_remote_key": {"where": "usbip",
                                      "server": "100.72.6.77",
                                      "busid": ""}}, f)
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
        webui_shot.api(url, "ui.select_tab", tab)
        time.sleep(4)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(14 if tab == "key_server" else 8)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out, full_page=True)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
