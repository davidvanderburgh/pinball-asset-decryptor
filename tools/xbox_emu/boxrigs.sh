#!/bin/bash
# boxrigs.sh - what box.sh / boxsave.sh / boxload.sh / boxslots.sh know about
# each rig (PAD-2523).  box_rig <rig> sets:
#   R_ROOT   where the rig writes           R_DIR    its folder under tools/
#   R_RIGS   its run folders for this slot (one per line)
#   R_CACHE  the unpacked games' folders its hard links come from (one per line)
#   R_TOOLS  what of tools/ (and beside it) its scripts use
#   R_NAME   the maker's name
# and box_kept <title>: the folders that outlive a run (settings, scores).
. "$(dirname "${BASH_SOURCE[0]}")/boxlib.sh"
box_rig() {
    BOX_SLOT=${PAD_SLOT:-0}
    local s=$BOX_SLOT common="rigboard.sh blkwatch_core.py modebot_core.py spike2_emu/rig_room.sh spike2_emu/room_follow.py replay rewind xbox_emu padvm proc_modes ap_emu/gamekeys.py pbio_emu/pbioaudio.py"
    # the Sound and video log (PAD-2754): playlog.sh and the listeners it puts in
    common="$common ap_emu/playlog.sh ap_emu/padplaylog.c ap_emu/pad_playlog.gd ap_emu/prebuilt spike2_emu/prebuilt.sh"
    R_RIG=$1 R_DIR=$1_emu
    case "$1" in
        bof) R_ROOT=${BOF_ROOT:-/var/tmp/pad_bof} R_NAME="Barrels of Fun"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache R_TOOLS="bof_emu $common" ;;
        spooky) R_ROOT=${SPK_ROOT:-/var/tmp/pad_spooky} R_NAME="Spooky"
             local p=${SPP_ROOT:-/var/tmp/pad_spkproc}
             R_RIGS=$R_ROOT/rig$s$'\n'$p/rig$s$'\n'${PROC_ROOT:-/var/tmp/pad_proc}/rig$s
             R_CACHE=$R_ROOT/cache$'\n'$p/cache R_TOOLS="spooky_emu proc_emu $common" ;;
        ap) R_ROOT=${AP_ROOT:-/var/tmp/pad_ap} R_NAME="American Pinball"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache R_TOOLS="ap_emu $common" ;;
        pb) R_ROOT=${PB_ROOT:-/var/tmp/pad_pb} R_NAME="Pinball Brothers"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache R_TOOLS="pb_emu $common" ;;
        pbio) R_ROOT=${PBIO_ROOT:-/var/tmp/pad_pbio} R_NAME="Pinball Brothers"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache R_TOOLS="pbio_emu pb_emu/pbswitches.py pb_emu/pbtitles.py jjp_emu/jjpvol.py jjp_emu/jjpslot.py $common" ;;
        dp) R_ROOT=${DP_ROOT:-/var/tmp/pad_dp} R_NAME="Dutch Pinball"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache
             R_TOOLS="dp_emu $common spooky_emu/modes/proc ../pinball_decryptor/core/video_mode/engine/prebuilt" ;;
        pedretti) R_ROOT=${PED_ROOT:-/var/tmp/pad_pedretti} R_NAME="Pedretti"
             R_RIGS=$R_ROOT/rig$s R_CACHE=$R_ROOT/cache R_TOOLS="pedretti_emu cgc_emu pb_emu/pbswitches.py pb_emu/pbtitles.py $common" ;;
        *) echo "boxrigs.sh: no such rig: $1" >&2; return 2 ;;
    esac
    BOX=$R_ROOT/box$s
    R_SAVES=$R_ROOT/saves
}
box_holder() {              # <rig>[,<rig>...] <title/slot>: the rig that has this save
    local r
    for r in ${1//,/ }; do
        (box_rig "$r" && [ -d "$R_SAVES/${2:-.}" ]) && { echo "$r"; return; }
    done
    echo "${1%%,*}"
}
box_kept() {                # <title>
    case "$R_RIG" in
        bof) echo "$R_ROOT/home/$1" ;;
        spooky|pb|pbio) echo "$R_ROOT/nv$BOX_SLOT/$1" ;;
        pedretti) echo "$R_ROOT/nv$BOX_SLOT/totan" ;;
    esac
}
box_state() {               # <key>: a line of the running game's status.sh
    [ -n "${BOX_STATUS:-}" ] || BOX_STATUS=$(box_in bash "$BOX/pad/tools/$R_DIR/status.sh" 2>/dev/null)
    sed -n "s/^$1=//p" <<< "$BOX_STATUS" | head -1
}
box_say_free() {            # <bytes needed>: 0 = that much is free under R_ROOT
    local free; free=$(df -B1 --output=avail "$R_ROOT" | tail -1)
    [ "$free" -ge "$1" ] && return 0
    echo "There is not enough disk space: $(($1 / 1000000000 + 1)) GB is needed, $((free / 1000000000)) GB is free."
    return 1
}
# the sound of the box, out here: always read (the game waits for its reader),
# played only on a run with sound
box_sound() {               # <audio 0|1>
    local a=(--fifo "$BOX/audio.fifo" --rig "$BOX")
    [ -s "$BOX/audio.rate" ] && a+=(--rate $(cat "$BOX/audio.rate"))
    pkill -f "(box_sound|pbioaudio\.py) --fifo $BOX/audio\.fifo " 2>/dev/null
    if [ "$1" = 1 ]; then
        [ -n "${PAD_AUDIO_CTL:-}" ] && a+=(--ctl "$PAD_AUDIO_CTL")
        a+=(--pulse "unix:${PAD_PULSE_SOCK:-/mnt/wslg/PulseServer}" --name "$R_NAME")
    else
        a+=(--pulse unix:/nonexistent)
    fi
    # it waits for the first process, and holds the FIFO open meanwhile
    BOX=$BOX PLAYER=$XBOX_TOOLS/../pbio_emu/pbioaudio.py setsid -f bash -c '
        exec 3<> "$BOX/audio.fifo"
        n=0; while [ ! -s "$BOX/game.pid" ] && [ $n -lt 1200 ]; do sleep 0.1; n=$((n + 1)); done
        while kill -0 "$(cat "$BOX/game.pid" 2>/dev/null)" 2>/dev/null; do
            python3 -u "$PLAYER" "$@" 3>&-; sleep 0.5; done' box_sound "${a[@]}" \
        < /dev/null > "$BOX/sound.log" 2>&1
}
box_name() {                # the game's name as people write it, "" if the rig has none
    [ "$R_RIG" != bof ] || { sed -n 's/^ *"title": *"\([^"]*\)".*/\1/p' \
        "$XBOX_TOOLS/../bof_emu/profiles/$(box_state title).json" 2>/dev/null | head -1; return; }
    box_state title_name
}
box_view() {                # <title>: the window onto the hidden picture
    [ -f "$BOX/boxed" ] || return 0
    if [ "$R_RIG" = pedretti ]; then        # it draws into a file: its own window shows that
        DISPLAY=${PED_DISPLAY:-:0} PED_MARK=$R_RIGS setsid -f python3 -u "$XBOX_TOOLS/../cgc_emu/cgcview.py" \
            --rig pedretti --slot "$BOX_SLOT" --title "$1" < /dev/null > "$BOX/view.log" 2>&1
        return 0
    fi
    setsid -f python3 -u "$XBOX_TOOLS/boxview.py" --rig "$R_RIG" --box "$BOX" --slot "$BOX_SLOT" --title "$1" \
        < /dev/null > "$BOX/view.log" 2>&1
}
