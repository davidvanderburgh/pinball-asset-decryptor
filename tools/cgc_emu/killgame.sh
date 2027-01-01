#!/bin/bash
# killgame.sh - stop this slot's game and PROVE it stopped.  Exit 0 when
# nothing of the slot is left running.  Only this slot's processes (by
# CGC_MARK): other rigs run qemu-arm too.
. "$(dirname "$0")/cgcpath.sh"

stop_pid() {        # <pid>: TERM, wait up to 3 s, then KILL
    local p=$1
    [ -n "$p" ] && kill -0 "$p" 2>/dev/null || return 0
    # the first process of a namespace never sees a TERM; its settings are in
    # a shared mapping, so nothing is lost
    cgc_savable "$p" && kill -KILL "$p" 2>/dev/null
    kill -TERM "$p" 2>/dev/null
    kill -CONT "$p" 2>/dev/null         # paused: it takes the TERM once it goes on
    for _ in $(seq 1 30); do kill -0 "$p" 2>/dev/null || return 0; sleep 0.1; done
    kill -KILL "$p" 2>/dev/null
}

# Stopped seconds after a start from the saved boot (cgcwarm.py has not trusted
# it again yet): the game was up, so the saved boot is good
B=$(cgc_boot_dir "$(cat "$CGC_RIG/title" 2>/dev/null)")
[ -f "$B/record.loading" ] && [ ! -f "$B/record.json" ] && cgc_game_alive && mv "$B/record.loading" "$B/record.json"

cgc_rewind_off
stop_pid "$(cgc_game_pid)"
P=$(cgc_slot_pids); [ -n "$P" ] && kill -TERM $P 2>/dev/null       # together: sound.sh waits for its relay
for p in $P; do stop_pid "$p"; done
# run_game.sh's namespace shell exec'd into runuser; a runuser whose game
# is gone may linger - checked by command line, so a reused pid is left alone.
ns=$(cat "$CGC_RIG/ns.pid" 2>/dev/null)
if [ -n "$ns" ] && [ -r "/proc/$ns/cmdline" ] &&
   tr '\0' ' ' 2>/dev/null < "/proc/$ns/cmdline" | grep -q "CGC_MARK=$CGC_RIG"; then
    kill -KILL "$ns" 2>/dev/null
fi
rm -f "$CGC_RIG/ns.pid"

# the runuser wrappers a pause froze, or they keep the dead game (PAD-2540)
stuck=; rigboard_unwrap "$CGC_RIG" || stuck=" launcher"

left=$(cgc_slot_pids)$stuck
if [ -n "$left" ]; then
    echo "killgame.sh: still running:" $left >&2
    exit 1
fi
rm -f "$CGC_RIG/game.pid"
rigboard_clear cgc "$CGC_SLOT"
echo stopped
