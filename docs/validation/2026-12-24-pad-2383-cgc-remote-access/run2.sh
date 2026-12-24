#!/bin/bash
# run2.sh <name> <partition file> <initsh|upstart> : boot the system a real Write made in QEMU, twice (the first is cut without a sync).
# The game program is a stand-in that just sleeps (no game board here); everything else is the card's.
N=$1; KIND=$3; B=$(dirname "$(readlink -f "$0")"); W=/var/tmp/pad2383; T=$W/$N; Q=${SECS:-150}
rm -rf $T; mkdir -p $T/fs/{m,r,dev}; cd $T || exit 1
arm-linux-gnueabihf-gcc -static -O1 -o fs/init $B/init.c || exit 1
for m in crc16 mbcache jbd2 ext4 mii libphy smsc911x; do cp $(find $W/k -name $m.ko) fs/m/; done
(cd fs && find . | cpio -o -H newc --quiet | gzip -1) > rd.gz
SZ=$(stat -c %s "$2"); O=1048576; C=4; while [ $((C<<30)) -lt $((SZ+4194304)) ]; do C=$((C*2)); done
truncate -s ${C}G t.img; printf 'label: dos\nstart=64,size=1024,type=c\nstart=2048,size=%s,type=83\n' $((SZ/512)) | sfdisk -q t.img
dd if="$2" of=t.img bs=1M seek=1 conv=sparse,notrunc status=none; P="t.img?offset=$O"
R=$(for d in /home/debian/emumm /home/debian/pin /home/ubuntu/pin; do debugfs -R "stat $d" "$P" 2>/dev/null | grep -q Inode: && echo $d && break; done); G=emumm; [ ${R##*/} = pin ] && G=pin
printf '#!/bin/sh\nwhile :; do sleep 3; done\n' > stub; : > cut
{ echo "rm $R/$G"; echo "write stub $R/$G"; echo "sif $R/$G mode 0100755"; echo "write $B/check2 /pad-check"; echo "sif /pad-check mode 0100755"; echo "write cut /cutpower"
  if [ $KIND = initsh ]; then debugfs -R "cat $R/init.sh" "$P" 2>/dev/null > i0.sh; awk '/service.sh/&&!d&&!/^#/{print "/pad-check &"; d=1} {print}' i0.sh > i.sh; echo "rm $R/init.sh"; echo "write i.sh $R/init.sh"; echo "sif $R/init.sh mode 0100755"
  else printf 'start on filesystem\ntask\nexec /pad-check 45\n' > j.conf; echo "write j.conf /etc/init/pad-check.conf"; fi; } > cmds
debugfs -w -f cmds "$P" > dbg.log 2>&1
GI=$R/init.sh; [ $KIND = upstart ] && GI=/sbin/init
for n in 1 2; do
timeout $Q qemu-system-arm -M vexpress-a9 -m 512 -kernel $W/k/boot/vmlinuz-3.2.0-4-vexpress -initrd rd.gz -append "console=ttyAMA0 GAMEINIT=$GI panic=5" \
  -drive if=sd,format=raw,file=t.img -nic user,restrict=on,model=lan9118 -display none -audio none -no-reboot -serial file:serial$n.log -monitor none </dev/null >qemu.log 2>&1
echo "== $N boot $n: qemu exit $?"; grep -aE 'panic|No such file' serial$n.log | head -5
sed -n '/PADCHECK begin/,/PADRUN over/p' serial$n.log | tr -d '\r' | cut -c1-150
done
