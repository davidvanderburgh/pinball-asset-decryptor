#!/bin/sh
# PAD-1738: in the guest before the game - the card's own boot_display + dprint show each screen PAD sends, one
# at a time; the job photographs it and acknowledges
D=/dump/pad1738
BD=""; DP=""
for d in /usr/local/spike /usr/local/bin; do
  [ -z "$BD" ] && [ -x $d/boot_display ] && BD=$d/boot_display
  [ -z "$DP" ] && [ -x $d/dprint ] && DP=$d/dprint
done
echo "boot_display=$BD dprint=$DP LD_PRELOAD=${LD_PRELOAD:-}" > $D/pre.log
# boot_display needs libpthread's symbol versions (the machine's libEGL brings it in; the rig's shim does not):
# the card's own binary with that one DT_NEEDED added (patchelf --add-needed libpthread.so.0), as PAD-1427 ran it
[ -x $D/boot_display ] && BD=$D/boot_display
(exec $BD) </dev/null >> $D/bd.log 2>&1 &
sleep 4
for f in $D/screens/*.txt; do
  n=$(basename $f .txt)
  $DP "$(cat $f)" >> $D/pre.log 2>&1
  echo "said $n" >> $D/pre.log
  touch $D/shown.$n
  i=0; while [ ! -f $D/ack.$n ] && [ $i -lt 120 ]; do sleep 1; i=$((i+1)); done
done
for p in /proc/[0-9]*; do grep -q boot_display $p/cmdline 2>/dev/null && kill ${p#/proc/} 2>/dev/null; done
touch $D/finished
