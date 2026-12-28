#!/bin/bash
# cuse.sh - inside the box, as root: the two things Spike 1's boards need of
# the kernel (PAD-2592). They are CUSE devices (tools/spike1_emu/s1hwshim.c):
#   /dev/cuse         where a program offers a device
#   /run/devtmpfs     where the kernel puts the device it made (a container's
#                     own /dev is a snapshot and never gets it); emu_root.sh's
#                     S1_DEV points there
# Exit 3: this kernel has no CUSE yet - rigbox.sh loads the module and asks
# again.
minor=$(awk '$2 == "cuse" {print $1}' /proc/misc)
[ -n "$minor" ] || exit 3
[ -c /dev/cuse ] || mknod -m 600 /dev/cuse c 10 "$minor" || exit 1
mkdir -p /run/devtmpfs
mountpoint -q /run/devtmpfs || mount -t devtmpfs devtmpfs /run/devtmpfs
