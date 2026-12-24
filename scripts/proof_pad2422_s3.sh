#!/bin/bash
# PAD-2422 emulator proof on a Spike 3 title: which games Insider Connected is sent, read from a stand-in agent
# (padagent64, the card's Offline Insider, answering 200 to everything) put in the run's own network.
#   (root, WSL)  bash proof_pad2422_s3.sh <card> <stage dir> <kit dir> <out dir> <games...>
# games: std | mode (our mode starts in ball 1) | coop (the start menu's CO-OP PLAY)
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd); T=$W/tools/spike3_emu
CARD=$1 STAGE=$2 KIT=$3 OUT=$4; shift 4
mkdir -p "$OUT"; N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; D=$SD/connectivity.up/dump
rm -f "$D/mode.log"
say() { echo "$(date +%T) $*" | tee -a "$OUT/timeline.txt"; }
PAD_HIDDEN=1 PAD_S3_MODE_SO=$W/tools/spike2_emu/modes/sdk/prebuilt/mode64.so PAD_S3_MODE_FILES=$STAGE \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs "${SECS:-1500}" > "$OUT/s3run.log" 2>&1 < /dev/null & RUN=$!
say "slot $N"
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
shot() { f=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$f" ] && cp "$f" "$OUT/$1.png"; }
end() { cp "$D/mode.log" "$OUT/mode.log"; cp "$AL" "$OUT/padagent.log"; kill $RUN 2>/dev/null; sleep 3; say "$1"; echo JOB DONE; exit; }
for i in $(seq 1 200); do grep -qa "gate is in" "$D/mode.log" 2>/dev/null && break; sleep 2; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
say "game process ${G:-none}"; [ -n "$G" ] || { AL=/dev/null; end "no game process"; }
mkdir -p "$D/pad2422" "$D/log/connectivity"; cp "$KIT"/{padinsider.cfg,achievements.json,properties.txt} "$D/pad2422/"
cp "$W/pinball_decryptor/resources/insider/padagent64" "$D/pad2422/padagent"; chmod 755 "$D/pad2422/padagent"
AL=$D/log/connectivity/padagent.log
nsenter -t "$G" -n -m --root --wd /dump/pad2422/padagent -v -c /dump/pad2422 > "$OUT/agent.out" 2>&1 < /dev/null &
for i in $(seq 1 60); do grep -q "picked protocol" "$AL" 2>/dev/null && break; sleep 2; done
say "agent: $(grep -a 'picked protocol' "$AL" | tail -1)"
sleep "${ATTRACT:-60}"; shot attract
n=0
for g in "$@"; do
    n=$((n+1)); a0=$(wc -l < "$AL"); m0=$(wc -l < "$D/mode.log")
    P coin "$N" 4; sleep 2
    if [ "$g" = coop ]; then
        P sw "$N" "LEFT FLIPPER BUTTON" 3500 & P sw "$N" "RIGHT FLIPPER BUTTON" 3500; wait $!; sleep 2
m() { grep -a "MODE CHALLENGE shows\|on the start menu$" "$D/mode.log" | tail -1; }
        for i in 1 2 3 4 5 6 7 8; do m | grep -q "shows CO-OP PLAY\|CO-OP PLAY picked" && break; P sw "$N" "RIGHT FLIPPER BUTTON" 150; sleep 1; done
        m | grep -q "a folder" && { P sw "$N" "ACTION BUTTON" 150; sleep 1.5; }
        shot "menu_$n"; say "menu: $(m | cut -c1-120)"
    fi
    P sw "$N" "START BUTTON" 200; sleep 8; shot "g${n}_${g}_start"
    [ "$g" = coop ] && { P sw "$N" "START BUTTON" 200; sleep 5; P sw "$N" "START BUTTON" 200; sleep 5; }
    for b in 1 2 3 4 5 6 7 8 9 10 11 12; do
        P sw "$N" "ACTION BUTTON" 200; sleep 6; P sw "$N" "LEFT SLINGSHOT" 100; sleep 2
        [ "$g$b" = mode1 ] && { echo 1 > "/proc/$G/root/connectivity/dump/mode.start"; sleep 12; }
        [ "$b" = 1 ] && shot "g${n}_${g}_play"
        for t in 1 2 3; do sleep 6; P drain "$N"; sleep 10; tail -n +$((m0+1)) "$D/mode.log" | grep -a "game: in_game" | tail -1 | grep -q "1 -> 0" && break; done
        for t in 1 2 3; do P sw "$N" "ACTION BUTTON" 150; sleep 1.5; done
        sleep 6; tail -n +$((m0+1)) "$D/mode.log" | grep -a "game: in_game" | tail -1 | grep -q "1 -> 0" && break
    done
    sleep 25; shot "g${n}_${g}_end"
    sed -n "$((a0+1)),\$p" "$AL" > "$OUT/agent_${n}_$g.txt"; sed -n "$((m0+1)),\$p" "$D/mode.log" > "$OUT/mode_${n}_$g.txt"
    say "game $n $g: $b ball(s), $(wc -l < "$OUT/agent_${n}_$g.txt") agent lines; $(grep -a 'insider:' "$OUT/mode_${n}_$g.txt" | tail -1 | cut -c1-150)"
done
end "$n games"
