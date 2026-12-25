#!/bin/bash
# Plays Pedretti's Tales of the Arabian Nights (`pp`, aarch64) without a Raspberry Pi or a playfield: the display and
# the balls are totan_shim_pad2384.c's, the player is a script (docs/architecture/pedretti.md, "Custom modes").
#   sudo unshare --mount --pid --net --fork bash scripts/totan_boot_pad2384.sh <sd image> <empty out dir> [shim.so]
# In the environment: PLAY=<the player's script>  PP=<a patched pp to run instead of the card's>
#                     LIB=<a pad_rules.so to preload>  SECS=<how long at most, 48>
#                     BLANK=1  starts with no saved settings, as a new machine does (PAD-2424)
#                     AUDIO=disk  writes what the game plays to sound.pcm (48000 Hz, 16-bit, stereo)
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
mkdir -m 777 "$R/shots" "$R/dev/dri"; for c in 0 1; do touch "$R/dev/dri/card$c"; chmod 666 "$R/dev/dri/card$c"; done
chown 1000:1000 "$R/home/pi" "$R/home/pi/pp"; rm -f "$R/home/pi/crash.log"
[ -z "$BLANK" ] || rm -f "$R"/home/pi/pp/{fram,sd_fram}.bin
[ -z "$PLAY" ] || cp "$PLAY" "$R/play.txt" || exit 1
[ -z "$PP" ] || install -m 755 "$PP" "$R/home/pi/pp/pp" || exit 1
PRE=/shim.so; if [ -n "$LIB" ]; then install -m 755 "$LIB" "$R/pad_rules.so" || exit 1; PRE=/pad_rules.so:/shim.so; fi
cat > "$R/go.sh" <<G
cd /home/pi/pp
export HOME=/home/pi SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=${AUDIO:-dummy} SDL_DISKAUDIOFILE=/shots/sound.pcm
exec timeout -s KILL ${SECS:-48} /usr/bin/qemu-aarch64-static -E LD_PRELOAD=$PRE ./pp
G
chroot --userspec=1000:1000 "$R" /usr/bin/qemu-aarch64-static /bin/bash /go.sh > "$OUT/out.txt" 2> "$OUT/err.txt"
echo "exit $?"
cp "$R"/home/pi/*.log "$R"/home/pi/pp/*.log "$OUT/" 2>/dev/null; cp "$R"/shots/* "$OUT/" 2>/dev/null
[ -d "$R/tmp/pad_vm" ] && cp "$R"/tmp/pad_vm/*.log "$OUT/" 2>/dev/null
tail -c 600 "$OUT/out.txt"; grep -a ^PAD "$OUT/err.txt" | tail -${TAIL:-40}
