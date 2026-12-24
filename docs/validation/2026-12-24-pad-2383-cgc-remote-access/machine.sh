#!/bin/bash
# machine.sh <partition file> : the really written card as a running machine.  Its own init.sh is process 1 of a sealed-off
# Linux space (own mounts, processes, name and network: one dummy eth0), its ARM programs run by qemu-arm.
# Stood in for: the game program (service.sh's "nice ./emumm" starts a sleeper of the same name; the real file stays, the
# Send compares it), udevd, and the gpio pins (WSL has none).
T=/var/tmp/pad2383/login; S=$T/root; mkdir -p $S $T/standin
umount -l $S 2>/dev/null
cp --sparse=always "$1" $T/part.img || exit 1
printf '#!/bin/sh\necho "$(date +%%T) game started" >> /standin/game.log\nwhile :; do sleep 2; done\n' > $T/standin/emumm
printf '#!/bin/sh\nexec /standin/emumm\n' > $T/standin/nice; chmod 755 $T/standin/*; : > $T/standin/game.log
cat > $T/up.sh <<U
mount -o loop $T/part.img $S && hostname "(none)"
mount -t proc proc $S/proc; mount -t sysfs -o ro sys $S/sys; mount -t tmpfs dev $S/dev; mount -t tmpfs run $S/run
for n in 'null c 1 3' 'zero c 1 5' 'random c 1 8' 'urandom c 1 9' 'tty c 5 0'; do set -- \$n; mknod -m 666 $S/dev/\$1 \$2 \$3 \$4; done
mkdir -p $S/dev/pts $S/standin; mount -t devpts -o newinstance,ptmxmode=0666 devpts $S/dev/pts; ln -s pts/ptmx $S/dev/ptmx
mount --bind $T/standin $S/standin; mount --bind $T/standin/nice $S/usr/bin/nice; mount --bind $S/bin/true $S/sbin/udevd
ip link set lo up; ip link add eth0 type dummy; ip link set eth0 up; ip addr add 10.9.9.2/24 dev eth0; ip route add default via 10.9.9.1
exec chroot $S /usr/bin/env -i HOME=/ TERM=linux PATH=/sbin:/bin:/usr/sbin:/usr/bin /home/debian/emumm/init.sh
U
tail -f /dev/null | unshare -m -p -f -n -u --propagation private bash $T/up.sh > $T/init.log 2>&1 &
for i in $(seq 40); do [ -s $T/standin/game.log ] && break; sleep 1; done
pgrep -f '^(/usr/bin/|/usr/libexec/)?qemu-arm.*emumm/init.sh|/bin/sh /home/debian/emumm/init.sh' > $T/pid; echo "machine pid $(head -n1 $T/pid)"; cat $T/standin/game.log
