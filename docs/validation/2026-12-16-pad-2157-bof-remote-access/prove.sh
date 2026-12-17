#!/bin/bash
# PAD-2157 proof: a Barrels of Fun machine stand-in (Labyrinth or Dune), installed by the vendor's own updater and
# logged in through the vendor's own ~/.bash_profile, unmodified.   prove.sh lab|dune      (root, WSL Ubuntu)
# The machine:  192.168.78.50 in netns padm.  Its root: an overlay on this Linux's own root (its upper layer on an
#               ext4 image of its own), read-only once the game runs, as a Barrels of Fun machine's is.  User pinball with
#               sudo without a password, as on the machine.  Its tty1 auto-login: a loop that logs pinball in again
#               when the login ends.  /tmp, /run, /proc and /dev are new each power-up.
# Stood in for: reboot, systemerror, nocode, logs, fbset, parsesettings, usleep, systemctl (logged, never run); the
#               game (~/startgame records the program it would start, then runs a stand-in named like the game);
#               ~/stopgame and Labyrinth's progress screen ~/updater/main.  On Dune the stand-in game also does what
#               the Godot game does at start: it copies the update's updated_bash_profile / updated_updatecode over
#               ~/.bash_profile / ~/updatecode.py when the date on their line 2 is newer.  Dune's updater is the
#               vendor's own pygame script, run with SDL's dummy display (pygame installed in the stand-in only, its
#               five screens stood in by plain pictures); the stick counts as pulled once it validates.
# The client:   192.168.78.1 in netns padc (client.py: the app's own scan / Send / care code).
set -u
GAME=${1:?lab or dune}
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-16-pad-2157-bof-remote-access
OUT=/mnt/c/tmp/PAD-2157/bof; P=$OUT/proof-$GAME; mkdir -p $P
case $GAME in
  lab)  FUN=lab.fun;  GAMEPROG=GDCraze.x86_64; UDN=GDCraze ;;
  dune) FUN=dune.fun; GAMEPROG=game.x86_64;    UDN=GDHarvest ;;
  *) echo "lab or dune"; exit 2 ;;
esac
T=/var/tmp/pad2157bof; S=$T/machine; H=/home/pinball; UD=$H/.local/share/godot/app_userdata/$UDN
KEYS=/root/.ssh/authorized_keys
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
C() { ip netns exec padc env PYTHONPATH=/tmp/pad2157-py GAME=$GAME python3 "$@"; }
IN() { M chroot $S "$@"; }
AS_PINBALL() { M chroot --userspec=pinball:pinball --groups=pinball $S /usr/bin/env -i HOME=$H USER=pinball LOGNAME=pinball \
  SHELL=/bin/bash TERM=linux PATH=/usr/local/sbin:/usr/local/bin:/usr/bin:/bin "$@"; }

rm -rf $T && mkdir -p $T/lower $T/fs $S $T/standin $T/stock && chmod 777 $T/standin
truncate -s 40G $T/fs.img && mkfs.ext4 -q -F $T/fs.img || exit 1
M bash -c "mount -o loop,discard $T/fs.img $T/fs && mkdir $T/fs/up $T/fs/wk && mount --bind -o ro / $T/lower &&
  mount -t overlay overlay -o lowerdir=$T/lower,upperdir=$T/fs/up,workdir=$T/fs/wk $S && hostname $GAME-standin" || exit 1

IN bash -s <<SETUP
useradd -m -s /bin/bash pinball && echo 'pinball ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/pinball && chmod 440 /etc/sudoers.d/pinball
echo '127.0.1.1 $GAME-standin' >> /etc/hosts; echo $GAME-standin > /etc/hostname
mkdir -p /standin /mnt/usb $H/craze $H/extracted $H/updater $H/images $UD/logs
for t in reboot systemerror nocode logs fbset parsesettings systemctl; do
  printf '#!/bin/sh\necho "\$(date +%%T) STANDIN %s \$*" >> /standin/machine.log\n[ %s != systemctl ] || [ "\$1" != is-enabled ]\n' \$t \$t > /usr/local/sbin/\$t
done
printf '#!/bin/sh\nexit 0\n' > /usr/local/bin/usleep
printf '#!/bin/sh\npkill -x $GAMEPROG\nexit 0\n' > $H/stopgame
printf '#!/bin/sh\nexit 0\n' > $H/updater/main
cat > $H/startgame <<'GAME'
#!/bin/sh
cd /home/pinball/craze
echo "\$(date +%T) game started: program \$(stat -c 'inode %i size %s' $GAMEPROG) GAMEFILESIZE \$(cat GAMEFILESIZE 2>/dev/null)" >> /standin/game.log
exec /standin/$GAMEPROG
GAME
printf '[audio]\nvolume=7\n' > $UD/settings.cfg
printf 'games played 12\n' > $UD/audits.dat
printf 'stand-in game log\n' > $UD/logs/godot.log
echo /mnt/usb > $H/testlog
chmod 755 /usr/local/sbin/* /usr/local/bin/usleep $H/stopgame $H/updater/main $H/startgame
SETUP
# the factory machine: the stock update's own updater and profile in pinball's home
if [ $GAME = lab ]; then
  gpg --batch --quiet --pinentry-mode loopback --passphrase funkey -d /mnt/d/Pinball/images/BoF/lab.fun 2>/dev/null |
    tar -xz -C $T/stock update
  M cp $T/stock/update/updatecode.sh $T/stock/update/.bash_profile $S$H/ && M chmod 755 $S$H/updatecode.sh || exit 1
else       # Dune's stock pair, as the vendor's dune.fun carries them (copied out of it beforehand: stock-dune/)
  M cp $OUT/stock-dune/updated_bash_profile $S$H/.bash_profile && M cp $OUT/stock-dune/updated_updatecode $S$H/updatecode.py &&
    M cp -r /tmp/pad2157-pygame/pygame /tmp/pad2157-pygame/pygame.libs $S/usr/lib/python3/dist-packages/ || exit 1
  IN python3 -c "import pygame
for i, n in enumerate(('updating', 'moving', 'nocode', 'validating', 'validated')):
    s = pygame.Surface((1280, 720)); s.fill((40 * i, 80, 120)); pygame.image.save(s, '$H/images/%s.png' % n)" || exit 1
fi
IN chown -R pinball:pinball $H
# the stand-in game leaves the root read-only, as the game does: it remounts it rw and ro around each settings save
cat > $T/standin/$GAMEPROG <<GAME
#!/bin/sh
if [ $GAME = dune ]; then    # the Godot game's own check: the update's profile and updater go in when their date is newer
  day() { sed -n 2p "\$1" 2>/dev/null | grep -o '20[0-9][0-9]\.[0-9][0-9]\.[0-9][0-9]'; }
  X=$H/extracted/decrypt
  for p in 'updated_bash_profile .bash_profile' 'updated_updatecode updatecode.py'; do set -- \$p
    new=\$(day \$X/\$1); old=\$(day $H/\$2)
    if [ -n "\$new" ] && [ "\$new" != "\$old" ] && [ "\$(printf '%s\n%s\n' "\$new" "\$old" | sort | tail -n 1)" = "\$new" ]; then
      cp \$X/\$1 $H/\$2 && echo "\$(date +%T) GAME installs \$1 as ~/\$2: \$old -> \$new" >> /standin/machine.log
    fi
  done
fi
sudo -n mount -o remount,ro /
while :; do sleep 1; done
GAME
chmod 755 $T/standin/$GAMEPROG

power_off() {
  M bash -c "kill \$(cat $T/getty.pid 2>/dev/null) 2>/dev/null
    for p in \$(ls /proc | grep -E '^[0-9]+\$'); do [ \"\$(readlink /proc/\$p/root)\" = $S ] && kill -9 \$p; done; sleep 1
    for m in $S/mnt/usb $S/standin $S/dev/pts $S/dev $S/tmp $S/run $S/proc; do umount -l \$m 2>/dev/null; done
    mount -o remount,rw $S"
}
fresh() {      # /proc, /tmp, /run and /dev new, as at power-up
  M bash -c "mount -t proc proc $S/proc && mount -t tmpfs tmp $S/tmp && mount -t tmpfs run $S/run && mount -t tmpfs dev $S/dev
    for n in 'null c 1 3' 'zero c 1 5' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do set -- \$n; mknod -m 666 $S/dev/\$1 \$2 \$3 \$4; done
    mkdir -p $S/dev/pts && mount -t devpts -o newinstance,ptmxmode=0666 devpts $S/dev/pts && ln -sf pts/ptmx $S/dev/ptmx
    mount --bind $T/standin $S/standin"
}
power_on() {   # the root read-write (the game makes it read-only), then tty1 logs pinball in (and again whenever the login ends)
  fresh
  M setsid bash -c "echo \$\$ > $T/getty.pid; while :; do
      echo \"\$(date +%T) tty1: pinball logged in\" >> $T/standin/machine.log
      chroot --userspec=pinball:pinball --groups=pinball $S /usr/bin/env -i HOME=$H USER=pinball LOGNAME=pinball SHELL=/bin/bash \
        TERM=linux PATH=/usr/local/sbin:/usr/local/bin:/usr/bin:/bin /bin/bash -c 'cd && exec bash --login' </dev/null >/dev/null 2>&1
      echo \"\$(date +%T) tty1: the login ended\" >> $T/standin/machine.log; sleep 1; done" </dev/null >/dev/null 2>&1 &
  sleep 6
}
look() {
  echo "-- the machine after power-up $1"
  C $WT/docs/validation/2026-12-16-pad-2157-pb-remote-access/banner.py 192.168.78.50
  IN /bin/sh -c "grep ' / ' /proc/mounts | cut -d' ' -f1-4; ls -ld /root; ls -l /usr/local/bin/dropbear /usr/local/sbin/pad-sshd $KEYS $H/extracted/decrypt/padssh 2>&1 | sed 's/ [A-Z][a-z][a-z] .* / /'
    ps -eo pid,user,args | grep -E 'dropbear|$GAMEPROG|bash --login' | grep -v grep; echo profile line 2: \$(sed -n 2p $H/.bash_profile), pad_startgame lines: \$(grep -c pad_startgame $H/.bash_profile)"
  tail -n 4 $T/standin/machine.log; tail -n 2 $T/standin/game.log 2>/dev/null
}
install() {    # the stick in: the vendor's updater, run as pinball (its own sudo where it asks for root)
  power_off; fresh
  M mount --bind -o ro $(dirname $1) $S/mnt/usb
  echo "== the vendor's updater installs $1"
  if [ $GAME = lab ]; then
    AS_PINBALL /bin/bash -c "cd $H && bash ./updatecode.sh /mnt/usb >/dev/null 2>&1; echo updater exit \$?, state \$(cat /tmp/UPDATESTATE)"
  else
    AS_PINBALL /bin/bash -c "cd $H && SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy timeout 1200 python3 updatecode.py >/dev/null 2>&1
      echo updater exit \$?; echo md5 wanted \$(cut -c1-32 extracted/decrypt/md5), the program now \$(md5sum craze/$GAMEPROG | cut -c1-32)"
  fi
  M umount $S/mnt/usb
  IN /bin/sh -c "ls -l $H/craze $H/extracted/decrypt | sed 's/ [A-Z][a-z][a-z] .* / /'; sed -n 1,9p $H/.bash_profile; grep -n 'startgame' $H/.bash_profile"
  tail -n 3 $T/standin/machine.log
}
boot() { power_off; power_on; look "$1"; }

{ power_on; look 1-factory-no-game; install $OUT/out/on/$FUN; } 2>&1 | tee $P/boot-1-install-on.log
[ $GAME = dune ] && boot 2a-the-game-installs-the-new-profile 2>&1 | tee $P/boot-2a-on-profile.log
boot 2-on 2>&1 | tee $P/boot-2-on.log
C $D/client.py 2>&1 | tee $P/client.log
boot 3-on-again 2>&1 | tee $P/boot-3-on-again.log
for i in $(seq 360); do grep -q '^RESULT' $OUT/build-$GAME-off.log 2>/dev/null && break; sleep 10; done   # the off build, if still being made
install $OUT/out/off/$FUN 2>&1 | tee $P/boot-4-install-off.log
[ $GAME = dune ] && boot 4a-the-game-installs-the-new-profile 2>&1 | tee -a $P/boot-4-install-off.log
boot 4-off 2>&1 | tee -a $P/boot-4-install-off.log
boot 5-off-again 2>&1 | tee $P/boot-5-off-again.log
cp $T/standin/machine.log $T/standin/game.log $P/
echo "== stopping"; power_off; kill $HOLDER; ip netns del padm; ip netns del padc; echo "== stand-in gone"
