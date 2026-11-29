#!/bin/bash
# proof_pb_update.sh <vm folder> [title] - PAD-1677: a Pinball Brothers update (pb*.upd) carrying a video mode, put
# on a USB stick and installed by the machine's OWN updater (/etc/init.d/S12zupdate.sh) inside the machine's own OS
# (the restored Alien image with 4.1.1 laid over it, as an overlay: nothing cached is changed), then the game started
# the way its init script starts it (source /etc/pinball.conf; cd $gamedir; ./pinprog): the door must be preloaded
# and wake in pinprog. Then the gate: a different pinprog (another build) must start with no preload at all.
# Run as root in PAD-Runtime. Prints PASS/FAIL lines and "proof_pb_update: OK" or "... N FAILED".
set -u
VM=${1:?vm folder}; TITLE=${2:-alien}
R=$(cd "$(dirname "$0")/../.." && pwd)
C=${PBIO_CACHE:-/var/tmp/pad_pbio/cache}
OS=$C/os-clonezilla-live-alien40/mnt; GAME=$C/upd-pbap411/tree
W=/var/tmp/pad1677_pbupd; fails=0
cleanup() { umount "$W/root/proc" 2>/dev/null; umount "$W/root" 2>/dev/null; }
trap cleanup EXIT
cleanup; rm -rf "$W"; mkdir -p "$W/up" "$W/work" "$W/root"
check() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails + 1)); fi; }

U=$W/pbpad_night_harbour.upd
python3 - "$R" "$VM" "$TITLE" "$GAME/game/alien/pinprog" "$U" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from pinball_decryptor.plugins.pb import video_modes as V
print("update:", len(V.write_update(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])), "members")
PY
mount -t overlay overlay -o "lowerdir=$GAME:$OS,upperdir=$W/up,workdir=$W/work" "$W/root" || exit 1
mount -t proc proc "$W/root/proc"
X=$W/root
echo "machine's own conf: $(cat $X/etc/pinball.conf)"
mkdir -p "$X/mnt/usb"; touch "$X/mnt/usb/nomount"; cp "$U" "$X/mnt/usb/"
chroot "$X" /bin/sh -c '/etc/init.d/S12zupdate.sh start' > "$W/update.out" 2>&1
check "the machine's own updater installed it ($(grep -c . $W/update.out) lines: $(grep -o 'Updating from [^ ]*' $W/update.out))" \
    "grep -q 'Updating from /mnt/usb/pbpad_night_harbour.upd' $W/update.out && [ -f $X/game/alien/pad/padvm_pbio.so ]"
check "its pinball.conf keeps the machine's gamedir and adds the preload" \
    "head -1 $X/etc/pinball.conf | grep -q 'PAD video mode' && grep -qx 'gamedir=/game/alien' $X/etc/pinball.conf"
rm -f "$X/game/alien/pad/vm/padvm.log" "$X/game/alien/pad/vm/padvm.shared"

# the init script's own way: S02pinprog sources the conf, then fork_program runs ./pinprog in $gamedir
run_game() {
    chroot "$X" /bin/sh -c 'test -f /etc/pinball.conf && source /etc/pinball.conf; echo "env LD_PRELOAD=${LD_PRELOAD:-} PADVM_DIR=${PADVM_DIR:-}"; cd $gamedir; ./pinprog -o /tmp/pinprog.log > /tmp/pinprog.out 2>&1 & p=$!; sleep 4; kill $p 2>/dev/null; sleep 0.3; kill -9 $p 2>/dev/null; exit 0'
}
run_game > "$W/run1.out" 2>&1
check "pinprog started with the door preloaded ($(head -1 $W/run1.out))" \
    "grep -q 'LD_PRELOAD=/game/alien/pad/padvm_pbio.so PADVM_DIR=/game/alien/pad/vm' $W/run1.out"
check "the door woke in pinprog: the play's shared file mapped, the game in attract ($(tail -1 $X/tmp/pinprog.log | cut -c1-60))" \
    "[ -s $X/game/alien/pad/vm/padvm.shared ] && ! grep -qs 'no video mode' $X/game/alien/pad/vm/padvm.log && grep -q amode $X/tmp/pinprog.log"

# the gate: another pinprog (a later maker's update) plays as it shipped
cp "$X/game/alien/pinprog" "$W/pinprog.ours"; printf 'x' >> "$X/game/alien/pinprog"
rm -f "$X/game/alien/pad/vm/padvm.log" "$X/game/alien/pad/vm/padvm.shared"
run_game > "$W/run2.out" 2>&1
check "a different pinprog starts with no preload ($(head -1 $W/run2.out))" \
    "grep -q 'env LD_PRELOAD= PADVM_DIR=$' $W/run2.out && [ ! -e $X/game/alien/pad/vm/padvm.shared ] && [ ! -e $X/game/alien/pad/vm/padvm.log ]"
cp "$W/pinprog.ours" "$X/game/alien/pinprog"
[ "$fails" = 0 ] && echo "proof_pb_update: OK" || echo "proof_pb_update: $fails FAILED"
