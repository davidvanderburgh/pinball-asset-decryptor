#!/bin/bash
# PAD-2157 proof: an American Pinball machine stand-in, Legends of Valhalla.  The machine's own start scripts run
# the game, its own unpack helper installs each update, and PAD's start-up service runs as systemd would run it.
# (root, WSL Ubuntu)      bash prove.sh
# The machine:  192.168.78.50 in netns padm.  Its root: an overlay on this Linux's own root (its upper layer on an
#               ext4 image of its own), read-only at power-up, as the machine's is (its own unlock-root / lock-root
#               make it writable and read-only again).  /game is a writable disk of its own, as on the machine.
#               /tmp, /run, /proc and /dev are new each power-up.  The machine's own files (from the os_files folder
#               American ships in its Legends of Valhalla update; there is no American restore image): its X start
#               file /etc/X11/xinit/xinitrc, its game loop /usr/bin/gamelauncher, unlock-root, lock-root, netup,
#               rotategamelog and pkgprocess (in its Python 3 form, same key).  tty1 logs root in (its getty@tty1
#               override: agetty --autologin root) and runs gamelauncher, which runs startx again and again; the X
#               start file runs "python2 launcher.py" in /game/legends, as root.
# Stood in for: systemctl (the Spooky P-ROC proof's standin/systemctl: runs pad-remote.service's ExecStart line,
#               and stops and starts the tty1 login as systemd does; logged), the boot (at power-up: PAD's service
#               when its multi-user.target link is there, then the tty1 login), root's login profile (not in the
#               os_files: it runs gamelauncher), startx (no X: it runs the X start file), python / python2
#               (standin/python: runs the launcher's lines before its main line in real Python, so PAD's start line
#               runs as it would; logs the game's start; runs until stopped), the screen setup
#               (/game/configure_monitors.sh) and dhcpcd (stub: logged, do nothing).  The update from a USB stick:
#               the steps of the machine's own codeupdate (standin/codeupdate-ap), run as root.
# The client:   192.168.78.1 in netns padc (client.py: the app's own scan / Send / care code).
set -u
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-17-pad-2157-ap-remote-access
SP=$WT/docs/validation/2026-12-16-pad-2157-spooky-proc-remote-access
OUT=/mnt/c/tmp/PAD-2157/ap; P=$OUT/proof; mkdir -p $P
OSF=/mnt/c/tmp/PAD-2158/ap_back/os_files    # os_files of lov-gamecode_25.08.27.pkg: the machine's own system files
STOCK=/mnt/d/Pinball/images/AP
T=/var/tmp/pad2157ap/machine; S=$T/root
PM=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
PKG=lov-gamecode_26.08.22.pkg
K=/var/tmp/pad2157ap/sticks
for s in stock on off; do
  if [ $s = stock ]; then f=$STOCK/$PKG; else f=$OUT/out/$s/$PKG; fi
  mkdir -p $K/$s && { cmp -s $f $K/$s/$PKG || cp $f $K/$s/$PKG; } || exit 1
done
UNIT=/etc/systemd/system/pad-remote.service; LINK=/etc/systemd/system/multi-user.target.wants/pad-remote.service
ip netns del padm 2>/dev/null; ip netns del padc 2>/dev/null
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
# the client's Python under a name of its own: the stand-in shares this Linux's process list, and the Send's hold
# stops the game by its name (python3 here, as on the machine)
ln -sf /usr/bin/python3 /var/tmp/pad2157ap/pyclient
C() { ip netns exec padc env PYTHONPATH=/tmp/pad2157-py /var/tmp/pad2157ap/pyclient "$@"; }
IN() { M chroot $S /usr/bin/env -i PATH=$PM HOME=/root TERM=linux "$@"; }

rm -rf $T && mkdir -p $T/lower $T/fs $S $T/standin && chmod 777 $T/standin
truncate -s 8G $T/fs.img && mkfs.ext4 -q -F $T/fs.img || exit 1
truncate -s 16G $T/disk.img && mkfs.ext4 -q -F $T/disk.img || exit 1
DISK=$S/game
M bash -c "mount -o loop,discard $T/fs.img $T/fs && mkdir $T/fs/up $T/fs/wk && mount --bind -o ro / $T/lower &&
  mount -t overlay overlay -o lowerdir=$T/lower,upperdir=$T/fs/up,workdir=$T/fs/wk $S && hostname lov-standin &&
  mount -t tmpfs -o mode=700 tmpfs $S/root && rm -rf $DISK && mkdir -p $DISK &&
  mount -o loop,discard $T/disk.img $DISK" || exit 1

# the machine's own files, and the stand-ins
M bash -s <<FILES || exit 1
set -e
cr() { sed 's/\r\$//' "\$1" > "\$2"; chmod 755 "\$2"; }
cr $SP/standin/systemctl $S/usr/local/sbin/systemctl
cr $SP/standin/stub $S/usr/local/sbin/dhcpcd
cr $D/standin/python $S/usr/local/bin/python; cr $D/standin/python $S/usr/local/bin/python2
cr $SP/standin/startx $S/usr/local/bin/startx
cr $SP/standin/getty.sh $T/standin/getty.sh
cr $D/standin/codeupdate-ap $T/standin/codeupdate-ap
sed 's/\r\$//' $D/standin/aprun.py > $T/standin/aprun.py
for f in gamelauncher unlock-root lock-root netup rotategamelog; do cr $OSF/usr/bin/\$f $S/usr/bin/\$f; done
sed -e 's/\r\$//' -e "s/^PACKAGE_SIGNING_KEY = '/PACKAGE_SIGNING_KEY = b'/" $OSF/usr/bin/pkgprocess > $S/usr/bin/pkgprocess
chmod 755 $S/usr/bin/pkgprocess
rm -rf $S/etc/X11/xinit && mkdir -p $S/etc/X11/xinit && sed 's/\r\$//' $OSF/etc/X11/xinit/xinitrc > $S/etc/X11/xinit/xinitrc
mkdir -p $S/game/legends $S/game/tmp $S/game/local_config
cr $SP/standin/stub $S/game/configure_monitors.sh
FILES
IN bash -c 'echo "127.0.1.1 lov-standin" >> /etc/hosts; echo lov-standin > /etc/hostname; mkdir -p /media /standin'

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
power_on() {   # the root read-only; systemd: PAD's service when multi-user.target wants it, then tty1's auto-login
  fresh
  M mount -o remount,ro $S
  IN /bin/sh -c "[ -L $LINK ] && [ -f $UNIT ] && echo \"\$(date +%T) systemd: multi-user.target wants pad-remote.service\" >> /standin/machine.log && systemctl start pad-remote.service"
  M setsid chroot $S /usr/bin/env -i PATH=$PM /bin/sh /standin/getty.sh root \
    /usr/bin/env -i HOME=/root USER=root LOGNAME=root SHELL=/bin/bash TERM=linux PATH=$PM \
    /bin/sh -c 'cd && exec /usr/bin/gamelauncher' </dev/null >/dev/null 2>&1 &
  for i in $(seq 90); do [ -n "$(M pgrep -f /standin/aprun.py)" ] && break; sleep 2; done; sleep 15
}
look() {
  echo "-- the machine after power-up $1"
  C $WT/docs/validation/2026-12-16-pad-2157-pb-remote-access/banner.py 192.168.78.50
  IN /bin/sh -c "grep -E ' / | /game ' /proc/mounts | cut -d' ' -f1-4
    ls -ld /usr/local/lib/pad $UNIT $LINK /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /root/.ssh/authorized_keys 2>&1 | sed 's/ [A-Z][a-z][a-z] .* / /'
    echo \"src: \$(cat /usr/local/lib/pad/src 2>&1)\"; ls -la /game/legends/padssh 2>/dev/null | head -n 4 | sed 's/ [A-Z][a-z][a-z] .* / /'
    ps -eo pid,user,comm,args | grep -E 'dropbear|aprun|gamelauncher|pad-run|pad-watch|getty' | grep -v grep | cut -c1-150"
  tail -n 8 $T/standin/machine.log; tail -n 2 $T/standin/game.log 2>/dev/null; tail -n 3 $S/game/xlog.txt 2>/dev/null
}
install() {    # the game's own update from a stick, then the machine is turned off and on
  power_off; fresh
  M mkdir -p $S/media/usb && M mount --bind $1 $S/media/usb
  echo "== the machine's update installs $1/$PKG"
  IN /bin/sh /standin/codeupdate-ap 2>&1 | tail -n 12
  if [ "${2:-}" = factory ]; then      # the game's own settings, as a played machine has them
    IN /bin/sh -c "[ -f /game/local_config/config.yaml ] || echo 'volume: 7  # Valhalla' > /game/local_config/config.yaml
      [ -f /game/local_config/game_user_data.yaml ] || echo 'games_played: 12' > /game/local_config/game_user_data.yaml; ls -l /game/local_config /game/legends | head -n 8"
  fi
  M umount $S/media/usb
}
boot() { power_off; power_on; look "$1"; }

{ install $K/stock factory; boot 1-factory-stock; install $K/on; } 2>&1 | tee $P/boot-1-install-on.log
boot 2-on 2>&1 | tee $P/boot-2-on.log
C $D/client.py 2>&1 | tee $P/client.log
boot 3-on-again 2>&1 | tee $P/boot-3-on-again.log
install $K/off 2>&1 | tee $P/boot-4-install-off.log
boot 4-off 2>&1 | tee -a $P/boot-4-install-off.log
boot 5-off-again 2>&1 | tee $P/boot-5-off-again.log
{ install $K/on; boot 6-on-once-more; install $K/stock; boot 7-stock-update; } 2>&1 | tee $P/boot-6-7-stock-update.log
cp $T/standin/machine.log $T/standin/game.log $P/
echo "== stopping"; power_off; M umount -l $DISK $S/root; M umount -l $S; kill $HOLDER; ip netns del padm; ip netns del padc
rm -rf $T $K /var/tmp/pad2157ap/pyclient; echo "== stand-in gone"
