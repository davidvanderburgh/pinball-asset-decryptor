# the steps of prove.sh.  The game's own counters, in its nvram/abba.nvr: byte 281 goes from 0 to 1 with the first game
# played, byte 345 up with every coin and game
G=$M/game; count() { [ -f $1/nvram/abba.nvr ] || { echo none; return; }; od -An -tu1 -j280 -N1 $1/nvram/abba.nvr | tr -d ' '; }
play() { local _; for _ in 1 2 3 4; do board tap 2 100; sleep 0.5; done; board tap 5 150; sleep 3; board plunge; sleep 4; } > /dev/null

say "== the stick goes in"
stick "$MULTI"
V=$(awk '!/^#/ && NF {print $1; exit}' $G/padboot/builds.txt); FIRST=$(sums $G/abba); SECOND=$(sums $G/padboot/files/$V)
say "      unpacked by the machine's own S12zupdate.sh; the other version is $V"
# the films and glyph maps only the factory image has: the rig's stand-ins for them (pbiomedia.py)
python3 $TOOLS/pbio_emu/pbiomedia.py fill abba $T/fill /var/tmp/pad_pbio/cache/standin.mp4 $M $R > $OUT/fill.txt 2>&1; cp -r --update=none $T/fill/game/abba/. $G/abba/

say "== first power-up, nobody presses"
power_on; menu_up; shot menu; game_up
ok "the countdown starts the first game" "$(running)" first
play; shot game_first; a1=$(settings $G/abba/nvram)
ok "its game is counted in its settings" "$(count $G/abba)" 1
ok "the other version has none counted" "$(count $G/abba-$V)" none

say "== power off and on, right flipper and START"
power_off; a1=$(settings $G/abba/nvram); power_on; menu_up; press R; shot menu_right; press S; game_up
ok "START starts the picked version" "$(running)" second
play; shot game_second
ok "its game is counted in its own settings" "$(count $G/abba-$V)" 1
ok "the first game's settings are as they were" "$(settings $G/abba/nvram)" "$a1"
ok "a file only the first game's folder had is there for both" "$(sha1sum < $G/abba-$V/media/fonts/bonus.ttf)" "$(sha1sum < $G/abba/media/fonts/bonus.ttf)"

say "== its display program dies; the machine's loop starts it again"
kill -9 $(pid vidprog); sleep 1; game_up 2
ok "the same version comes back, with no menu" "$(running) $(grep -c 'menu: 2 versions' $G/padboot/padselect.log)" "second 1"

say "== power off and on, nobody presses"
power_off; b1=$(count $G/abba-$V); power_on; menu_up; game_up 8
ok "the last pick starts by itself" "$(running)" second
ok "its count is still there" "$(count $G/abba-$V)" "$b1"

say "== the menu program is killed"
power_off; power_on; menu_up; pkill -9 -x dpselect; game_up 5
ok "a dead menu ends on the first game" "$(running)" first
power_off; a1=$(count $G/abba)

say "== Pinball Brothers' own later update over it"
stick "$LATER"; FIRST=$(sums $G/abba)
ok "it went into the first game's folder" "$FIRST" "$SECOND"
power_on; menu_up; ok "the menu is still there" "$(pgrep -cx dpselect)" 1
press R; press S; game_up 3
ok "both versions' settings are still there" "$(count $G/abba) $(count $G/abba-$V)" "$a1 $b1"
power_off

say "== the menu comes off: a stick with a pinball.conf"
mkdir -p $R/mnt/usb; touch $R/mnt/usb/nomount; echo "gamedir=/game/abba" > $R/mnt/usb/pinball.conf
inside /bin/bash /etc/init.d/S12zupdate.sh start >> $OUT/s12.txt 2>&1
power_on; game_up 3
ok "the first game starts with no menu" "$(running) $(pgrep -cx dpselect)" "first 0"
