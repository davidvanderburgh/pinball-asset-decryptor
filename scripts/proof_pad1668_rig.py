"""PAD-1668 emulator proof: a blocks mode lights a shot, plays a two-phase video mode from it, and starts a multiball
whose ball count comes from the phases won - a scripted game on a real card, hidden and muted, on a rig slot of its own.

    python scripts/proof_pad1668_rig.py <out dir> --slot N --card godzilla|xmen [--video-modes 0|1|2|3]

The project (scripts/pad1668_project.py): SCOOP RAID, Night Harbour cut to two phases (original placeholder art), and
the blocks mode VIDEO SCOOP: each ball lights its start shot (Godzilla: the right scoop; Uncanny X-Men Pro, which has
no scoop a mode may hold: the X-jet target), that shot starts it, it plays SCOOP RAID with a multiplier of 2 passed in,
and when that is over it starts a multiball of 1 + the phases won, ending when the multiball does.

Two recordings are made on the machine's own pack (vmrun on the build's vm_data.h pack, PAD-1660's way): "both" (the
engine's bot: both phases won) and "one" (nothing pressed: the chase survived, the charge lost). The app is served
headless from this tree; Try it builds the card and boots it; a game is started; for each recording, in turn:
  the recording goes in /dump (scoop-raid.replay / .inputs), the ball is plunged, the start shot's switch is pressed;
  the video mode's END must be the native run's (steps, hash), its pays (points, add-a-balls, phases) vmrun's PAYS;
  the blocks mode hears it ("video mode scoop-raid is over: played 1, N phase(s) won") and asks for 1 + N balls;
  what the game serves is launched, then balls drained one at a time until the multiball is over: 3 balls take 2
  drains, 2 balls 1 (the balls really were in play).
X-Men's start shot is made with the ball in play: the flippers go dead under the video mode, the ball drains, the
video mode's ball save serves it back and the play goes on (a drain by accident does not end it).

Saved in <out>: rig shots, mode.log, result.json.
"""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, REPO)
import webui_shot  # noqa: E402
import rig_scratch  # noqa: E402  (PAD-1706: the scratch is removed when the run ends)
import pad1668_project as PROJ  # noqa: E402
from proof_pad1030_rig import LAUNCHER, win_to_wsl  # noqa: E402

VIDEO = PROJ.VIDEO
CARDS = {
    "godzilla": (r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw", "1.16",
                 "Godzilla LE 1.16", "Right scoop", 53, 2500),
    "xmen": (r"D:\Pinball\images\Stern\spike2\uncanny_xmen_pro-0_98_0.Release.16G.sdcard.raw", "0.98",
             "Uncanny X-Men Pro 0.98", "Xjet tgt", None, 200),
}
RIG_HELPER = """#!/bin/bash
export PAD_SLOT=%(slot)s PAD_LABEL=PAD-1668 PAD_HOME=/mnt/wsl/paddata/spike2 HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
for h in /home/pad /home/david; do   # the slots' home after a WSL restart, or the rig in Ubuntu (PAD_RIG_DISTRO)
    [ -d "$PAD_HOME/padslots/%(slot)s/root/dump" ] || PAD_HOME=$h
done
ROOT=$PAD_HOME/padslots/%(slot)s/root
CFG=$ROOT/dump/buttons.cfg
[ -f "$CFG" ] || CFG=$ROOT/usr/local/padmode/buttons.cfg
case "$1" in
    shot)    bash glshot.sh "$2" ;;
    coin)    python3 plunge.py coin 8 ;;
    game)    python3 plunge.py game ;;
    plunge)  python3 plunge.py plunge ;;
    drain)   python3 plunge.py drain ;;
    press)   python3 swpoke.py "$2" "$3" ;;
    speed)   python3 padspeed.py "$2" ;;
    names)   python3 modes/newbuild/vmdrive.py names "$CFG" ;;
    modelog) cat "$ROOT/dump/mode.log" 2>/dev/null ;;
    put)     cp "$2" "$ROOT/dump/$3" && chmod 666 "$ROOT/dump/$3" ;;
    rm)      rm -f "$ROOT/dump/$2" ;;
    ls)      ls -la "$ROOT/dump/" "$ROOT/usr/local/padmode/" 2>/dev/null | grep -E "scoop|video|buttons|mode|:$" ;;
    ps)      ps -eo pid,etime,args | grep -E 'qemu|padglhost|watch.sh' | grep "padslots/%(slot)s" | grep -v grep | cut -c1-160 ;;
esac
"""


def say(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


class Rig:
    def __init__(self, slot, out):
        self.slot, self.out = slot, out
        self.win = os.path.join(out, "pad1668_rig.sh")
        with open(self.win, "w", encoding="utf-8", newline="\n") as f:
            f.write(RIG_HELPER % {"slot": slot, "rig": win_to_wsl(os.path.join(REPO, "tools", "spike2_emu"))})
        self.sh = win_to_wsl(self.win)
        self.seen = 0

    def __call__(self, *args, timeout=180, tries=4):
        for _ in range(tries):
            try:
                r = subprocess.run(["wsl", "-d", os.environ.get("PAD_RIG_DISTRO", "PAD-Runtime"), "-u", "root", "--", "bash", self.sh] + [str(a) for a in args],
                                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                                   env=dict(os.environ, MSYS_NO_PATHCONV="1"))
            except subprocess.TimeoutExpired:
                r = None
            if r is not None and "Wsl/Service" not in (r.stdout or "") + (r.stderr or "").replace(chr(0), ""):
                return (r.stdout or "") + (r.stderr or "")
            time.sleep(10)
        return "(WSL did not answer)"

    def put(self, path, name):
        return self("put", win_to_wsl(path), name)

    def shot(self, name):
        dst = os.path.join(self.out, name)
        self("shot", win_to_wsl(dst))
        return dst if os.path.isfile(dst) else None

    def new_lines(self):
        lines = self("modelog").splitlines()
        new = lines[self.seen:]
        self.seen = len(lines)
        return new


def wait_line(rig, pat, seconds, keep=None):
    if keep is not None:                             # a line read already (by an earlier wait) counts
        for ln in keep:
            m = re.search(pat, ln)
            if m and ln not in _SEEN:
                _SEEN.add(ln)
                return ln, m
    t0 = time.time()
    while time.time() - t0 < seconds:
        for ln in rig.new_lines():
            if keep is not None:
                keep.append(ln)
            m = re.search(pat, ln)
            if m and (keep is None or ln not in _SEEN):
                if keep is not None:
                    _SEEN.add(ln)
                return ln, m
        time.sleep(2)
    return None, None


_SEEN = set()


def recordings(project, out):
    """The two plays on the machine's own pack: {run: {"inputs": path, "end": {...}, "pays": {...}}}."""
    from pinball_decryptor.plugins.stern import video_mode_build as VMB
    from pinball_decryptor.core.video_mode import document as D, pays as VP
    from pinball_decryptor.core.video_mode.engine import build
    folder = os.path.join(project, "modes", VIDEO)
    doc = D.load(os.path.join(folder, "video_mode.json"))
    comp, _fonts = VMB.compile_for_machine(folder, doc)
    assert comp.ok, comp.problems
    d = os.path.join(out, "runs")
    os.makedirs(d, exist_ok=True)
    pack, paysf = os.path.join(d, "machine.pack"), os.path.join(d, "machine.pays")
    with open(pack, "wb") as f:
        f.write(comp.pack)
    with open(paysf, "wb") as f:
        f.write(VP.compile_pays(doc).blob())
    exe = build.build_native(d)
    res = {}
    for run, args in (("both", ["--bot"]), ("one", [])):
        inputs = os.path.join(d, run + ".inputs")
        txt = subprocess.run([exe, pack, "--record", inputs, "--quiet", "--pays", paysf, "--mult", "2"] + args,
                             capture_output=True, text=True).stdout.strip().splitlines()
        end = dict(kv.split("=", 1) for kv in txt[-1].split()[1:])
        pays = {k: int(v) for k, v in (kv.split("=") for kv in txt[-2].split()[1:])}
        res[run] = {"inputs": inputs, "end": end, "pays": pays}
        say("native", run, end, "phases_won", pays["phases_won"], "points", pays["points"])
    return res


def one_play(rig, run, r, start_sw, press_ms, out, plunge_first, drain_during=False):
    """One recording played from the start shot: the video mode's END and pays, the blocks mode's answer and the
    multiball's balls, counted by draining them."""
    got = {"run": run}
    for f in (".replay", ".inputs", ".start", ".stop"):
        rig("rm", VIDEO + f)
    rig.put(r["inputs"], VIDEO + ".inputs")
    tmp = os.path.join(out, "tmp_" + run)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    rig.put(os.path.join(tmp, "replay"), VIDEO + ".replay")
    rig.new_lines()
    if plunge_first:
        got["plunge"] = rig("plunge").strip()[-120:]
        time.sleep(4)
    got["press"] = rig("press", start_sw, press_ms).strip()[-120:]
    lines = []
    ln, m = wait_line(rig, r"vm %s: begins .*|vm %s: not started.*" % (VIDEO, VIDEO), 60, lines)
    got["begin"] = ln and ln[-240:]
    say(run, "begin:", got["begin"])
    if not ln or "not started" in ln:
        got["lines"] = lines[-30:]
        return got
    time.sleep(6)
    rig.shot("rig_%s_playing.png" % run)
    if drain_during:
        got["drain_during"] = rig("drain").strip()[-120:]   # a drain by accident while it plays (X-Men: the ball was up)
    ln, m = wait_line(rig, r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)", 600, lines)
    if m:
        got["end"] = {"steps": m.group(1), "hash": m.group(2), "outcome": m.group(3), "score": m.group(4), "why": m.group(5)}
    say(run, "END", got.get("end"))
    rig("rm", VIDEO + ".replay")
    ln, m = wait_line(rig, r"video mode %s is over: played (-?\d+), (\d+) phase\(s\) won, (-?\d+) points" % VIDEO, 30, lines)
    got["heard"] = ln and ln[-200:]
    ln2, m2 = wait_line(rig, r"multiball: (\d+) balls \(worked out: (-?\d+)\)", 20, lines)
    got["multiball"] = ln2 and ln2[-160:]
    got["asked_balls"] = int(m2.group(1)) if m2 else 0
    time.sleep(2)
    for _ in range(6):                               # launch what the game serves
        rig("plunge")
        time.sleep(2)
    rig.shot("rig_%s_multiball.png" % run)
    drains = 0
    ended = None
    for _ in range(6):                               # drain them one at a time until the multiball is over
        ln3, m3 = wait_line(rig, r"multiball: ours is over|its multiball is over|END \((.*)\): \d+ scores", 3, lines)
        if ln3:
            ended = ln3
            break
        rig("drain")
        drains += 1
        ln3, m3 = wait_line(rig, r"multiball: ours is over|its multiball is over|END \((.*)\): \d+ scores", 8, lines)
        if ln3:
            ended = ln3
            break
    got["drains_to_end"] = drains
    got["blocks_end"] = ended and ended[-160:]
    got["lines"] = [x[-220:] for x in lines if re.search(r"vm %s|VIDEO SCOOP|multiball|ball save|answered|paid|saved value"
                                                         % VIDEO, x)][-40:]
    say(run, "heard:", got["heard"], "| asked", got["asked_balls"], "| drains to end", drains, "|", got["blocks_end"])
    time.sleep(10)
    for _ in range(3):                               # the next ball: the last one home
        rig("drain")
        time.sleep(3)
    time.sleep(10)
    return got


def main():
    out = os.path.abspath(sys.argv[1])
    slot = sys.argv[sys.argv.index("--slot") + 1] if "--slot" in sys.argv else ""
    card_key = sys.argv[sys.argv.index("--card") + 1] if "--card" in sys.argv else "godzilla"
    if slot not in ("1", "2", "3", "4", "5"):
        print("refused: --slot must be a rig slot of 1 to 5 taken for PAD-1668, not %r" % slot)
        return 2
    card, ver, label, shot, sw, press_ms = CARDS[card_key]
    os.makedirs(out, exist_ok=True)
    result = {"card": label, "start_shot": shot}
    rig = Rig(slot, out)
    scratch = rig_scratch.make("pad1668rig-")
    project = os.path.join(scratch, "%s Extract" % label)
    os.makedirs(os.path.join(project, "modes"))
    PROJ.make(project, shot, media=True)
    from pinball_decryptor.plugins.stern import block_modes as BM, video_mode_build as VMB
    BM.save(project, PROJ.BLOCKS, BM.load(project, PROJ.BLOCKS))
    VMB.refresh(project, log=say)
    with open(os.path.join(project, ".extract_source.json"), "w", encoding="utf-8") as f:
        json.dump({"input_path": card, "input_name": os.path.basename(card), "card_version": ver}, f)
    runs = recordings(project, out)
    result["native"] = {k: {"end": v["end"], "pays": v["pays"]} for k, v in runs.items()}
    real = os.path.expandvars(r"%APPDATA%\pinball_decryptor\settings.json")
    with open(real, encoding="utf-8") as f:
        codes = json.load(f).get("preview_codes", [])
    launcher = os.path.join(scratch, "launch1668.py")
    with open(launcher, "w", encoding="utf-8") as f:
        f.write(LAUNCHER % REPO)
    settings = os.path.join(scratch, "settings.json")
    with open(settings, "w", encoding="utf-8") as f:
        json.dump({"disclaimer_accepted": True, "last_manufacturer": "stern", "preview_codes": codes,
                   "emulate_card": card, "manufacturers": {"stern": {"extract_output": project, "write_assets": project}}}, f)
    cfgdir = os.path.join(scratch, "cfg", "pinball_decryptor")
    os.makedirs(cfgdir, exist_ok=True)
    with open(os.path.join(cfgdir, "audio_ctl.json"), "w", encoding="utf-8") as f:
        json.dump({"gain": 0.0, "muted": True}, f)
    import site
    tmp = os.path.join(scratch, "tmp")
    os.makedirs(tmp, exist_ok=True)
    env = {"PYTHONPATH": site.getusersitepackages(), "TEMP": tmp, "TMP": tmp, "PAD_UI_NO_RIG": "",
           "PAD_UI_NO_PREREQS": "1", "PAD_SLOT": slot, "PAD_TICKET": "", "PAD_LABEL": "PAD-1668",
           "PAD_HIDDEN": "1", "PAD_AUDIO": "0", "PAD_PWLIB": r"C:\tmp\pwlib"}
    proc, url = webui_shot.start_server(settings, scratch, app_cmd=[sys.executable, launcher], extra_env=env)
    say("server", url.split("?")[0], "scratch", scratch)
    try:
        webui_shot.api(url, "ui.pick_manufacturer", "stern")
        webui_shot.api(url, "ui.select_tab", "modes")
        time.sleep(3)
        say("rig before:", rig("ps").strip() or "(nothing running)")
        webui_shot.api(url, "modes.tryit")
        t0, last, ts = time.time(), None, {}
        while time.time() - t0 < 3600:
            ts = (webui_shot.state(url).get("modes", {}) or {}).get("tryit") or {}
            now = (ts.get("state"), (ts.get("reason") or "")[:300])
            if now != last:
                say("%5ds tryit %s" % (time.time() - t0, now))
                last = now
            if ts.get("state") in ("live", "ended", "failed"):
                break
            time.sleep(10)
        result["tryit"] = {"state": ts.get("state"), "reason": ts.get("reason")}
        if (ts.get("state") or "") != "live":
            return 2
        result["card_files"] = rig("ls")
        time.sleep(90)
        if sw is None:
            names = rig("names")
            m = re.search(r"^(\d+)\s+%s\s*$" % re.escape(shot), names, re.M | re.I)
            sw = int(m.group(1)) if m else None
            result["switch_names"] = [x for x in names.splitlines() if re.search(r"jet|tgt", x, re.I)][:20]
        say("start shot", shot, "switch", sw)
        if sw is None:
            return 3
        for k in range(6):                            # a game in play (X-Men can take a while to come to attract)
            say("coin", rig("coin").strip()[-80:])
            say("game", rig("game").strip()[-120:])
            time.sleep(25)
            if re.search(r"in_game 0 -> 1", rig("modelog")):
                break
            say("no game yet: again in 30 s")
            time.sleep(30)
        result["game_started"] = bool(re.search(r"in_game 0 -> 1", rig("modelog")))
        rig.shot("rig_game.png")
        result["plays"] = {}
        for run in ("both", "one"):
            got = one_play(rig, run, runs[run], sw, press_ms, out, plunge_first=True, drain_during=(card_key == "xmen"))
            e, n = got.get("end") or {}, runs[run]["end"]
            got["same_as_native"] = bool(e) and e.get("hash") == n["hash"] and e.get("steps") == n["steps"]
            got["want_balls"] = 1 + runs[run]["pays"]["phases_won"]
            result["plays"][run] = got
        with open(os.path.join(out, "mode.log"), "w", encoding="utf-8") as f:
            f.write(rig("modelog"))
        return 0
    finally:
        with open(os.path.join(out, "result.json"), "w", encoding="utf-8") as f:
            json.dump(result, f, indent=1, default=str)
        try:
            webui_shot.api(url, "ui.select_tab", "emulate")
            st = webui_shot.state(url).get("emulate", {})
            if st.get("up") or st.get("running"):
                webui_shot.api(url, "emulate.toggle")
                time.sleep(20)
        except Exception as e:                        # noqa: BLE001
            print("stop:", e, flush=True)
        proc.terminate()
        say("rig after:", rig("ps").strip() or "(nothing running)")


if __name__ == "__main__":
    sys.exit(main() or 0)
