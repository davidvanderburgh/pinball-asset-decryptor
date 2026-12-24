#!/bin/bash
# Starts Pedretti's Tales of the Arabian Nights (`pp`, aarch64) without a Raspberry Pi, as far as it goes today:
# "load end", sys_setup(), then its main loop with blank frames (docs/architecture/pedretti.md, "Custom modes").
#   sudo unshare --mount --pid --net --fork bash scripts/totan_boot_pad2384.sh <sd image> <empty out dir> [shim.so]
# The image is only read; everything written goes to a tmpfs that is gone at the end.  Needs qemu-user-static and
# gcc-aarch64-linux-gnu, or the shim built elsewhere (python -m ziglang cc -target aarch64-linux-gnu -shared).
[ $# -ge 2 ] && [ -d "$2" ] || { echo "usage: $0 <sd image> <out dir> [shim.so]"; exit 2; }
IMG=$(readlink -f "$1"); OUT=$(readlink -f "$2"); SHIM=$3; HERE=$(cd "$(dirname "$0")" && pwd)
START=$(sfdisk -d "$IMG" | sed -n 's/.*start= *\([0-9]*\),.*type=83.*/\1/p' | head -1)
[ -n "$START" ] || { echo "no Linux partition in $IMG"; exit 1; }
mount --make-rprivate /
W=$(mktemp -d /var/tmp/totan.XXXX); mount -t tmpfs -o size=3g tmpfs "$W"
trap 'umount -l "$W"; rmdir "$W"' EXIT
mkdir -p "$W"/{lo,up,wk,r}; R=$W/r
mount -o ro,noload,loop,offset=$((START * 512)) "$IMG" "$W/lo" || exit 1
mount -t overlay overlay -o "lowerdir=$W/lo,upperdir=$W/up,workdir=$W/wk" "$R" || exit 1
mount -t tmpfs tmpfs "$R/dev"
for n in "null 1 3" "zero 1 5" "random 1 8" "urandom 1 9"; do set -- $n; mknod -m 666 "$R/dev/$1" c "$2" "$3"; done
mkdir -p "$R/dev/shm"; chmod 1777 "$R/dev/shm"; mount -t proc proc "$R/proc"
if [ -n "$SHIM" ]; then cp "$SHIM" "$R/shim.so" || exit 1
else aarch64-linux-gnu-gcc -shared -fPIC -O1 -o "$R/shim.so" "$HERE/totan_shim_pad2384.c" || exit 1; fi
cp /usr/bin/qemu-aarch64-static "$R/usr/bin/"
mkdir -m 777 "$R/shots"; touch "$R/fb.raw"; chmod 666 "$R/fb.raw"
cat > "$R/go.sh" <<'G'
cd /home/pi/pp
export HOME=/home/pi SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy
exec timeout -s KILL 48 /usr/bin/qemu-aarch64-static -E LD_PRELOAD=/shim.so ./pp
G
chroot --userspec=1000:1000 "$R" /usr/bin/qemu-aarch64-static /bin/bash /go.sh > "$OUT/out.txt" 2> "$OUT/err.txt"
echo "exit $?"
cp "$R"/shots/* "$OUT/" 2>/dev/null
tail -c 1500 "$OUT/out.txt"; grep -a PAD "$OUT/err.txt" | tail -3
