#!/bin/bash
# Tear the jail down, innermost mount first.  Lazy unmounts because a wedged
# game can pin a bind mount, and a pinned mount is how the Spike 2 rig once
# needed a full `wsl --shutdown` to recover.
#
#   unjail.sh --keep-upper    (PAD-2785) the jail alone: what the runs wrote stays in the tmpfs, for
#                             the same image's next jail.  Only when the jail really came down: an
#                             overlay something still holds must not get a second one on its folders.
set -u
KEEP_UPPER=0
[ "${1:-}" = "--keep-upper" ] && KEEP_UPPER=1
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "unjail" || exit 75
[ "$(id -u)" = "0" ] || { echo "unjail.sh: must run as root" >&2; exit 2; }

if [ "$KEEP_UPPER" = 1 ]; then
    # Rig 0 with no game up has only its licence daemons in the jail, ended below; dongle.sh starts them again.
    if [ "$JJP_SLOT" != 0 ] || [ "$(( $(jjp_game_count) + $(jjp_select_count) ))" != 0 ]; then
        bash "$HERE/killgame.sh" --all || KEEP_UPPER=0
    fi
    for p in /proc/[0-9]*; do
        [ "$(readlink "$p/root" 2>/dev/null)" = "$JJP_JAIL" ] && kill -9 "${p#/proc/}" 2>/dev/null
    done
else
    bash "$HERE/killgame.sh" || echo "warning: game processes survived; unmounting anyway"
fi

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
if [ "$KEEP_UPPER" = 1 ]; then
    findmnt -rn -o TARGET | grep "^$JJP_JAIL/" | sort -r | while read -r m; do umount -l "$m" 2>/dev/null; done
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        mountpoint -q "$JJP_JAIL" || break
        umount "$JJP_JAIL" 2>/dev/null || sleep 0.3
    done
    mountpoint -q "$JJP_JAIL" || { echo "the jail is down; what its runs wrote is kept"; exit 0; }
    echo "something still holds the jail: a new one is made from nothing" >&2
fi
umount -l "$JJP_OVLB" 2>/dev/null
umount -l "$JJP_JAIL" 2>/dev/null
umount -l "$JJP_OVL"  2>/dev/null
echo "remaining jail mounts: $(mount | grep -c "$JJP_JAIL")"
