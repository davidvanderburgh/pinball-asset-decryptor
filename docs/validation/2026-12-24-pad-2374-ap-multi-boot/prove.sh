#!/bin/bash
# PAD-2374 proof: two versions of Legends of Valhalla on one American Pinball machine.  The real games, on the rig's
# board and hidden display, muted; started by the machine's own game loop and X start file, installed by its own unpack
# helper (all three from the os_files folder of American's update).    (root, WSL PAD-Runtime)
#   bash prove.sh <machine files> <multi .pkg> <American's plain .pkg> <out folder>
# Stood in for: standin/ (X server, sudo, the name python2, the P-ROC button reader, PyCrypto).  /game is a folder of
# its own on this disk, in a private mount view.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
if [ "${PROOF_NS:-}" != 1 ]; then PROOF_NS=1 exec unshare -m --propagation private bash "$HERE/prove.sh" "$@"; fi
OS=$1; MULTI=$2; PLAIN=$3; OUT=$4
export STANDIN=$HERE/standin PAD_TOOLS=$(cd "$HERE/../../../tools" && pwd)
M=/var/tmp/pad2374/machine
rm -rf "${M:?}"; mkdir -p $M/game/{tmp,local_config,images} $M/rig $M/bin $M/xinit $OUT
export AP_RIG=$M/rig DISPLAY=:169 HOME=$M/rig LANG=C.UTF-8 AP_LOG=$M/rig/rig.log AP_FIFO=$M/rig/input AP_PIDFILE=$M/rig/game.pid
export SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=/dev/null SDL_DISKAUDIODELAY=0 PYSDL2_DLL_PATH=/var/tmp/pad_ap/py27/lib
export PYTHONPATH=$PAD_TOOLS/ap_emu/py:/game/legends PADSELECT_PROCSW="bash $STANDIN/buttons" PADSELECT_AUDIO_PLAYER=none
mkfifo $AP_RIG/input $AP_RIG/btn
for f in startx sudo python2; do tr -d '\r' < $STANDIN/$f > $M/bin/$f; done
for f in gamelauncher pkgprocess; do tr -d '\r' < $OS/os_files_pi__usr__bin__$f > $M/bin/$f; done
tr -d '\r' < $OS/os_files_pi__etc__X11__xinit__xinitrc > $M/xinit/xinitrc
chmod 755 $M/bin/*; export PATH=$M/bin:$PATH
mkdir -p /game /etc/X11/xinit
mount --bind $M/game /game; mount --bind $M/xinit /etc/X11/xinit
L=/game/legends; PASS=0; FAIL=0
say() { echo "$*" | tee -a $OUT/results.txt; }
ok() { if [ "$2" = "$3" ]; then PASS=$((PASS+1)); say "ok    $1"; else FAIL=$((FAIL+1)); say "FAIL  $1: got '$2', wanted '$3'"; fi; }
: > $OUT/results.txt
codeupdate() {   # the machine's codeupdate, its steps in its order, without its screen
    mkdir -p $L /game/tmp; rm -rf /game/legends/* /game/tmp/*
    cp "$1" /game/tmp/lov-gamecode.pkg
    ( cd /game; python2 $M/bin/pkgprocess /game/tmp/lov-gamecode.pkg ) > $OUT/pkgprocess.txt 2>&1
    mv -f /game/tmp/extracted/* $L; rm -rf $L/local_config; ln -s /game/local_config $L/local_config
    rm -rf $L/config.yaml; ln -s /game/local_config/config.yaml $L/config.yaml; rm -rf /game/tmp/*
}
power_on() { : > $AP_LOG; rm -f $AP_PIDFILE; setsid $M/bin/gamelauncher </dev/null >/dev/null 2>&1 & LOOP=$!; disown; }
stop_game() { kill -9 $(cat $AP_PIDFILE) 2>/dev/null; sleep 1; }
power_off() { kill -9 -- -$LOOP 2>/dev/null; stop_game; pkill -9 -f "$M/bin/startx"; pkill -xf "Xvfb -nolisten tcp $DISPLAY .*"; pkill -9 -f "$STANDIN/buttons"; pkill -9 -f 'pad/boot/(dpselect|padselect)'; sleep 1; }
menu_up() { for _ in $(seq 1 400); do pgrep -f 'pad/boot/dpselect' >/dev/null && { sleep 1.5; return; }; sleep 0.1; done; say "no menu"; }
game_up() { for _ in $(seq 1 1800); do grep -q '^[0-9:]* run_loop' $AP_LOG && { sleep 3; return; }; sleep 0.1; done; say "no game: $(tail -3 /game/log.txt)"; }
press() { local v; for v in 1 0; do timeout 1 bash -c "echo '$1 $v' > $AP_RIG/btn"; sleep 0.2; done; }   # the menu may be gone before the release
sw() { timeout 5 bash -c "echo '$1' > $AP_FIFO"; }
running() {   # which version the game's own process sees in /game/legends: the version whose package its files match
    local r=/proc/$(cat $AP_PIDFILE)/root$L
    [ "$(sha1sum < $r/$DIFFERS)" = "$SUM_NEW" ] && { echo $V; return; }
    [ "$(sha1sum < $r/$DIFFERS)" = "$SUM_OLD" ] && echo stock
}
games() { sed -n "s/^  Games Started: //p" $1/game_user_data.yaml; }
shot() { ffmpeg -loglevel error -y -f x11grab -video_size 1366x768 -i $DISPLAY+0,0 -frames:v 1 $OUT/$1.png; }
trap power_off EXIT
. "$HERE/steps.sh"
say "$PASS ok, $FAIL failed"
[ $FAIL = 0 ]
