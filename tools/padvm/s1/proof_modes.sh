#!/bin/bash
# proof_modes.sh - custom modes (PAD-2162) proven in a grown Spike 1 game program on the emulator rig, hidden and
# muted. Run as root in PAD-Runtime, with a rig lock held (stop.sh ends every Spike 1 run):
#
#   proof_modes.sh <grown dir: game + padvm/> <out dir> <prefix>
#
# S1_START "node idx,node idx,..."  the mode's start switches, pressed in turn (each once)
# S1_CARD  the card image, when the rig's work folder has no game yet
# S1_SHOT  "node idx"               a shot switch, pressed S1_SHOTS times (default 4)
#
# Out: <prefix>_padvm.log (the rules' own lines), <prefix>_panel.dmd (the DMD frame a second into the mode),
# <prefix>_wire.cap (the node bus from the mode's start to its end: coils and LEDs), <prefix>_run.txt.
set -u
GROWN=$1; OUT=$2; PFX=$3
T=$(cd "$(dirname "$0")/../../spike1_emu" && pwd)
export S1_WORK=${S1_WORK:-/var/tmp/pad1677_s1work} PAD_HIDDEN=1 PAD_LABEL=${PAD_LABEL:-PAD-2162} PAD_AUDIO=0
G=$S1_WORK/game
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
say() { echo "[$(date +%T)] $*"; }
# start.sh plays the grown program for this start only (as Try it does) and puts the stock one back after
LOG=$G/padvm/padvm.log
(cd "$T" && S1_PAD_OVERLAY="$GROWN" bash start.sh ${S1_CARD:+"$S1_CARD"} > "$OUT/${PFX}_start.log" 2>&1)
grep -q READY "$OUT/${PFX}_start.log" || { say "the rig did not come up"; tail -5 "$OUT/${PFX}_start.log"; exit 3; }
for _ in $(seq 1 240); do grep -q "ready in the game program" "$LOG" && break; sleep 1; done
say "$(grep "ready in the game" "$LOG" | tail -1)"
sleep 20
press() {
    python3 - "$S1_WORK/s1sw.input" "$1" "$2" "$3" <<'PY'
import os, struct, sys
p, node, idx, on = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4])
try:
    b = bytearray(open(p, "rb").read())
except OSError:
    b = bytearray()
if len(b) < 140 or struct.unpack_from("<I", b, 0)[0] != 0x53315357:
    b = bytearray(struct.pack("<III", 0x53315357, 1, 0) + bytes(128))
slot = node * 64 + idx
b[12 + (slot >> 3)] = (b[12 + (slot >> 3)] | (1 << (slot & 7))) if on else (b[12 + (slot >> 3)] & ~(1 << (slot & 7)))
struct.pack_into("<I", b, 8, struct.unpack_from("<I", b, 8)[0] + 1)
open(p + ".tmp", "wb").write(b); os.replace(p + ".tmp", p)
PY
}
tap() { press "$1" "$2" 1; sleep 0.4; press "$1" "$2" 0; sleep 0.6; }
# a slow booter (WWE LE, with its video) can still be in its attract start-up: coin and Start again
for try in 1 2; do
    python3 "$T/s1ball.py" coin ${S1_COINS:-4} --work "$S1_WORK" >/dev/null 2>&1; sleep ${S1_COIN_WAIT:-7}
    python3 "$T/s1ball.py" start --work "$S1_WORK" >/dev/null 2>&1
    for _ in $(seq 1 30); do grep -q "a game starts" "$LOG" && break; sleep 1; done
    grep -q "a game starts" "$LOG" && break
done
grep -q "a game starts" "$LOG" || { say "no game started"; tail -5 "$LOG"; exit 4; }
for _ in $(seq 1 30); do grep -q "rules: ball" "$LOG" && break; sleep 1; done
say "$(grep "a game starts" "$LOG" | tail -1); $(grep "rules: ball" "$LOG" | tail -1)"
sleep 3
W0=$(stat -c %s "$S1_WORK/ttyS4.cap")
IFS=, read -ra STARTS <<< "${S1_START:-}"
for s in "${STARTS[@]}"; do tap $s; done
for _ in $(seq 1 20); do grep -q "started (" "$LOG" && break; sleep 0.5; done
grep -q "started (" "$LOG" || { say "no mode started"; tail -8 "$LOG"; exit 5; }
say "$(grep "started (" "$LOG" | tail -1)"
sleep 1.5
tail -c 2048 "$S1_WORK/spi0.cap" > "$OUT/${PFX}_panel.dmd"
for _ in $(seq 1 ${S1_SHOTS:-4}); do tap ${S1_SHOT}; done
for _ in $(seq 1 60); do grep -q "ended (" "$LOG" && break; sleep 0.5; done
sleep 1
W1=$(stat -c %s "$S1_WORK/ttyS4.cap")
tail -c +$((W0 + 1)) "$S1_WORK/ttyS4.cap" | head -c $((W1 - W0)) > "$OUT/${PFX}_wire.cap"
say "$(grep "ended (" "$LOG" | tail -1)"
cp "$LOG" "$OUT/${PFX}_padvm.log"
pgrep -f qemu-arm >/dev/null && say "game still running" || say "GAME GONE"
(cd "$T" && bash stop.sh >/dev/null 2>&1)
cp "$G/game.stock" "$G/game"
say "done"
