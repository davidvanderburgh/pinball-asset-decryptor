# replayrig.sh - Alien, Queen and ABBA's part of a replay (PAD-2376); sourced by ../pb_emu/replayrig.sh. What each
# function is for: ../replay/replayrun.sh.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
. "$AT/pbiopath.sh"
RIG=$PBIO_RIG GTRACE=$PBIO_RIG/vm/pad_input_trace FEED=$AT/pbioreplay.py
# the slot keeps the player's own settings: a replay gets a folder of its own, with the machine's
RNV=$PBIO_ROOT/.replaynv$PAD_SLOT
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    rm -rf "$PBIO_RIG" "$RNV"           # nothing of an older run is read as this one's
    # without a machine's settings the folder is left to run_game.sh, which fills it from the game's own
    [ -d "$REC/nvram/nvram" ] && mkdir -p "$RNV" && cp -r "$REC/nvram/nvram/." "$RNV/"
    export PBIO_NV_DIR=$RNV
    [ -d "$REC/pad" ] && export PADVM_DIR=$REC/pad
    return 0
}
rr_boot() { bash "$AT/watch.sh" "$UPD"; }
rr_ready() { pbio_attract && pbio_game_alive && GLOG=$PBIO_RIG/vm/padvm.log; }
rr_alive() { pbio_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
rr_clip() {
    clip_args "$(cat "$PBIO_RIG/window" 2>/dev/null || echo 2166x768)" 0,0 "$PBIO_RIG/ctl.sock"
    [ "$(cat "$PBIO_RIG/visible" 2>/dev/null)" = 1 ] || CLIPARGS+=(--netns "$(cat "$PBIO_RIG/xvfb.pid")")
}
rr_stop() { bash "$AT/killgame.sh"; rm -rf "$RNV"; }
rr_errors() { cat "$PBIO_RIG/pinprog.out" "$PBIO_RIG/vidprog.out"; }
