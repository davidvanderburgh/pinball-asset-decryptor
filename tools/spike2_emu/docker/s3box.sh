#!/bin/bash
# s3box.sh - the first step of every Spike 3 box on a Mac (PAD-2186): padbox.sh
# runs it as root in a privileged box, with the arguments for s3launch.sh.
#
# The card's game is aarch64. On Apple silicon the box is aarch64 too and runs
# it natively. On an Intel Mac it runs through qemu-user, which binfmt hands
# it to: the engine's Linux needs a FIXED (F) qemu-aarch64 entry, and a box
# only sees the handler table once it mounts it. s3launch.sh --setup makes the
# entry from the image's own qemu-aarch64-static; the engine keeps it until it
# restarts, so this is quick every time after the first.
D=/proc/sys/fs/binfmt_misc
[ -e "$D/register" ] || mount -t binfmt_misc binfmt_misc "$D" 2>/dev/null
L=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../spike3_emu" && pwd)/s3launch.sh
if [ "$(uname -m)" != aarch64 ] && [ "${1:-}" != --setup ] &&
   ! grep -qs '^flags:.*F' "$D/qemu-aarch64"; then
    bash "$L" --setup >/dev/null 2>&1
fi

# THE WINDOWS SIDE BY SIDE. A Spike 3 game window is the game's own 1920x1080,
# the whole of the box's old screen, so the virtual playfield and the second
# display opened behind it, out of sight in Screen Sharing. padbox.sh gives
# this box a 3200x1800 screen; openbox puts the game top left, the second
# display under it and the playfield down the right, still free to drag.
if [ -n "${DISPLAY:-}" ] && [ -s /etc/xdg/openbox/rc.xml ] && id pad >/dev/null 2>&1; then
    RC=/home/pad/.config/openbox/rc.xml
    mkdir -p "${RC%/*}"
    python3 - /etc/xdg/openbox/rc.xml "$RC" <<'PY'
import sys
# every rule a title matches applies, the later over the earlier: the second
# display's title matches the game's rule too, so its own comes after
rules = """<applications>
  <application title="* - Stern Spike 3 emulator">
    <position force="yes"><x>0</x><y>0</y></position></application>
  <application title="*[display *] - Stern Spike 3 emulator">
    <position force="yes"><x>0</x><y>1100</y></position></application>
  <application title="*virtual playfield">
    <position force="yes"><x>1940</x><y>0</y></position>
    <size><width>1260</width><height>1760</height></size></application>
"""
s = open(sys.argv[1], encoding="utf-8").read()
open(sys.argv[2], "w", encoding="utf-8").write(s.replace("<applications>", rules, 1))
PY
    chown -R pad: /home/pad/.config 2>/dev/null
    runuser -u pad -- openbox --reconfigure 2>/dev/null
fi
exec bash "$L" "$@"
