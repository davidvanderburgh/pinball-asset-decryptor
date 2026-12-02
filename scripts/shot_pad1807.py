"""PAD-1807 proof shot: the Emulate tab's Replay a machine game card while a replay plays.

    python scripts/shot_pad1807.py <repo> <out dir> --zip <logs zip> --live <mode.live.log> --shift MS --at S
                                   [--prefix after]

Serves <repo> on a scratch settings folder, picks <logs zip> and its first game, and starts the replay. The rig is
not booted: the Emulate tab's process launcher is replaced by a stand-in that says what replayrun.sh says, writes
swreplay.py's state (*S* seconds into the game, its ``shift`` MS) and the mode.live.log a real replay copied out
(<mode.live.log>, from a rig run of the same zip), then waits. Main has no live view, so it shows the card as it was
mid-replay; the branch shows the two logs so far. Shoots ``<prefix>_replay_live.png``. Needs Playwright (the user
site-packages one) and the installed Edge.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

LAUNCHER = r'''
import json, os, shutil, subprocess, sys
sys.path.insert(0, %(repo)r)
from pinball_decryptor.webui import compat
compat.filedialog.askopenfilename = lambda **kw: %(zip)r
from pinball_decryptor.webui.tabs import emulate as E


def popen(self, cmd, **kw):
    p = self._mr_paths
    shutil.copy(%(live)r, os.path.join(p["out"], "mode.live.log"))
    with open(p["state"], "w") as f:
        json.dump(dict(at=p["start_ms"] + %(at)d * 1000, first=0, last=0, speed=1.0, paused=False, fed=40, total=64,
                       missed=0, jump=None, done=False, shift=%(shift)d), f)
    script = ("import time\nprint('[replay 1 ms] rig 3 (/root): replaying', flush=True)\n"
              "print('[replay 2 ms] handing the game the record', flush=True)\ntime.sleep(600)")
    return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL)


E.EmulateTab._popen = popen
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def _arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    repo = os.path.abspath(sys.argv[1])
    out = os.path.abspath(sys.argv[2])
    prefix = _arg("--prefix", "after")
    card = _arg("--card", r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw")
    os.makedirs(out, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pad1807-")
    launcher = os.path.join(scratch, "launch1807.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % {"repo": repo, "zip": os.path.abspath(_arg("--zip")),
                            "live": os.path.abspath(_arg("--live")), "shift": int(_arg("--shift")),
                            "at": int(_arg("--at"))})
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern",
                   "manufacturers": {"stern": {"extract_input": card, "write_original": card}}}, f)
    import site
    env = {"PYTHONPATH": site.getusersitepackages()}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge")
            page = browser.new_page(viewport={"width": 1500, "height": 1100})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            webui_shot.api(url, "ui.select_tab", "emulate")
            time.sleep(3)
            print("pick:", webui_shot.api(url, "emulate.mreplay_pick"), flush=True)
            t0 = time.time()
            while time.time() - t0 < 30 and not (webui_shot.state(url).get("emulate") or {}).get(
                    "mreplay", {}).get("card"):
                time.sleep(0.5)
            print("select:", webui_shot.api(url, "emulate.mreplay_select", 0), flush=True)
            print("start:", webui_shot.api(url, "emulate.mreplay_start"), flush=True)
            time.sleep(4)
            mr = (webui_shot.state(url).get("emulate") or {}).get("mreplay") or {}
            print("run:", mr.get("run"), "live:", (mr.get("live") or {}).get("text"), flush=True)
            card_el = page.locator(".emu-mreplay")
            card_el.scroll_into_view_if_needed()
            time.sleep(1.5)
            path = os.path.join(out, "%s_replay_live.png" % prefix)
            card_el.screenshot(path=path)
            print("saved", path, "page errors:", errors, flush=True)
            browser.close()
    finally:
        proc.terminate()


if __name__ == "__main__":
    main()
