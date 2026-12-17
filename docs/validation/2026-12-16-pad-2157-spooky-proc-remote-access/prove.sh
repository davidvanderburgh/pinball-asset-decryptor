#!/bin/bash
# PAD-2157 proof: a Spooky P-ROC machine stand-in, Rick and Morty (rm) or Alice Cooper (ac).  The machine's own start
# scripts run the game, its own unpack helper installs each update, and PAD's start-up service runs as systemd would
# run it.  (root, WSL Ubuntu)      bash prove.sh rm|ac
# The machine:  192.168.78.50 in netns padm.  Its root: an overlay on this Linux's own root (its upper layer on an
#               ext4 image of its own), read-only at power-up, as the machine's is (its own unlock-root / lock-root
#               make it writable and read-only again).  /tmp, /run, /proc and /dev are new each power-up.
#   rm:         /home is a writable disk of its own and /game a link to /home/game/, as on the machine.  tty1 logs
#               the user launch in; launch's login shell is the machine's own /usr/sbin/startgame, which runs startx,
#               whose X start file (the machine's ~/.xinitrc) runs ~/.local/rmstart.sh: "python RMGame.pyc" in
#               /game/RickAndMorty.  The update script (run-on-update.sh) is the update's own, run as root.
#   ac:         /game is a writable disk of its own and root's home, as on the machine.  tty1 logs root in and runs
#               startx; the X start file is the update's own xinitrc (copied to /etc/X11/xinit, as the machine's
#               does), which starts the display (uptest/main.x86_64) and then "python2 ACGame.py" in /game/code.
# Stood in for: systemctl (standin/systemctl: runs pad-remote.service's ExecStart line, and stops and starts the
#               tty1 login, standin/getty.sh, as systemd does; logged), the boot (at power-up: PAD's service when its
#               multi-user.target link is there, then the tty1 login), startx (no X: it runs the X start file),
#               python / python2 (standin/python: logs the game's start, runs until stopped), the Unity display (the
#               real program, with "-batchmode -nographics" added to its line, so it runs with no screen), the
#               machine's checks before the game (bootcheck.sh), reboot, the window manager, and the P-ROC firmware
#               and disk tools (standin/stub: logged, do nothing).  The game's update from a USB stick: the steps
#               of the machine's own codeupdate (standin/codeupdate-rm, -ac), run as root, with the machine's own
#               /usr/bin/pkgprocess (from the Rick and Morty autoflash image, in its Python 3 form; Alice Cooper's
#               key and folder for ac) decrypting and unpacking it.
# The client:   192.168.78.1 in netns padc (client.py: the app's own scan / Send / care code).
set -u
G=${1:?rm or ac}
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-16-pad-2157-spooky-proc-remote-access
OUT=/mnt/c/tmp/PAD-2157/proc; P=$OUT/proof-$G; mkdir -p $P
GOLD=$OUT/x/rmimg/root/goldimage          # root/goldimage of rick_and_morty_autoflash_usb.iso
STOCK=/mnt/d/Pinball/images/Spooky
T=/var/tmp/pad2157proc/machine; S=$T/root
PM=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
if [ "$G" = rm ]; then PKG=rm-gamecode-20220902.pkg; NAME=rick-standin; else PKG=ac-gamecode.pkg; NAME=alice-standin; fi
# the sticks: the stock update and PAD's two, on this Linux's own disk (the machine's helper reads in 24 KB pieces)
K=/var/tmp/pad2157proc/sticks-$G
for s in stock on off; do
  if [ $s = stock ]; then f=$STOCK/$PKG; else f=$OUT/out/$s/$PKG; fi
  mkdir -p $K/$s && rm -f $K/$s/game_user_* $K/$s/log_* && { cmp -s $f $K/$s/$PKG || cp $f $K/$s/$PKG; } || exit 1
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
C() { ip netns exec padc env PYTHONPATH=/tmp/pad2157-py python3 "$@"; }
IN() { M chroot $S /usr/bin/env -i PATH=$PM HOME=/root TERM=linux "$@"; }

rm -rf $T && mkdir -p $T/lower $T/fs $S $T/standin && chmod 777 $T/standin
truncate -s 8G $T/fs.img && mkfs.ext4 -q -F $T/fs.img || exit 1
truncate -s 16G $T/disk.img && mkfs.ext4 -q -F $T/disk.img || exit 1
if [ "$G" = rm ]; then DISK=$S/home; else DISK=$S/game; fi
M bash -c "mount -o loop,discard $T/fs.img $T/fs && mkdir $T/fs/up $T/fs/wk && mount --bind -o ro / $T/lower &&
  mount -t overlay overlay -o lowerdir=$T/lower,upperdir=$T/fs/up,workdir=$T/fs/wk $S && hostname $NAME &&
  mount -t tmpfs -o mode=700 tmpfs $S/root && mount -t tmpfs -o mode=755 tmpfs $S/home && mkdir -p $DISK &&
  mount -o loop,discard $T/disk.img $DISK" || exit 1

# the machine's own files, and the stand-ins
M bash -s <<FILES || exit 1
set -e
cr() { sed 's/\r\$//' "\$1" > "\$2"; chmod 755 "\$2"; }
cr $D/standin/systemctl $S/usr/local/sbin/systemctl
for f in reboot pacman pinprocfw fdisk mkfs.ext4 e2label blkid openbox; do cr $D/standin/stub $S/usr/local/sbin/\$f; done
cr $D/standin/startx $S/usr/local/bin/startx
cr $D/standin/python $S/usr/local/bin/python; cr $D/standin/python $S/usr/local/bin/python2
for f in getty.sh codeupdate-rm codeupdate-ac; do cr $D/standin/\$f $T/standin/\$f; done
cp $GOLD/usr/bin/unlock-root $GOLD/usr/bin/lock-root $S/usr/bin/ && chmod 755 $S/usr/bin/unlock-root $S/usr/bin/lock-root
sed -e "s/^PACKAGE_SIGNING_KEY = '/PACKAGE_SIGNING_KEY = b'/" \
    -e 's/print "Extraction returned code " + str(p.returncode)/print("Extraction returned code " + str(p.returncode))/' \
    $GOLD/usr/bin/pkgprocess > $S/usr/bin/pkgprocess
if [ $G = ac ]; then
  sed -i -e "s|^PACKAGE_SIGNING_KEY = .*|PACKAGE_SIGNING_KEY = b'cc180ac8e1239a56fcc5d3dcccccaaac'|" \
         -e 's|"/game/RickAndMorty")|"/game/code")|' $S/usr/bin/pkgprocess
else
  L=$S/home/game/images/launch
  mkdir -p \$L/.local $S/home/game/images/tools $S/home/game/RickAndMorty
  rm -rf $S/game && ln -s /home/game/ $S/game        # (this Linux has a /game of its own)
  cp $GOLD/usr/bin/codeupdate $S/usr/bin/codeupdate && chmod 755 $S/usr/bin/codeupdate
  cp $GOLD/usr/bin/startgame $S/usr/sbin/startgame && chmod 555 $S/usr/sbin/startgame
  cp $GOLD/home/game/images/launch/.xinitrc \$L/ && cp $GOLD/home/game/images/launch/.local/rmstart.sh \$L/.local/
  chmod 755 \$L/.local/rmstart.sh
  cr $D/standin/stub \$L/.fehbg
  printf '#!/bin/bash\n# PAD-2157 stand-in: the machine checks before the game pass\nexit 0\n' > $S/home/game/images/tools/bootcheck.sh
  : > $S/home/game/log.txt
fi
FILES
IN G=$G NAME=$NAME bash -s <<'SETUP'
echo "127.0.1.1 $NAME" >> /etc/hosts; echo $NAME > /etc/hostname
mkdir -p /media /standin
if [ $G = rm ]; then
  useradd -M -d /home/game/images/launch -s /usr/sbin/startgame launch
  chown -R launch:launch /home/game/images/launch /home/game/log.txt /home/game/RickAndMorty
else
  usermod -d /game root && mkdir -p /game/code /game/tmp
fi
grep -E '^(root|launch):' /etc/passwd
SETUP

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
  if [ "$G" = rm ]; then
    M setsid chroot $S /usr/bin/env -i PATH=$PM /bin/sh /standin/getty.sh launch setpriv --reuid=launch --regid=launch --init-groups \
      /usr/bin/env -i HOME=/home/game/images/launch USER=launch LOGNAME=launch SHELL=/usr/sbin/startgame TERM=linux PATH=$PM \
      /bin/sh -c 'cd && exec /usr/sbin/startgame' </dev/null >/dev/null 2>&1 &
  else
    M setsid chroot $S /usr/bin/env -i PATH=$PM /bin/sh /standin/getty.sh root \
      /usr/bin/env -i HOME=/game USER=root LOGNAME=root SHELL=/bin/bash TERM=linux PATH=$PM \
      /bin/sh -c 'cd && exec startx' </dev/null >/dev/null 2>&1 &
  fi
  for i in $(seq 90); do [ -n "$(M pgrep -x 'python|python2')" ] && break; sleep 2; done; sleep 15
}
look() {
  echo "-- the machine after power-up $1"
  C $WT/docs/validation/2026-12-16-pad-2157-pb-remote-access/banner.py 192.168.78.50
  IN /bin/sh -c "grep -E ' / | /home | /game ' /proc/mounts | cut -d' ' -f1-4
    ls -ld /usr/local/lib/pad $UNIT $LINK /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /root/.ssh/authorized_keys /game/.ssh/authorized_keys 2>&1 | sed 's/ [A-Z][a-z][a-z] .* / /'
    ls -la /game/code/uptest 2>/dev/null | grep -E 'main|pad' | sed 's/ [A-Z][a-z][a-z] .* / /'; ls -la /game/RickAndMorty/padssh 2>/dev/null | head -n 4 | sed 's/ [A-Z][a-z][a-z] .* / /'
    ps -eo pid,user,comm,args | grep -E 'dropbear|python|main.x86_64|pad-run|pad-watch|getty' | grep -v grep | cut -c1-150"
  tail -n 8 $T/standin/machine.log; tail -n 2 $T/standin/game.log 2>/dev/null
  [ -n "${DIAG:-}" ] && IN /bin/sh -c "[ -x /usr/local/sbin/pad-sshd ] && ! pgrep -x dropbear >/dev/null && { echo DIAG; sh -x /usr/local/sbin/pad-sshd start 2>&1 | tail -n 30; }"
}
install() {    # the game's own update from a stick, then the machine is turned off and on
  power_off; fresh
  M mkdir -p $S/media/usb && M mount --bind $1 $S/media/usb
  echo "== the machine's update installs $1/$PKG"
  IN /bin/sh /standin/codeupdate-$G 2>&1 | grep -v 'screen size is bogus' | tail -n 12
  if [ "$G" = ac ] && [ "${2:-}" = factory ]; then
    # the stock image's X start file: the update's own, as its run-on-update.sh puts it (with no screen here)
    IN /bin/sh -c "unlock-root; mkdir -p /etc/X11/xinit; cp -f /game/code/xinitrc /etc/X11/xinit/xinitrc && sed -i 's|^\./main.x86_64 \. &|./main.x86_64 . -batchmode -nographics -logFile /game/unity.log \&|' /etc/X11/xinit/xinitrc; grep -n main.x86_64 /etc/X11/xinit/xinitrc; lock-root"
  fi
  if [ "${2:-}" = factory ]; then      # the game's own settings, as a played machine has them
    if [ "$G" = rm ]; then C2=/game/RickAndMorty/config; O=launch:launch; else C2=/game/code/config; O=root:root; fi
    IN /bin/sh -c "mkdir -p $C2; [ -f $C2/game_user_data.yaml ] || echo 'games_played: 12  # Morty' > $C2/game_user_data.yaml
      [ -f $C2/game_user_settings.yaml ] || echo 'volume: 7  # Gromflomite' > $C2/game_user_settings.yaml; chown $O $C2/game_user_*; ls -l $C2 | head -n 5"
  fi
  M umount $S/media/usb
}
boot() { power_off; power_on; look "$1"; }

{ install $K/stock factory; boot 1-factory-stock; install $K/on; } 2>&1 | tee $P/boot-1-install-on.log
boot 2-on 2>&1 | tee $P/boot-2-on.log
C $D/client.py $G 2>&1 | tee $P/client.log
boot 3-on-again 2>&1 | tee $P/boot-3-on-again.log
install $K/off 2>&1 | tee $P/boot-4-install-off.log
boot 4-off 2>&1 | tee -a $P/boot-4-install-off.log
boot 5-off-again 2>&1 | tee $P/boot-5-off-again.log
{ install $K/on; boot 6-on-once-more; install $K/stock; boot 7-stock-update; } 2>&1 | tee $P/boot-6-7-stock-update.log
cp $T/standin/machine.log $T/standin/game.log $P/
echo "== stopping"; power_off; M umount -l $DISK $S/home $S/root; M umount -l $S; kill $HOLDER; ip netns del padm; ip netns del padc
rm -rf $T $K; echo "== stand-in gone"
