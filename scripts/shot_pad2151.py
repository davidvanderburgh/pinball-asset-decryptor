r"""PAD-2151 proof shots: the Emulate tab's Replay a machine game card while a Spike 3 game replays.

    python scripts/shot_pad2151.py <app tree> <out dir> <prefix>

Serves <app tree> on scratch settings (PAD_UI_NO_RIG) with the rig stood in for: the logs zip is a small Spike 3
game made here, and the replay's process is a stand-in that writes the state file a running replay writes. So
nothing runs on a rig and nothing in WSL is touched. Shoots <prefix>_mreplay.png with the run going: before PAD-2151
the card has no speeds and no jump for a Spike 3 game, after it has both.
"""
import sys as _sys
_sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import io
import json
import os
import shutil
import site
import sys
import tarfile
import time
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import webui_shot  # noqa: E402

TRACE = """[trace] 30000 ms game 1 start at 1796176000 - star_wars_elg 1.10, switches 1..80
[swstate] 30000 ms closed 60,62,63
[swmap] 30000 ms 53:8.28,60:8.35,62:8.40,63:8.41,9:0.9
[sw] 29500 ms -60h
[sw] 29600 ms +60h
[sw] 31000 ms -62h +53h
[sw] 32000 ms +9h
[sw] 95000 ms -9h
[trace] 100000 ms ball_end 1 player 1 scores 61000 0 0 0
[sw] 150000 ms +9h
[trace] 170000 ms ball_end 2 player 1 scores 120500 0 0 0
[sw] 200000 ms -9h
[trace] 236000 ms ball_end 3 player 1 scores 182030 0 0 0
[swmap] 236500 ms 53:8.28,60:8.35,62:8.40,63:8.41,9:0.9
[trace] 236500 ms game 1 over scores 182030 0 0 0
"""
MODE_LOG = "       0 [pad] port /dump/game.port: star_wars_elg 1.10\n"

LAUNCHER = r'''
import json, os, subprocess, sys
sys.path.insert(0, %(tree)r)
from pinball_decryptor.webui import emulate_replay as ER
from pinball_decryptor.webui.tabs import emulate as E
ER.replay_dir = lambda: %(replays)r

def popen(self, cmd, **kw):
    p = self._mr_paths
    with open(p["state"], "w") as f:
        json.dump(dict(at=p["start_ms"] + 75000, speed=1.0, paused=False, fed=3, total=7), f)
    script = ("import time\nprint('[replay 1 ms] rig 1 (/var/tmp/pad-s3/slot1): replaying');"
              "print('[replay 2 ms] handing the game the record', flush=True); time.sleep(900)")
    return subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            **{k: v for k, v in kw.items() if k == "stdin"})
E.EmulateTab._popen = popen
E.EmulateTab._card = lambda self: %(card)r
E.EmulateTab._mr_ask = lambda self: %(zip)r
from pinball_decryptor.webui import host
sys.argv = ["host"] + sys.argv[1:]
sys.exit(host.main())
'''


def make_zip(path):
    tb = io.BytesIO()
    with tarfile.open(fileobj=tb, mode="w") as t:
        ti = tarfile.TarInfo("nv/star_wars_elg/SYS_NVRAM/00000000")
        ti.size, ti.mode = 4, 0o4040
        t.addfile(ti, io.BytesIO(b"\1\2\3\4"))
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("dump/pad_input_trace", TRACE)
        z.writestr("dump/mode.log", MODE_LOG)
        z.writestr("nv.tar", tb.getvalue())
        z.writestr("pad-machine-settings.json", json.dumps({"title": "star_wars_elg"}))


def main():
    tree, out, prefix = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2]), sys.argv[3]
    print("REPO:", tree)
    os.makedirs(out, exist_ok=True)
    scratch = os.path.join(out, "_scratch_" + prefix)
    shutil.rmtree(scratch, ignore_errors=True)
    os.makedirs(scratch)
    card = os.path.join(scratch, "star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw")
    open(card, "wb").close()
    zp = os.path.join(scratch, "logs.zip")
    make_zip(zp)
    launcher = os.path.join(scratch, "launch.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % dict(tree=tree, replays=os.path.join(scratch, "replays"), card=card, zip=zp))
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
            page = browser.new_page(viewport={"width": 1400, "height": 1250})
            page.add_init_script("try { localStorage.setItem('pad.log.open', '0');"
                                 " localStorage.setItem('pad.colorbar.open', '0'); } catch (e) {}")
            page.goto(url)
            page.wait_for_function("window.__padReady === true", timeout=60000)
            api("ui.pick_manufacturer", "stern")
            api("ui.select_tab", "emulate")
            api("ui.set", "emulate", "card", card)
            time.sleep(4)
            api("emulate.mreplay_pick")
            time.sleep(3)
            api("emulate.mreplay_select", 0)
            time.sleep(1)
            print("START:", api("emulate.mreplay_start"))
            time.sleep(6)
            btn = page.get_by_role("button", name="Pause")
            btn.first.scroll_into_view_if_needed(timeout=10000)
            page.mouse.wheel(0, 250)
            time.sleep(1)
            path = os.path.join(out, "%s_mreplay.png" % prefix)
            page.screenshot(path=path)
            print("shot", path)
            box = btn.first.locator("xpath=ancestor::div[contains(@class,'stack')][1]")
            print("CARD:", box.inner_text(timeout=3000).replace("\n", " | "))
            api("emulate.mreplay_stop")
            browser.close()
    finally:
        webui_shot.stop_all()


if __name__ == "__main__":
    main()
