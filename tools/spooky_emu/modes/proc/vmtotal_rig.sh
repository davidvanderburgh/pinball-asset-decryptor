#!/bin/bash
# vmtotal_rig.sh <rm .pkg> <pad folder> <out dir> [<holder switch>]   (as root in PAD-Runtime)
#
# A video mode played to its end on Rick and Morty (P-ROC), hidden and muted, with screen grabs of the
# total PAD-1849 puts on the last frame (PAD-1860). <pad folder> is a Try it folder with a video mode
# whose replay plays it (scripts/pad1675_runs.py stages one), started from <holder switch> (default
# scoop). Boots the game with the folder as its pad/, coins up, starts, launches the ball, holds the
# holder's switch closed and waits for padmodes.log's "the play is over".
# Out: before_play.png, during.png, total_a.png (0.4 s into the total), total_b.png (1.2 s),
# after.png (5 s: the game's screen), after2.png (the switch let go), padmodes.log, run.out,
# game_tail.txt, game_errors.txt.  Takes a rig with riglock.sh (any free slot) and lets it go.
set -u
M=$(cd "$(dirname "$0")" && pwd)
T=$(cd "$M/../.." && pwd)
P=$T/proc
L=$T/../spike2_emu/riglock.sh
PKG=${1:?usage: vmtotal_rig.sh <pkg> <pad folder> <out dir> [holder]}; PAD=${2:?pad folder}; OUT=${3:?out dir}
HOLDER=${4:-scoop}
mkdir -p "$OUT"; rm -f "$OUT"/*.png "$OUT"/*.log
WHO=${PAD_LABEL:-PAD-1860}
S=
for k in $(seq 1 120); do
    S=$(bash "$L" take --any "$WHO" "Spooky P-ROC video mode total proof" 2>/dev/null | sed -n 's/^slot=//p')
    [ -n "$S" ] && break; sleep 15
done
[ -n "$S" ] || { echo "no free rig"; exit 1; }
echo "slot $S"
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0 SPK_PAD_OVERLAY=$PAD
. "$P/sppath.sh"
( while sleep 30; do bash "$L" use "$S" "$WHO" "Spooky P-ROC video mode total proof" >/dev/null 2>&1 || true; done ) &
KEEP=$!
timeout 900 bash "$P/watch.sh" "$PKG" > "$OUT/run.out" 2>&1
echo "watch rc=$?"
LOG=$SPP_RIG/game/RickAndMorty/pad/padmodes.log
ok=0
for i in $(seq 1 90); do
    grep -q 'PadModes joined the game' "$LOG" 2>/dev/null && { ok=1; break; }
    spp_alive game || break
    sleep 2
done
if [ $ok = 1 ]; then
    echo "joined"; sleep 8
    bash "$P/sw.sh" tap coin1 150; sleep 2
    bash "$P/sw.sh" tap startButton 200; sleep 8
    bash "$P/shot.sh" "$OUT/before_play.png" >/dev/null 2>&1
    bash "$P/sw.sh" tap launchBall 200; sleep 5
    bash "$P/sw.sh" sw "$HOLDER" 1; sleep 1
    t=0; got=0
    while [ $t -lt 200 ]; do
        grep -q 'the play is over' "$LOG" 2>/dev/null && { got=1; break; }
        [ $t = 25 ] && bash "$P/shot.sh" "$OUT/during.png" >/dev/null 2>&1
        sleep 1; t=$((t+1))
    done
    if [ $got = 1 ]; then
        echo "over after ~${t}s"
        sleep 0.4; bash "$P/shot.sh" "$OUT/total_a.png" >/dev/null 2>&1
        sleep 0.8; bash "$P/shot.sh" "$OUT/total_b.png" >/dev/null 2>&1
        sleep 4;   bash "$P/shot.sh" "$OUT/after.png" >/dev/null 2>&1
        bash "$P/sw.sh" sw "$HOLDER" 0
        sleep 3
        bash "$P/shot.sh" "$OUT/after2.png" >/dev/null 2>&1
    else
        echo "no end in 200 s"; bash "$P/shot.sh" "$OUT/noend.png" >/dev/null 2>&1
    fi
else
    echo "runtime never joined"
fi
cp "$LOG" "$OUT/padmodes.log" 2>/dev/null
tail -60 "$SPP_RIG/game.out" > "$OUT/game_tail.txt" 2>/dev/null
grep -a -E "Traceback|Error|padmodes|padvideo" "$SPP_RIG/game.out" 2>/dev/null | tail -30 > "$OUT/game_errors.txt"
bash "$P/killgame.sh" >/dev/null 2>&1
kill $KEEP 2>/dev/null
bash "$L" release "$S" "$WHO" >/dev/null 2>&1
echo "done slot $S"
