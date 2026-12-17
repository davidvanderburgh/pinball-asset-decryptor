#!/bin/bash
# PAD-2157 proof: a Dutch Pinball machine stand-in, The Big Lebowski, from a real machine's disk image
# (TBL_justin_113_v10.img: Arch Linux, game 1.13).
# (root, WSL Ubuntu)      bash prove.sh
# The machine:  192.168.78.50 in netns padm.  Its root: the image's own root partition (NXPIN) under an overlay,
#               read-only at power-up, as its fstab mounts it.  /home: the image's own DP partition under an overlay,
#               writable, as on the machine.  /tmp, /run, /proc and /dev are new each power-up.  The image's own
#               sshd (its own sshd_config and host keys, PAM) runs at power-up, as its sshd.service does.  tty1 logs
#               dp in by itself (its getty override: agetty --autologin dp); dp's .bash_profile runs startx, X runs
#               dp's own ~/.xinitrc, which runs the machine's own ~/game/run.sh, which runs <version>/start.
# Stood in for: the getty / .bash_profile / startx chain (standin/session.sh: runs dp's own .xinitrc again and
#               again, as dp, logged), the game itself (standin/game.so, preloaded on tty1: the moment a program
#               called start or start.game begins, it logs its start and waits, so the real start program and
#               PAD's wrapper run as on the machine, without a P-ROC board), the game's first run of a new version
#               (it keeps the player's settings: the stand-in copies database.db across when the new version has
#               none).  The update from a USB stick: the steps of the game's own updater (standin/update-dp.py),
#               run as dp in the running version's folder, then the version picked in the version menu.
# The client:   192.168.78.1 in netns padc (check.py and client.py: the app's own scan / login / Send / care code).
set -u
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-17-pad-2157-dp-remote-access
OUT=/mnt/c/tmp/PAD-2157/dp; P=$OUT/proof; mkdir -p $P
IMG=/mnt/d/Pinball/TBL/justin_img/TBL_justin_113_v10.img
STOCK="/mnt/d/Pinball/images/Dutch Pinball/TBL-v1.15.zip"
T=/var/tmp/pad2157dp/machine; S=$T/root
PM=/usr/local/sbin:/usr/local/bin:/usr/bin:/usr/sbin:/bin:/sbin
K=/var/tmp/pad2157dp/sticks
rm -rf $K; mkdir -p $K/stock $K/on $K/off
cp "$STOCK" $K/stock/TBL-v1.15.zip && cp $OUT/out/on/TBL-v1.15.zip $K/on/TBL-v1.16.zip &&
  cp $OUT/out/off/TBL-v1.15.zip $K/off/TBL-v1.16.zip || exit 1

ip netns del padm 2>/dev/null; ip netns del padc 2>/dev/null
ip link del pad2157m 2>/dev/null
ip netns add padm && ip netns add padc
ip link add pad2157m type veth peer name pad2157c
ip link set pad2157m netns padm && ip link set pad2157c netns padc
ip -n padm addr add 192.168.78.50/24 dev pad2157m && ip -n padm link set pad2157m up && ip -n padm link set lo up
ip -n padc addr add 192.168.78.1/24 dev pad2157c && ip -n padc link set pad2157c up && ip -n padc link set lo up
ip -n padc route add default via 192.168.78.50
ip netns exec padm unshare -m -u --propagation private sleep infinity &
HOLDER=$!
sleep 1
M() { nsenter -t $HOLDER -m -u -n -- "$@"; }
C() { ip netns exec padc env PYTHONPATH=/var/tmp/pad2157-py python3 "$@"; }
IN() { M chroot $S /usr/bin/env -i PATH=$PM HOME=/root TERM=linux "$@"; }
AS_DP() { M chroot --userspec=1000:1000 $S /usr/bin/env -i PATH=$PM HOME=/home/dp USER=dp LOGNAME=dp SHELL=/bin/bash TERM=linux "$@"; }

rm -rf $T && mkdir -p $T/rootlo $T/homelo $T/fs $S $T/standin && chmod 777 $T/standin
truncate -s 32G $T/fs.img && mkfs.ext4 -q -F $T/fs.img || exit 1
LOOP=$(losetup -P -r -f --show $IMG) || exit 1
sleep 1
RP=$(blkid -L NXPIN 2>/dev/null | grep "^$LOOP"); HP=$(blkid -L DP 2>/dev/null | grep "^$LOOP")
[ -n "$RP" ] || RP=$(for p in ${LOOP}p*; do [ "$(blkid -s LABEL -o value $p)" = NXPIN ] && echo $p; done | head -n 1)
[ -n "$HP" ] || HP=$(for p in ${LOOP}p*; do [ "$(blkid -s LABEL -o value $p)" = DP ] && echo $p; done | head -n 1)
echo "== the image: $LOOP, root $RP, home $HP"
[ -n "$RP" ] && [ -n "$HP" ] || exit 1
M bash -c "mount -o loop,discard $T/fs.img $T/fs && mkdir -p $T/fs/up $T/fs/wk $T/fs/hup $T/fs/hwk &&
  mount -o ro,noload $RP $T/rootlo && mount -o ro,noload $HP $T/homelo &&
  mount -t overlay overlay -o lowerdir=$T/rootlo,upperdir=$T/fs/up,workdir=$T/fs/wk $S &&
  mount -t overlay overlay -o lowerdir=$T/homelo,upperdir=$T/fs/hup,workdir=$T/fs/hwk $S/home && hostname tbl-standin" || exit 1

# the stand-ins
gcc -shared -fPIC -O2 -o $T/standin/game.so $D/standin/game.c || exit 1
echo "game.so needs glibc up to: $(objdump -T $T/standin/game.so | grep -o 'GLIBC_[0-9.]*' | sort -uV | tail -n 1) (the machine has 2.33)"
sed 's/\r$//' $D/standin/session.sh > $T/standin/session.sh
sed 's/\r$//' $D/standin/update-dp.py > $T/standin/update-dp.py
chmod 755 $T/standin/session.sh
IN /bin/sh -c 'mkdir -p /standin /media/usb; grep -E "^(dp|sshd):" /etc/passwd | cut -d: -f1,3,4,6,7; cat /home/dp/game/version
  ls -la /home/dp | grep -E " \.s.h| \.pad| game$"; ls /etc/systemd/system/multi-user.target.wants/ | tr "\n" " "; echo'

power_off() {
  M bash -c "for p in \$(ls /proc | grep -E '^[0-9]+\$'); do [ \"\$(readlink /proc/\$p/root)\" = $S ] && kill -9 \$p; done; sleep 2
    for m in $S/media/usb $S/standin $S/dev/shm $S/dev/pts $S/dev $S/tmp $S/run $S/proc; do umount -l \$m 2>/dev/null; done
    mount -o remount,rw $S"
}
fresh() {      # /proc, /tmp, /run and /dev new, as at power-up
  M bash -c "mount -t proc proc $S/proc && mount -t tmpfs tmp $S/tmp && chmod 1777 $S/tmp && mount -t tmpfs run $S/run && mount -t tmpfs dev $S/dev
    for n in 'null c 1 3' 'zero c 1 5' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do set -- \$n; mknod -m 666 $S/dev/\$1 \$2 \$3 \$4; done
    mkdir -p $S/dev/pts $S/dev/shm && mount -t devpts -o newinstance,ptmxmode=0666 devpts $S/dev/pts && ln -sf pts/ptmx $S/dev/ptmx
    mount -t tmpfs -o mode=1777 shm $S/dev/shm && mount --bind $T/standin $S/standin"
}
games() { grep -c "game started" $T/standin/game.log 2>/dev/null || echo 0; }
power_on() {   # the root read-only; systemd: sshd, then tty1's auto-login of dp
  fresh
  M mount -o remount,ro $S
  echo "$(date +%T) systemd: sshd.service" >> $T/standin/machine.log
  IN /usr/bin/sshd -E /standin/sshd.log
  local g0; g0=$(games)
  M setsid chroot --userspec=1000:1000 $S /usr/bin/env -i PATH=$PM HOME=/home/dp USER=dp LOGNAME=dp SHELL=/bin/bash \
    TERM=linux LD_PRELOAD=/standin/game.so /bin/bash /standin/session.sh </dev/null >/dev/null 2>&1 &
  for i in $(seq 60); do [ "$(games)" -gt "$g0" ] && break; sleep 1; done; sleep 3
}
look() {
  echo "-- the machine after power-up $1"
  C $D/check.py 2>&1 | tail -n 4
  IN /bin/sh -c "grep -E ' / | /home ' /proc/mounts | cut -d' ' -f1-4; echo \"version: \$(cat /home/dp/game/version)\"
    ls -ld /home/dp/.s''sh /home/dp/.s''sh/authorized_keys /home/dp/.pad /home/dp/.pad/gate 2>&1 | sed 's/ [A-Z][a-z][a-z] .* / /'
    echo \"PAD's key lines: \$(grep -c ' pad-remote\$' /home/dp/.s''sh/authorized_keys 2>/dev/null || echo 0)\"
    V=/home/dp/game/\$(cat /home/dp/game/version); ls \$V/padssh 2>/dev/null | tr '\n' ' '; echo; head -c 300 \$V/start | grep -a -c 'PAD remote access'
    ps -eo pid,user,args | grep -E 'sshd|start|session.sh|run.sh' | grep -v grep | cut -c1-120"
  tail -n 4 $T/standin/machine.log; tail -n 2 $T/standin/game.log 2>/dev/null; tail -n 3 $T/standin/sshd.log 2>/dev/null
}
install() {    # the game's own update from a stick, then the machine is turned off and on
  power_off; fresh
  M mount --bind $1 $S/media/usb
  echo "== the game's update installs $(ls $1)"
  AS_DP /bin/sh -c "python3 /standin/update-dp.py /media/usb/$(ls $1) 2>&1 | tail -n 8
    V=\$HOME/game/\$(cat \$HOME/game/version)
    if [ ! -f \$V/database/database.db ]; then
      for o in \$(ls -d \$HOME/game/[0-9]* | sort -rV); do [ -f \$o/database/database.db ] && cp -p \$o/database/database.db \$V/database/ && echo \"first run: settings kept from \$o\" && break; done
    fi"
  M umount $S/media/usb
}
boot() { power_off; power_on; look "$1"; }

stop_all() {
  echo "== stopping"; power_off; M umount -l $S/home; M umount -l $S; M umount -l $T/rootlo $T/homelo $T/fs
  kill $HOLDER; ip netns del padm; ip netns del padc; losetup -d $LOOP
  rm -rf $T $K; echo "== stand-in gone"
}
if [ -n "${PAD_DEBUG:-}" ]; then          # a look at one step: the "on" build installed, then the script named
  install $K/on; boot debug; C "$PAD_DEBUG"; tail -n 5 $T/standin/game.log; stop_all; exit 0
fi
{ boot 1-stock-1.13; install $K/on; } 2>&1 | tee $P/boot-1-install-on.log
boot 2-on 2>&1 | tee $P/boot-2-on.log
C $D/client.py 2>&1 | tee $P/client.log
boot 3-on-again 2>&1 | tee $P/boot-3-on-again.log
{ install $K/off; boot 4-off; boot 5-off-again; } 2>&1 | tee $P/boot-4-5-off.log
{ install $K/on; boot 6-on-once-more; install $K/stock; boot 7-stock-update; } 2>&1 | tee $P/boot-6-7-stock-update.log
cp $T/standin/machine.log $T/standin/game.log $T/standin/sshd.log $P/ 2>/dev/null
stop_all
