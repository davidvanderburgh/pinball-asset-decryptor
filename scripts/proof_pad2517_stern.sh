#!/bin/bash
# PAD-2517: the mode that came in a shared game (proof_pad2517_stern.py), played on Stern. Root in WSL, hidden and muted:
#   proof_pad2517_stern.sh sp2 <staged dir> <card .raw> <key, e.g. godzilla_pro-1.17>    a rig slot from the lock
#   proof_pad2517_stern.sh sp3 <staged dir> <card .raw>                                  a Spike 3 ad-hoc slot
# The mode is started as the Modes tab's Start button does (dump/mode.start), in ball 1 of a game.
set -u
KIND=$1; D=$2; CARD=$3; WHO=PAD-2517
W=$(cd "$(dirname "$0")/.." && pwd); . "$D/run.env"
export PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
PROOF=$D/proof.txt; : > "$PROOF"
say() { echo "$(date +%T) $*" | tee -a "$PROOF"; }
finish() { grep -a -i "pack proof\|mode 0\|game: in_game" "$D/game.log" | cut -c1-200 | sed 's/^/    log: /' | tail -n 25 | tee -a "$PROOF"; say "PROOF DONE"; }
if [ "$KIND" = sp2 ]; then
    L=$W/tools/spike2_emu/riglock.sh
    for _ in $(seq 60); do S=$(bash "$L" take --any "$WHO" "received mode, sp2" 2>/dev/null | sed -n 's/^slot=//p'); [ -n "$S" ] && break; sleep 5; done
    [ -n "$S" ] || { say "no free rig"; exit 1; }
    export PAD_SLOT=$S JOB_OUT=$D/job
    ( while sleep 60; do bash "$L" use "$S" "$WHO" "received mode, sp2" >/dev/null 2>&1; done ) & KEEP=$!
    . "$W/tools/spike2_emu/rigjob.sh"
    bash "$RIG/slot.sh" up "$S" > /dev/null 2>&1
    job_begin "$4" "$CARD"
    trap 'job_cleanup; kill $KEEP 2>/dev/null; bash "$L" release "$S" "$WHO" >/dev/null 2>&1' EXIT
    bash "$RIG/modes/tryit.sh" install "$STAGE" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || { say "install: $(tail -1 "$JOB_OUT/install.txt")"; job_fail install; }
    job_boot 30; job_wait_attract 1000 || { say "no attract: $JOB_WHY"; job_fail "$JOB_WHY"; }
    say "rig $S in attract"; job_sleep 10
    job_start_game || { say "no game: $JOB_WHY"; job_fail "$JOB_WHY"; }
    say "a game is on"; job_sleep 5; bash "$RIG/modes/tryit.sh" start 0 > /dev/null 2>&1 < /dev/null
    job_sleep 3; job_shot "$D/mode.png"; job_sleep 25
    cp "$DUMP/mode.log" "$D/game.log"; finish; job_pass
fi
T=$W/tools/spike3_emu
# the card unpacked once into a store of its own (the key: $PAD_SPIKE3_KEYFILE, or padkeys.json beside the card)
export PAD_SPIKE3_STORE=${PAD_SPIKE3_STORE:-/var/tmp/pad2517_s3store}; mkdir -p "$PAD_SPIKE3_STORE"
python3 "$T/s3store.py" path "$CARD" > /dev/null 2>&1 || python3 "$T/s3store.py" build "$CARD" > "$D/store.log" 2>&1 < /dev/null \
    || { say "store: $(tail -1 "$D/store.log")"; exit 3; }
N=$(bash "$T/s3slot.sh" free); SD=/var/tmp/pad-s3/slot$N; X=$SD/connectivity.up/dump; rm -f "$X/mode.log"
bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs 900 > "$D/run.log" 2>&1 < /dev/null & RUN=$!
trap 'kill $RUN 2>/dev/null; sleep 2; bash "$T/s3slot.sh" trim "$N" >/dev/null 2>&1' EXIT
say "Spike 3 slot $N"
for _ in $(seq 240); do grep -qa "gate is in" "$X/mode.log" 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 2; done
G=
for p in $(pgrep -f game); do grep -q "slot$N/" "/proc/$p/mountinfo" 2>/dev/null && [ -e "/proc/$p/root/connectivity/dump/mode.log" ] && [ ! -e "/proc/$p/root/mnt/c" ] && G=$p; done
[ -n "$G" ] || { say "no game process: $(tail -3 "$D/run.log")"; exit 3; }
say "game process $G"; sleep 60
P() { python3 "$T/s3press.py" "$@" > /dev/null 2>&1 < /dev/null; }
P coin "$N" 4; sleep 2; P sw "$N" "START BUTTON" 200; sleep 8; P sw "$N" "ACTION BUTTON" 200; sleep 6
echo 1 > "/proc/$G/root/connectivity/dump/mode.start"; sleep 4
F=$(ls -t "$SD/frames/"*.png 2>/dev/null | sed -n 2p); [ -n "$F" ] && cp "$F" "$D/mode.png"; sleep 25
cp "$X/mode.log" "$D/game.log"; finish
