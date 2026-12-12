#!/bin/bash
# Tear the jail down, innermost mount first.  Lazy unmounts because a wedged
# game can pin a bind mount, and a pinned mount is how the Spike 2 rig once
# needed a full `wsl --shutdown` to recover.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "unjail" || exit 75
[ "$(id -u)" = "0" ] || { echo "unjail.sh: must run as root" >&2; exit 2; }

bash "$HERE/killgame.sh" || echo "warning: game processes survived; unmounting anyway"

bash "$HERE/jjpgpu.sh" --unbind      # /usr/lib/wsl, bound in for the graphics card (PAD-1955)
# A jail built before PAD-2071 has shared binds: an unmount there would
# reach the host's own /dev/pts and /dev/shm (and another slot's jail).
# Cut that link for the whole jail before unmounting anything.
mountpoint -q "$JJP_JAIL" && mount --make-rslave "$JJP_JAIL" 2>/dev/null
for m in /tmp/.X11-unix /mnt/wslg /dev/bus/usb /dev/shm /dev/pts /dev /sys /proc; do
    umount -l "$JJP_JAIL$m" 2>/dev/null
done
# Root B's overlay (a multi-boot ISO; item 117) sits inside the jail: it goes first.
umount -l "$JJP_JAIL$JJP_MULTI_B" 2>/dev/null
umount -l "$JJP_OVLB" 2>/dev/null
umount -l "$JJP_JAIL" 2>/dev/null
umount -l "$JJP_OVL"  2>/dev/null
echo "remaining jail mounts: $(mount | grep -c "$JJP_JAIL")"
