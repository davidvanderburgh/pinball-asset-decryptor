#!/bin/bash
# PAD-2157 stand-in: tty1 on The Big Lebowski.  getty logs dp in by itself (agetty --autologin dp), dp's
# .bash_profile counts down and runs startx, and X runs ~/.xinitrc (the machine's own: ./game/run.sh) from dp's home.
# There is no X here, so this runs .xinitrc as startx would; when it ends, getty logs dp in again.  Runs as dp.
cd "$HOME" || exit 1
while :; do
  echo "$(date +%T) tty1: dp logged in, X runs .xinitrc" >> /standin/machine.log
  /bin/bash ./.xinitrc
  echo "$(date +%T) tty1: .xinitrc ended" >> /standin/machine.log
  sleep 2
done
