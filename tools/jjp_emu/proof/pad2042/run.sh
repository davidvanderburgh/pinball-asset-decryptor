#!/bin/bash
# PAD-2042 proof: a Blocks mode in the place of one of the game's own modes, the game's mode let run now,
# after ours, not at all, and not after a drain.  TITLE=wonka (default; Candy Lane, cl_mode, Wonka's key
# attached) or TITLE=gnr (Guns N' Roses 03.03, its AFDMode, GNR's key attached).
# As root in Ubuntu, hidden and muted:  [TITLE=gnr] bash run.sh  (rc 0 = every wait in steps.txt met)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
EMU=$(cd "$HERE/../.." && pwd)
TITLE=${TITLE:-wonka}
case $TITLE in
    wonka) ISO=Wonka-v03.03; GM=cl_mode; GM_RE=cl_mode; SW=switch_target_bank_1; SW_END=switch_target_l_loop ;;
    gnr)   ISO=GunsNRoses-v03.03; GM=AFDMode; GM_RE='\\S+'; SW=switch_target_jam; SW_END=switch_target_coma ;;   # GM_RE: its global or class name
    *) echo "TITLE is wonka or gnr"; exit 2 ;;
esac
export PAD_HIDDEN=1 PAD_AUDIO=0 PAD_LABEL=PAD-2042 JJP_ISO=${JJP_ISO:-/mnt/d/Pinball/images/JJP/$ISO.iso}
export JJP_MODS_SO=${JJP_MODS_SO:-/var/tmp/pad2042/$TITLE/jjpmodes.so}
# the modes and steps for this title: Wonka's, with its mode and switches swapped in
W=/var/tmp/pad2042/$TITLE; rm -rf "$W/modes"; mkdir -p "$W/modes"
cp "$HERE/modes/1_place.mode" "$HERE/modes/place.blocks.json" "$HERE/modes/place.cpp" "$W/modes/"
# place.cpp is the Modes tab's C++ of place.blocks.json (a test keeps them the same)
sed -i "s/cl_mode/$GM/g" "$W/modes/place.blocks.json" "$W/modes/place.cpp"
if [ "$TITLE" = wonka ]; then cp "$HERE/modes/title.cfg" "$W/modes/"
else printf 'game = GunsNRoses\ningame_state = 5\n' > "$W/modes/title.cfg"
     # GNR's ball saver puts the first drains back: ours runs 15 s (the rig drains an untouched ball at 20 s) and its ball saver puts drains back, so the 4th ball ends by tilt
     sed -i "s/^seconds = 6$/seconds = 15/" "$W/modes/1_place.mode"; fi
sed -e "s/cl_mode/$GM_RE/g" -e "s/switch_target_bank_1/$SW/g" -e "s/switch_target_l_loop/$SW_END/g" "$HERE/steps.txt" > "$W/steps.txt"
[ "$TITLE" = gnr ] && sed -i "s/^drain$/press dswitch_plumb_tilt\nsleep 1\npress dswitch_plumb_tilt\nsleep 1\npress dswitch_plumb_tilt\nsleep 1\ndrain/" "$W/steps.txt"
export JJP_MODS_DIR=$W/modes
bash "$EMU/jjplock.sh" take PAD-2042 "PAD-2042 place proof" || exit 75
# the runtime, built against the image's glibc whenever jjpmodes.c is newer than it; the mode's own C++
if [ ! -f "$JJP_MODS_SO" ] || [ "$EMU/jjpmodes.c" -nt "$JJP_MODS_SO" ]; then
    bash "$EMU/mount.sh" "$JJP_ISO" && bash "$EMU/jail.sh" && bash "$EMU/buildmods.sh" || exit 2
fi
python3 "$EMU/mkjjpmodes.py" code --modes "$W/modes" --all || exit 2
# the game's mode on a switch; another ends it
export JJP_MODS_TEST_GAMEMODE=$GM JJP_MODS_TEST_SWITCH=$SW JJP_MODS_TEST_END_SWITCH=$SW_END
bash "$EMU/watch.sh" || exit 3
export JJP_DISPLAY=${JJP_NESTED:-:1}        # grab.sh: the hidden run's own screen (display.sh)
python3 "$EMU/jjpdrive.py" "$W/steps.txt"
rc=$?
LOG=/var/tmp/jjp_run/jjpe/temp/jjpmodes.log
[ -f "$LOG" ] && cp -f "$LOG" "$HERE/jjpmodes_$TITLE.log"
bash "$EMU/killgame.sh" >/dev/null 2>&1      # the rig cleaned up as it goes
exit $rc
