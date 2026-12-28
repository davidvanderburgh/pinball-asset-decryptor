#!/bin/bash
# PAD-2489: captions on a Stern Spike 1 game, on the emulator, hidden and muted. Root in PAD-Runtime with a rig lock:
#   proof_pad2489_s1.sh <card> <grown dir from proof_pad2489_s1_grow.py> <out dir>
# The page is opened with the two flipper buttons as a person does it, Captions turned On, and a game played.
set -u
CARD=$1; GROWN=$2; OUT=$3
R=$(cd "$(dirname "$0")/.." && pwd); T=$R/tools/spike1_emu
export S1_WORK=${S1_WORK:-/var/tmp/${PROOF_WHO:-PAD-2489}-s1} PAD_HIDDEN=1 PAD_LABEL=${PROOF_WHO:-PAD-2489} PAD_AUDIO=0
G=$S1_WORK/game; LOG=$G/padvm/padvm.log; mkdir -p "$OUT"; V=PASS
say() { echo "[$(date +%T)] $*"; }
check() { if [ "$2" = 1 ]; then say "  ok: $1"; else say "  FAIL: $1"; V=FAIL; fi; }
press() { python3 - "$S1_WORK/s1sw.input" "$1" "$2" <<'PY'
import os, struct, sys
p, slot, on = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
b = bytearray(open(p, "rb").read()) if os.path.isfile(p) else bytearray()
if len(b) < 140 or struct.unpack_from("<I", b, 0)[0] != 0x53315357:
    b = bytearray(struct.pack("<III", 0x53315357, 1, 0) + bytes(128))
b[12 + (slot >> 3)] = (b[12 + (slot >> 3)] | (1 << (slot & 7))) if on else (b[12 + (slot >> 3)] & ~(1 << (slot & 7)))
struct.pack_into("<I", b, 8, struct.unpack_from("<I", b, 8)[0] + 1)
open(p + ".tmp", "wb").write(b); os.replace(p + ".tmp", p)
PY
}
frame() { tail -c 2048 "$S1_WORK/spi0.cap" > "$OUT/$1.dmd"; }
said() { grep -c "captions: [A-Z]" "$LOG"; }
read -r L RR < <(sed -n 's/.*PR_PAGE = {[0-9]*, {[^}]*}, \([0-9]*\), \([0-9]*\),.*/\1 \2/p' "$GROWN/build/padrules_data.h")
rm -f "$OUT"/*.dmd
(cd "$T" && S1_PAD_OVERLAY="$GROWN" bash start.sh "$CARD" > "$OUT/start.log" 2>&1)
grep -q READY "$OUT/start.log" || { say "the rig did not come up"; tail -5 "$OUT/start.log"; exit 3; }
for _ in $(seq 180); do grep -q "ready in the game program" "$LOG" && break; sleep 1; done
say "$(grep "ready in the game" "$LOG" | tail -1)"; sleep 20
play() {          # play <name>: a game with shots, a picture for each new caption
    for _ in 1 2; do
        python3 "$T/s1ball.py" coin 4 --work "$S1_WORK" >/dev/null 2>&1; sleep 7
        python3 "$T/s1ball.py" start --work "$S1_WORK" >/dev/null 2>&1; sleep 4
        grep -q "a game starts" "$LOG" && break
    done
    local n=0 was now k=0
    was=$(said); frame "$1-0"
    for i in $(seq ${SECS:-25}); do
        s=${HITS[$((i % ${#HITS[@]}))]}; press $s 1; sleep 0.3; press $s 0; sleep 0.5
        now=$(said); [ "$now" -gt "$was" ] && [ $n -lt 8 ] && { was=$now; n=$((n + 1)); frame "$1-$n"; }
    done
}
read -ra HITS <<< "${S1_HITS:?switch numbers, node*64+index}"
play off; check "Off to start with: no words" "$([ "$(said)" = 0 ] && echo 1)"
(cd "$T" && bash stop.sh >/dev/null 2>&1); cp "$G/game.stock" "$G/game" 2>/dev/null
(cd "$T" && S1_PAD_OVERLAY="$GROWN" bash start.sh "$CARD" > "$OUT/start2.log" 2>&1)
for _ in $(seq 180); do grep -q "ready in the game program" "$LOG" && break; sleep 1; done; sleep 20
press $L 1; press $RR 1; sleep 6; press $L 0; press $RR 0; sleep 0.5; frame page-off
press $RR 1; sleep 0.3; press $RR 0; sleep 0.4; frame page-on
press $L 1; sleep 0.3; press $L 0; sleep 0.4; frame page-place
press $L 1; press $RR 1; sleep 0.3; press $L 0; press $RR 0; sleep 1
grep "settings page" "$LOG" | tail -3
check "the page saved Captions On" "$(grep -q 'settings page: captions 1' "$LOG" && echo 1)"
[ -n "${REC:-}" ] && { mkdir -p "$OUT/film"; rm -f "$OUT"/film/*; python3 - "$S1_WORK/spi0.cap" "$OUT/film" <<'PY' &
import os, sys, time                                  # PAD-2578: the display ten times a second, named by the clock
end = time.time() + 45
while time.time() < end:
    t = time.time()
    with open(sys.argv[1], "rb") as f:
        f.seek(max(0, os.fstat(f.fileno()).st_size - 2048)); b = f.read()
    open("%s/%.2f.dmd" % (sys.argv[2], t), "wb").write(b)
    time.sleep(max(0, 0.1 - (time.time() - t)))
PY
}
play on; check "words shown" "$([ "$(said)" -gt 0 ] && echo 1)"
grep "captions: [A-Z]" "$LOG" | tail -10
check "the game still runs" "$(pgrep -f qemu-arm >/dev/null && echo 1)"
cp "$LOG" "$OUT/padvm.log"
(cd "$T" && bash stop.sh >/dev/null 2>&1); cp "$G/game.stock" "$G/game" 2>/dev/null
say "PROOF $V"
