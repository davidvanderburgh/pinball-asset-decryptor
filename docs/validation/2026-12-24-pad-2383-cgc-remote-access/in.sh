#!/bin/bash
# in.sh <command file> : run it in the machine as root, as its own server would
P=$(head -n1 /var/tmp/pad2383/login/pid)
exec nsenter -t $P -m -p -n -u chroot /var/tmp/pad2383/login/root /usr/bin/env -i HOME=/root USER=root PATH=/usr/sbin:/usr/bin:/sbin:/bin /bin/sh -c "$(cat "$1")"
