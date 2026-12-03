#!/bin/bash
# PAD-1793 rig proof: recorded Godzilla LE 1.16 games with planted faults, for Check this machine
# (core/machine_check.py). Run in WSL:
#
#   bash scripts/proof_pad1793.sh go [set ...]      sets: switches mode board eject (default: all four)
#
# Takes its own rig slot (riglock, holder PAD-1793), runs hidden and muted, and copies each set's
# /dump/pad_history, pad_crashes and pad_health to $OUT/<set>/dump/ (OUT=/mnt/c/tmp/PAD-1793_proof).
#   switches  6 games: lanes and slings pressed in games 1-3 (copied as the set "clean"), then in games 4-6
#             Right Return Lane held closed the whole time (stuck) and Left Outlane never pressed (dead)
#   mode      PAD's crash_test mode: 2 games, then an 8 s hang in its tick (slow, hang), then a null write (crash)
#   board     the Topper board (node 12) answers, then hwshim unplugs it at 300 s (in game 1): 3 games
#   eject     ballfeed off: the trough ejects and nothing reaches the shooter lane, for a minute
# Every game is ended by tilting each ball (the rig's ball save never runs out).
WT=$(cd "$(dirname "$0")/.." && pwd)
RIG=$WT/tools/spike2_emu
OUT=${OUT:-/mnt/c/tmp/PAD-1793_proof}
CARD=${CARD:-/mnt/d/Pinball/images/Stern/spike2/godzilla_le-1_16_0_spike2.Release.8G.sdcard.raw}
HOLDER=PAD-1793
SO=/tmp/pad1793/crashmode.so

if [ "$1" = go ]; then
    shift
    sets=${*:-switches mode board eject}
    mkdir -p /tmp/pad1793 "$OUT"
    bash "$RIG/modes/sdk/build_mode.sh" -o "$SO" "$RIG/modes/sdk/crash_test_mode.c" || { echo "build failed"; exit 3; }
    cd "$RIG" || exit 3
    pick="--any"; [ -n "${SLOTWANT:-}" ] && pick="--slot $SLOTWANT"
    slot=$(bash riglock.sh take $pick $HOLDER "Check this machine: planted faults" 2>&1 | grep -oE '[0-9]+' | tail -1)
    echo "slot=$slot"
    [ -n "$slot" ] && [ "$slot" != 0 ] || { echo "no rig"; exit 2; }
    ( while sleep 30; do bash riglock.sh note "$slot" "PAD-1793 proof: recorded games with planted faults" > /dev/null 2>&1; done ) &
    BEAT=$!
    export PAD_SLOT=$slot PAD_LABEL=$HOLDER PAD_HIDDEN=1 PAD_AUDIO=0 CARD
    for s in $sets; do
        echo "=== set $s $(date +%T)"
        SET=$s bash "$WT/scripts/proof_pad1793.sh" job
        echo "=== set $s exit $? $(date +%T)"
    done
    kill $BEAT
    bash riglock.sh release $HOLDER > /dev/null 2>&1
    bash alive.sh --total 2>/dev/null | tail -1
    echo "GO DONE"
    exit 0
fi

if [ "$1" = stockonce ]; then
    # "Play one game with PAD's modes off" (machine_care.play_stock_once): the flag left on the card, the game
    # booted with PAD's mode library as usual. The runtime must delete the flag and hook nothing, and the
    # flight recorder still record the game (no runtime marks in it).
    KEY=$2 CARD=$3
    export JOB_OUT=/tmp/pad1793/stockonce-$KEY PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=${PAD_LABEL:-PAD-1793}
    rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
    . "$RIG/rigjob.sh"
    job_begin "$KEY" "$CARD"
    cp "$RIG/modes/sdk/ports/$KEY.port" "$DUMP/game.port" || job_fail "no port for $KEY"
    cp "$RIG/modes/sdk/prebuilt/mode.so" "$DUMP/padmode-1793.so" || job_fail "no prebuilt mode.so"
    rm -rf "$DUMP"/pad_history "$DUMP"/pad_crashes "$DUMP"/pad_health "$DUMP"/pad_input_trace* "$DUMP"/mode.log "$DUMP"/pad_flight "$DUMP"/pad_flight.1
    : > "$DUMP/pad_stock_once"
    export PAD_MODE_SO=/dump/padmode-1793.so PAD_REC=1 PAD_SEGV_HEADER=0 PAD_SEGV_REPORT=0
    job_boot 20
    job_wait_attract 480 || job_fail "$JOB_WHY"
    job_sleep 6
    job_start_game || job_fail "start: $JOB_WHY"
    for r in 1 2 3 4 5 6; do job_press "$SW_LF" 200; job_sleep 0.8; job_press "$SW_RF" 200; job_sleep 1.5; done
    job_sleep 3
    d=$OUT/stockonce/$KEY
    rm -rf "$d"; mkdir -p "$d/dump"
    cp -r "$DUMP/pad_history" "$d/dump/" 2>/dev/null; cp "$DUMP/mode.log" "$d/" 2>/dev/null
    said=$(grep -c "stock once" "$DUMP/mode.log" 2>/dev/null)
    [ -e "$DUMP/pad_stock_once" ] && job_fail "the flag is still there"
    [ "${said:-0}" -ge 1 ] || job_fail "mode.log does not say stock once"
    marks=$(python3 -c "
import glob, sys
n = 0
for p in glob.glob(sys.argv[1] + '/*'):
    b = open(p, 'rb').read()
    n += sum(1 for o in range(0, len(b) - 15, 16) if b[o + 4] == 0x60)
print(n)" "$DUMP/pad_history")
    edges=$(python3 -c "
import glob, sys
n = 0
for p in glob.glob(sys.argv[1] + '/*'):
    b = open(p, 'rb').read()
    n += sum(1 for o in range(0, len(b) - 15, 16) if b[o + 4] == 0x10)
print(n)" "$DUMP/pad_history")
    [ "$marks" = 0 ] || job_fail "$marks runtime marks in the recording"
    [ "${edges:-0}" -gt 0 ] || job_fail "nothing recorded"
    job_pass "flag taken, mode.log: $(grep -m1 'stock once' "$DUMP/mode.log"); recorded $edges switch edges, 0 marks"
fi

if [ "$1" = sweep ]; then
    # one clean game on one build, for the library sweep (rigbatch runs this as `sweep <key> <card>`, with
    # SW_TILT/SW_LF/SW_RF from the list: the title's switch numbers, worked out from its switch list)
    KEY=$2 CARD=$3
    export JOB_OUT=/tmp/pad1793/sweep-$KEY PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=${PAD_LABEL:-PAD-1793}
    rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
    . "$RIG/rigjob.sh"
    job_begin "$KEY" "$CARD"
    cp "$RIG/modes/sdk/ports/$KEY.port" "$DUMP/game.port" || job_fail "no port for $KEY"
    cp "$RIG/modes/sdk/prebuilt/mode.so" "$DUMP/padmode-1793.so" || job_fail "no prebuilt mode.so"
    rm -rf "$DUMP"/pad_history "$DUMP"/pad_crashes "$DUMP"/pad_health "$DUMP"/pad_health.1 "$DUMP"/crash_test \
           "$DUMP"/ballfeed.off "$DUMP"/pad_input_trace* "$DUMP"/pad_flight "$DUMP"/pad_flight.1 "$DUMP"/pad_stock_once
    export PAD_MODE_SO=/dump/padmode-1793.so PAD_REC=1 PAD_SEGV_HEADER=0 PAD_SEGV_REPORT=0
    job_boot 30
    job_wait_attract 480 || job_fail "$JOB_WHY"
    job_sleep 6
    # games over: the recorder's own "game over" marks (kind 0x60, node 2) in its files
    overs() { python3 -c "
import glob, struct, sys
n = 0
for p in glob.glob(sys.argv[1] + '/*'):
    b = open(p, 'rb').read()
    n += sum(1 for o in range(0, len(b) - 15, 16) if b[o + 4] == 0x60 and b[o + 5] == 2)
print(n)" "$DUMP/pad_history" 2>/dev/null || echo 0; }
    job_start_game || job_fail "start: $JOB_WHY"
    job_sleep 3
    n0=$(overs)                        # after the start: the recorder closes the attract file as the game starts
    done_=""
    for ball in 1 2 3 4 5 6; do
        for r in 1 2 3 4 5 6; do job_press "$SW_LF" 200; job_sleep 0.8; job_press "$SW_RF" 200; job_sleep 1.5; done
        for k in 1 2 3; do job_press "$SW_TILT" 120; job_sleep 4.5; done
        job_sleep 3
        (cd "$RIG" && . ./padpath.sh && python3 plunge.py drain) >> "$JOB_OUT/plunge.txt" 2>&1
        for i in $(seq 1 12); do [ "$(overs)" -gt "$n0" ] && { done_=$ball; break; }; job_dead && break; job_sleep 1; done
        [ -n "$done_" ] && break
        job_dead && break
    done
    job_sleep 6
    d=$OUT/sweep/$KEY
    rm -rf "$d"; mkdir -p "$d/dump"
    for p in pad_history pad_crashes; do [ -d "$DUMP/$p" ] && cp -r "$DUMP/$p" "$d/dump/"; done
    for p in pad_health pad_health.1; do [ -f "$DUMP/$p" ] && cp "$DUMP/$p" "$d/dump/"; done
    cp "$DUMP/mode.log" "$JOB_OUT/timeline.txt" "$d/" 2>/dev/null
    job_dead && job_fail "the game died: $(job_died_why)"
    [ -n "$done_" ] || job_fail "no game over after 6 balls"
    job_pass "game over after ball $done_; $(ls "$d/dump/pad_history" 2>/dev/null | wc -l) history files"
fi

# ---- the job: one set, one boot ----
export JOB_OUT=/tmp/pad1793/job-$SET
rm -rf "$JOB_OUT"; mkdir -p "$JOB_OUT"
. "$RIG/rigjob.sh"
job_begin godzilla_le-1.16 "$CARD"
cp "$SO" "$DUMP/crashmode-1793.so"
cp "$RIG/modes/sdk/ports/godzilla_le-1.16.port" "$DUMP/game.port" || job_fail "port copy failed"
rm -rf "$DUMP"/pad_history "$DUMP"/pad_crashes "$DUMP"/pad_health "$DUMP"/pad_health.1 "$DUMP"/crash_test \
       "$DUMP"/ballfeed.off "$DUMP"/pad_input_trace* "$DUMP"/pad_flight "$DUMP"/pad_flight.1
export PAD_MODE_SO=/dump/crashmode-1793.so PAD_REC=1 PAD_SEGV_HEADER=0 PAD_SEGV_REPORT=0
[ "$SET" = board ] && export PAD_NB_UNPLUG=12@300

LF=60; RF=59; TILT=38; LSL=64; RSL=63; LOUT=55; LRET=56; RRET=57; ROUT=58

grab() {   # <set name>
    local d=$OUT/$1
    rm -rf "$d"; mkdir -p "$d/dump"
    for p in pad_history pad_crashes; do [ -d "$DUMP/$p" ] && cp -r "$DUMP/$p" "$d/dump/"; done
    for p in pad_health pad_health.1; do [ -f "$DUMP/$p" ] && cp "$DUMP/$p" "$d/dump/"; done
    cp "$DUMP/mode.log" "$JOB_OUT/watch.log" "$JOB_OUT/timeline.txt" "$d/" 2>/dev/null
    (cd "$d" && rm -f "../$1.zip" && python3 -c "
import os, sys, zipfile
with zipfile.ZipFile('../$1.zip', 'w', zipfile.ZIP_DEFLATED) as z:
    for root, _, files in os.walk('dump'):
        for f in files: z.write(os.path.join(root, f))")
    job_say "grabbed $1: $(ls "$d/dump/pad_history" 2>/dev/null | tr '\n' ' ')"
}
# games over so far, by the runtime's input trace ("game N over", written at each ball's end)
overs() { local n; n=$(grep -c 'game [0-9]* over' "$DUMP/pad_input_trace" 2>/dev/null); echo "${n:-0}"; }
over() {   # <count before> [game seconds]
    local i
    for i in $(seq 1 "${2:-10}"); do [ "$(overs)" -gt "$1" ] && return 0; job_dead && return 1; job_sleep 1; done
    return 1
}
# one game: lanes per ball (skip $SKIP), tilt each ball, until a finished history file appears
play() {
    local n0 ball t k
    n0=$(overs)
    job_start_game || return 1
    for ball in 1 2 3 4 5 6; do
        job_sleep 3
        # about a minute of play per ball: the check judges switches only in games of 60 s or more
        for r in 1 2 3 4 5 6 7 8; do
            job_press $LF 200; job_sleep 0.8; job_press $RF 200; job_sleep 0.8
            for t in $LOUT $LRET $RRET $ROUT $LSL $RSL; do
                case " $SKIP " in *" $t "*) continue ;; esac
                job_press $t 120; job_sleep 0.7
            done
            job_sleep 2
        done
        for k in 1 2 3; do job_press $TILT 120; job_sleep 4.5; done
        job_sleep 3
        (cd "$RIG" && . ./padpath.sh && python3 plunge.py drain) >> "$JOB_OUT/plunge.txt" 2>&1
        over "$n0" 12 && { job_say "game over after ball $ball"; job_sleep 6; return 0; }
    done
    job_say "no game over after 6 balls"
    return 1
}

job_boot 40
job_wait_attract 480 || job_fail "$JOB_WHY"
job_sleep 6
case "$SET" in
switches)
    SKIP=""
    for g in 1 2 3; do play || job_fail "game $g: $JOB_WHY"; done
    grab clean
    # Right Return Lane held closed from here on, through three games; Left Outlane never pressed again
    (cd "$RIG" && . ./padpath.sh && export PAD_ROOT && python3 swpoke.py $RRET 3000000) > "$JOB_OUT/hold.txt" 2>&1 &
    HOLD=$!
    job_sleep 3
    SKIP="$RRET $LOUT"
    for g in 4 5 6; do play || job_fail "game $g: $JOB_WHY"; done
    kill $HOLD 2>/dev/null
    grab switches
    ;;
mode)
    SKIP=""
    for g in 1 2; do play || job_fail "game $g: $JOB_WHY"; done
    job_start_game || job_fail "game 3: $JOB_WHY"
    job_sleep 4
    for t in $LOUT $LRET $RRET $ROUT; do job_press $t 120; job_sleep 0.5; done
    job_say "asking for a hang"
    echo hang > "$DUMP/crash_test"
    for i in $(seq 1 40); do grep -q "the game went on" "$DUMP/pad_crashes/hangs.log" 2>/dev/null && break; sleep 1; done
    rm -f "$DUMP/crash_test"
    job_sleep 25                       # health samples (every 10 s) carry the slow tick
    job_say "asking for a crash"
    echo null > "$DUMP/crash_test"
    for i in $(seq 1 60); do job_dead && break; sleep 1; done
    job_say "the game died: $(job_died_why)"
    sleep 3
    grab mode
    ;;
board)
    SKIP=""
    for g in 1 2 3; do play || job_fail "game $g: $JOB_WHY"; done
    grab board
    ;;
eject)
    # the feeder answers no eject: Start puts a ball in the shooter lane only by the feeder, so start by hand
    touch "$DUMP/ballfeed.off"
    (cd "$RIG" && . ./padpath.sh && python3 plunge.py coin && sleep 1 && python3 plunge.py start) >> "$JOB_OUT/plunge.txt" 2>&1
    job_sleep 75
    rm -f "$DUMP/ballfeed.off"
    grab eject
    ;;
esac
job_pass "set $SET recorded"
