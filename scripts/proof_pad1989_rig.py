"""PAD-1989 emulator proof: which in-game clip does Godzilla Premium/LE 1.16 play at each Planet X Multiball
award, and above all when the hurry-up is collected at the scoop?

DoomWalrus666 asked to play a clip of his own choice at that moment instead of "one of the Planet X Award videos
(jackpots)". The game program keeps six award records in one table (planetx_award1..4, planetx_victoryaward1..2),
and its award screen plays record N, N coming with the event - so which N the hurry-up's scoop asks for decides
whether the moment already has a clip of its own.

On the stock LE 1.16 card, hidden and muted, on a rig slot of its own (rigbatch -n 1, holder PAD-1989), with
stock_probe.c beside the runtime:
  * its LE 1.16 config, plus `watch` lines on rule 7 (Planet X Multiball) and rule 22 (Planet X Hurry Up), and an
    `award clipname` hook INSIDE clip_play (r1 = the clip's name, PAD-444's recipe), so every clip the game asks
    for is a logged line;
  * a game is started, rule 7 started from the probe's trigger, and its lit shots made one after another (the
    switch of each lit bit) until the hurry-up runs; then the scoop.

    python scripts/proof_pad1989_rig.py prep <out dir>      write the files and start the rig job
    python scripts/proof_pad1989_rig.py drive <out dir>     play the mode through, log every clip by name
    python scripts/proof_pad1989_rig.py stop <out dir>      end the job (the rig is stopped and given back)

Saved in <out>: timeline.txt, mode.log, clips.txt (every clip asked for, by name, with the moment), result.json.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
sys.path.insert(0, REPO)

CARD = os.environ.get("PAD1989_CARD") or r"D:\Pinball\images\Stern\spike2\godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw"
KEY = "godzilla_le-1.16"
ELF = os.environ.get("PAD1989_ELF") or r"C:\tmp\PAD-1989\gz_le116.elf"         # the card's /godzilla_le/game (sha1 ea8c6d36...), for the names
HOLDER = "PAD-1989"
SDK = os.path.join(REPO, "tools", "spike2_emu", "modes", "sdk")
EXTRA_CFG = """
# PAD-1989: every clip the game asks for: inside clip_play, r1 = the name (PAD-444)
award    clipname 0x52a20 0xe28d2004 0xe28d000c
award    pxentry 0xf99a0 0xe1a02003 0xe0813003
# ^ inside the Planet X award display (LE 1.16; Pro 0xf7238): r3 = the award entry index x 44
# 7 cmode_planet_x_multiball, 22 cmode_planet_x_hurry_up (the port's rule lines)
watch 7  planetx_mb   vt 0x0063f2c8
watch 22 planetx_hurry vt 0x0063f4e8
"""
#: shot bit -> switch (MODE_SDK.md's table, Pro 1.15; checked here against the probe's `SP shot` lines)
SWITCH_OF = {
    0x00100000: 73, 0x00200000: 81, 0x00400000: 77, 0x00080000: 76, 0x08000000: 48,
    0x10000000: 78, 0x20000000: 79, 0x40000000: 80, 0x80000000: 85, 0x100000000: 86, 0x200000000: 87,
    0x1000000000: 82,
}
SCOOP = 53
COLLECT = 0x2000000000      # Planet X Hurry Up's lit shot: the scoop's SELECT CITY bit
HURRY_WAIT = int(os.environ.get("PAD1989_HURRY_WAIT", "12"))   # seconds the hurry-up runs before the scoop (99 = let it time out)

JOB = r"""#!/bin/bash
# PAD-1989 rig job: the stock card with stock_probe beside the runtime, a game started, then the slot held
# (a rig note every 30 s) until %(out_wsl)s/stop appears or 45 minutes pass.
. "%(rig)s/rigjob.sh"
job_begin "$1" "$2"
cp /tmp/pad1989/stockprobe.so "$ROOT/lib/stockprobe.so"
cp "%(sdk_wsl)s/ports/godzilla_le-1.16.port" "$DUMP/game.port"
cp "%(out_wsl)s/stockprobe.cfg" "$DUMP/stockprobe.cfg"
rm -f "$DUMP/mode.log"
export PAD_MODE_SO=/lib/stockprobe.so
job_boot 60
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || job_fail "$JOB_WHY"
job_sleep 5
job_start_game || job_fail "attract=${JOB_ATTRACT_S}s $JOB_WHY"
job_say "GAME READY slot=$PAD_SLOT root=$ROOT"
echo "$PAD_SLOT" > "%(out_wsl)s/slot.txt"
for i in $(seq 1 90); do
    [ -f "%(out_wsl)s/stop" ] && break
    bash "$RIG/riglock.sh" note "$PAD_SLOT" "PAD-1989 planet x proof" >/dev/null 2>&1
    sleep 30
done
cp "$DUMP/mode.log" "%(out_wsl)s/mode.log" 2>/dev/null
job_pass "held until stop"
"""

HELPER = r"""#!/bin/bash
export PAD_SLOT=$(cat "%(out_wsl)s/slot.txt") PAD_LABEL=PAD-1989 PAD_HOME=/home/pad HOME=/home/david
RIG=%(rig)s
cd "$RIG" || exit 9
. "$RIG/padpath.sh"
D=$ROOT/dump
case "$1" in
    press)   python3 swpoke.py "$2" "${3:-150}" ;;
    plunge)  python3 plunge.py plunge ;;
    start)   echo "$2" > "$D/stockprobe.start"; chmod 666 "$D/stockprobe.start" ;;
    mark)    echo "$2" > "$D/stockprobe.mark" ;;
    dshot)   echo "$2" > "$D/stockprobe.shot"; chmod 666 "$D/stockprobe.shot" ;;
    log)     tail -n +"${2:-1}" "$D/mode.log" 2>/dev/null ;;
    shot)    bash glshot.sh "$2" ;;
    padvid)  for f in $(ls -t "$PAD_LOGDIR"/padvid*.log 2>/dev/null | head -1); do grep serving "$f" | tail -n "${2:-40}"; done ;;
    note)    bash riglock.sh note "$PAD_SLOT" "PAD-1989 planet x proof" ;;
esac
"""


def wsl_path(p):
    p = os.path.abspath(p).replace("\\", "/")
    return "/mnt/%s%s" % (p[0].lower(), p[2:])


def run(args, timeout=120):
    r = subprocess.run(["wsl", "-d", "PAD-Runtime", "-u", "root", "--"] + args, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, env=dict(os.environ, MSYS_NO_PATHCONV="1"))
    return (r.stdout or "") + (r.stderr or "")


def prep(out):
    os.makedirs(out, exist_ok=True)
    for f in ("stop", "slot.txt", "mode.log"):
        if os.path.exists(os.path.join(out, f)):
            os.remove(os.path.join(out, f))
    with open(os.path.join(SDK, "stock_probe.godzilla_le-1.16.cfg"), encoding="utf-8") as f:
        cfg = f.read()
    v = {"out_wsl": wsl_path(out), "sdk_wsl": wsl_path(SDK), "rig": wsl_path(os.path.join(REPO, "tools", "spike2_emu"))}
    for name, text in (("stockprobe.cfg", cfg + EXTRA_CFG), ("job.sh", JOB % v), ("rig.sh", HELPER % v),
                       ("list.txt", "%s|%s|PAD_SPEED=1 PAD_JOB_CAP=3000\n" % (KEY, wsl_path(CARD)))):
        with open(os.path.join(out, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    launch = os.path.join(out, "launch.sh")
    with open(launch, "w", encoding="utf-8", newline="\n") as f:
        f.write("cd %s && RIG=$(pwd) setsid nohup env HOME=/home/david bash rigbatch.sh -n 1 --who %s --speed 1 "
                "--job-cap 3000 --out %s/batch %s/list.txt -- bash %s/job.sh > %s/batch.log 2>&1 < /dev/null &\n"
                "disown; sleep 3\n" % (v["rig"], HOLDER, v["out_wsl"], v["out_wsl"], v["out_wsl"], v["out_wsl"]))
    print(run(["bash", wsl_path(launch)]))


class Rig:
    def __init__(self, out):
        self.sh = wsl_path(os.path.join(out, "rig.sh"))
        self.seen = 1

    def __call__(self, *a, timeout=120):
        return run(["bash", self.sh] + [str(x) for x in a], timeout=timeout)

    def new(self):
        txt = self("log", self.seen)
        lines = [x for x in txt.splitlines() if x.strip()]
        self.seen += len(lines)
        return lines


def names_at():
    """{VA: C string} for decoding the clipname hook's r1."""
    from pinball_decryptor.plugins.stern import progreloc
    raw = open(ELF, "rb").read()
    segs = progreloc.load_segments(raw)
    _o2v, v2o = progreloc.seg_maps(segs)

    def name(va):
        o = v2o(va)
        if o is None:
            return None
        e = raw.find(b"\0", o)
        t = raw[o:e]
        return t.decode("latin1") if 0 < len(t) < 80 and all(32 <= c < 127 for c in t) else None
    return name


AWARD = re.compile(r"SP AWARD (\S+) .*")


def drive(out):
    rig = Rig(out)
    name = names_at()
    log, clips = [], []
    moment = ["before"]

    def take():
        for ln in rig.new():
            log.append(ln)
            m = re.search(r"SP AWARD clipname .*?r1 0x([0-9a-f]+)", ln)
            if m:
                n = name(int(m.group(1), 16)) or ("?0x" + m.group(1))
                clips.append((time.strftime("%H:%M:%S"), moment[0], n))
                print("  CLIP", moment[0], n, flush=True)
            elif re.search(r"SP (START|STOP|SHOT|AWARD|shot|event|STATE 7|STATE 22|refused)", ln):
                print("  ", ln[:220], flush=True)

    def lit():
        for ln in reversed(log):
            m = re.search(r"SP STATE (7|22) .*?lit 0x([0-9a-f]+)", ln)
            if m:
                return int(m.group(2), 16)
        return 0

    take()
    base = len(log)                         # a later drive on the same game: older lines hold an earlier hurry-up
    moment[0] = "start rule 7"
    rig("start", 7)
    for _ in range(4):
        time.sleep(2)
        take()
    for step in range(120):
        take()
        cur = lit()
        hurry = any(re.search(r"SP START 22", x) for x in log[base:])
        bits = [b for b in SWITCH_OF if cur & b]
        if not cur and not hurry:
            time.sleep(1.0)                 # the last bridge shot: give the hurry-up's start time to reach the log
            take()
            hurry = any(re.search(r"SP START 22", x) for x in log[base:])
        if hurry and step > 0:
            moment[0] = "hurry-up running, scoop not hit"
            rig("mark", "hurry_wait")
            for _ in range(HURRY_WAIT // 2):
                time.sleep(2)
                take()
            moment[0] = "scoop hit (hurry-up collect)"
            rig("mark", "scoop")
            rig("press", SCOOP, 150)
            rig("dshot", "0x%x" % COLLECT)  # the scoop's mode shot (SELECT CITY), the bit the hurry-up lights
            for _ in range(6):
                time.sleep(2)
                take()
            break
        if not cur:
            moment[0] = "nothing lit: scoop"
            rig("press", SCOOP, 150)
            time.sleep(2)
            continue
        if bits and False:     # switches proved unreliable (Big loop 82 never dispatched): the probe sends every shot
            b = bits[0]
            moment[0] = "lit 0x%x sw %d" % (cur, SWITCH_OF[b])
            rig("press", SWITCH_OF[b], 150)
        else:
            b = cur & -cur          # its lowest lit bit, dispatched by the probe (a spinner: 0x800)
            moment[0] = "lit 0x%x shot 0x%x" % (cur, b)
            rig("dshot", "0x%x" % b)
        time.sleep(1.0)
    take()
    with open(os.path.join(out, "clips.txt"), "w", encoding="utf-8") as f:
        for c in clips:
            f.write("%s\t%s\t%s\n" % c)
    with open(os.path.join(out, "drive_log.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(log))
    print(rig("padvid", 60))


def main():
    cmd, out = sys.argv[1], os.path.abspath(sys.argv[2])
    if cmd == "prep":
        prep(out)
    elif cmd == "drive":
        drive(out)
    elif cmd == "stop":
        open(os.path.join(out, "stop"), "w").close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
