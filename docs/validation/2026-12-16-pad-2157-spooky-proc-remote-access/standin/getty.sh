#!/bin/sh
# PAD-2157 P-ROC proof: the stand-in machine's tty1 console with auto-login (getty@tty1.service, Restart=always).
# getty.sh WHO COMMAND...: logs WHO in by running COMMAND in a session of its own, and again whenever the login
# ends, unless systemctl stop getty@tty1.service stopped it (/run/getty.off) until systemctl start.
WHO=$1; shift
while :; do
  if [ -e /run/getty.off ]; then sleep 0.3; continue; fi
  echo "$(date +%T) tty1: $WHO logged in" >> /standin/machine.log
  setsid "$@" </dev/null >/dev/null 2>&1 &
  echo $! > /run/login.pid
  wait $!
  echo "$(date +%T) tty1: the login ended" >> /standin/machine.log
  sleep 1
done
