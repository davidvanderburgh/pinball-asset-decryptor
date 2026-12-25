#!/bin/bash
# PAD-2374 proof: two versions of ABBA on one Pinball Brothers machine.  The real pinprog and vidprog, started by the
# machine's own S02pinprog and S11vidprog and installed from a "stick" by its own S12zupdate.sh, on the rig's emulated
# I/O boards and a hidden display, muted.    (root, WSL PAD-Runtime)
#   bash prove.sh <folder with the machine's three scripts> <root layer> <multi .upd> <maker's later .upd> <out folder>
# Stood in for: standin/ (startx, clock and power commands, dmesg) and the system under /game: this distro with the
# libraries the two programs need laid over it (<root layer>), busybox as /bin/sh.
# The machine has its own mounts, processes and network; nothing outside it is seen or stopped.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ "${PROOF_NS:-}" != 1 ]; then PROOF_NS=1 exec unshare -m -n -p --fork --kill-child --propagation private bash "$HERE/prove.sh" "$@"; fi
SCRIPTS=$1; LAYER=$2; MULTI=$3; LATER=$4; OUT=$5
TOOLS=$(cd "$HERE/../../../tools" && pwd)
M=/var/tmp/pad2374/pbmachine; T=/mnt/pb2374; R=$T/root; RIG=$M/rig
mount -t proc proc /proc
python3 -c "import socket,fcntl,struct; fcntl.ioctl(socket.socket(), 0x8914, struct.pack('16sh', b'lo', 0x41))"
rm -rf "${M:?}"; mkdir -p $M/game $RIG $OUT $T; mount -t tmpfs tmpfs $T; mkdir -p $T/{upper,work,root}; cp -a $LAYER $T/layer
mount -t overlay overlay -o lowerdir=$T/layer:/,upperdir=$T/upper,workdir=$T/work $R || exit 1
mkdir -p $R/game $R/mnt/usb $R/etc/init.d $R/root
mount --bind $M/game $R/game
mount -t tmpfs -o mode=755 tmpfs $R/dev; mkdir -p $R/dev/shm $R/dev/pts
for d in null zero random urandom tty full; do touch $R/dev/$d; mount --bind /dev/$d $R/dev/$d; done
mount -t tmpfs tmpfs $R/sys
for c in HDMI-A-1 DP-1; do mkdir -p $R/sys/class/drm/card0-$c; echo connected > $R/sys/class/drm/card0-$c/status; done
# busybox as /bin/sh; this distro's prefers its own commands to the ones on the PATH, so the names stood in for are
# renamed inside the copy (one letter on, the list stays sorted)
rm -f $R/usr/bin/sh $R/etc/pinball.conf
LC_ALL=C sed 's/\x00dmesg\x00/\x00dmesh\x00/; s/\x00date\x00/\x00datf\x00/; s/\x00hwclock\x00/\x00hwclocl\x00/
    s/\x00reboot\x00/\x00rebooz\x00/; s/\x00poweroff\x00/\x00powerofg\x00/; s/\x00halt\x00/\x00halu\x00/' /usr/bin/busybox > $R/usr/bin/sh
chmod 755 $R/usr/bin/sh
# what a machine has from the factory and no update carries: the settings folder and the fonts (a stand-in font here)
mkdir -p $M/game/abba/nvram $M/game/abba/media/fonts
for f in BC BoringSansBold Danger UbuntuMono-B VCR_OSD_MONO_1.001 bonus; do cp /usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf $M/game/abba/media/fonts/$f.ttf; done
put() { rm -f "$R$2"; tr -d '\r' < "$1" > "$R$2"; chmod 755 "$R$2"; }
standins() {
    local f
    for f in startx dmesg date; do put $HERE/standin/$f /usr/bin/$f; done
    for f in /usr/sbin/{hwclock,reboot,poweroff,halt,shutdown} /usr/bin/firmware-update.sh /usr/bin/sysinfo.sh; do put $HERE/standin/noop $f; done
}
standins
for f in S02pinprog S11vidprog S12zupdate.sh; do put $SCRIPTS/$f /etc/init.d/$f; done
PASS=0; FAIL=0; : > $OUT/results.txt
say() { echo "$*" | tee -a $OUT/results.txt; }
ok() { if [ "$2" = "$3" ]; then PASS=$((PASS+1)); say "ok    $1"; else FAIL=$((FAIL+1)); say "FAIL  $1: got '$2', wanted '$3'"; fi; }
inside() {
    setpriv --bounding-set -sys_time,-sys_boot,-sys_module,-sys_rawio,-mknod env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
        HOME=/root TERM=linux LANG=C.UTF-8 SDL_AUDIODRIVER=dummy chroot $R "$@"
}

PBIO_TITLE=abba python3 $TOOLS/pbio_emu/pbioboard.py $RIG > $OUT/board.out 2>&1 < /dev/null &
for _ in $(seq 1 50); do [ -f $RIG/usb.tty ] && break; sleep 0.1; done
touch $R/dev/ttyACM0 $R/dev/ttyUSB0
mount --bind $(cat $RIG/acm.tty) $R/dev/ttyACM0; mount --bind $(cat $RIG/usb.tty) $R/dev/ttyUSB0
board() { python3 -c 'import socket, sys
s = socket.socket(socket.AF_UNIX); s.connect(sys.argv[1]); s.sendall((sys.argv[2] + "\n").encode())
print(s.makefile().readline().strip())' $RIG/ctl.sock "$*"; }
stick() {       # stick <.upd>: in the machine at power-up; S12 unpacks it over the running system
    local f=$R/mnt/usb/$(basename "$1")
    mkdir -p $R/mnt/usb; touch $R/mnt/usb/nomount $f; mount --bind "$1" $f
    inside /bin/bash /etc/init.d/S12zupdate.sh start >> $OUT/s12.txt 2>&1; echo "S12zupdate.sh: exit $?" >> $OUT/s12.txt
    umount $f; rm -f $f; standins
}
power_on() {    # its init: the two scripts in their order.  /run is empty, /tmp stays, the kernel's boot id is a new one
    cat /proc/sys/kernel/random/uuid > $T/boot_id; rm -f $R/run/*prog.pid; board reset > /dev/null
    export R T; export -f inside
    unshare -m -p --fork --kill-child --propagation private bash -c 'mount -t proc proc $R/proc
        mount --bind $T/boot_id $R/proc/sys/kernel/random/boot_id
        inside /bin/sh -c "/etc/init.d/S02pinprog start; /etc/init.d/S11vidprog start; sleep 100000"' >> $OUT/init.txt 2>&1 < /dev/null &
    MACHINE=$!
}
power_off() { kill -9 $MACHINE 2>/dev/null; wait $MACHINE 2>/dev/null; sleep 0.5; }
waitfor() { local i; for i in $(seq 1 $(($1 * 10))); do eval "$2" && return 0; sleep 0.1; done; say "FAIL  waited $1 s for: $2"; exit 1; }
menu_up() { waitfor 25 'pgrep -x dpselect >/dev/null' && sleep 2; }
pid() {         # the game's program, not the launcher of the same name (that one is a script: its exe is busybox)
    local p; for p in $(pgrep -x $1); do case "$(readlink /proc/$p/exe)" in */$1) echo $p; return ;; esac; done
}
game_up() { waitfor 40 '[ -n "$(pid pinprog)" ] && [ -n "$(pid vidprog)" ]' && sleep ${1:-14}; }
sums() { echo "$(sha1sum < $1/pinprog)$(sha1sum < $1/vidprog)"; }
running() {     # which version both programs are, by the program files the kernel has open
    local s; s="$(sha1sum < /proc/$(pid pinprog)/exe)$(sha1sum < /proc/$(pid vidprog)/exe)"
    case "$s" in "$FIRST") echo first ;; "$SECOND") echo second ;; *) echo neither ;; esac
}
settings() { ( cd $1 && find . -type f | sort | xargs sha1sum ) | sha1sum | cut -c1-12; }
shot() { XAUTHORITY=$R/root/.Xauthority ffmpeg -loglevel error -y -f x11grab -video_size 1920x1080 -i :0 -frames:v 1 $OUT/$1.png < /dev/null; }
R_BTN=18; START=5
press() { local n=$START; [ "$1" = R ] && n=$R_BTN; board tap $n 200 > /dev/null; sleep 0.6; }
. "$HERE/steps.sh"
power_off; cp $M/game/padboot/*.log* $OUT/ 2>/dev/null
say "$PASS ok, $FAIL failed"
[ $FAIL = 0 ]
