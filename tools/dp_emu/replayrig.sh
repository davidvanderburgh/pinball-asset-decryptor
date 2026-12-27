# replayrig.sh - the Dutch Pinball rig's part of a replay (PAD-2376: The Big Lebowski); sourced by
# ../replay/replayrun.sh, which says what each function is for.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$AT/dppath.sh"
RIG=$DP_RIG GTRACE=$DP_RIG/game/logs/pad_input_trace FEED=$AT/dpreplay.py
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    dp_clear_rig || return 1            # nothing of an older run is read as this one's
    [ -d "$REC/nvram/database" ] && export DP_SETTINGS=$REC/nvram/database
    [ -d "$REC/pad/modes" ] && export PADMODES_DIR=$REC/pad/modes     # this rig takes the folder of mode files
    return 0
}
# the disk image, and the updates that go on it in turn (run.json's "updates")
rr_boot() {
    local ups=()
    mapfile -t ups < <(python3 -c 'import json,sys; print("\n".join(json.load(open(sys.argv[1])).get("updates") or []))' \
        "$REC/run.json" | grep .)
    timeout 1800 bash "$AT/watch.sh" "$UPD" ${ups[@]+"${ups[@]}"}
}
rr_ready() {
    grep -q 'the game has loaded' "$DP_RIG/vm/padmodes.log" 2>/dev/null && GLOG=$DP_RIG/vm/padmodes.log
}
rr_alive() { dp_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
# (nothing on this rig says which lights are lit: the video has none)
rr_clip() {
    local box; box=$(sed -n 's/^video: \([0-9]*x[0-9]*\).*/\1/p' "$DP_RIG/rig.log" | tail -1)
    clip_args "${box:-1366x512}" 0,0 ""
}
rr_stop() { bash "$AT/killgame.sh"; }
rr_errors() { grep -a -i -E 'padmodes|exception|traceback|error' "$DP_RIG/game.out"; }
