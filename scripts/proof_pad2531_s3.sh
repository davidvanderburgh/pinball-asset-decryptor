#!/bin/bash
# PAD-2531 emulator proof: whole games on a Spike 3 title with RACE YOUR BEST on (stage: tools/spike3_emu/proofs/menuproof.py
# --rows race_best).
#   (root, WSL)  bash proof_pad2531_s3.sh <card> <stage dir> <row's live address> <work dir>
# Boots the card, then runs <work dir>/<n>.sh (1, 2, 3 ...) in order, each in this shell, its output in <n>.out and <n>.done
# when it is over; `quit` in one ends the run, and so do 30 minutes with nothing to do. What they may call:
#   play <name> <players> "<hits per ball ...>"   a whole game: that many hits a ball, then tilted away and drained
#   row <0|1>      the row's setting, as the operator would set it      shot <name>      the glass
#   reboot         the machine off and on, its settings and files kept  film <name> <s>  every frame of that long
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 AT=$3 C=$4; OUT=$C/out; mkdir -p "$OUT"
N=${SLOT:-$(bash "$T/s3slot.sh" free)}; SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump; ML=$D/mode.log
say() { echo "$(date +%T) $*"; }
P() { python3 "$T/s3press.py" "$@" 2>&1 < /dev/null | tail -1; }
sw() { P sw "$N" "$1" "${2:-120}"; }
last() { ls "$SD"/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1; }
shot() { local f; f=$(last); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
film() { local e p= f; mkdir -p "$OUT/$1"; e=$(($(date +%s) + $2))
    while [ "$(date +%s)" -lt "$e" ]; do f=$(last); [ -n "$f" ] && [ "$f" != "$p" ] && cp "$f" "$OUT/$1/$(date +%s%3N).png" 2>/dev/null && p=$f; sleep 0.03; done; }
# the first of these names the title's switch table has (some write L / R for LEFT / RIGHT)
named() { python3 - "$SD/switches.json" "$@" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for n in sys.argv[2:]:
    for x in (n, n.replace("LEFT ", "L ").replace("RIGHT ", "R ")):
        if x in d:
            print(x); sys.exit()
print(sys.argv[2])
PY
}
row() { python3 - "$N" "$AT" "$1" <<'PY'
import glob, os, re, struct, sys
slot, at, v = sys.argv[1], int(sys.argv[2], 0), int(sys.argv[3])
mine = re.compile(r"slot%s(?!\d)" % slot)
for p in glob.glob("/proc/[0-9]*"):
    try:
        maps = open(p + "/maps").read()
        if "mode.so" not in maps or not mine.search(open(p + "/mountinfo").read() + open(p + "/environ").read()):
            continue
        spot = at + min(int(x.split("-")[0], 16) for x in maps.splitlines() if re.search(r"/game( \(deleted\))?$", x))
        with open(p + "/mem", "r+b", 0) as m:
            m.seek(spot); was = struct.unpack("<i", m.read(4))[0]
            m.seek(spot); m.write(struct.pack("<i", v))
        print("row %d -> %d" % (was, v)); break
    except (OSError, ValueError):
        continue
else:
    print("row: no game process")
PY
}
since() { tail -n +$((M0 + 1)) "$ML" | grep -a "race your best"; }
best() { md5sum "$D"/pad_race_best_* 2>&1 | cut -c1-120; }
up() {
    rm -f "$ML"; export PAD_HIDDEN=1 PAD_LABEL=PAD-2531 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE
    bash "$T/s3run.sh" "$CARD" --slot "$N" "$@" --bus --bridge --secs "${SECS:-7000}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
    local i; for i in $(seq 1 300); do grep -qaE "race your best: (armed|off|no )" "$ML" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || { say "the run ended"; tail -5 "$OUT/s3run.log"; return 1; }; sleep 1; done
    say "slot $N"; grep -a "race your best" "$ML"
    START=$(named "START BUTTON"); ACT=$(named "ACTION BUTTON"); TILT=$(named "TILT PENDULUM" "PLUMB BOB TILT" "TILT")
    HIT=("$(named "LEFT SLINGSHOT" "LEFT SLING")" "$(named "RIGHT SLINGSHOT" "RIGHT SLING")")
    # a first boot stops at GAME SETUP, left by a held Start
    for i in $(seq 1 8); do sleep 6; P gamesetup "$N"; done; shot boot
}
down() { kill $RUN 2>/dev/null; wait $RUN 2>/dev/null; sleep 3; }
reboot() { down; up; }
quit() { cp "$ML" "$OUT/mode.log"; down; QUIT=1; }
hits() { local i; for i in $(seq 1 "$1"); do sw "${HIT[$((i % ${#HIT[@]}))]}" 80; sleep 0.5; done; }
tiltout() { local i; for i in 1 2 3 4; do sw "$TILT"; sleep 2; done; sleep 2; P drain "$N"; }
play() {
    local name=$1 np=$2 n b h i k; local -a hh=($3)
    M0=$(wc -l < "$ML"); P coin "$N" 4; sleep 1; sw "$START" 200; sleep 5
    for i in $(seq 2 "$np"); do sw "$START" 200; sleep 2; done
    for n in $(seq 1 14); do
        b=$(since | grep -c " over at "); h=${hh[$(((n - 1) % ${#hh[@]}))]}
        sw "$ACT" 200; sleep 4; hits "$h"; sleep 1.5; shot "${name}_${n}_live"
        tiltout
        for i in $(seq 1 60); do [ "$(since | grep -c " over at ")" -gt "$b" ] && break; sleep 0.4; done
        for k in 1 2 3; do sleep 0.6; shot "${name}_${n}_end$k"; done
        for i in 1 2 3 4 5 6; do since | grep -qE "game over \(|not kept" && break 2; sleep 1; done
    done
    for k in 1 2 3; do shot "${name}_over$k"; sleep 1; done
    for i in 1 2 3 4 5 6; do sw "$ACT" 200; sleep 1.2; done; sleep 8
    echo "== $name"; since; grep -a "score feed\|game: in_game" <(tail -n +$((M0 + 1)) "$ML") | tail -3 | cut -c1-160; best
}
trap down EXIT
up --fresh > "$C/boot.out" 2>&1; echo $? > "$C/boot.done"
i=1; idle=$(date +%s); QUIT=
while [ -z "$QUIT" ] && [ $(($(date +%s) - idle)) -lt 1800 ]; do
    if [ -f "$C/$i.sh" ]; then . "$C/$i.sh" > "$C/$i.out" 2>&1; echo done > "$C/$i.done"; i=$((i + 1)); idle=$(date +%s); fi
    sleep 1
done
echo JOB DONE
