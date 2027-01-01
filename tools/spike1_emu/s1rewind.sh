#!/bin/bash
# s1rewind.sh - keep Rewind (rwgroup, PAD-2735) on whatever game the Spike 1 rig is running: the one that boots,
# the next one after the game restarts itself, one loaded from a save state. Started by start.sh, as root; ends
# with the rig. A save or a load holds it off (s1_rewind_hold in prereqs.sh): criu cannot dump a traced game.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
. "$HERE/prereqs.sh"
s1_paths
. "$HERE/../rewind/rigrewind.sh"
while pgrep -f emu_root.sh > /dev/null; do
    sleep 2
    [ -e "$S1_WORK/s1rewind.hold" ] && continue
    g=$(S1_WORK="$S1_WORK" bash "$HERE/s1own.sh" game 2>/dev/null | head -1)
    [ -n "$g" ] && [ "$(ps -o etimes= -p "$g" 2>/dev/null || echo 0)" -ge 4 ] || continue
    d=$(rig_rewind_pid "$S1_WORK")
    if [ -n "$d" ]; then
        tr '\0' ' ' < "/proc/$d/cmdline" 2>/dev/null | grep -q -- "--member $g " && continue
        rig_rewind_off "$S1_WORK"
    fi
    n=$(bash "$HERE/s1own.sh" nodebus 2>/dev/null | head -1)
    b=$(pgrep -f "s1ball.py daemon" | head -1)
    [ -n "$n" ] || continue
    (
        flock 9
        [ -e "$S1_WORK/s1rewind.hold" ] && exit 0
        # its node bus and ball keeper go back with the game, and so does what they write for each other and
        # the capture the windows follow. The buttons the player holds (s1sw.input) stay as they are.
        rig_rewind_on "$S1_WORK" --member "$g" --vdso "$g" --member "$n" ${b:+--member $b} --back "$S1_WORK/ttyS4.cap" \
            --back "$S1_WORK/s1ball.cmd" --back "$S1_WORK/s1auto.input" --back "$S1_WORK/s1ball.state" \
            --back "$S1_WORK/rootfs/data/s1cpusw.input" 9>&-
    ) 9> "$S1_WORK/.s1rewind.lock"
done
rig_rewind_off "$S1_WORK"
