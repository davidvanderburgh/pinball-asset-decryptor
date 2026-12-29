#!/bin/bash
# proof_pad2629_s3.sh <card, or its folder in the store> <stage dir> <out dir> <server port> - a challenge of the week on a
# Spike 3 title with no champion pages (one slot, hidden and muted).  As root in WSL.
# <stage dir>: WK_SWAP=1 scripts/proof_pad2604_stage.py, so the short name has the second week.
# The board's clock is a week ahead: the second mode is offered, last week's winner after its name on the start menu, and a
# run of it is posted.  The machine's own clock stays, so this is also the server's time winning over a wrong clock.
set -u
W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 OUT=$3 PORT=$4; mkdir -p "$OUT"; rm -f "${OUT:?}"/*.png "${OUT:?}/state.json"
N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump; ML=$D/mode.log; rm -f "$ML"; SRV=; RUN=
say() { echo "$(date +%T) $*"; }
SERVE=(python3 "$W/scripts/proof_pad2604_server.py" "$STAGE" "$PORT" "$OUT/offset" "$OUT/state.json")
echo 0 > "$OUT/offset"; "${SERVE[@]}" > "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
for i in $(seq 20); do grep -q basement "$OUT/server.out" && break; sleep 0.5; done; kill $SRV; echo 604800 > "$OUT/offset"
say "last week: $(tail -1 "$OUT/server.out" | cut -c1-120)"
PAD_LABEL=PAD-2629 PAD_HIDDEN=1 PAD_AUDIO=0 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE/stage \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-1500}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { local f; f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
end() { cp "$ML" "$OUT/mode.log" 2>/dev/null; kill $RUN $SRV 2>/dev/null; sleep 3; bash "$T/s3slot.sh" trim "$N" > /dev/null 2>&1; say "$1"; echo RUN-DONE; exit; }
for i in $(seq 300); do grep -qa "gate is in" "$ML" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 1; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { tail -n 5 "$OUT/s3run.log"; end "FAIL no game process"; }
nsenter -t "$G" -n "${SERVE[@]}" >> "$OUT/server.out" 2>&1 < /dev/null & SRV=$!
for i in $(seq 150); do grep -qa "last week's winner is" "$ML" && break; sleep 2; done
grep -a "weekly challenge:" "$ML" | cut -c1-170
grep -qa "last week's winner is" "$ML" || end "FAIL the winner never came"
for i in $(seq 1 8); do sleep 5; P gamesetup "$N"; done; shot attract
m() { grep -a "MODE CHALLENGE shows\|on the start menu$" "$ML" | tail -1; }
P coin "$N" 4; sleep 2
P sw "$N" "LEFT FLIPPER BUTTON" 3500 & H=$!; P sw "$N" "RIGHT FLIPPER BUTTON" 3500; wait $H; sleep 2; shot menu_0
for i in 1 2 3 4 5 6 7 8; do
    m | grep -q "shows KAIJU RUSH\|KAIJU RUSH picked" && break
    m | grep -q "a folder" && P sw "$N" "ACTION BUTTON" 150 || P sw "$N" "RIGHT FLIPPER BUTTON" 150
    sleep 1.5; shot "menu_$i"
done
sleep 1; shot menu; say "menu: $(m | cut -c1-140)"
P sw "$N" "START BUTTON" 200; sleep 8; shot started
for b in $(seq 1 8); do
    P sw "$N" "ACTION BUTTON" 200; sleep 6
    for i in 1 2 3; do P sw "$N" "LEFT SLINGSHOT" 100; sleep 0.7; done; [ "$b" = 1 ] && shot playing
    for t in 1 2 3; do sleep 6; P drain "$N"; sleep 9; grep -qa "mode boards: game .* posted" "$ML" && break 2; done
done
for i in $(seq 40); do grep -qa "mode boards: game .* posted" "$ML" && break; sleep 2; done
grep -a "challenge\|mode boards:" "$ML" | tail -12 | cut -c1-190
if m | grep -q "KAIJU RUSH" && grep -qa "week 2975 has KAIJU RUSH" "$ML" && grep -qa "posted to the board of KAIJU RUSH.*HTTP 200" "$ML"; then end "PASS s3"; else end "FAIL s3"; fi
