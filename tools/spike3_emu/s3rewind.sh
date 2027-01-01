#!/bin/bash
# s3rewind.sh - Rewind on a Spike 3 run (PAD-2735): the group daemon (../rewind/rwgroup.c)
# beside the slot's game.
#
#   wsl -u root -e bash s3rewind.sh on|off|running SLOT
#
# What goes back together: everything in the game's pid namespace and s3bridge.py, the
# boards it talks to. The renderer and the video host stay and are told (--gl, --feed).
# nodesw goes back with the boards, whose ball simulator writes it, and s3keys.py then
# presses what the player's hands hold now. The window's block (--sw) goes back field by
# field; the CPU board's switches (spi.in: coins, door, service buttons) stay as they are.
# spi.out, the node boards' power as the game last sent it, goes back with the game (PAD-2793).
#
# on       waits for the game (a boot or a load), then starts it and returns
# off      stops it and waits until it has let the game go (before criu looks at it)
# running  exit 0 while it runs
set -u
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DO=${1:?usage: s3rewind.sh on|off|running SLOT}
SLOT=${2:?usage: s3rewind.sh on|off|running SLOT}
SD=/var/tmp/pad-s3/slot$SLOT
BIN=$SD/rwgroup

pid() { pgrep -f "^$BIN $SD/rewind( |\$)" | head -1; }

case "$DO" in
running) [ -n "$(pid)" ] ;;
off)
    p=$(pid); [ -n "$p" ] || exit 0
    kill -TERM "$p" 2>/dev/null
    for _ in $(seq 1 100); do kill -0 "$p" 2>/dev/null || exit 0; sleep 0.05; done
    echo "[s3rewind] the daemon did not stop; ending it" >&2
    kill -9 "$p" 2>/dev/null ;;
on)
    [ -z "$(pid)" ] || exit 0
    for f in speed padgl.ring s3vid.feed padvid.shm dump/padsw nodesw spi.in; do
        [ -s "$SD/$f" ] || { echo "[s3rewind] no Rewind on this run: it has no $f"; exit 1; }
    done
    g=""
    for _ in $(seq 1 240); do
        for p in $(pgrep -x game); do
            # its overlay's upper layer is this slot's, seen from inside (pivoted) or out
            grep -q "upperdir=/var/tmp/pad-s3/slot$SLOT/root.up," "/proc/$p/mountinfo" 2>/dev/null && g=$p && break 2
        done
        sleep 0.5
    done
    [ -n "$g" ] || { echo "[s3rewind] no game came up in slot $SLOT"; exit 1; }
    # a load: criu holds the game until all of it is back
    n=0
    for _ in $(seq 1 240); do
        [ "$(awk '/^State/ {st=$2} /^TracerPid/ {print st $2}' "/proc/$g/status" 2>/dev/null | tr -d 'RSD')" = 0 ] && n=$((n + 1)) || n=0
        [ "$n" -ge 4 ] && break
        sleep 0.5
    done
    b=$(pgrep -f "s3bridge.py $SD " | head -1)
    [ -n "$b" ] || { echo "[s3rewind] no board bridge in slot $SLOT"; exit 1; }
    cp -f "$S/../rewind/rwgroup_x86_64" "$BIN" && chmod 755 "$BIN" || exit 1
    setsid "$BIN" "$SD/rewind" --ns "$g" --member "$b" --clock "$SD/speed" \
        --gl "$SD/padgl.ring" --feed "$SD/s3vid.feed" --sw "$SD/dump/padsw" \
        --now "$SD/padvid.shm" --now "$SD/spi.in" --back "$SD/spi.out" --wait 3000 \
        < /dev/null >> "$SD/rewind.log" 2>&1 &
    echo "[s3rewind] on (game $g, boards $b)" ;;
*) echo "usage: s3rewind.sh on|off|running SLOT" >&2; exit 2 ;;
esac
