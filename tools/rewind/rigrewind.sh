# rigrewind.sh - Rewind (rwgroup, PAD-2735) beside a rig that has no box around it (xbox_emu/boxlib.sh does the
# boxed ones, spike3_emu/s3rewind.sh Spike 3). Sourced; <rig> is the rig's own folder of this run:
#
#   rig_rewind_on <rig> <rwgroup's options>    start it: --member PID or --ns PID, --clock BLOCK ...
#   rig_rewind_off <rig>                       end it, and its copies of the game with it
#   rig_rewind_pid <rig>                       its pid, while it runs
#   rig_rewind_line <rig>                      "rewind=<control file>" for status.sh, while it runs
#   rig_clock <rig> <padspeed's file>          put the game's clock in <rig>: padspeed.so and its block, padspeed
#
# PAD_REWIND=0 keeps it off. Before anything else looks at the game (criu) or ends it, turn it off: the daemon
# traces the game, and its copies of it look just like the game to pgrep.
REWIND_TOOLS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

rig_rewind_pid() { pgrep -f "^$1/rwgroup " | head -1; }
rig_rewind_on() {
    local rig=$1; shift
    [ "${PAD_REWIND:-1}" != 0 ] && [ "$(uname -m)" = x86_64 ] || return 0
    [ -z "$(rig_rewind_pid "$rig")" ] && [ -f "$REWIND_TOOLS/rwgroup_x86_64" ] || return 0
    rm -f "$rig/rwgroup" "$rig/rewind"
    cp "$REWIND_TOOLS/rwgroup_x86_64" "$rig/rwgroup" && chmod 755 "$rig/rwgroup" || return 0
    : > "$rig/rewind"; chmod 666 "$rig/rewind"
    setsid -f "$rig/rwgroup" "$rig/rewind" "$@" < /dev/null >> "$rig/rewind.log" 2>&1
}
rig_rewind_off() {
    local p; p=$(rig_rewind_pid "$1"); [ -n "$p" ] || return 0
    kill "$p" 2>/dev/null
    for _ in $(seq 1 100); do kill -0 "$p" 2>/dev/null || break; sleep 0.05; done
    kill -KILL "$p" 2>/dev/null
    rm -f "$1/rewind"
}
rig_rewind_line() { [ -z "$(rig_rewind_pid "$1")" ] || echo "rewind=$1/rewind"; }
rig_clock() {
    cp -f "$REWIND_TOOLS/../replay/$2" "$1/padspeed.so" && chmod 755 "$1/padspeed.so" &&
        python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import replayclock; replayclock.make(sys.argv[2])' \
            "$REWIND_TOOLS/../replay" "$1/padspeed"
}
