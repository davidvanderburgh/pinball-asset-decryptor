#!/bin/bash
# PAD-2777: a hidden, muted Godzilla LE for scripts/prove_pad2777.py.
#   prove_pad2777_s2.sh take <out>                 a rig slot of its own; its settings folder is kept aside
#   prove_pad2777_s2.sh play <out> <name> <balls>  boot, show Quick Adjustments, play, end every ball by tilting
#   prove_pad2777_s2.sh give <out>                 the slot as it was
W=$(cd "$(dirname "$0")/.." && pwd); export HOME=/home/david; RIGS=$W/tools/spike2_emu; OUT=$2; G=godzilla_le
KEPT=$HOME/pad2777.kept                # there: a slot is ours to put back; what it had waits beside it as <game>.pad2777
CARD=${PAD2777_CARD:-/mnt/e/PAD-2443-cards/godzilla_le-1_17_0_spike2.Release.8G.sdcard.raw}
case "$(readlink -f "$CARD")" in /mnt/d/*) echo "no card is read off D:"; exit 1;; esac
if [ "$1" = take ]; then
    [ -e "$KEPT" ] && { echo "$KEPT is still there from a run before"; exit 1; }
    bash "$RIGS/riglock.sh" take --any PAD-2777 "house rules proof" > "$OUT/lock"
    S=$(sed -n 's/^slot=\([1-9]\)$/\1/p' "$OUT/lock")
    [ -n "$S" ] || { cat "$OUT/lock"; exit 1; }
    echo "$S" > "$OUT/slot"
fi
S=$(cat "$OUT/slot" 2>/dev/null); case "$S" in [1-9]) ;; *) echo "no numbered slot"; exit 1;; esac
export PAD_SLOT=$S PAD_LABEL=PAD-2777; . "$RIGS/rigjob.sh"; trap - EXIT
case "$ROOT" in */padslots/$S/root) ;; *) echo "wrong rig $ROOT"; exit 1;; esac
NV=$ROOT/data/nv/$G
case "$1" in
take)
    mkdir -p "$ROOT/data/nv"
    [ -e "$NV" ] && { mv -T "$NV" "$NV.pad2777" || { bash "$RIGS/riglock.sh" release "$S" PAD-2777; exit 1; }; }
    touch "$KEPT"
    cp -r /var/tmp/pad2777-seed/$G "$NV" && chmod -R u+rwX "$NV" && echo "$ROOT" > "$OUT/root" || { bash "$0" give "$OUT"; exit 1; };;
give)
    [ -e "$KEPT" ] || { echo "already given back"; exit 0; }
    for i in $(seq 25); do pkill -f "prove_pad2777_s2.sh play $OUT " || break; sleep 1; done     # one still playing
    bash "$RIGS/killgame.sh" > /dev/null 2>&1
    rm -rf "$NV"; [ -e "$NV.pad2777" ] && { mv -T "$NV.pad2777" "$NV" || exit 1; }
    rm -f "$KEPT"
    bash "$RIGS/riglock.sh" release "$S" PAD-2777;;
play)
    N=$3; P=$OUT/$N; JOB_OUT=$OUT/$N.job
    job_begin $G-1.17 "$CARD"
    export PAD_SHOW_WAIT=20; job_boot 25; job_wait_attract 420 || job_fail "$JOB_WHY"
    for i in 1 2 3; do job_press 25; job_sleep 2; done; job_shot "$P.menu.png"
    for i in 1 2 3; do job_press 28; job_sleep 1.5; done
    job_start_game || job_fail "$JOB_WHY"
    job_sleep 3; A=$(stat -c %s "$DUMP/audio.raw" 2>/dev/null || echo 0); cat "$DUMP/audio.fmt" > "$P.fmt" 2>/dev/null
    job_sleep 12; tail -c +$((A + 1)) "$DUMP/audio.raw" 2>/dev/null > "$P.pcm"
    # what the game told its sound chip (the .pcm is before the chip, so it is equally loud at any volume)
    grep -a 'game volume: "PCM" on card #0' "$PAD_LOGDIR/gzwatch.log" | tail -1 > "$P.volume"
    touch "$P.inplay"; for i in $(seq 120); do [ -e "$P.go" ] && break; sleep 1; done
    for b in $(seq "$4"); do
        job_dead && job_fail "the game ended before ball $b"
        job_shot "$P.ball$b.png"
        job_press 38 120; job_sleep 2.5; job_press 38 120; job_sleep 1; job_shot "$P.ball$b.two.png"
        job_sleep 1.5; job_press 38 120; job_sleep 2.5; job_press 38 120; job_sleep 4
        python3 "$RIGS/plunge.py" drain > /dev/null 2>&1 < /dev/null; job_sleep 14
        python3 "$RIGS/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 4
    done
    job_shot "$P.end.png"
    job_pass "played $4";;
esac
