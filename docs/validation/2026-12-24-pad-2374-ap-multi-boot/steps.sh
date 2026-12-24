# the steps of prove.sh
say "== the update goes on"
codeupdate "$MULTI"
V=$(awk '!/^#/ && NF {print $1; exit}' $L/pad/boot/builds.txt)
DIFFERS=$(cd $L/pad/boot/files/$V && for f in $(find . -name '*.pyc'); do [ -f $L/$f ] && { echo $f; break; }; done)
SUM_NEW=$(sha1sum < $L/pad/boot/files/$V/$DIFFERS); SUM_OLD=$(sha1sum < $L/$DIFFERS)
say "      installed by the machine's own unpack helper; the other version is $V; told apart by $DIFFERS"
python2 $PAD_TOOLS/ap_emu/py/mkconfig.py $L /game/local_config/config.yaml $PYSDL2_DLL_PATH $L >/dev/null
A=/game/local_config; B=/game/pad_boot/$V/local_config
play() { sw "startButton tap"; sleep 4; }

say "== first start, nobody presses"
power_on; menu_up; shot menu; game_up
ok "the countdown starts the first game" "$(running)" stock
play; shot game_first; stop_game
a1=$(games $A); say "      the first game's Games Started: $a1"

say "== the machine's loop starts it again; right flipper and START"
menu_up; : > $AP_LOG; press R; shot menu_right; press S; game_up
ok "START starts the picked version" "$(running)" $V
b0=$(games $B); play; play; shot game_second
ok "Linux and the machine's loop see the first game's folder" "$(sha1sum < $L/$DIFFERS)" "$SUM_OLD"
stop_game
b1=$(games $B); say "      $V's Games Started: $b0 before, $b1 after"
ok "its games are counted in its own settings" "$([ "$b1" -gt "$b0" ] && echo yes)" yes
ok "the first game's count is as it was" "$(games $A)" "$a1"

say "== power off and on, nobody presses"
power_off; power_on; menu_up; game_up
ok "the last pick starts by itself" "$(running)" $V
ok "its count is still there" "$(games $B)" "$b1"
stop_game

say "== the menu program is killed"
menu_up; : > $AP_LOG; pkill -9 -f pad/boot/dpselect; game_up
ok "a dead menu ends on the first game" "$(running)" stock
stop_game; power_off
cp /game/pad_boot/padselect.log $OUT/; cp /game/log.txt $OUT/game-log.txt

say "== American's own update over it"
codeupdate "$PLAIN"
python2 $PAD_TOOLS/ap_emu/py/mkconfig.py $L $A/config.yaml $PYSDL2_DLL_PATH $L >/dev/null
SUM_OLD=none
power_on; game_up
ok "no menu, the update's own game" "$(pgrep -f pad/boot/dpselect >/dev/null && echo menu; running)" $V
ok "the settings of both are still on the machine" "$(games $A) $(games $B)" "$a1 $b1"
