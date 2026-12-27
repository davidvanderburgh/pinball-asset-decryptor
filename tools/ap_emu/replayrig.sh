# replayrig.sh - the American Pinball rig's part of a replay (PAD-2376); sourced by ../replay/replayrun.sh, which
# says what each function is for.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$AT/appath.sh"
RIG=$AP_RIG GTRACE=$AP_RIG/logs/pad_input_trace FEED=$AT/apreplay.py
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    rm -rf "$AP_RIG"                    # run_game.sh makes it anew: nothing of an older run is read as this one's
    [ -d "$REC/nvram/local_config" ] && export AP_SETTINGS=$REC/nvram/local_config
    [ -d "$REC/pad" ] && export PADMODES_DIR=$REC/pad
    return 0
}
rr_boot() { timeout 1800 bash "$AT/watch.sh" "$UPD"; }
rr_ready() {
    grep -q '^[0-9:]* run_loop' "$AP_RIG/rig.log" 2>/dev/null \
        && grep -q 'PadModes joined the game' "$AP_RIG/padmodes.log" 2>/dev/null && GLOG=$AP_RIG/padmodes.log
}
rr_alive() { ap_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
rr_clip() {
    local box; box=$(drawn_box 2720x1560)
    [ -n "$box" ] || box="1366x768 0,0"
    clip_args ${box% *} ${box#* } "$AP_RIG/lights.json"
}
rr_stop() { bash "$AT/killgame.sh"; }
rr_errors() { grep -a -i -E 'padmodes|exception|traceback|error' "$AP_RIG/game.out"; }
