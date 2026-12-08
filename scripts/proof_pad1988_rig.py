"""PAD-1988 emulator proof: the Emulate tab's Start a mode starts the game's own modes on a stock card.

    python scripts/proof_pad1988_rig.py <out dir> --slot N

The app is served headless from this tree on rig slot N (muted, hidden) with the stock Godzilla LE 1.16 card in the
Emulate tab and no project. Start emulator boots it; with the game in attract (no game in play), the tab's card
starts "Planet X Multiball" (the game's wizard start): the runtime holds it, the card puts a game in play, the mode
starts. Then "Planet X Hurry Up" (a rule start) in the same game. Each one's card text, the runtime's mode.log lines
and the clips the game played after the press (padvid.log) are kept, with a frame of the game after each.

Saved in <out>: result.json, mode.log, padvid.log, frames.
"""
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402
from proof_pad1030_rig import LAUNCHER, win_to_wsl  # noqa: E402
from proof_pad1668_rig import Rig as _Rig  # noqa: E402

CARD = r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
MODES = ("Planet X Multiball", "Planet X Hurry Up")
HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_HOME=/mnt/wsl/paddata/spike2 HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
ROOT=$PAD_HOME/padslots/%(slot)s/root
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    modelog) cat "$ROOT/dump/mode.log" 2>/dev/null ;;
    vid)     f=$(ls -t "$ROOT"/home/*/padvid.log "$ROOT"/root/padvid.log 2>/dev/null | head -1); [ -n "$f" ] && cat "$f" ;;
    dump)    ls -la "$ROOT/dump/" | grep -E "startmode|soundlog|mode" ;;
    ps)      ps -eo pid,etime,args | grep -E 'qemu|padglhost|watch.sh' | grep "padslots/%(slot)s" | grep -v grep | cut -c1-160 ;;
esac
"""


class Rig(_Rig):
    def __init__(self, slot, out):
        self.slot, self.out, self.seen = slot, out, 0
        self.win = os.path.join(out, "pad1988_rig.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(HELPER % {"slot": slot, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
        self.sh = win_to_wsl(self.win)


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def gms(url):
    return (webui_shot.state(url).get("emulate", {}) or {}).get("gms") or {}


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    if slot not in ("2", "3", "4", "5"):
        print("refused: --slot must be a free rig slot of 2 to 5")
        return 2
    os.makedirs(out, exist_ok=True)
    rig = Rig(slot, out)
    result = {"card": "Godzilla LE 1.16 (stock)", "slot": slot, "modes": {}}
    scratch = rig_scratch.make("pad1988rig-")
    launcher = os.path.join(scratch, "launch1988.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "emulate_card": CARD}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1988",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0])
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "emulate")
        time.sleep(8)
        g = gms(url)
        result["list"] = [m["label"] for m in g.get("modes", [])]
        say("modes listed:", len(result["list"]), "| running:", g.get("running"))
        say("rig before:", rig("ps").strip() or "(nothing running)")
        webui_shot.api(url, "emulate.toggle")
        # up, then the runtime armed and the attract show going (a request before then would only wait)
        t0, armed = time.time(), None
        while time.time() - t0 < 900:
            log = rig("modelog")
            armed = re.search(r"start a mode: armed[^\n]*", log)
            if armed and gms(url).get("running") and re.search(r"\[vid\]|soundlog|sound ", log):
                break
            time.sleep(10)
        result["armed"] = armed.group(0) if armed else None
        say("armed:", result["armed"], "| running:", gms(url).get("running"))
        if not armed:
            say("dump:", rig("dump"))
            return 1
        time.sleep(45)                                   # the attract clip loaded (Start waits for it)
        rig.shot(os.path.join(out, "frame_attract.png"))
        for label in MODES:
            vid_before = len(rig("vid").splitlines())
            log_before = len(rig("modelog").splitlines())
            picked = webui_shot.api(url, "emulate.gms_pick", label)
            webui_shot.api(url, "emulate.gms_start")
            say("start", label, picked)
            t0, texts = time.time(), []
            while time.time() - t0 < 240:
                g = gms(url)
                if g.get("text") and (not texts or texts[-1] != g["text"]):
                    texts.append(g["text"])
                    say("  card:", g["text"])
                if not g.get("busy") and texts and not texts[-1].startswith("Starting"):
                    break
                time.sleep(2)
            time.sleep(12)                               # the mode's opening clip
            frame = rig.shot(os.path.join(out, "frame_%s.png" % re.sub(r"\W+", "_", label.lower())))
            lines = [ln for ln in rig("modelog").splitlines()[log_before:] if "start a mode:" in ln]
            vids = rig("vid").splitlines()[vid_before:]
            result["modes"][label] = {"value": picked, "card": texts, "mode_log": lines,
                                      "clips_after": [v for v in vids if "->" in v or "play" in v.lower()][:40],
                                      "frame": frame}
            for ln in lines:
                say("  log:", ln.strip()[-160:])
            say("  clips after:", len(vids))
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        with open(os.path.join(out, "padvid.log"), "w", encoding="utf-8") as f:
            f.write(rig("vid"))
    finally:
        try:
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(15)
        except Exception as e:                           # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
        say("rig after:", rig("ps").strip() or "(nothing running)")
    ok = all(any("started (" in ln for ln in m["mode_log"]) for m in result["modes"].values()) and \
        len(result["modes"]) == len(MODES)
    say("RESULT", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
