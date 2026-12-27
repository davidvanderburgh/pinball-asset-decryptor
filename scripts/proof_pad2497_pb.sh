#!/bin/bash
# PAD-2497 rig proof: proof_pad2497_pb.sh <staged game dir> <update> <theme> (run as root in PAD-Runtime)
# A Pinball Brothers game with <theme> saved: attract pictured, then a game started and pictured; the files its screen program has
# open are listed in open_<theme>.log. Hidden and muted.
set -u
D=$1; UPD=$2; N=$3
W=$(cd "$(dirname "$0")/.." && pwd); L=$W/tools/spike2_emu/riglock.sh; WHO=PAD-2497-t$N
. "$D/env.sh"
S=$(bash "$L" take --any "$WHO" "themes abba $N" 2>/dev/null | sed -n 's/^slot=//p')
[ -n "$S" ] || { echo "no free rig"; exit 1; }
export PAD_SLOT=$S PAD_LABEL=$WHO PAD_HIDDEN=1 PAD_VISIBLE=0 PAD_AUDIO=0
T=$W/tools/pbio_emu; . "$T/pbiopath.sh"
trap 'cp "$PBIO_RIG"/*.log "$D/logs_$N/" 2>/dev/null; cp "$PBIO_RIG/vm/padvm.log" "$D/play_$N.log"; bash "$T/killgame.sh" >/dev/null 2>&1; bash "$T/stop.sh" >/dev/null 2>&1; bash "$L" release "$S" "$WHO" >/dev/null 2>&1' EXIT
mkdir -p "$D/logs_$N"
[ -d "$D/vm_$N" ] || cp -r "$D/$PAD_REL" "$D/vm_$N"
echo "set.theme = $((N - 1))" > "$D/vm_$N/pad_settings.cfg"
PADVM_DIR=$D/vm_$N bash "$T/watch.sh" "$UPD" > "$D/boot_$N.out" 2>&1 || { tail -4 "$D/boot_$N.out"; exit 4; }
ctl() { bash "$T/ctl.sh" "$@"; }
case $(basename "$D") in pb_abba) COIN=2; START=5; SCOOP=65 ;; *) COIN=82; START=75; SCOOP=70 ;; esac
for i in 1 2 3 4 5 6; do bash "$T/shot.sh" "$D/att${N}_$i.png" main >/dev/null 2>&1; sleep 4; done
if [ -n "${CHANGE:-}" ]; then        # the settings page, its last row, one step on: the screen program starts again
    set -- $(sed -n 's/^pbuttons //p' "$D/vm_$N/padmodes.cfg")
    ctl sw $1 1 >/dev/null; ctl sw $2 1 >/dev/null; sleep 6; ctl sw $1 0 >/dev/null; ctl sw $2 0 >/dev/null; sleep 1.2
    for _ in 1 2 3; do ctl tap $1 >/dev/null; sleep 1; done; ctl tap $2 >/dev/null; sleep 1
    ctl sw $1 1 >/dev/null; ctl sw $2 1 >/dev/null; sleep 0.6; ctl sw $1 0 >/dev/null; ctl sw $2 0 >/dev/null
    for i in 1 2 3 4 5 6; do bash "$T/shot.sh" "$D/chg${N}_$i.png" main >/dev/null 2>&1; sleep 1.5; done
fi
for _ in 1 2 3 4; do ctl tap $COIN >/dev/null; sleep 1.2; done
ctl tap $START >/dev/null; : > "$D/open_$N.log"
for i in $(seq 1 14); do
    [ "$i" = 3 ] && ctl plunge >/dev/null
    [ "$i" -gt 4 ] && ctl tap $SCOOP >/dev/null
    bash "$T/shot.sh" "$D/play${N}_$(printf %02d "$i").png" main >/dev/null 2>&1
    for p in $(pgrep -f vidprog); do ls -l "/proc/$p/fd" 2>/dev/null | sed -n 's#.* -> \(.*\.\(mp4\|png\)\)$#\1#p'; done | sort -u >> "$D/open_$N.log"
    sleep 2.5
done
sort -u "$D/open_$N.log" | tail -12
