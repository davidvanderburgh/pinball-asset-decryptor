#!/bin/bash
# PAD-2157 proof: a Spooky Scooby-Doo machine stand-in.  The vendor's own ~/.profile (the update's _profile,
# unmodified) installs each update and starts the game, and the real Scooby-Doo program runs.  (root, WSL Ubuntu)
# The machine:  192.168.78.50 in netns padm.  Its root: an overlay on this Linux's own root (its upper layer on an
#               ext4 image of its own), read-only at power-up as a Spooky machine's is (unlock-root / lock-root make
#               it writable and read-only again).  /game: an ext4 disk of its own, writable.  User norville with sudo
#               without a password, as on the machine.  Its tty1 auto-login (XDG_VTNR=1): a loop that logs norville
#               in again when the login ends.  /tmp, /run, /proc and /dev are new each power-up.
# Stood in for: unlock-root and lock-root (remount / rw and ro), gcp (cp), uname -r (6.1.0-21-amd64: the profile
#               starts sway on it), reboot and systemctl (logged, never run), and sway: it runs the exec lines of
#               ~/.config/sway/config as sway would, adding "-batchmode -nographics" so the real game runs with no
#               screen.  The game's own install from a USB stick (what its service menu does: the update file
#               copied to /game/tmp, unpacked into /game/update, uptest/.update_file removed) is done here as the game
#               does it.  A watcher logs each start of a main.x86_64 process (the program it runs) in game.log.
# The client:   192.168.78.1 in netns padc (client.py: the app's own scan / Send / care code).
set -u
WT=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2157
D=$WT/docs/validation/2026-12-16-pad-2157-spooky-remote-access
OUT=/mnt/c/tmp/PAD-2157/spk; P=$OUT/proof; mkdir -p $P
UPD=v2025.12.01.09.scooby
STOCK=/mnt/d/Pinball/images/Spooky/$UPD
T=/var/tmp/pad2157spk/machine; S=$T/root; H=/home/norville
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
IN() { M chroot $S "$@"; }
AS_NORVILLE() { M chroot --userspec=norville:norville $S /usr/bin/env -i HOME=$H USER=norville LOGNAME=norville \
  SHELL=/bin/bash TERM=linux PATH=/usr/local/sbin:/usr/local/bin:/usr/bin:/bin "$@"; }

rm -rf $T && mkdir -p $T/lower $T/fs $S $T/standin && chmod 777 $T/standin
truncate -s 8G $T/fs.img && mkfs.ext4 -q -F $T/fs.img || exit 1
truncate -s 32G $T/game.img && mkfs.ext4 -q -F $T/game.img || exit 1
M bash -c "mount -o loop,discard $T/fs.img $T/fs && mkdir $T/fs/up $T/fs/wk && mount --bind -o ro / $T/lower &&
  mount -t overlay overlay -o lowerdir=$T/lower,upperdir=$T/fs/up,workdir=$T/fs/wk $S && hostname scooby-standin &&
  mount -t tmpfs -o mode=755 tmpfs $S/home && mount -t tmpfs -o mode=700 tmpfs $S/root &&
  mkdir -p $S/game && mount -o loop,discard $T/game.img $S/game" || exit 1

IN bash -s <<SETUP
useradd -m -s /bin/bash norville && echo 'norville ALL=(ALL) NOPASSWD: ALL' > /etc/sudoers.d/norville && chmod 440 /etc/sudoers.d/norville
echo '127.0.1.1 scooby-standin' >> /etc/hosts; echo scooby-standin > /etc/hostname
mkdir -p /standin /mnt/usb /game/code/uptest /game/code/config /game/update /game/backup /game/logs /game/tmp /game/audits $H/.config/sway
for t in reboot systemctl; do
  printf '#!/bin/sh\necho "\$(date +%%T) STANDIN %s \$*" >> /standin/machine.log\n[ %s != systemctl ] || [ "\$1" != is-enabled ]\n' \$t \$t > /usr/local/sbin/\$t
done
printf '#!/bin/sh\necho "\$(date +%%T) STANDIN unlock-root" >> /standin/machine.log\nsudo mount -o remount,rw /\n' > /usr/local/sbin/unlock-root
printf '#!/bin/sh\necho "\$(date +%%T) STANDIN lock-root" >> /standin/machine.log\nsync; sudo mount -o remount,ro /\n' > /usr/local/sbin/lock-root
printf '#!/bin/sh\nexec cp "\$@"\n' > /usr/local/bin/gcp
printf '#!/bin/sh\n[ "\$1" = -r ] && { echo 6.1.0-21-amd64; exit 0; }\nexec /bin/uname "\$@"\n' > /usr/local/bin/uname
cat > /usr/local/bin/sway <<'SWAY'
#!/bin/sh
C=\$HOME/.config/sway/config
echo "\$(date +%T) sway started in \$(pwd), as \$(id -un)" >> /standin/machine.log
sed -n 's/^exec --no-startup-id //p' \$C | while read cmd; do
  echo "\$(date +%T) sway: exec \$cmd" >> /standin/machine.log
  \$cmd -batchmode -nographics -logFile /game/logs/unity.log </dev/null >/dev/null 2>&1 &
done
while :; do sleep 1; done
SWAY
printf '{"volume": 7}\n' > /game/code/config/settings.json
printf 'games played 12\n' > /game/audits/audits.dat
printf 'SCOOBY 1000000\n' > /game/highscores.config
chmod 755 /usr/local/sbin/* /usr/local/bin/gcp /usr/local/bin/uname /usr/local/bin/sway
SETUP
# the factory machine: the vendor's profile and sway config as their update carries them, the stock update waiting in
# /game/update (the profile's first start-up installs it, as at the factory)
echo "== the factory machine: the stock update unpacked into /game/update"
M tar -zxf $STOCK -C $S/game/update || exit 1
M cp $S/game/update/_profile $S$H/.profile && M cp $S/game/update/sway_config $S$H/.config/sway/config || exit 1
IN chown -R norville:norville $H /game

power_off() {
  M bash -c "kill \$(cat $T/getty.pid $T/watch.pid 2>/dev/null) 2>/dev/null
    for p in \$(ls /proc | grep -E '^[0-9]+\$'); do [ \"\$(readlink /proc/\$p/root)\" = $S ] && kill -9 \$p; done; sleep 2
    for m in $S/mnt/usb $S/standin $S/dev/shm $S/dev/pts $S/dev $S/tmp $S/run $S/proc; do umount -l \$m 2>/dev/null; done
    mount -o remount,rw $S"
}
fresh() {      # /proc, /tmp, /run and /dev new, as at power-up
  M bash -c "mount -t proc proc $S/proc && mount -t tmpfs tmp $S/tmp && chmod 1777 $S/tmp && mount -t tmpfs run $S/run && mount -t tmpfs dev $S/dev
    for n in 'null c 1 3' 'zero c 1 5' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do set -- \$n; mknod -m 666 $S/dev/\$1 \$2 \$3 \$4; done
    mkdir -p $S/dev/pts $S/dev/shm && mount -t devpts -o newinstance,ptmxmode=0666 devpts $S/dev/pts && ln -sf pts/ptmx $S/dev/ptmx
    mount -t tmpfs -o mode=1777 shm $S/dev/shm && mount --bind $T/standin $S/standin"
}
power_on() {   # the root read-only, then tty1 logs norville in (and again whenever the login ends)
  fresh
  M mount -o remount,ro $S
  M setsid bash -c "echo \$\$ > $T/watch.pid; last=; while :; do
      p=\$(pgrep -x main.x86_64 | head -n 1)
      if [ -n \"\$p\" ] && [ \"\$p\" != \"\$last\" ]; then
        echo \"\$(date +%T) game started: pid \$p program \$(readlink /proc/\$p/exe) inode \$(stat -L -c %i /proc/\$p/exe)\" >> $T/standin/game.log
      fi; last=\$p; sleep 0.5; done" </dev/null >/dev/null 2>&1 &
  M setsid bash -c "echo \$\$ > $T/getty.pid; while :; do
      echo \"\$(date +%T) tty1: norville logged in\" >> $T/standin/machine.log
      chroot --userspec=norville:norville $S /usr/bin/env -i HOME=$H USER=norville LOGNAME=norville SHELL=/bin/bash \
        TERM=linux XDG_VTNR=1 PATH=/usr/local/sbin:/usr/local/bin:/usr/bin:/bin /bin/bash -c 'cd && exec bash --login' </dev/null >/dev/null 2>&1
      echo \"\$(date +%T) tty1: the login ended\" >> $T/standin/machine.log; sleep 1; done" </dev/null >/dev/null 2>&1 &
  for i in $(seq 90); do [ -n "$(M pgrep -x main.x86_64)" ] && break; sleep 2; done; sleep 15
}
look() {
  echo "-- the machine after power-up $1"
  C $WT/docs/validation/2026-12-16-pad-2157-pb-remote-access/banner.py 192.168.78.50
  IN /bin/sh -c "grep -E ' / | /game ' /proc/mounts | cut -d' ' -f1-4; ls -l /usr/local/bin/dropbear /usr/local/sbin/pad-sshd /root/.ssh/authorized_keys 2>&1 | sed 's/ [A-Z][a-z][a-z] .* / /'
    ls -la /game/code/uptest | grep -E 'main|pad|\.update|\.backup' | sed 's/ [A-Z][a-z][a-z] .* / /'; ls /game/pad/ra 2>/dev/null | wc -l | sed 's/^/links in \/game\/pad\/ra: /'
    ps -eo pid,user,comm,args | grep -E 'dropbear|main.x86_64|pad-run|sway' | grep -v grep | cut -c1-150; ls -ld /game /home/norville | cut -c1-40"
  tail -n 6 $T/standin/machine.log; tail -n 2 $T/standin/game.log 2>/dev/null; grep -m 3 -E "Mono path|Initialize engine" $S/game/logs/*.log 2>/dev/null
}
install() {    # the game's own install from the stick (its service menu), then the machine restarts
  power_off; fresh
  M mount --bind -o ro $(dirname $1) $S/mnt/usb
  echo "== the game installs $1 from the stick, as its update menu does"
  AS_NORVILLE /bin/sh -c "cp /mnt/usb/$UPD /game/tmp/ && tar -zxf /game/tmp/$UPD -C /game/update/ && [ -f /game/update/main.x86_64 ] &&
    rm /game/code/uptest/.update_file && rm -f /game/tmp/$UPD && echo installed: \$(ls /game/update | wc -l) files waiting in /game/update"
  M umount $S/mnt/usb
}
boot() { power_off; power_on; look "$1"; }

{ power_on; look 1-factory-stock; install $OUT/out/on/$UPD; } 2>&1 | tee $P/boot-1-install-on.log
boot 2-on 2>&1 | tee $P/boot-2-on.log
C $D/client.py 2>&1 | tee $P/client.log
boot 3-on-again 2>&1 | tee $P/boot-3-on-again.log
install $OUT/out/off/$UPD 2>&1 | tee $P/boot-4-install-off.log
boot 4-off 2>&1 | tee -a $P/boot-4-install-off.log
boot 5-off-again 2>&1 | tee $P/boot-5-off-again.log
cp $T/standin/machine.log $T/standin/game.log $P/
echo "== stopping"; power_off; M umount -l $S/game $S/home $S/root; kill $HOLDER; ip netns del padm; ip netns del padc
rm -rf $T; echo "== stand-in gone"
