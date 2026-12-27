# replayrig.sh - the Dutch Pinball rig's part of a replay (PAD-2376: The Big Lebowski; PAD-2543: Alice's Adventures in
# Wonderland, a program of its own in a chroot); sourced by ../replay/replayrun.sh, which says what each function is for.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$AT/dppath.sh"
RIG=$DP_RIG GTRACE=$DP_RIG/game/logs/pad_input_trace FEED=$AT/dpreplay.py
ALICE=$(python3 -c 'import json,sys; print(int(json.load(open(sys.argv[1])).get("game") == "aaiw"))' "$REC/run.json" 2>/dev/null)
[ "$ALICE" = 1 ] && GTRACE=$DP_RIG/upper/opt/pad_logs/pad_input_trace
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    dp_clear_rig || return 1            # nothing of an older run is read as this one's
    [ -d "$REC/nvram/database" ] && export DP_SETTINGS=$REC/nvram/database
    [ -d "$REC/nvram/eeprom" ] && export AAIW_SETTINGS=$REC/nvram/eeprom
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
    if [ "$ALICE" = 1 ]; then
        grep -q 'custom modes ready in the game program' "$DP_RIG/root/tmp/pad_vm/rules.log" 2>/dev/null \
            && GLOG=$DP_RIG/root/tmp/pad_vm/rules.log
        return
    fi
    grep -q 'the game has loaded' "$DP_RIG/vm/padmodes.log" 2>/dev/null && GLOG=$DP_RIG/vm/padmodes.log
}
rr_alive() { dp_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
# (nothing on this rig says which lights are lit: the video has none)
rr_clip() {
    if [ "$ALICE" = 1 ]; then       # the big screen, its first; the round one is a second window
        set -- $(sed -n 's/^video: \([0-9]*x[0-9]*\)@\([0-9]*,[0-9]*\).*/\1 \2/p' "$DP_RIG/rig.log" | head -1)
        clip_args "${1:-1366x768}" "${2:-0,256}" ""
        return
    fi
    local box; box=$(sed -n 's/^video: \([0-9]*x[0-9]*\).*/\1/p' "$DP_RIG/rig.log" | tail -1)
    clip_args "${box:-1366x512}" 0,0 ""
}
rr_stop() { bash "$AT/killgame.sh"; }
rr_errors() { grep -a -i -E 'padmodes|exception|traceback|error' "$DP_RIG/game.out"; }
