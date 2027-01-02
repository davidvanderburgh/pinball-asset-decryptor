#!/bin/bash
# PAD-2836: attract items with a sound of their own on a JJP title, hidden and muted (the sound is captured to a
# file, never played).  Run as root in Ubuntu, after proof_pad2836_media.py made the folder:
#   bash proof_pad2836_jjp.sh <modes dir> <out dir> [/mnt/d/Pinball/images/JJP/<Title>.iso]
# Boot "silent": the same folder with every sound= taken out (what main does).  Boot "sound": a whole round, then a
# flipper press, a coin and a game start, each while an item with a sound is up.
set -u
MODES=$1; OUT=$2; ISO=${3:-/mnt/d/Pinball/images/JJP/Godfather-v02.03.iso}
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2836 "attract sounds on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
export PAD_LABEL=PAD-2836 PAD_HIDDEN=1 PAD_AUDIO=0 JJP_ISO=$ISO JJP_AUDIO_CAPTURE=/jjpe/temp/pad_audio.wav
unset JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')
LOG=$JAIL/jjpe/temp/jjpmodes.log
done_() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; bash "$T/jjplock.sh" release PAD-2836; }
trap done_ EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
grep -i "warning" "$OUT/build.log" | head
export JJP_MODS_SO="$OUT/jjpmodes.so"
rm -rf "$OUT/modes_silent"; cp -r "$MODES" "$OUT/modes_silent"
sed -i 's/ sound=[^ ]*//' "$OUT/modes_silent/title.cfg"
run() {     # run <name> <modes dir> <steps file>
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; sleep 2
    export JJP_MODS_DIR=$2 JJP_AUDIO_KEEP=$OUT/snd_$1
    rm -f "$OUT"/snd_$1.*
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch_$1.log" 2>&1
    hostname Eagle
    local pid=
    for _ in $(seq 1 120); do
        pid=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$pid" ] && break; sleep 2
    done
    if [ -z "$pid" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2>/dev/null; then
        say "NO GAME ($1)"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; tail -n 4 "$OUT/watch_$1.log"; exit 2
    fi
    say "booted ($1), game pid $pid"
    (cd "$T" && python3 jjpdrive.py "$3") > "$OUT/drive_$1.log" 2>&1; say "drive $1 rc=$?"
    cp -f "$LOG" "$OUT/jjpmodes_$1.log"
    grep "attract item\|game sounds:\|title.cfg: own sound" "$LOG" | cut -c1-170 | sed 's/^/    /' | head -90
}
COIN=${COIN:-dswitch_coin_1}; FLIP=${FLIP:-dswitch_l_flipper_lo}
cat > "$OUT/steps_silent.txt" <<S
wait game state 2 -> 4 300
wait attract item 5 down 180
shot $OUT/silent_attract.png
mark
waitnew attract item 1 up 60
sleep 4
press $COIN
sleep 3
press dswitch_start
sleep 12
S
cat > "$OUT/steps_sound.txt" <<S
wait game state 2 -> 4 300
wait attract item 1 sound: .* plays 300
sleep 3
shot $OUT/sound_item1.png
wait attract item 5 down 180
mark
waitnew attract item 1 sound: .* plays 90
sleep 4
note FLIPPER
press $FLIP
sleep 2
mark
waitnew attract item 1 sound: .* plays 60
sleep 4
note COIN
press $COIN
sleep 5
note START
press dswitch_start
sleep 25
S
[ -n "${ONLY_SOUND:-}" ] || run silent "$OUT/modes_silent" "$OUT/steps_silent.txt"
run sound "$MODES" "$OUT/steps_sound.txt"
say "PROOF DONE"
