#!/bin/bash
# PAD-2157 proof: a Pinball Brothers Queen machine stand-in, booted by its own /etc/init.d/rcS, five times.
#   prove.sh            run as root in WSL Ubuntu; Queen's root (clonezilla-live-queen20d) mounted read-only at $LOWER
# The machine:   192.168.78.50 in netns padm, its root a writable overlay on Queen's (kept across "power cycles";
#                /tmp, /run, /proc and /dev new each boot).  The hardware scripts (repartition, udev, sound,
#                watchdog, network, cron, syslog, finish) are set aside in the stand-in: the rest is the machine's own.
# The client:    192.168.78.1  in netns padc  (client.py: the app's own scan / Send / care code)
set -u
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-16-pad-2157-pb-remote-access
LOWER=/mnt/wsl/pad2157/queen
T=/var/tmp/pad2157; S=$T/machine
OUT=/mnt/c/tmp/PAD-2157; P=$OUT/proof
ON=$OUT/out/on/pbq0210G_pad2157.upd; OFF=$OUT/out/off/pbq0210G_pad2157.upd
mkdir -p $T $P
mountpoint -q $LOWER || { echo "Queen's root is not mounted at $LOWER"; exit 1; }

ip netns del padm 2>/dev/null; ip netns del padc 2>/dev/null
ip netns add padm && ip netns add padc
ip link add pad2157m type veth peer name pad2157c
ip link set pad2157m netns padm && ip link set pad2157c netns padc
ip -n padm addr add 192.168.78.50/24 dev pad2157m && ip -n padm link set pad2157m up && ip -n padm link set lo up
ip -n padc addr add 192.168.78.1/24 dev pad2157c && ip -n padc link set pad2157c up && ip -n padc link set lo up
ip -n padc route add default via 192.168.78.50   # the app finds this computer's own network by its default route

# the machine's mount and UTS namespaces live as long as this holder
ip netns exec padm unshare -m -u --propagation private sleep infinity &
H=$!
sleep 1
M() { nsenter -t $H -m -u -n -- "$@"; }
C() { ip netns exec padc env PYTHONPATH=/tmp/pad2157-py python3 "$@"; }
M bash -c "rm -rf $T/up $T/wk $T/log && mkdir -p $S $T/up $T/wk $T/log $T/usb &&
  mount -t overlay overlay -o lowerdir=$LOWER,upperdir=$T/up,workdir=$T/wk $S && hostname queen-standin" || exit 1
M bash -c "cd $S/etc/init.d && mkdir -p ../init.d.standin-off &&
  mv S01arepart.sh S01asound.sh S01syslogd S02klogd S02sysctl S10udev S15watchdog S20urandom S40network S90dcron S99finish ../init.d.standin-off/ &&
  echo 'init scripts the stand-in runs:' S??*"

# the stand-in game: the real pinprog and vidprog need the I/O board; this one logs which Service_Down.ogg it sees
cat > $T/standin-game <<'GAME'
#!/bin/sh
echo "$(date +%T) stand-in $(basename $0) started, pid $$, Service_Down.ogg $(sha1sum /game/queen/audio/Audio_Master_Files/Service_Down.ogg | cut -c1-12)" >> /mnt/log/standin-game.log
while true; do sleep 1; done
GAME
chmod 755 $T/standin-game

boot() {  # $1 label, $2 the update on the USB stick (or nothing)
  local L=$P/boot-$1.log
  echo "== boot $1 ${2:+(stick: $2)}" | tee $L
  # power off: every process of the machine ends; /tmp, /run, /proc and /dev are new
  M bash -c "for p in \$(ls /proc | grep -E '^[0-9]+\$'); do [ \"\$(readlink /proc/\$p/root)\" = $S ] && kill -9 \$p; done; sleep 1
    for m in $S/mnt/usb $S/mnt/log $S/dev/pts $S/dev $S/tmp $S/run $S/proc; do umount -l \$m 2>/dev/null; done
    mount -t proc proc $S/proc && mount -t tmpfs tmp $S/tmp && mount -t tmpfs run $S/run && mount -t tmpfs dev $S/dev
    for n in 'null c 1 3' 'zero c 1 5' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do set -- \$n; mknod -m 666 $S/dev/\$1 \$2 \$3 \$4; done
    mkdir -p $S/dev/pts && mount -t devpts -o newinstance,ptmxmode=0666 devpts $S/dev/pts && ln -sf pts/ptmx $S/dev/ptmx
    mkdir -p $S/mnt/log && mount --bind $T/log $S/mnt/log && touch $T/log/pinprog.log"
  rm -rf $T/usb/*
  if [ -n "${2:-}" ]; then
    cp "$2" $T/usb/ && touch $T/usb/nomount
    M bash -c "mkdir -p $S/mnt/usb && mount --bind $T/usb $S/mnt/usb"
  fi
  M chroot $S /etc/init.d/rcS >> $L 2>&1
  echo "rcS rc=$?" >> $L
  # the stand-in game takes the real one's place, run by the machine's own init scripts
  M bash -c "chroot $S /etc/init.d/S02pinprog stop; chroot $S /etc/init.d/S11vidprog stop" >> $L 2>&1
  M unshare -m --propagation private bash -c "mount --bind $T/standin-game $S/game/queen/pinprog &&
    mount --bind $T/standin-game $S/game/queen/vidprog && chroot $S /etc/init.d/S02pinprog start &&
    chroot $S /etc/init.d/S11vidprog start" >> $L 2>&1
  sleep 3
  {
    echo "-- the machine after boot $1"
    C $D/banner.py 192.168.78.50
    M chroot $S /bin/sh -c 'ls -l /etc/init.d/S49padsshd /etc/init.d/S50sshd /var/lib/pad/stock/ /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /root/.ssh/authorized_keys 2>&1; ls -ld /root; ps -o pid,args | grep -E "ssh|dropbear|pinprog|vidprog" | grep -v grep'
    tail -n 2 $T/log/standin-game.log
  } 2>&1 | tee -a $L
}

boot 1-factory
boot 2-stick-on "$ON"
boot 3-on
C $D/client.py "$ON" 2>&1 | tee $P/client.log
boot 4-stick-off "$OFF"
boot 5-off

echo "== stopping"
M bash -c "for p in \$(ls /proc | grep -E '^[0-9]+\$'); do [ \"\$(readlink /proc/\$p/root)\" = $S ] && kill -9 \$p; done"
kill $H
ip netns del padm; ip netns del padc
echo "== stand-in gone"
