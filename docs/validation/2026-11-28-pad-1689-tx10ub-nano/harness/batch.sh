#!/bin/bash
B=/mnt/c/tmp/PAD-1689/qemu/batch.out; : > $B
for c in "old 8851b 0 0" "ours 8851b 0 2" "ours 8851b 1 0" "ours 8822b 0 0" "ours 8821c 0 0" "ours 8761b 0 0" "ours 8822c 0 0" "ours 8821c 1 0" "ours 8821c cd 0"; do
  bash /mnt/c/tmp/PAD-1689/qemu/run_case.sh $c > /dev/null 2>&1
  set -- $c; L=/mnt/c/tmp/PAD-1689/qemu/logs/case_$1_$2_$3_k$4.log
  echo "=== $c" >> $B
  grep -a -E "VERDICT|vendor read|FAKE .* ready|insmod /mod/(8851|8821|btusb)|RTL:|8851|rtw_|Oops|BUG" $L | grep -v "PAD1685-KLOG <6>usbcore" | cut -c1-170 | head -30 >> $B
  python.exe "C:/Users/david/Documents/development/pad-triage/padtriage_cli.py" progress PAD-1689 "QEMU case $c done" --step qemu --count $(grep -c "^===" $B)/9 >/dev/null 2>&1
done
echo BATCH-DONE >> $B
