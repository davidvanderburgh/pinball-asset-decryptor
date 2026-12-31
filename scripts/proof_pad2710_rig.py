"""PAD-2710 emulator proof: an effect and a 20 s bed made in the "Make a sound" window play in the slots they replaced.

    python scripts/proof_pad2710_rig.py <out dir> --slot N --project <sounds of a Spike 2 card> --payloads <dir>
                                        --effect <rel> --music <rel> [--do stock|make|made]

The app is served headless from this tree on rig slot N (muted, hidden).  "stock" boots the card with the project as
it is; "make" makes both sounds through the window's own calls and uses them (no rig); "made" boots again through the
right-click menu's "See it in the game".  A slot's lock lapses in minutes without a run in it, so take one after
"make"; every rig command checks that the slot is still ours, and the script ends without touching it when it is not.  In each run the game is asked for both sounds twice (tryit.sh startmode sound), and what its
sound card was given is cut out of the rig's capture.  measure() then finds the slot's file in each cut by
correlation, so the level is that of the sound itself, whatever else the game was playing.

Saved in <out>: result_<do>.json, <run>_<name>_<n>.wav, mode logs.
"""
import json
import os
import re
import site
import sys
import time
import wave

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import rig_scratch  # noqa: E402
import webui_shot  # noqa: E402
from proof_pad1030_rig import LAUNCHER, win_to_wsl  # noqa: E402
from proof_pad1668_rig import Rig as _Rig  # noqa: E402

WORDS = {"effect": "a steel ball shot down a metal chute, deep whoosh and clank",
         "music": "driving orchestral battle music with big drums and low brass, giant monster movie"}
RATE = 44100
HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_HOME=/mnt/wsl/paddata/spike2 HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
bash riglock.sh use %(slot)s PAD-2710 "made sounds proof" > /dev/null 2>&1 || { echo LOSTSLOT; exit 7; }
D=$PAD_HOME/padslots/%(slot)s/root/dump
games() {
    for p in $(pgrep -x game); do
        e=$(tr '\\0' '\\n' < /proc/$p/environ 2>/dev/null)
        echo "$e" | grep -qx PAD_SLOT=%(slot)s || continue
        echo "$(echo "$e" | sed -n 's/^PAD_LABEL=//p' | grep . || echo unlabelled) $(ps -o pid=,etime= -p $p)"
    done | sort -k1,1 -u
}
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    modelog) cat "$D/mode.log" 2>/dev/null ;;
    ask)     bash modes/tryit.sh startmode sound "$2" $3 ;;
    size)    stat -c %%s "$D/audio.raw" 2>/dev/null || echo 0 ;;
    cut)     tail -c +$(($2 / 4 * 4 + 1)) "$D/audio.raw" | head -c "$3" > "$4" ;;
    up)      # every game in this slot, whoever's: "<label> <pid> <age>"
             games ;;
    stop)    # the rig's own stop, and only when every game in the slot is ours
             games | grep -qv '^PAD-2710 ' && { echo "not stopped, another ticket's game is here:"; games; exit 0; }
             bash killgame.sh > /dev/null 2>&1; games ;;
esac
"""


class LostSlot(Exception):
    pass


class Rig(_Rig):
    def __init__(self, slot, out):
        self.slot, self.out, self.seen = slot, out, 0
        self.win = os.path.join(out, "pad2710_rig.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(HELPER % {"slot": slot, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
        self.sh = win_to_wsl(self.win)

    def __call__(self, *args, **kw):
        out = super().__call__(*args, **kw)
        if "LOSTSLOT" in out:
            raise LostSlot("rig %s is someone else's now" % self.slot)
        return out

    def size(self):
        return int(re.sub(r"\D", "", self("size").strip().splitlines()[-1]) or 0)


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def read(path):
    """The file as mono floats at RATE."""
    import numpy as np
    with wave.open(path, "rb") as w:
        ch, rate, width = w.getnchannels(), w.getframerate(), w.getsampwidth()
        raw = w.readframes(w.getnframes())
    if width == 3:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3).astype(np.int32)
        x = ((b[:, 0] | b[:, 1] << 8 | b[:, 2] << 16) << 8 >> 8) / 8388608.0
    else:
        x = np.frombuffer(raw, "<i2") / 32768.0
    x = x.reshape(-1, ch).mean(1)
    if rate != RATE:
        x = np.interp(np.arange(0, len(x), rate / RATE), np.arange(len(x)), x)
    return x


def measure(ref, cut):
    """How the sound in *ref* sits in *cut*: the match (1 = nothing else played), when it starts, and its own level
    in the game's output, in dB RMS over its length."""
    import numpy as np
    a, b = read(ref), read(cut)
    n = 1 << (len(a) + len(b)).bit_length()
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)[:len(b)]
    at = int(np.argmax(np.abs(corr)))
    part = b[at:at + len(a)]
    a = a[:len(part)]
    gain = float(np.dot(a, part) / np.dot(a, a))
    match = float(np.dot(a, part) / np.sqrt(np.dot(a, a) * np.dot(part, part) + 1e-12))
    return {"match": round(match, 3), "at_s": round(at / RATE, 2), "heard_s": round(len(part) / RATE, 2),
            "level_db": round(20 * float(np.log10(abs(gain) * np.sqrt(np.mean(a * a)) + 1e-9)), 1)}


def main():
    out = os.path.abspath(sys.argv[1])

    def opt(name, default=""):
        return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default
    slot, project = opt("--slot"), os.path.abspath(opt("--project"))
    rels = {"effect": opt("--effect"), "music": opt("--music")}
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5, taken with riglock.sh")
        return 2
    os.makedirs(out, exist_ok=True)
    rig = Rig(slot, out)
    do = opt("--do", "stock")
    if do != "make":
        there = rig("up").strip()
        if there:
            print("refused: a game is already running in rig %s: %s" % (slot, there))
            return 3
    from pinball_decryptor.plugins.stern import engine, see_in_game
    asks = {k: see_in_game.resolve(project, "audio", r)[1].targets[-1].args[1:] for k, r in rels.items()}
    say("asks", asks)
    result = {"asks": asks, "slots": rels, "runs": {}}
    scratch = rig_scratch.make("pad2710rig-")
    launcher, settings = os.path.join(scratch, "launch.py"), os.path.join(scratch, "settings.json")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "manufacturers": {
            "stern": {"extract_output": project, "write_assets": project}}}, f)
    cfg = os.path.join(scratch, "cfg", "pinball_decryptor")
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(cfg, exist_ok=True)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(cfg, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env={
        "PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
        "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-2710", "PAD_HIDDEN": "1",
        "PAD_AUDIO": "0", "PAD_PAYLOAD_DIR": os.path.abspath(opt("--payloads"))})
    api = lambda m, *a: webui_shot.api(url, m, *a)                  # noqa: E731
    emu = lambda: webui_shot.state(url).get("emulate", {}) or {}    # noqa: E731
    snd = lambda: webui_shot.state(url)["audio"].get("mksnd") or {}  # noqa: E731

    def stop():
        if emu().get("up") or emu().get("running"):
            api("emulate.toggle")
        t0 = time.time()
        while rig("up").strip() and time.time() - t0 < 20:
            time.sleep(2)
        left = rig("stop").strip()
        say("stopped" if not left else "STILL UP: " + left)

    def run(name, first):
        """Boot through See it in the game, then ask for both sounds twice each."""
        say(name, "see:", api("audio.menu_action", "see_game", rels[first]))
        t0, texts = time.time(), []
        while time.time() - t0 < 1500:
            see = emu().get("see") or {}
            if see.get("text") and (not texts or texts[-1] != see["text"]):
                texts.append(see["text"])
                say("  card:", see["text"])
            if texts and not see.get("busy"):
                break
            time.sleep(3)
        rows = result["runs"][name] = {"card": texts, "heard": []}
        time.sleep(5)
        rig("shot", win_to_wsl(os.path.join(out, name + "_frame.png")))
        for n in (1, 2):
            moved = engine.read_override_manifest(os.path.join(tmp, "spike2_overrides")).get("sound_keys")
            for kind, (request, *key) in asks.items():
                request, *key = see_in_game.moved_args(("sound", request, *key), moved)[1:]
                before, since = len(rig("modelog").splitlines()), rig.size()
                rig("ask", request, *key)
                secs = 27 if kind == "music" else 7
                time.sleep(secs)
                wav = os.path.join(out, "%s_%s_%d.wav" % (name, kind, n))
                raw = wav[:-4] + ".raw"
                rig("cut", str(since), str((secs + 2) * RATE * 4), win_to_wsl(raw))
                with open(raw, "rb") as f, wave.open(wav, "wb") as w:
                    w.setnchannels(2)
                    w.setsampwidth(2)
                    w.setframerate(RATE)
                    data = f.read()
                    w.writeframes(data[:len(data) // 4 * 4])
                os.remove(raw)
                got = [ln.strip() for ln in rig("modelog").splitlines()[before:] if "sound" in ln][:6]
                m = measure(os.path.join(project, rels[kind].replace("/", os.sep)) if name == "stock"
                            else made[kind], wav)
                rows["heard"].append(dict(m, kind=kind, n=n, log=got))
                say("  ", kind, n, m, got[:2])
        with open(os.path.join(out, name + "_mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))

    made, ours = {}, True
    try:
        time.sleep(3)
        api("ui.pick_manufacturer", "stern")
        api("ui.set_era", "spike2")
        api("ui.select_tab", "audio")
        t0 = time.time()
        while time.time() - t0 < 180:
            a = webui_shot.state(url)["audio"]
            if a.get("rows") and not a.get("scanning") and "still checking" not in (a.get("status") or ""):
                break
            time.sleep(2)
        if do == "stock":
            run("stock", "effect")
        for kind, rel in rels.items() if do == "make" else ():
            assert api("audio.ms_open", rel), snd()
            t0 = time.time()
            assert api("audio.ms_start", WORDS[kind], kind, 20 if kind == "music" else snd()["seconds"]), snd()
            while snd()["state"] == "work":
                time.sleep(1)
            took = round(time.time() - t0, 1)
            assert len(snd()["takes"]) == 3, snd()
            assert api("audio.ms_use", 1)
            names = sorted((os.path.getmtime(os.path.join(project, "Made sounds", n)), n)
                           for n in os.listdir(os.path.join(project, "Made sounds")))
            made[kind] = os.path.join(project, "Made sounds", names[-1][1])
            result.setdefault("made", {})[kind] = {"three_takes_s": took, "file": names[-1][1], "words": WORDS[kind]}
            say("made", kind, took, "s", names[-1][1])
        if do == "made":
            assigned = webui_shot.state(url)["audio"]
            say("assigned:", assigned.get("status"))
            for kind in rels:
                made[kind] = os.path.join(project, "Made sounds", opt("--made-" + kind))
            run("made", "effect")
        ours = True
    except LostSlot as e:
        ours = False
        say("STOPPED:", e)
    finally:
        if do != "make" and ours:
            stop()
        proc.terminate()
        with open(os.path.join(out, "result_%s.json" % do), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1)
    say("RESULT", json.dumps({n: [(h["kind"], h["match"], h["level_db"]) for h in r["heard"]]
                              for n, r in result["runs"].items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
