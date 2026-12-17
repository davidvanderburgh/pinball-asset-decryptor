# ready.sh: wait until slot 177's game has drawn attract for a while (frames >= N)
for i in $(seq 1 300); do n=$(ls /var/tmp/pad-s3/slot177/frames 2>/dev/null | wc -l); [ "$n" -ge 40 ] && break; sleep 2; done
echo "frames $n after $((i*2))s"
