#!/bin/bash
# jjpslotdev.sh <jail> <prefix> -- <command...>
#
# A rig slot's game gets a /dev of its own (PAD-2071).  Run INSIDE the game's
# private mount namespace (run_game.sh starts it under `unshare -m`), right
# before the chroot: it puts a tmpfs over the jail's /dev - which jail.sh bound
# to the host's - and fills it with the host's devices, minus every JJP board
# node, then gives the slot's own boards (/dev/<prefix>jjpio100 ...) their
# standard names (/dev/jjpio100 ...).  So the game opens its own boards and
# never rig 0's or another slot's, and nothing outside this namespace changes:
# the daemons, the jail's other users and rig 0 see the host's /dev as before.
#
# Device nodes are copied (cp -a: same major/minor), not bound, so a board
# restarted between runs is picked up by the next run.  Directories (pts, shm,
# bus/usb, aks, dri ...) are bound whole.
set -u
J=${1:?jail}; P=${2:?prefix}; shift 2
[ "${1:-}" = "--" ] && shift
T=$J/dev

mount -t tmpfs -o mode=0755,size=4m jjpslotdev "$T" || {
    echo "jjpslotdev.sh: could not give the slot's game a /dev of its own" >&2; exit 90; }
for e in /dev/*; do
    n=${e#/dev/}
    case "$n" in jjp*|pad[0-9]*jjp*) continue ;; esac
    if [ -d "$e" ] && [ ! -L "$e" ]; then
        mkdir -p "$T/$n" && mount --rbind "$e" "$T/$n" 2>/dev/null
    else
        cp -a "$e" "$T/$n" 2>/dev/null
    fi
done
nb=0
for e in /dev/"$P"jjp*; do
    [ -c "$e" ] || continue
    n=${e#/dev/$P}
    mknod -m 0666 "$T/$n" c "$((16#$(stat -c %t "$e")))" "$((16#$(stat -c %T "$e")))" && nb=$((nb + 1))
done
echo "[rig] slot /dev: $nb board(s) from /dev/${P}jjp*"
exec "$@"
