"""PAD-1965 proof shot: the JJP Emulate tab's Security key card while WSL is
asleep, with the key on another PC (the network).

    python scripts/shot_pad1965.py <out-dir> <name> <free|silent|used>

writes <out-dir>/<name>.png.  WSL is made to look asleep (every wsl.exe
command "would boot it"), so the status poll never reaches WSL, as on David's
PC on 2026-12-07.  The key server's directory is stubbed:

    free    answers: The Godfather on USB port 1-1, free (David's case)
    used    answers: The Godfather on 1-1, in use by another PC
    silent  does not answer the directory question (an older PAD, or a JJP
            machine with only usbipd); its USB/IP port does answer

Before PAD-1965 the card says "Looking for the key..." in every case.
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
import sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.core import wsl_up
from pinball_decryptor.keyserver import core as ks
from pinball_decryptor.webui import emulate_jjp_core as jjp
MODE = %(mode)r
wsl_up.cmd_would_boot = lambda *a, **k: True
from pinball_decryptor.webui import emulate_jjp_common as ejc
ejc.rig_off = lambda: False     # the shot server sets PAD_UI_NO_RIG
def _never(*a, **k):
    raise AssertionError("PAD-1965 shot: something asked WSL")
jjp.remote_run = _never
jjp.key_on_pc = lambda: False
def ask_list(host, port=ks.DIR_PORT, timeout=1.5):
    if MODE == "silent":
        return None
    key = {"busid": "1-1", "game": "godfather", "state": "free", "user": ""}
    if MODE == "used":
        key.update(state="used", user="The PC called ARCADE (192.168.1.40)")
    return {"pad_keys": 1, "name": "chuwiwuwi", "port": 3240, "keys": [key]}
ks.ask_list = ask_list
ks.usbip_answers = lambda *a, **k: True
from pinball_decryptor.webui import host
sys.exit(host.main(sys.argv[1:]))
'''


def main():
    out_dir, name, mode = os.path.abspath(sys.argv[1]), sys.argv[2], sys.argv[3]
    os.makedirs(out_dir, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1965-")
    hostpy = os.path.join(scratch, "host.py")
    with open(hostpy, "w", encoding="utf-8") as f:
        f.write(HOST % {"repo": REPO, "mode": mode})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "jjp",
                   "jjp_remote_key": {"where": "usbip",
                                      "server": "100.72.6.77",
                                      "busid": "1-1"}}, f)
    import site
    proc, url = webui_shot.start_server(
        settings, scratch, app_cmd=[sys.executable, hostpy],
        extra_env={"PYTHONPATH": site.getusersitepackages(),
                   "PYTHONUSERBASE": os.path.join(os.environ.get("APPDATA", ""), "Python")})
    print("repo", REPO, "url", url, flush=True)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "jjp")
        webui_shot.api(url, "ui.select_tab", "emulate_jjp")
        time.sleep(8)
        if os.environ.get("PAD_PWLIB"):
            sys.path.insert(0, os.environ["PAD_PWLIB"])
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1440, "height": 1000})
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            time.sleep(4)
            out = os.path.join(out_dir, "%s.png" % name)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
