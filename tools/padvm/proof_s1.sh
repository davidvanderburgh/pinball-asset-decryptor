#!/bin/bash
# proof_s1.sh <vm folder> <out dir> <prefix> - one play of a video mode grown into a Spike 1 game program (GOT LE by
# default), in the emulator (PAD-1677). Run as root in PAD-Runtime, with nobody else's Spike 1 run up (the rig is one
# a machine: stop.sh stops every one). The folder is scripts/pad1677_runs.py's vm_<run>: `game` (the grown program)
# and padvm/ (the play's files). It boots the grown program hidden and muted in this ticket's own work folder
# ($S1_WORK, never David's), asks for the play (<slug>.start; or both flipper buttons held with the ball served to
# the lane: PROOF_HOLD_START=1), and at each held step keeps the DMD frame the game sent (<prefix>_<step>.dmd, from
# the /dev/spi0 capture) and lets it go on; then waits for the END line. PROOF_EXTRA=<script> is sourced once the
# play has begun.
set -u
VMD=$1; OUT=$2; PFX=$3
T=$(cd "$(dirname "$0")/../spike1_emu" && pwd)
export S1_WORK=${S1_WORK:-/var/tmp/pad1677_s1work} PAD_HIDDEN=1 PAD_LABEL=${PAD_LABEL:-PAD-1677} PAD_AUDIO=0
G=$S1_WORK/game
mkdir -p "$OUT"
exec > >(tee "$OUT/${PFX}_run.txt") 2>&1
say() { echo "[$(date +%T)] $*"; }
[ -f "$G/game.stock" ] || cp "$G/game" "$G/game.stock"
cp "$VMD/game" "$G/game"; chmod 755 "$G/game"
rm -rf "$G/padvm"; cp -r "$VMD/padvm" "$G/padvm"; chmod -R a+rwX "$G/padvm"
LOG=$G/padvm/padvm.log; : > "$LOG"; chmod 666 "$LOG"
SLUG=$(basename "$(ls "$G"/padvm/*.inputs "$G"/padvm/*.replay 2>/dev/null | head -1)" | sed 's/\.[a-z]*$//')
[ -n "$SLUG" ] || SLUG=night_harbour
(cd "$T" && bash start.sh > "$OUT/${PFX}_start.log" 2>&1)
grep -q READY "$OUT/${PFX}_start.log" || { say "the rig did not come up"; tail -5 "$OUT/${PFX}_start.log"; exit 3; }
for _ in $(seq 1 240); do grep -q "ready in the game program" "$LOG" && break; sleep 1; done
say "$(grep "ready in the game" "$LOG" | tail -1)"
sleep 20                                              # attract: the game's own boot screens done
press() {                                             # press <node> <index> <1|0>: the viewer's switch input file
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
if [ "${PROOF_HOLD_START:-0}" = 1 ]; then
    python3 "$T/s1ball.py" coin ${S1_COINS:-4} --work "$S1_WORK" >/dev/null 2>&1; sleep ${S1_COIN_WAIT:-$(( ${S1_COINS:-4} * 12 / 10 + 2 ))}   # the keeper spaces its coin pulses: Start once they have all counted                          # the ball keeper's own pulses
    python3 "$T/s1ball.py" start --work "$S1_WORK" >/dev/null 2>&1                                   # it serves the ball to the lane
    # the game's own start first (the runtime logs it): the older framework (Whoa Nellie, can crusher, Primus) takes
    # both flipper buttons held at Start as something else, and starts no game
    for _ in $(seq 1 ${S1_START_WAIT:-5}); do grep -q "a game starts" "$LOG" && break; sleep 1; done
    # S1_ASK=1: once the game runs, the play is asked for (the start token) rather than started by the flippers held
    # as the ball comes - the older framework's single-ball titles serve the ball before a game has begun
    [ "${S1_ASK:-0}" = 1 ] && { echo "$PFX" > "$G/padvm/$SLUG.start"; chmod 666 "$G/padvm/$SLUG.start"; }
    # the title's flipper buttons (node index): S1_L / S1_R, Game of Thrones' by default (Ghostbusters LE: 8 25 / 8 24)
    [ "${S1_ASK:-0}" = 1 ] || { press ${S1_L:-8 2} 1; press ${S1_R:-8 3} 1; }   # held as the ball comes
    for _ in $(seq 1 90); do grep -q "begins" "$LOG" && break; sleep 1; done
    sleep 0.5; press ${S1_L:-8 2} 0; press ${S1_R:-8 3} 0
    say "a game started, both flipper buttons held as the ball came"
else
    echo "$PFX" > "$G/padvm/$SLUG.start"; chmod 666 "$G/padvm/$SLUG.start"
fi
for _ in $(seq 1 60); do grep -q "begins" "$LOG" && break; sleep 0.5; done
grep -q begins "$LOG" || { say "no play began"; grep -v buttons "$LOG" | tail -5; exit 4; }
say "$(grep begins "$LOG" | tail -1)"
[ -n "${PROOF_EXTRA:-}" ] && . "$PROOF_EXTRA"
for h in $(cat "$G/padvm/$SLUG.holds" 2>/dev/null); do
    for _ in $(seq 1 900); do grep -q "held at step $h\$" "$LOG" && break; grep -q "END steps" "$LOG" && break; sleep 0.5; done
    sleep 2                                           # frames of the held step reach the capture
    tail -c 2048 "$S1_WORK/spi0.cap" > "$OUT/${PFX}_$(printf %05d "$h").dmd"
    say "kept the DMD frame at step $h"
    echo "$h" > "$G/padvm/$SLUG.go"; chmod 666 "$G/padvm/$SLUG.go"
done
for _ in $(seq 1 1200); do grep -q "END steps" "$LOG" && break; sleep 0.5; done
sleep 2
echo "--- padvm.log"
cat "$LOG"
cp "$LOG" "$OUT/${PFX}_padvm.log"
pgrep -f qemu-arm-pad >/dev/null && echo "game still running" || echo "GAME GONE"
