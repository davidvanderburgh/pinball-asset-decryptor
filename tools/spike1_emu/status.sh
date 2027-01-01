#!/bin/bash
# Spike 1 emulator status — one key=value per line, for the GUI control panel.
# Ordinary-user safe (only reads process state + file sizes); never mutates.
#
# The GUI parses this (pinball_decryptor/gui/_rig.parse_status), so every line
# MUST be key=value and nothing here may print prose to stdout.
#
# THE PATHS COME FROM prereqs.sh, not from a copy of them here.  This script
# carried its own three lines of "where the rig lives" and they were right
# until the user's WORK moved onto its own disk while the binaries we install
# stayed in the home (core/rigdata.py, S1_SHIM_DIR).  After that this file
# looked for the device model under $S1_WORK, did not find it, and reported
# hwshim_built=0 to the control panel OVER A RUNNING GAME that was using it.
# Two scripts answering "where is the shim" is how they start disagreeing.
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/prereqs.sh"
s1_paths

echo "wsl=1"
echo "work=$S1_WORK"
# the distro name lets the GUI reach the run-dir files over \\wsl.localhost\<d>\
# (in a Mac's container there is none, and the app asks s1io.py instead)
echo "distro=${WSL_DISTRO_NAME:-${S1_BOX:+box}}"

# one-time setup present?
[ -x "$S1_QEMU" ] && echo "qemu_built=1" || echo "qemu_built=0"
[ -x "$S1_SHIM_DIR/s1hwshim" ] && echo "hwshim_built=1" || echo "hwshim_built=0"
[ -f "$S1_WORK/game/game" ] && echo "game_ready=1" || echo "game_ready=0"

# the emulated game.  By COMM, not cmdline: pgrep -f qemu-arm-pad counted the
# restart-loop wrapper pair and never the game itself (the binfmt guest's
# cmdline is "./game"), and a PIVOTED or criu-RESTORED guest (item 87) says
# "/.padqemu/game" — no qemu-arm-pad anywhere, so a live restored game read
# as "Not running".  comm=game is the rig's one stable guest identity.
#
# ...but it is not a UNIQUE one: the Spike 2 rig names its guest `game` too,
# so a bare `pgrep -x game` here reported ITS run as ours and the app opened
# the Spike 1 DMD and switch windows over a Spike 2 game (PAD-98).  s1own.sh
# keeps the guests that are running on THIS rig's mounts; its header has the
# whole story.
pids=$(S1_WORK="$S1_WORK" bash "$HERE/s1own.sh" game 2>/dev/null)
procs=$(printf '%s' "$pids" | grep -c .)
echo "game_procs=$procs"
if [ "$procs" != "0" ]; then
    # uptime + CPU/RSS of the busiest guest (a slam-tilt restart can briefly
    # leave two; busiest-by-CPU is the live one)
    pid=$(for p in $pids; do
              c=$(ps -o pcpu= -p "$p" 2>/dev/null | tr -d ' ')
              echo "${c:-0} $p"
          done | sort -rn | awk 'NR==1{print $2}')
    if [ -n "$pid" ]; then
        secs=$(ps -o etimes= -p "$pid" 2>/dev/null | tr -d ' ')
        echo "game_uptime_s=${secs:-0}"
        read -r cpu rss <<EOF
$(ps -o pcpu=,rss= -p "$pid" 2>/dev/null)
EOF
        [ -n "$cpu" ] && echo "cpu=${cpu}"
        [ -n "$rss" ] && echo "rss_mb=$((rss / 1024))"
    fi
fi

# the node-bus responder, the ball keeper + the viewers.  The responder is
# asked for by ITS OWN path (s1own.sh again): the Spike 2 rig has a nodebus.py
# too, so a bare `pgrep -f nodebus.py` read a Spike 2 run as this rig's — and
# this key is what sends the app's quit hook into stop.sh (PAD-98).
if [ -n "$(S1_WORK="$S1_WORK" bash "$HERE/s1own.sh" nodebus 2>/dev/null)" ]; then
    echo "responder=1"
else
    echo "responder=0"
fi
pgrep -f "s1ball.py daemon" >/dev/null 2>&1 && echo "keeper=1" || echo "keeper=0"
. "$HERE/../rewind/rigrewind.sh"
rig_rewind_line "$S1_WORK"
pgrep -f "s1dmd.py" >/dev/null 2>&1 && echo "dmd_view=1" || echo "dmd_view=0"
pgrep -f "s1view.py" >/dev/null 2>&1 && echo "sw_view=1" || echo "sw_view=0"

# DMD activity: frames captured (2048 bytes each), and the capture path so the
# GUI can render a live DMD preview in the tab (reads the last 2048-byte frame).
cap="$S1_WORK/spi0.cap"
echo "dmd_cap=$cap"
if [ -f "$cap" ]; then
    sz=$(stat -c%s "$cap" 2>/dev/null || echo 0)
    echo "dmd_frames=$((sz / 2048))"
fi

# node registration: the game reads a REGISTERED node's board id with cmd 0xf9
# (GetFullBoardID) and, once booted, continuously polls its switches with cmd
# 0x11 — so either frame in the node-bus capture proves the boot got past
# "LOCATING NODE BOARDS".  Both frames are `<node> <len> <cmd> …`; the board-id
# frame is len 3 (cmd,page,checksum -> bytes 03 f9) and the switch poll is len 2
# (cmd,checksum -> bytes 02 11).  The OLD check looked for `02 f9` (len 2 + cmd
# f9), which NO real frame carries, so it matched only on a coincidental data
# byte pair in the growing capture — making the GUI flap between "Booting…" and
# "Running".  Match the real frames instead: switch polling (continuous, so it
# is present and stable the moment the game is scanning) OR a board-id read.
# save-state slots: the saves dir's mtime, so the GUI re-lists only when
# something changed (a save, a delete) instead of shelling the lister per poll.
if [ -d "$S1_WORK/saves" ]; then
    echo "saves_mtime=$(find "$S1_WORK/saves" -mindepth 2 -maxdepth 2 -printf '%T@\n' 2>/dev/null | sort -rn | head -1)"
else
    echo "saves_mtime="
fi

nbcap="$S1_WORK/ttyS4.cap"
if [ -f "$nbcap" ]; then
    if [ "$(cat "$S1_WORK/s1era" 2>/dev/null)" = early ]; then
        # The 2012 cards speak s1early.py's wire format, which has neither
        # frame.  Theirs is the health poll of the one board (node 8), sent
        # round and round once the game has set the board up.
        frames=$'\x88\x01\xff'
    else
        frames=$'\x02\x11|\x03\xf9'
    fi
    if LC_ALL=C grep -qaE "$frames" "$nbcap" 2>/dev/null; then
        echo "nodes_registered=1"
    else
        echo "nodes_registered=0"
    fi
fi
