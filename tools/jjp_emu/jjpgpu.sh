#!/bin/bash
# Let the game draw on the PC's graphics card (PAD-1955).
#
# WHY.  The game draws into a nested X server (display.sh), whose own GLX is
# software, so Mesa in the image fell back to llvmpipe: Wonka at ~170% CPU,
# Godfather at 300-340% and dropping frames.
#
# HOW.  Under WSL the graphics card is reached through /dev/dxg and the
# libraries Windows puts in /usr/lib/wsl (libd3d12, libdxcore and the card
# maker's driver under drivers/).  Every JJP image ships Mesa's d3d12 driver
# (usr/lib/x86_64-linux-gnu/dri/d3d12_dri.so, Mesa 21.2.6).  It draws on the
# card and hands each finished frame to the X server as a picture, so it works
# on Xephyr and on a hidden run's Xvfb alike.  The jail needs two things for
# it: /usr/lib/wsl bound in (the driver looks for it at that path), and
#     GALLIUM_DRIVER=d3d12   LD_LIBRARY_PATH += /usr/lib/wsl/lib
# for the game.
#
# NEVER ON TRUST.  Before saying yes this makes a GL context INSIDE the jail,
# with exactly those settings, on the display the game will use
# (jjpglprobe.py).  Only a context that names a D3D12 renderer and presents a
# frame turns it on; anything else leaves the game on software drawing, as it
# always ran.  PAD_JJP_GPU=0 turns it off outright.
#
#   jjpgpu.sh           prints the game's export line when the card is usable,
#                       nothing when not; the reason goes to stderr
#   jjpgpu.sh --unbind  takes /usr/lib/wsl out of the jail (unjail.sh)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"

WSL=/usr/lib/wsl
ENV_LINE='export GALLIUM_DRIVER=d3d12; export LD_LIBRARY_PATH="${LD_LIBRARY_PATH:+$LD_LIBRARY_PATH:}/usr/lib/wsl/lib"'

if [ "${1:-}" = "--unbind" ]; then
    mountpoint -q "$JJP_JAIL$WSL" && umount -l "$JJP_JAIL$WSL" 2>/dev/null
    exit 0
fi

no() { echo "drawing: software ($*)" >&2; exit 0; }

[ "${PAD_JJP_GPU:-1}" = "0" ] && no "PAD_JJP_GPU=0"
[ -e /dev/dxg ] || no "no /dev/dxg: this Linux has no graphics card from Windows"
[ -f "$WSL/lib/libd3d12.so" ] || no "no $WSL/lib/libd3d12.so"
[ -f "$JJP_JAIL/usr/lib/x86_64-linux-gnu/dri/d3d12_dri.so" ] || no "this image's Mesa has no d3d12 driver"
[ -x "$JJP_JAIL/usr/bin/python3" ] || no "this image has no python3 to check the card with"
[ "$(id -u)" = "0" ] || no "not root"

mkdir -p "$JJP_JAIL$WSL" 2>/dev/null
mountpoint -q "$JJP_JAIL$WSL" || mount --rbind -o ro "$WSL" "$JJP_JAIL$WSL" 2>/dev/null \
    || no "could not bind $WSL into the jail"
mountpoint -q "$JJP_JAIL$WSL" && mount --make-rslave "$JJP_JAIL$WSL" 2>/dev/null

mkdir -p "$JJP_JAIL/tmp"
cp -f "$HERE/jjpglprobe.py" "$JJP_JAIL/tmp/jjpglprobe.py" || no "could not copy the check into the jail"
OUT=$(timeout -s KILL "${JJP_GPU_PROBE_S:-20}" chroot "$JJP_JAIL" /usr/bin/env \
        DISPLAY="${JJP_DISPLAY:-:1}" GALLIUM_DRIVER=d3d12 LD_LIBRARY_PATH="$WSL/lib" \
        /usr/bin/python3 /tmp/jjpglprobe.py 2>&1)
REND=$(printf '%s\n' "$OUT" | sed -n 's/^renderer: //p' | head -1)
case "$REND" in
    D3D12*) echo "drawing: graphics card, $REND" >&2
            echo "$ENV_LINE" ;;
    "")     no "the check made no GL context: $(printf '%s' "$OUT" | tail -1 | cut -c1-120)" ;;
    *)      no "the check got $REND, not the card" ;;
esac
