#!/bin/bash
# PAD-1805: replay a game recorded on a Jersey Jack machine on the JJP rig.
#
#   jjpreplayrun.sh <recording folder> [<out folder>]
#
# The recording is machine_replay.build_jjp_recording's: run.json (the stock ISO, the mode
# runtime and mode folder), perm/ (the machine's settings), switches.log (the game's trace).
# Boots the rig hidden and muted with the machine's settings, feeds the game (jjpreplay.py),
# then leaves in <out> (default <recording>/replay): the rig's own trace of it
# (pad_input_trace.log), its jjpmodes.log, game.log and state.json - what the Emulate JJP
# tab's divergence check reads.  The rig's own /jjpe/perm is put back at the end.
# As root in WSL.  rc: 0 fed, 2 bad recording, 3 rig did not start, 4 no attract,
# 5 stopped (<out>/ctl said "stop").
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REC=${1:?usage: jjpreplayrun.sh <recording folder> [<out folder>]}
OUT=${2:-$REC/replay}
mkdir -p "$OUT"
rm -f "$OUT/ctl" "$OUT/state.json" "$OUT/pad_input_trace.log" "$OUT/jjpmodes.log"
JAIL=${JJP_JAIL:-/var/tmp/jjp_run}
PERM_SAVE=${JJP_PERM_SAVE:-/var/tmp/jjp_perm_before_replay.tar}
export JJP_PERM_SAVE=$PERM_SAVE

get() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])).get(sys.argv[2]); print("" if v is None else (v[int(sys.argv[3])] if len(sys.argv) > 3 else v))' "$REC/run.json" "$@" 2>/dev/null; }
ISO=$(get iso)
[ -n "$ISO" ] && [ -f "$ISO" ] || { echo "jjpreplayrun: the recording names no ISO here ($ISO)" >&2; exit 2; }
[ -f "$REC/switches.log" ] || { echo "jjpreplayrun: no switches.log in $REC" >&2; exit 2; }
SO=$(get modes 0); MODDIR=$(get modes 1)

export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=${PAD_LABEL:-replay} JJP_ISO=$ISO
if [ -n "$SO" ]; then
    [ -f "$SO" ] || { echo "jjpreplayrun: the mode runtime $SO is missing" >&2; exit 2; }
    export JJP_MODS_SO=$SO
    [ -n "$MODDIR" ] && [ -d "$MODDIR" ] && export JJP_MODS_DIR=$MODDIR
fi
[ -d "$REC/perm" ] && export JJP_PERM_SEED=$REC/perm

put_back() {
    bash "$HERE/killgame.sh" >/dev/null 2>&1
    if [ -f "$PERM_SAVE" ] && [ -d "$JAIL/jjpe" ]; then
        find "$JAIL/jjpe/perm" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} + 2>/dev/null
        tar xf "$PERM_SAVE" -C "$JAIL/jjpe" && rm -f "$PERM_SAVE"
    fi
}

bash "$HERE/watch.sh" > "$OUT/watch.log" 2>&1 || { tail -5 "$OUT/watch.log"; put_back; exit 3; }
python3 "$HERE/jjpreplay.py" "$REC/switches.log" --log "$JAIL/jjpe/temp/jjpmodes.log" \
    --state "$OUT/state.json" --ctl "$OUT/ctl" ${JJP_REPLAY_ARGS:-}
rc=$?
for f in jjpmodes.log pad_input_trace.log game.log; do
    [ -f "$JAIL/jjpe/temp/$f" ] && cp -f "$JAIL/jjpe/temp/$f" "$OUT/$f"
done
put_back
exit $rc
