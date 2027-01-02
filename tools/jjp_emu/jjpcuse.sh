#!/bin/bash
# Bring up the fake playfield boards as REAL character devices via CUSE.
#
# Why CUSE and not the LD_PRELOAD shim: the game's Sentinel envelope resolves
# libc for itself (it imports dl_iterate_phdr / dladdr / dlsym / dlvsym) instead
# of going through the PLT, so an LD_PRELOAD interposer is never called - proven
# by a control run where the shim was mapped into the game with LD_PRELOAD set
# and still logged zero open() and zero fopen() calls.  A CUSE device is served
# by the kernel, so it does not matter how the game calls open().
#
# One CUSE session = one device, so this starts one daemon per board.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
[ "$(id -u)" = "0" ] || { echo "jjpcuse.sh: must run as root" >&2; exit 2; }

BIN=${JJP_CUSE_BIN:-/var/tmp/jjpcuse}
[ -x "$BIN" ] || { echo "jjpcuse.sh: $BIN missing; run build.sh" >&2; exit 3; }
[ -e /dev/cuse ] || { echo "jjpcuse.sh: no /dev/cuse (modprobe cuse)" >&2; exit 4; }

# name:board[:unit], matching the enum in jjpshm.h
# A rig slot (PAD-2071) names its boards /dev/pad<N>jjpio100 and so on; its game
# sees them under the plain names in a /dev of its own (jjpslotdev.sh).
P=${JJP_DEV_PREFIX:-}
BOARDS="${P}jjpio100:0 ${P}jjpled100:1 ${P}jjpacc100:2 ${P}jjpcab100:3 ${P}jjptop100:4"

# The mechanism boards, OPT-IN (PAD-1925).  Without their nodes the game sees no
# LilyPad, stepper or second topper board and never sends them a frame, so the
# block has nothing to show for a stepper, a motor driven from one, or a
# LilyPad.  With them it does, but the game then also reads each board's
# firmware revision (JJP_IOCTL_REVISION, answered from JJP_BOARD_REV, default
# 0) and may start its own update, and it waits for each board's IN reply,
# which stays all zero until a driver writes unit_in.  So they come up only for
# a title that expects them (jjp_mech_nodes in padpath.sh, PAD-1954: Godfather's
# ten LilyPad lamp boards), or when a run asks by name, which wins even empty:
#   JJP_MECH_NODES="jjplp100 jjplp101 jjpstep100 jjptop2100"
MECH_NODES=${JJP_MECH_NODES-$(jjp_mech_nodes)}
for name in $MECH_NODES; do
    case "$name" in
        jjplp*)   n=${name#jjplp};   board=6 ;;
        jjpstep*) n=${name#jjpstep}; board=7 ;;
        jjptop2*) n=;                board=5 ;;
        *) echo "jjpcuse.sh: JJP_MECH_NODES: $name is not a LilyPad, stepper or top2 node - skipped" >&2
           continue ;;
    esac
    unit=0
    if [ -n "$n" ]; then
        case "$n" in *[!0-9]*) echo "jjpcuse.sh: $name: unit is not a number - skipped" >&2; continue ;; esac
        n=$((10#$n)); [ "$n" -ge 100 ] && n=$((n - 100)); unit=$((n & 15))
    fi
    BOARDS="$BOARDS $P$name:$board:$unit"
done

case "${1:-start}" in
stop)
    pkill -f "$BIN" 2>/dev/null
    sleep 1
    echo "cuse daemons left: $(pgrep -fc "$BIN" 2>/dev/null || true)"
    exit 0 ;;
esac

modprobe cuse 2>/dev/null

# A daemon still running a binary that build.sh has since replaced keeps its
# node, so the "already present" skip below would leave the OLD code serving
# the board: a jjpshm.h change (what the block records) then never reaches the
# run (PAD-1927: the cabinet's LED pages stayed unrecorded for exactly this).
# Stop such daemons so the loop starts fresh ones - but never under a live
# game, which holds the nodes open.
stale=
for p in $(pgrep -f "^$BIN --name=" 2>/dev/null); do
    case "$(readlink "/proc/$p/exe" 2>/dev/null)" in *" (deleted)") stale="$stale $p" ;; esac
done
if [ -n "$stale" ]; then
    if [ "$(jjp_game_count)" != 0 ]; then
        echo "jjpcuse.sh: boards run an old build, but a game is up - left as they are" >&2
    else
        echo "jjpcuse.sh: boards run an old build - restarting them"
        pkill -f "^$BIN --name=" 2>/dev/null
        for i in $(seq 1 10); do
            left=0
            for spec in $BOARDS; do [ -e "/dev/${spec%%:*}" ] && left=1; done
            [ "$left" = "0" ] && break
            sleep 0.5
        done
    fi
fi

# Mechanism boards still up from an earlier run but not wanted now - another
# title's, or a run that named them: stop them, or a title that never had a
# LilyPad would see one (PAD-1954).  Never under a live game, which holds them.
unwanted=
for node in /dev/${P}jjplp* /dev/${P}jjpstep* /dev/${P}jjptop2*; do
    [ -e "$node" ] || continue
    case " $BOARDS " in *" ${node#/dev/}:"*) ;; *) unwanted="$unwanted ${node#/dev/}" ;; esac
done
if [ -n "$unwanted" ]; then
    if [ "$(jjp_game_count)" != 0 ]; then
        echo "jjpcuse.sh: boards this title does not use are up (${unwanted# }), but a game is up - left as they are" >&2
    else
        echo "jjpcuse.sh: stopping boards this title does not use:$unwanted"
        for name in $unwanted; do pkill -f "^$BIN --name=$name " 2>/dev/null; done
        for i in $(seq 1 10); do
            left=0
            for name in $unwanted; do [ -e "/dev/$name" ] && left=1; done
            [ "$left" = "0" ] && break
            sleep 0.5
        done
    fi
fi

for spec in $BOARDS; do
    name=${spec%%:*}; rest=${spec#*:}; board=${rest%%:*}
    # --unit only for a LilyPad / stepper node.  A daemon built before
    # PAD-1925 refuses the option outright, and /var/tmp/jjpcuse is shared by
    # every branch's runs, so the base boards must start with either build.
    unitopt=
    [ "$rest" != "$board" ] && unitopt="--unit=${rest#*:}"
    if [ -e "/dev/$name" ]; then
        echo "/dev/$name already present - skipping"
        continue
    fi
    setsid "$BIN" --name="$name" --board="$board" $unitopt -f \
        >>$JJP_LOG_DIR/jjpcuse_$name.log 2>&1 &
done

for i in $(seq 1 150); do
    sleep 0.1
    missing=0
    for spec in $BOARDS; do
        [ -e "/dev/${spec%%:*}" ] || missing=1
    done
    [ "$missing" = "0" ] && break
done

echo "--- devices ---"
for spec in $BOARDS; do
    name=${spec%%:*}
    if [ -e "/dev/$name" ]; then
        # The game runs as root here, but keep it permissive so a non-root
        # run works too.
        chmod 666 "/dev/$name" 2>/dev/null
        ls -l "/dev/$name"
    else
        echo "MISSING /dev/$name  (see $JJP_LOG_DIR/jjpcuse_$name.log)"
    fi
done
