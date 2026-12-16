r"""PAD-2186 proof shots: a Spike 3 card on a Mac's Emulate tab, picked and started.

    python scripts/shot_pad2186.py <app tree> <out png> <card> <mac|before> [replay log]

Serves <app tree> on scratch settings as a Mac would run it, picks <card> (a Spike 3 card) and
presses Start.  The run itself is the tree's OWN watch.sh in WSL, on a scratch guest folder, which
is what the Mac's container runs: "before" shows the old rig trying to build its guest from the
encrypted card; "mac" (the fixed tree, with the tab told it is on a Mac) starts the Spike 3 box.
There is no Docker here, so in "mac" the box's check answers ok and its run replays [replay log],
the output of the real box flow run in an arm64 Ubuntu tree (artifacts/PAD-2186/armproof).
"""
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import json
import os
import shutil
import site
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import sys
sys.path.insert(0, %(tree)r)
MODE = %(mode)r
WSL_RIG = %(wsl_rig)r
WSL_CARD = %(wsl_card)r
REPLAY = %(replay)r
from pinball_decryptor.webui import emulate_rig, emulate_core, host
from pinball_decryptor.core import rigslot
from pinball_decryptor.webui.tabs import emulate as _tab
rigslot.claim_for_run = lambda *a, **k: 0
emulate_rig.rig_available = lambda: True
emulate_rig.spike3_rig_present = lambda: False
if MODE == "before":
    emulate_rig.spike3_cmd = lambda path: None          # what macOS answered before the fix
else:
    _tab._on_mac = lambda: True
    emulate_rig.spike3_rig_present = lambda: True
    _tab.no_rig = lambda: False                             # the run is replayed, not real
    _tab.EmulateTab._open_playfield = lambda self, *a, **k: None   # a Mac opens none itself
    emulate_rig.setup_settled = lambda facts: True           # a Mac has no WSL to warn about
    _rp = [sys.executable, "-c", (
        "import sys,time\n"
        "sys.stdout.reconfigure(encoding='utf-8', errors='replace')\n"
        "go=False\n"
        "for ln in open(sys.argv[1], encoding='utf-8', errors='replace'):\n"
        "    ln=ln.rstrip()\n"
        "    go = go or ln.startswith('s3launch: starting slot')\n"
        "    if not go or '%%' in ln and ln.startswith('[s3store]'): continue\n"
        "    print(ln, flush=True); time.sleep(0.12)\n"
        "    if 'progress run 100' in ln: break\n"
        "time.sleep(120)\n"), REPLAY]
    emulate_rig.spike3_check_cmd = lambda: [sys.executable, "-c", "print('s3check: ok')"]
    emulate_rig.spike3_launch_cmd = lambda *a, **k: list(_rp)
    emulate_rig.spike3_slots_cmd = lambda *a: [sys.executable, "-c", "pass"]
    emulate_rig.spike3_stop_cmd = lambda slot: [sys.executable, "-c", "pass"]
# the pick-time probe runs (PAD_UI_NO_RIG would skip it); nothing else changes
_kick = _tab.EmulateTab._spike3_kick
def _kick_rig(self):
    keep = _tab.no_rig
    _tab.no_rig = lambda: False
    try:
        return _kick(self)
    finally:
        _tab.no_rig = keep
_tab.EmulateTab._spike3_kick = _kick_rig
# the run: this tree's watch.sh in WSL on a scratch guest, as the Mac's box would run it
def _watch(self, env):
    return ["wsl.exe", "-d", "Ubuntu", "--", "env", "PAD_ROOT=/tmp/p2186shot/root",
            "PAD_HOME=/tmp/p2186shot/home", "PAD_SLOT=", "PAD_HIDDEN=1", "PAD_CARD=" + WSL_CARD,
            "bash", "-c", "rm -rf /tmp/p2186shot; mkdir -p /tmp/p2186shot/home; "
            "exec bash " + WSL_RIG + "/watch.sh 0"]
_tab.EmulateTab._watch_cmd = _watch
import subprocess as _sp
_popen = _tab.EmulateTab._popen
def _popen_ours(self, cmd, **kw):
    if cmd and cmd[0] == "open":                             # macOS's open: not here
        print("[shot] would run:", " ".join(cmd), flush=True)
        return _sp.Popen([sys.executable, "-c", "pass"])
    if cmd and cmd[0] == "wsl.exe" and "PAD_ROOT=/tmp/p2186shot/root" in cmd:
        kw.setdefault("creationflags", 0x08000000)          # CREATE_NO_WINDOW
        return _sp.Popen(cmd, **kw)
    return _popen(self, cmd, **kw)
_tab.EmulateTab._popen = _popen_ours
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _wsl(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def main():
    tree, out, card, mode = (os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]),
                             os.path.abspath(sys.argv[3]), sys.argv[4])
    scratch = os.path.join(os.path.dirname(out), "_scratch_" + mode)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"tree": tree, "mode": mode,
                            "wsl_rig": _wsl(os.path.join(tree, "tools", "spike2_emu")),
                            "wsl_card": _wsl(card),
                            "replay": os.path.abspath(sys.argv[5]) if len(sys.argv) > 5 else ""})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": card}, f)
    env = {"PYTHONPATH": site.getusersitepackages(), "PAD_UI_NO_RIG": "1", "PAD_UI_NO_PREREQS": "1",
           "PAD_SPACE_KEEPER": "0", "PAD_DISK_GIVEBACK": "0"}
    proc, url = webui_shot.start_server(settings, scratch, extra_env=env, app_cmd=[sys.executable, launcher])
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1400, "height": 1100})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '1');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            try:
                page.get_by_text("Got it").click(timeout=3000)
            except Exception:                                   # noqa: BLE001
                pass
            api("ui.select_tab", "emulate")
            api("ui.set", "emulate", "card", card)
            time.sleep(6)
            api("emulate.toggle")
            t0 = time.monotonic()
            while time.monotonic() - t0 < 120:
                body = page.inner_text("body")
                if ("could not be built" in body or "cannot start it" in body
                        or "cannot be emulated on a Mac" in body and time.monotonic() - t0 > 4
                        or "Screen Sharing" in body and "attract" in body):
                    break
                time.sleep(0.5)
            time.sleep(3)
            page.screenshot(path=out)
            print("shot", out, flush=True)
            browser.close()
    finally:
        webui_shot.stop_server(proc) if hasattr(webui_shot, "stop_server") else proc.kill()


if __name__ == "__main__":
    main()
