#!/bin/bash
# entrypoint.sh - PID 1 of the AP / BoF / CGC / DP / PB box (PAD-2501): the
# display, VNC and the sound server, then idle until the box is removed.
# rigbox.sh starts the box with this and runs the rig's scripts in it with
# `docker exec`, so a run ends with `docker rm -f`.
#
# The screen is :0 and the sound socket /mnt/wslg/PulseServer: what WSLg gives
# the rigs on Windows, so their scripts are the same here.
set -u

TOOLS=${PAD_TOOLS:-/pad/app/tools}
XDISPLAY=${DISPLAY:-:0}
GEOM=${PAD_VNC_GEOMETRY:-2960x1100x24}
PORT=${PAD_VNC_PORT:-5900}
AUDIO_PORT=${PAD_AUDIO_PORT:-45980}
RATE=${PAD_AUDIO_RATE:-48000}
PULSE_SOCK=${PAD_PULSE_SOCK:-/mnt/wslg/PulseServer}

[ -f "$TOOLS/rigbox/rigbox.sh" ] || {
    if [ -z "$(ls -A "$TOOLS" 2>/dev/null)" ]; then
        echo "[box] no emulator at $TOOLS: the folder is empty in here, so the container" >&2
        echo "[box] engine did not share the folder it was given" >&2
    else
        echo "[box] no emulator at $TOOLS - mount the app's folder at /pad/app" >&2
    fi
    exit 1
}

as_pad() { runuser -u pad -- "$@"; }

# LOOP DEVICES. A container's /dev is a snapshot of the engine's, so a loop
# device the kernel adds later has no name in here and `mount -o loop` of a
# card says "failed to set up loop device". Name plenty up front (python: one
# process, where a mknod each would be 256 of them).
python3 - <<'PY'
import os, stat
for name, dev in [("loop-control", os.makedev(10, 237))] + [
        ("loop%d" % n, os.makedev(7, n)) for n in range(256)]:
    path = "/dev/" + name
    if not os.path.exists(path):
        kind = stat.S_IFCHR if name == "loop-control" else stat.S_IFBLK
        try:
            os.mknod(path, kind | 0o660, dev)
        except OSError:
            pass
PY

echo "[box] starting Xvfb on $XDISPLAY at $GEOM"
mkdir -p /tmp/.X11-unix && chmod 1777 /tmp/.X11-unix
Xvfb "$XDISPLAY" -screen 0 "$GEOM" -nolisten tcp >/tmp/xvfb.log 2>&1 &
XVFB_PID=$!
for _ in $(seq 1 40); do
    xdpyinfo -display "$XDISPLAY" >/dev/null 2>&1 && break
    sleep 0.25
done
xdpyinfo -display "$XDISPLAY" >/dev/null 2>&1 || {
    echo "[box] Xvfb did not come up:" >&2; cat /tmp/xvfb.log >&2; exit 1; }

# The game and its playfield share the screen: the playfield window (about
# 1000 px wide) at PAD_PF_AT, everything else at PAD_GAME_AT (rigbox.sh picks
# them per maker). Winchester's two displays are one window 3286 wide, so its
# playfield goes under the game.
PF_AT=${PAD_PF_AT:-0,0}; GAME_AT=${PAD_GAME_AT:-1010,0}
cat > /tmp/openbox-rc.xml <<XML
<?xml version="1.0" encoding="UTF-8"?>
<openbox_config xmlns="http://openbox.org/3.4/rc">
  <applications>
    <application class="*">
      <position force="yes"><x>${GAME_AT%,*}</x><y>${GAME_AT#*,}</y></position>
    </application>
    <application title="*virtual playfield*">
      <position force="yes"><x>${PF_AT%,*}</x><y>${PF_AT#*,}</y></position>
    </application>
    <application title="* - switches">
      <position force="yes"><x>${PF_AT%,*}</x><y>${PF_AT#*,}</y></position>
    </application>
    <application title="*Winchester*- switches">
      <position force="yes"><x>0</x><y>810</y></position>
    </application>
  </applications>
</openbox_config>
XML
DISPLAY=$XDISPLAY as_pad openbox --config-file /tmp/openbox-rc.xml >/tmp/openbox.log 2>&1 &

# A password, because macOS Screen Sharing refuses a VNC server with none; the
# port is loopback only.
VNC_AUTH=(-nopw)
if [ -n "${PAD_VNC_PASSWD:-}" ]; then
    as_pad x11vnc -storepasswd "$PAD_VNC_PASSWD" /home/pad/.vncpw >/dev/null 2>&1 \
        && VNC_AUTH=(-rfbauth /home/pad/.vncpw)
fi
(
    while :; do
        as_pad x11vnc -display "$XDISPLAY" -rfbport "$PORT" -forever -shared -quiet \
               -threads "${VNC_AUTH[@]}"
        echo "[box] x11vnc exited ($?); starting it again"
        sleep 1
    done
) >/tmp/x11vnc.log 2>&1 &
echo "[box] VNC on port $PORT"

# THE SOUND: one null sink, its monitor served raw (s16le, $RATE Hz, stereo)
# to whoever connects to $AUDIO_PORT - rigbox.sh's player on the Mac. The
# socket is anonymous so the games (pad) and the volume keepers (root) both
# reach it.
mkdir -p "$(dirname "$PULSE_SOCK")" && chown pad: "$(dirname "$PULSE_SOCK")"
as_pad env HOME=/home/pad pulseaudio -n --daemonize=no --exit-idle-time=-1 \
    --disallow-exit --log-target=file:/tmp/pulse.log \
    -L "module-null-sink sink_name=box rate=$RATE channels=2 format=s16le" \
    -L "module-native-protocol-unix socket=$PULSE_SOCK auth-anonymous=1" \
    -L "module-simple-protocol-tcp source=box.monitor record=true playback=false port=$AUDIO_PORT listen=0.0.0.0 rate=$RATE channels=2 format=s16le" \
    -L "module-always-sink" >/tmp/pulse.out 2>&1 &
for _ in $(seq 1 40); do [ -S "$PULSE_SOCK" ] && break; sleep 0.25; done
[ -S "$PULSE_SOCK" ] && chmod 777 "$PULSE_SOCK" \
    || echo "[box] the sound server did not start; runs will be silent" >&2

trap 'kill -9 "$XVFB_PID" 2>/dev/null; exit 0' INT TERM

# rigbox.sh waits for this before it runs anything in the box.
echo "$RATE" > /run/pad-box.ready
echo "[box] ready"
while :; do sleep 3600 & wait $!; done
