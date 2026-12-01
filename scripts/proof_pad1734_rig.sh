#!/bin/bash
# PAD-1734 rig proof, step 2 (PAD-Runtime, as root, PAD_SLOT/PAD_LABEL set):
#
#   proof_pad1734_rig.sh <out dir> <tag> <restore iso> <upd>
#
# Boots Queen (<upd> over <restore iso>) hidden and muted on the PB I/O-board
# rig from the image's own NVRAM and shoots the whole screen:
#   <tag>_boot_NNN.png   every ~0.4 s while the game programs start up
#                        (vidprog's STARTING GAME, PLEASE WAIT... splash)
#   <tag>_tilt_K_N.png   a game started, the ball served, TILT nudged 3 times
#   <tag>_menu_NN.png    the service menu (pinprog's own text): Enter, then
#                        Down/Enter steps
# and keeps the game's log lines about the tilt (<tag>_pinprog_tail.txt).
set -u
OUT=$1 TAG=$2 ISO=$3 UPD=$4
T=$(cd "$(dirname "$0")/../tools/pbio_emu" && pwd)
mkdir -p "$OUT"
. "$T/pbiopath.sh"
export PAD_VISIBLE=0 PBIO_FRESH=1
unset PAD_AUDIO
sw() { python3 "$T/sw.py" "$@" >/dev/null; sleep 1.3; }
shot() { bash "$T/shot.sh" "$OUT/${TAG}_$1.png" main >/dev/null 2>&1; }

bash "$T/stop.sh" >/dev/null 2>&1
( n=0; while [ ! -e "$OUT/.$TAG.ready" ] && [ $n -lt 400 ]; do
      shot "boot_$(printf %03d $n)"; n=$((n + 1)); sleep 0.4; done ) &
SHOOTER=$!
bash "$T/watch.sh" "$ISO" "$UPD" | tail -3
touch "$OUT/.$TAG.ready"; wait $SHOOTER; rm -f "$OUT/.$TAG.ready"
sleep 4

# a game, then the tilt
for i in 1 2 3 4 5 6; do sw coin; done
sw start; sleep 4
python3 "$T/sw.py" plunge >/dev/null; sleep 4
shot inplay
for k in 1 2 3; do
    python3 "$T/sw.py" tilt pulse 150 >/dev/null
    for n in 0 1 2 3 4 5; do shot "tilt_${k}_$n"; sleep 0.6; done
    sleep 2
done
grep -a -E "SW.?88|deff_start 07|TILT|OOPS|WARN" "$PBIO_RIG/pinprog.log" 2>/dev/null | grep -v "adj:" | tail -20 > "$OUT/${TAG}_pinprog_tail.txt"

# the service menu
sw enter; shot menu_00
for n in 01 02 03 04 05; do sw down; shot menu_$n; done
sw enter; shot menu_06
sw escape; sw escape; sw escape; sleep 6
bash "$T/status.sh" > "$OUT/${TAG}_after_menu_status.txt" 2>&1
bash "$T/stop.sh" >/dev/null 2>&1
echo "DONE $TAG"
