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
exec bash "$L" "$@"
