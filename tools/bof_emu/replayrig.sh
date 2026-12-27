# replayrig.sh - the Barrels of Fun rig's part of a replay (PAD-2376); sourced by ../replay/replayrun.sh, which says
# what each function is for. The update's passphrase comes in BOF_KEYS, as for watch.sh.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$AT/bofpath.sh"
RIG=$BOF_RIG GTRACE=$BOF_RIG/pad/pad_input_trace FEED=$AT/bofreplay.py
# the emulator's own home keeps the player's settings: a replay gets one of its own, with the machine's
RHOME=$BOF_ROOT/home/.replay$PAD_SLOT
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    rm -rf "$BOF_RIG" "$RHOME"          # nothing of an older run is read as this one's
    mkdir -p "$RHOME/.local/share/godot"
    [ -d "$REC/nvram/app_userdata" ] && cp -r "$REC/nvram/app_userdata" "$RHOME/.local/share/godot/"
    export BOF_HOME_DIR=$RHOME BOF_TITLE=$TITLE
    [ -d "$REC/pad" ] && export BOF_PAD_OVERLAY=$REC/pad
    return 0
}
rr_boot() { bash "$AT/watch.sh" "$UPD"; }
rr_ready() {
    grep -q 'PadModes joined the game' "$BOF_RIG/pad/pad_modes.log" 2>/dev/null \
        && python3 "$AT/bofctl.py" --slot "$PAD_SLOT" state 2>/dev/null | grep -q '"hardware_connected": true' \
        && GLOG=$BOF_RIG/pad/pad_modes.log
}
rr_alive() { bof_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
rr_clip() {
    local box; box=$(drawn_box 3840x1440)
    [ -n "$box" ] || box="1920x1080 0,0"
    clip_args ${box% *} ${box#* } "$BOF_RIG/hw/ctl.sock"
}
rr_stop() { bash "$AT/killgame.sh"; rm -rf "$RHOME"; }
rr_errors() { grep -a -E 'SCRIPT ERROR|ERROR:' "$BOF_RIG/game.log"; }
