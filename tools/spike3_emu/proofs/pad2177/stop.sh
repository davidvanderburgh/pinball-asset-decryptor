# stop.sh OUTDIR: end slot 177's drive + run, keep logs
pkill -f "bash drive.sh" ; sleep 1
bash /mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2177/tools/spike3_emu/s3launch.sh --stop 177
sleep 8
SD=/var/tmp/pad-s3/slot177; O=/mnt/c/tmp/PAD-2177/rig/$1
cp -L $SD/bridge.log $SD/game.err $SD/game.out $O/ 2>/dev/null
pgrep -af "slot177|pad-qemu|gdb-multiarch" | cut -c1-120
echo stopped
