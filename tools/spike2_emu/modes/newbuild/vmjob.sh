#!/bin/bash
# vmjob.sh <key> <card> - PAD-1672: the worked video mode (Night Harbour) inside a real game, on one build.
#
#   VMS=<dir>        this build's stage: buttons.cfg (the card's input lines, as Write writes it) and
#                    night_harbour.assets (written from this build's port profile, as Write writes it)
#   VMO=<dir>        the build-free part (default /mnt/c/tmp/PAD-1672/obj): mode.so (night_harbour.c + mode_file.c,
#                    sdk/build_mode.sh) and night_harbour.padgfx
#   VMR=<dir>        the recordings (default /mnt/c/tmp/PAD-1672/runs, scripts/pad1660_runs.py): win.inputs,
#                    loss.inputs, runs.json (each run's native END and its chosen steps)
#   PORT=<port>      default modes/sdk/ports/<key>.port
#   NOACTION=1       the title has no Action button
#
# The job (vmcheck.py gives the verdict from what it saved):
#   1. boot, a game with its ball left in the shooter lane (coin and Start, no plunge); the flipper rules read
#   2. the win and the loss: the recording in /dump, Start mode now (its own trigger file); held at each chosen step,
#      the glass shot (rig_<run>_<step>.png); its END must be the native engine's
#   3. started again, ended from outside by Service Select (the service menu); the menu left
#   4. a live play on the cabinet's buttons (vmdrive.py play, 3 s: it must not end by itself first), ended from
#      outside by a tilt (the ball's end); the ball drained. A cabinet with no tilt (a home edition): it ends by itself
#   5. the pinball game played on (vmdrive.py playon): the flipper rules back, balls launched and drained
#   6. started again, ended from outside by the slam tilt (the game's end), where the cabinet has one
# Writes $JOB_OUT/{mode.log,gzwatch.log,rules.txt,steps.txt,rig_*.png,check.txt}.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "${1:?usage: vmjob.sh <key> <card>}" "${2:?usage: vmjob.sh <key> <card>}"
MODES=$RIG/modes
HERE=$MODES/newbuild
SLUG=night_harbour
VMO=${VMO:-/mnt/c/tmp/PAD-1672/obj}
VMR=${VMR:-/mnt/c/tmp/PAD-1672/runs}
PORT=${PORT:-$MODES/sdk/ports/$KEY.port}
CFG=${VMS:?VMS=<stage dir>}/buttons.cfg
[ -f "$PORT" ] && [ -f "$CFG" ] && [ -f "$VMS/$SLUG.assets" ] || job_fail "needs PORT, VMS/buttons.cfg, VMS/$SLUG.assets"
[ -f "$VMO/mode.so" ] && [ -f "$VMO/$SLUG.padgfx" ] || job_fail "needs VMO/mode.so and VMO/$SLUG.padgfx"
[ -e "$DUMP/ballfeed.off" ] && job_fail "this rig's dump/ballfeed.off: no ball reaches the shooter lane here (a slot fault)"
S=$JOB_OUT/stage
mkdir -p "$S"
cp "$VMO/mode.so" "$S/pad_mode.so" && cp "$PORT" "$S/game.port" && cp "$CFG" "$S/buttons.cfg" \
    && cp "$VMS/$SLUG.assets" "$VMO/$SLUG.padgfx" "$S/" || job_fail "could not stage"
bash "$MODES/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "tryit.sh install: $(tail -1 "$JOB_OUT/install.txt")"
rm -f "$DUMP/$SLUG".{start,stop,go,replay,inputs,holds}
export PAD_MODE_SO=/lib/pad_mode.so PAD_COIL_PROBE=1
job_boot
log=$DUMP/mode.log
GZ=${LOG:-$PAD_LOGDIR/gzwatch.log}
VMKEEP=${VMKEEP:-/mnt/c/tmp/PAD-1672/keep}/$KEY     # what the verdict table is made from, kept on the Windows side
end() { cp "$log" "$JOB_OUT/mode.log" 2>/dev/null; [ -f "$GZ" ] && cp "$GZ" "$JOB_OUT/gzwatch.log"; }
keep() { rm -rf "$VMKEEP"; mkdir -p "$VMKEEP" && cp "$JOB_OUT"/*.txt "$JOB_OUT"/*.png "$JOB_OUT"/*.log "$JOB_OUT"/*.json "$VMKEEP/" 2>/dev/null; }
trap 'keep; job_cleanup' EXIT
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || { end; job_fail "$JOB_WHY"; }
job_wait_log "$log" "vm $SLUG: (ready|not ready|cannot)" 20 || { end; job_fail "the video mode never said it was ready"; }
grep -aE "vm $SLUG: (ready|not ready|cannot)" "$log" | head -1 | cut -c1-300 > "$JOB_OUT/ready.txt"
: > "$JOB_OUT/rules.txt"; : > "$JOB_OUT/steps.txt"
rules() { echo "$1 $(python3 "$HERE/sgdrive.py" rules "$DUMP/padled")" >> "$JOB_OUT/rules.txt"; }
step() { echo "$(job_elapsed) $*" >> "$JOB_OUT/steps.txt"; job_say "$*"; }
mark() { grep -ac "" "$log" 2>/dev/null || echo 0; }
# wait_after <mark> <regex> <game seconds>: 0 when a line after line <mark> matches (WAITED = that line)
wait_after() {
    local m=$1 re=$2 gs=$3 endt
    endt=$(awk -v s="$gs" -v k="$(pad_speed)" -v t="$(date +%s)" 'BEGIN { if (k + 0 <= 0) k = 1; printf "%d", t + s / k + 1 }')
    while :; do
        WAITED=$(tail -n +"$((m + 1))" "$log" 2>/dev/null | grep -aE -m1 -- "$re")
        [ -n "$WAITED" ] && return 0
        job_dead && { JOB_WHY="the run ended while waiting for '$re': $(job_died_why)"; return 1; }
        [ "$(date +%s)" -ge "$endt" ] && { JOB_WHY="no '$re' within $gs game-seconds"; return 1; }
        sleep 0.3
    done
}
coin_start() {     # a game, its ball left in the shooter lane (no plunge: never job_start_game, it launches)
    python3 "$RIG/plunge.py" coin > /dev/null 2>&1 < /dev/null; job_sleep 1.5
    python3 "$RIG/plunge.py" start > /dev/null 2>&1 < /dev/null; job_sleep 6
}
# start_vm <label>: Start mode now (the mode's own trigger), a game first when the mode says there is none
start_vm() {
    local try m
    for try in 1 2 3 4; do
        m=$(mark)
        rm -f "$DUMP/$SLUG.start"; touch "$DUMP/$SLUG.start"
        if wait_after "$m" "vm $SLUG: (begins|not started)" 30 && [[ $WAITED == *begins* ]]; then
            step "$1 begins: ${WAITED##*begins}"
            return 0
        fi
        step "$1 try $try refused: ${WAITED:-nothing logged}"
        job_dead && return 1
        job_guided_setup 2 && { job_say "left Guided Setup by Save & Exit"; pad_gsleep 3; }
        coin_start
    done
    return 1
}
# the cabinet's tilt and slam (a home edition, Jurassic Park The Pin, has neither: its live play ends by itself, no slam)
# read from the run's switch table, which the rig writes in the background after boot (Led Zeppelin's came late, and
# a read before it said no tilt and no slam): wait for it, up to 120 game seconds. Never written: both taken as there,
# so a missing switch fails the job by name rather than skipping its check
for i in $(seq 24); do
    IDS=$(python3 "$HERE/vmdrive.py" ids "$CFG" 2>/dev/null < /dev/null)
    case " $IDS " in *" switches=0 "*|"") job_sleep 5 ;; *) break ;; esac
done
[ -n "$IDS" ] || IDS="switches=0"
HAS_TILT=0; HAS_SLAM=0
case " $IDS " in *" tilt="*|*" switches=0 "*) HAS_TILT=1 ;; esac
case " $IDS " in *" slam="*|*" switches=0 "*) HAS_SLAM=1 ;; esac
echo "ids $IDS" >> "$JOB_OUT/rules.txt"
coin_start
rules before
echo "cabinet tilt=$HAS_TILT slam=$HAS_SLAM" >> "$JOB_OUT/rules.txt"
# 2. the two recordings, held and shot at their chosen steps
for run in win loss; do
    holds=$(python3 -c "import json,sys; print(' '.join(str(s) for s in json.load(open(sys.argv[1]))[sys.argv[2]]['steps_chosen']))" "$VMR/runs.json" "$run")
    cp "$VMR/$run.inputs" "$DUMP/$SLUG.inputs" || job_fail "could not put $run.inputs in /dump"
    printf 'seed 1 level 0 offset 0\n' > "$DUMP/$SLUG.replay"
    printf '%s\n' "$holds" > "$DUMP/$SLUG.holds"
    rm -f "$DUMP/$SLUG.go"
    m0=$(mark)
    start_vm "$run" || { end; job_fail "$run: the video mode did not begin: ${WAITED:-}"; }
    rm -f "$DUMP/$SLUG.replay"
    m=$m0
    while wait_after "$m" "held at step [0-9]+|END steps=" 400; do
        m=$(grep -anF -- "$WAITED" "$log" | tail -1 | cut -d: -f1)
        if [[ $WAITED =~ held\ at\ step\ ([0-9]+) ]]; then
            n=${BASH_REMATCH[1]}
            sleep 1.5                                # two frames of the glass at least, in the wall's time
            job_shot "$JOB_OUT/$(printf 'rig_%s_%05d.png' "$run" "$n")"
            rm -f "$DUMP/$SLUG.go"; touch "$DUMP/$SLUG.go"
        else
            step "$run ${WAITED##*vm $SLUG: }"
            break
        fi
    done
    wait_after "$m0" "vm $SLUG: ended" 30 && step "$run ${WAITED##*vm $SLUG: }"
    rm -f "$DUMP/$SLUG".{inputs,holds,go}
    job_sleep 2
    job_shot "$JOB_OUT/rig_${run}_after.png"
done
rules after_replays

# 3. Service Select ends it (the game goes on); the menu left with Service Back
m0=$(mark)
if start_vm door; then
    job_sleep 4
    python3 "$HERE/vmdrive.py" door "$CFG" select > /dev/null 2>&1 < /dev/null
    wait_after "$m0" "vm $SLUG: ended" 20 && step "door ${WAITED##*vm $SLUG: }"
    job_sleep 2
    job_shot "$JOB_OUT/rig_door.png"
    for k in 1 2 3 4 5; do python3 "$HERE/vmdrive.py" door "$CFG" back > /dev/null 2>&1 < /dev/null; job_sleep 1.5; done
fi
job_sleep 3

# 4. a live play on the cabinet's buttons (3 s: Night Harbour may end itself lost from about 20 s), ended by a tilt
m0=$(mark)
if start_vm live; then
    python3 "$HERE/vmdrive.py" play "$CFG" 3 > "$JOB_OUT/live.txt" 2>&1 < /dev/null
    job_shot "$JOB_OUT/rig_live.png"
    if [ "$HAS_TILT" = 1 ]; then
        # three pendulum hits a round; a round the game missed (a starved rig: Elvira and Metallica once ran the play
        # on to its own end) is followed by another, up to three, each one logged in tilt.txt
        for r in 1 2 3; do
            echo "round $r" >> "$JOB_OUT/tilt.txt"
            python3 "$HERE/vmdrive.py" tilt "$CFG" >> "$JOB_OUT/tilt.txt" 2>&1 < /dev/null
            if wait_after "$m0" "vm $SLUG: ended" 30; then
                step "tilt ${WAITED##*vm $SLUG: }"; [ "$r" -gt 1 ] && step "tilt took round $r"; break
            fi
        done
    else
        wait_after "$m0" "vm $SLUG: ended" 150 && step "no tilt on this cabinet: ${WAITED##*vm $SLUG: }"
    fi
fi
job_sleep 3
python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null
job_sleep 8

# 5. the pinball game played on: the flipper rules back
rules after_ends
pm=$(grep -ac "" "$GZ" 2>/dev/null || echo 0)
python3 "$HERE/vmdrive.py" playon "$CFG" 60 > "$JOB_OUT/playon.txt" 2>&1 < /dev/null
echo "playon_coils $(tail -n +"$((pm + 1))" "$GZ" 2>/dev/null | grep -a -c 'coildrive')" >> "$JOB_OUT/rules.txt"
job_shot "$JOB_OUT/rig_playon.png"
rules after_playon
# a read in the game's own ball end (its bonus, the next ball being served) shows the flippers off (Guardians LE once):
# read again every 5 game seconds, up to 30, until the rules read after the plays are back. A play that left them off
# still reads off after that, and vmcheck.py fails it; the last read is the one it compares
rules_back() {
    python3 - "$JOB_OUT/rules.txt" <<'PY'
import sys
r = {}
for x in open(sys.argv[1]):
    k, _, v = x.strip().partition(" ")
    r[k] = v
kv = lambda t: dict(a.split("=", 1) for a in t.split() if "=" in a)
m, a = kv(r.get("after_replays", "")), kv(r.get("after_playon", ""))
sys.exit(0 if m and all(a.get(k) == v for k, v in m.items()) else 1)
PY
}
for i in 1 2 3 4 5 6; do
    rules_back && break
    job_sleep 5; rules after_playon; step "flipper rules read again after the play on ($i)"
done

# 6. the slam: the game's end
m0=$(mark)
if [ "$HAS_SLAM" = 0 ]; then
    step "no slam switch on this cabinet: the game's end from outside not tried"
elif start_vm slam; then
    job_sleep 3
    python3 "$HERE/vmdrive.py" slam "$CFG" > /dev/null 2>&1 < /dev/null
    wait_after "$m0" "vm $SLUG: ended" 30 && step "slam ${WAITED##*vm $SLUG: }"
fi
job_sleep 3
end
python3 "$HERE/vmcheck.py" "$JOB_OUT" "$VMR/runs.json" ${NOACTION:+--noaction} > "$JOB_OUT/check.txt" 2>&1
v=$?
tail -3 "$JOB_OUT/check.txt"
[ "$v" = 0 ] || job_fail "$(grep '^FAIL' "$JOB_OUT/check.txt" | tr '\n' ';' | cut -c1-400)"
job_pass "attract=${JOB_ATTRACT_S}s $(grep -c '^PASS' "$JOB_OUT/check.txt") checks: $(tail -1 "$JOB_OUT/check.txt")"
