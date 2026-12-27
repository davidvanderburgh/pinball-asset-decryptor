#!/bin/bash
# PAD-2489 rig proof on Alice's Adventures in Wonderland (root, PAD-Runtime; hidden, muted):
#   DP_ROOT=<rig root> proof_pad2489_aaiw.sh <prepared build> <out dir>
# The mode folder has captions and NO custom mode: the callouts of a short game show their words, each photographed.
# Then captions off, with the starter modes: nothing of ours is said. The photos are there to be looked at.
set -u
WHO=${PROOF_WHO:-PAD-2489}
B=$1; OUT=$2; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/dp_emu; L=$W/tools/spike2_emu/riglock.sh
mkdir -p "$OUT/modes"; rm -f "$OUT"/*.png "$OUT"/modes/*.mode; : > "$OUT/proof.txt"
say() { echo "$(date +%H:%M:%S) $*" | tee -a "$OUT/proof.txt"; }
S=$(bash "$L" take --any "$WHO" "captions Alice" | sed -n 's/^slot=//p')
[ -n "$S" ] || { say "FAIL: no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PADMODES_DIR=$OUT/modes
. "$T/dppath.sh"
end() { bash "$T/killgame.sh" >/dev/null 2>&1; bash "$L" release "$S" "$WHO" >/dev/null; }
trap end EXIT
M=$DP_ROOT/words; mkdir -p "$M"; mount -o ro,loop,noload "$B/root.ext4" "$M" || { say "FAIL: no image"; exit 1; }
VOICE_RE='/vo/' python3 "$W/scripts/proof_pad2489_words.py" "$OUT/modes/captions.cfg" "$M/opt/assets/alice"; umount "$M"
say "$(wc -l < "$OUT/modes/captions.cfg") callouts, like: $(sed -n 5p "$OUT/modes/captions.cfg" | tr '\t' '|')"
tap() { bash "$T/ctl.sh" tap "$1" ${2:-} >/dev/null; }
LOG=$DP_RIG/root/tmp/pad_vm/rules.log
play() {                                     # play <name>: a short game, a photo at each new caption
    local seen=0 n=0 k now
    bash "$T/run_game.sh" "$B" 2>&1 | tail -2 | tee -a "$OUT/proof.txt"
    sleep 25; tap 59; tap 59; tap 59; tap 59; sleep 1; tap 54; sleep 6
    tap 0 300
    if [ -n "${REC:-}" ]; then         # PAD-2578: a film (TIMED=1 gives each word a time)
        mkdir -p "$OUT/bin"; cp "$W/scripts/proof_pad2578_rec.sh" "$OUT/bin/ffmpeg"; chmod 755 "$OUT/bin/ffmpeg"
        PATH="$OUT/bin:$PATH" REC_FILE=1 REC_SECS=60 REC_OUT=$OUT/rec.mp4 bash "$T/shot.sh" "$OUT/start.png" >/dev/null
        echo "    rec from $(date +%T.%N | cut -c1-10)"
    fi
    for k in $(seq 1 ${PLAY:-45}); do
        set -- 43 31 39 20 48 42 32 34 23 17 14 41 8 21; shift $((k % 14)); tap "$1"
        for _ in 1 2 3 4; do
            sleep 0.3; now=$(grep -c "captions: .*: " "$LOG" 2>/dev/null); now=${now:-0}
            if [ "$now" -gt "$seen" ] && [ $n -lt 10 ]; then
                seen=$now; n=$((n+1)); bash "$T/shot.sh" "$OUT/$NAME-cap$n.png" >/dev/null
                say "photo cap$n.png: $(date +%T.%1N) $(grep "captions: .*: " "$LOG" | tail -1)"
            fi
        done
    done
    bash "$T/shot.sh" "$OUT/$NAME-end.png" >/dev/null
    grep "captions: on" "$LOG" 2>/dev/null | tee -a "$OUT/proof.txt"; say "$NAME: $now captions"; cp "$LOG" "$OUT/$NAME.log" 2>/dev/null
    grep -a "exit:" "$DP_RIG/rig.log" | tee -a "$OUT/proof.txt"
    dp_game_alive && say "$NAME: the game is up" || say "$NAME: FAIL: the game stopped"
    COUNT=$now
}
printf 'game = Alice'"'"'s Adventures in Wonderland\ncaptions = on\n' > "$OUT/modes/title.cfg"
NAME=on; play; ON=$COUNT
[ -n "${REC:-}" ] && { [ "$ON" -gt 0 ] && say "PROOF PASS" || say "PROOF FAIL"; exit; }
printf 'game = Alice'"'"'s Adventures in Wonderland\n' > "$OUT/modes/title.cfg"
cp "$T"/modes/examples/AAIW/*.mode "$OUT/modes/"           # with captions off only custom modes put our library in
NAME=off; PLAY=12; play
if [ "$ON" -gt 0 ] && [ "$COUNT" = 0 ] && ! grep -q FAIL "$OUT/proof.txt"; then say "PROOF PASS"; else say "PROOF FAIL"; exit 1; fi
