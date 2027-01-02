# clock.sh - put a rig's game on the replay's clock (PAD-2376). Sourced by the rigs' run_game.sh.
#
#   . tools/replay/clock.sh
#   replay_clock <rig folder> <the game's programs, as | separated parts of their path or command line>
#
# With PAD_REPLAY_CLOCK=1 (the replay runners set it, and so does a watch.fast file in the folder of modes a run is given:
# the Modes tab's bot plays faster than real time, PAD-2579; an ordinary run keeps real time) it copies padspeed.so into the
# rig folder, makes a new control block there (<rig folder>/padspeed) and sets
#   CLOCK_PRE   "<rig folder>/padspeed.so:", for the front of the game's LD_PRELOAD (and soundturn.so while a video is made)
#   CLOCK_SO    the same without the colon
#   CLOCK_ENV   "PAD_SPEED=... PAD_SPEED_EXE=...", for the game's environment
# Without it all three are empty, and a block an earlier replay left is removed.
#
# A game that can be saved (PAD_BOX, xbox_emu/box.sh) has the clock too, at real speed: Rewind (PAD-2735) takes the
# game's time back with it. Not only while Rewind is ticked, so that a save made without it can be rewound once loaded.
#
#   replay_steps <override.cfg>
#
# for a Godot game: on the replay's clock a slow frame may owe the game more than the 8 physics steps Godot runs at
# most, and it drops the rest, so the game's own timers fall behind. Its override.cfg gets a limit of 64.
#
# CLOCK_IN=<folder> names the rig folder as the game sees it, when that is another path (a chroot).
for _d in "${SPK_PAD_OVERLAY:-}" "${BOF_PAD_OVERLAY:-}" "${PADVM_DIR:-}" "${PADMODES_DIR:-}"; do
    [ -n "$_d" ] && { [ -f "$_d/watch.fast" ] || [ -f "$_d/../watch.fast" ]; } && PAD_REPLAY_CLOCK=1
done
unset _d

replay_clock() {
    local rig=$1 names=$2 here in
    here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    in=${CLOCK_IN:-$rig}
    CLOCK_PRE="" CLOCK_SO="" CLOCK_ENV=""
    rm -f "$rig/padspeed" "$rig/padspeed.so"
    [ "${PAD_REPLAY_CLOCK:-0}" = 1 ] || [ -n "${PAD_BOX:-}" ] || return 0
    cp -f "$here/padspeed_x86_64.so" "$rig/padspeed.so" && chmod 755 "$rig/padspeed.so" \
        && python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import replayclock; replayclock.make(sys.argv[2])' \
            "$here" "$rig/padspeed" || { echo "clock.sh: no replay clock; the game keeps real time" >&2; return 0; }
    CLOCK_SO="$in/padspeed.so"
    # filming (PAD-2803): the game goes on while its sound waits. A game in a system of its own (CLOCK_IN) mixes otherwise
    if [ -n "${PAD_CLIP:-}${SPK_CLIP:-}" ] && [ -z "${CLOCK_IN:-}" ]; then
        cp -f "$here/soundturn_x86_64.so" "$rig/soundturn.so" && chmod 755 "$rig/soundturn.so" && CLOCK_SO="$CLOCK_SO:$in/soundturn.so"
    fi
    CLOCK_PRE="$CLOCK_SO:"
    CLOCK_ENV="PAD_SPEED=$in/padspeed PAD_SPEED_EXE=$names"
    [ -n "${PAD_S3_SPEED_LOG:-}" ] && CLOCK_ENV="$CLOCK_ENV PAD_S3_SPEED_LOG=1"
    [ "${PAD_REPLAY_CLOCK:-0}" != 1 ] || echo "clock.sh: the game runs on the replay's clock ($rig/padspeed)"
}

replay_steps() {
    [ "${PAD_REPLAY_CLOCK:-0}" = 1 ] || return 0
    { cat "$1" 2>/dev/null; printf '\n[physics]\n\ncommon/max_physics_steps_per_frame=64\n'; } > "$1.new" \
        && chmod a+r "$1.new" && mv -f "$1.new" "$1"
}
