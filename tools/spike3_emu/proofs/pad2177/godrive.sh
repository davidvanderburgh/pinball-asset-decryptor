# godrive.sh WHICH MIN TAG GAP
cd /mnt/c/tmp/PAD-2177/rig
TAG=$3 GAP=$4 setsid nohup bash drive.sh $1 $2 > /mnt/c/tmp/PAD-2177/rig/drive_$1$3.log 2>&1 < /dev/null &
disown; sleep 3; echo launched
