# replayrig.sh - the Pinball Brothers rig's part of a replay (PAD-2376); sourced by ../replay/replayrun.sh, which says
# what each function is for. Predator runs on this rig (its FAST boards); a game whose trace says `pb io` - Alien,
# Queen, ABBA - runs on PB's own board: ../pbio_emu/replayrig.sh.
AT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
if [ "$(j machine.runtime)" = io ]; then
    . "$AT/../pbio_emu/replayrig.sh"
else
. "$AT/pbpath.sh"
RIG=$PB_RIG GTRACE=$PB_RIG/vm/pad_input_trace FEED=$AT/pbreplay.py
# the slot keeps the player's own settings: a replay gets a folder of its own, with the machine's
RNV=$PB_ROOT/.replaynv$PAD_SLOT
rr_prepare() {
    bash "$AT/killgame.sh" > /dev/null 2>&1
    rm -rf "$PB_RIG" "$RNV"             # nothing of an older run is read as this one's
    mkdir -p "$RNV/nvram"
    [ -d "$REC/nvram/nvram" ] && cp -r "$REC/nvram/nvram/." "$RNV/nvram/"
    export PB_NV_DIR=$RNV
    [ -d "$REC/pad" ] && export PADVM_DIR=$REC/pad
    return 0
}
rr_boot() { bash "$AT/watch.sh" "$UPD"; }
rr_ready() { [ -s "$PB_RIG/switches.json" ] && pb_game_alive && GLOG=$PB_RIG/vm/padvm.log; }
rr_alive() { pb_game_alive; }
rr_shot() { bash "$AT/shot.sh" "$1"; }
rr_clip() { clip_args 1920x1080 0,0 "$PB_RIG/ctl.sock"; }
rr_stop() { bash "$AT/killgame.sh"; rm -rf "$RNV"; }
rr_errors() { cat "$PB_RIG/pinprog.out" "$PB_RIG/vidprog.out"; }
fi
