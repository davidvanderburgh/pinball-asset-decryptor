#!/bin/bash
# runbridge.sh <log> <seconds> [gpu|soft] - run the game with rendering bridged
# to a native host process.
#
# The ring lives at spike2root/dump/padgl, which the chrooted guest sees as
# /dump/padgl, so no extra mount is needed. The host is started FIRST (it
# creates the ring and waits), and is killed with the guest afterwards - the
# same process-group discipline as runlim.sh, because nothing here exits on its
# own and orphans spin at full CPU.
. "$(dirname "$0")/padpath.sh"
. "$(dirname "$0")/ensurebuild.sh"
set -u
# $PAD_HOME, not $HOME - watch.sh's own `cd` carries the reason (PAD-182).
cd "$PAD_HOME"

# The measurement path gets the same guarantee as watch.sh: what runs is built,
# and built from these sources. It used to get neither, so a rig whose renderer
# had never been compiled failed here as `env: './padglhost': No such file or
# directory` and a rig whose sources had moved on measured the OLD binary -
# which is worse than failing, because the numbers look fine.
pad_ensure_rootfs || exit 1
pad_ensure_guest_exec || exit 1
pad_ensure_shim || exit 1
pad_ensure_bridge || exit 1
LOG=${1:-gzbridge.log}
SECS=${2:-30}
MODE=${3:-gpu}
# Timed instrument: keep the old boot-off-9p hybrid rather than spending the
# whole budget inside item 74's pre-copy wait. See runlim.sh.
export PAD_CARD_PRECOPY=${PAD_CARD_PRECOPY:-0}

RING_HOST=$ROOT/dump/padgl
RING_GUEST=/dump/padgl
HOSTLOG=$PAD_HOME/padglhost.log

# 1360x768 is the game's own UI size, not a guess: its post-boot screens set a
# scissor of exactly 0,312,1360,768 inside a 1920x1080 surface. At 1920x1080 the
# picture therefore filled the top-left corner and the other 63% stayed black,
# which is what "the picture goes black after the splash" actually was. At
# 1360x768 the frame is 100% lit and the splash still renders.
export PAD_GL_W=${PAD_GL_W:-1360}
export PAD_GL_H=${PAD_GL_H:-768}

rm -f "$RING_HOST"
if [ "$MODE" = gpu ]; then
    export GALLIUM_DRIVER=d3d12
    # Name the adapter, or Mesa takes DXCore's adapter 0: on a machine with an
    # integrated GPU beside a discrete one that is the integrated one, and every
    # number this script measures is the slow GPU's (PAD-1883; watch.sh's
    # PAD-258 block has the measurements). Same rule as watch.sh: a caller's
    # PAD_GL_ADAPTER wins, PAD_GL_ADAPTER=default keeps Mesa's own pick, and
    # gpupick.py prints nothing when there is only one GPU to choose from.
    if [ -z "${PAD_GL_ADAPTER:-}" ] && [ "$IS_WSL" = 1 ]; then
        PAD_GL_ADAPTER=$(python3 "$RIG/gpupick.py" 2>/dev/null)
    fi
    [ "${PAD_GL_ADAPTER:-}" = default ] && PAD_GL_ADAPTER=
    if [ -n "${PAD_GL_ADAPTER:-}" ]; then
        export MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER"
        echo "renderer: d3d12 (GPU: $PAD_GL_ADAPTER)"
    else
        unset MESA_D3D12_DEFAULT_ADAPTER_NAME
        echo "renderer: d3d12 (GPU)"
    fi
else
    unset GALLIUM_DRIVER MESA_D3D12_DEFAULT_ADAPTER_NAME
    echo "renderer: llvmpipe (software)"
fi

setsid env PAD_GL_DUMP="${PAD_GL_DUMP:-}" \
           PAD_GL_FRAME_EVERY="${PAD_GL_FRAME_EVERY:-30}" \
           PAD_GL_MAX_FRAMES="${PAD_GL_MAX_FRAMES:-20}" \
           "$PAD_GLHOST_BIN" "$RING_HOST" > "$HOSTLOG" 2>&1 &
HOSTPG=$!

# wait for the host to create and publish the ring
for i in $(seq 1 100); do
    [ -s "$RING_HOST" ] && break
    sleep 0.1
done
sleep 0.3
grep -aE 'GL |ring |ready' "$HOSTLOG" | head -3

setsid env PAD_THREAD_ENTRY=1 PAD_AUDIO_UNGATE=1 PAD_GL_BRIDGE="$RING_GUEST" \
           bash "$RIG/run_game.sh" > "$LOG" 2>&1 &
GAMEPG=$!

# Ctrl-C used to leak BOTH processes: they are setsid'd into their own sessions
# so the terminal's SIGINT never reaches them, and the script died inside the
# sleep below before any kill ran. Trap it.
trap 'echo "[runbridge] interrupted, tearing down"; teardown; exit 130' INT TERM

teardown() {
    kill -9 -"$GAMEPG" 2>/dev/null
    # comm-based, which matches exactly one process and does not depend on how
    # the guest's path happened to be spelled on the exec. See alive.sh.
    pad_pkill -9 -x game
    pad_pkill -9 -f arm-binfmt
    kill -9 -"$HOSTPG" 2>/dev/null
    pad_pkill -9 -x padglhost
}

sleep "$SECS"
kill -9 -"$GAMEPG" 2>/dev/null
pad_pkill -9 -x game
pad_pkill -9 -f arm-binfmt
sleep 1
# SIGINT first so it prints its totals, then make sure. Killing the process
# GROUP alone proved unreliable here, so sweep by name too - the same lesson as
# runlim.sh: verify what is left, never assume the kill landed.
kill -INT -"$HOSTPG" 2>/dev/null
pad_pkill -INT -x padglhost
sleep 1
kill -9 -"$HOSTPG" 2>/dev/null
pad_pkill -9 -x padglhost
sleep 1

echo "--- host ---"
grep -aE 'fps|UNKNOWN|FAILED|wrote|stopped' "$HOSTLOG" | tail -12
echo "--- guest ---"
grep -a '\[bridge\]' "$LOG" | head -4
# Count LIVE processes only, and give the just-killed ones a moment to be
# reaped. Two false alarms came from doing this the obvious way: counting
# zombies reported a survivor that had already exited, and an `ps | awk` count
# picked up WSL's "your 131072x1 screen size is bogus" warning as a match.
# pgrep counts processes and nothing else. A check that cries wolf is worse
# than no check, because you learn to ignore it.
#
# Counted by comm rather than by the old `-f 'godzilla_pro/game'`. That pattern
# does match the running guest, but it ALSO matches any shell whose command
# line contains the string, so it can cry wolf; `-x game` cannot. See alive.sh.
# `pgrep -c` prints 0 AND exits non-zero on no match, so `|| echo 0` would emit
# "0\n0" and break every arithmetic use downstream.
live() { local c; c=$(pad_count "$@"); echo "${c:-0}"; }
for i in 1 2 3 4 5; do
    G=$(live -x game); Q=$(live -f arm-binfmt); H=$(live -x padglhost)
    [ "$G" = 0 ] && [ "$Q" = 0 ] && [ "$H" = 0 ] && break
    sleep 0.5
done
printf 'leftover game processes: %s (MUST be 0)\n' "$G"
printf 'leftover qemu arm      : %s (MUST be 0)\n' "$Q"
printf 'leftover padglhost     : %s (MUST be 0)\n' "$H"
