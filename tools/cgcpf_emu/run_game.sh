#!/bin/bash
# run_game.sh [<build>] [--visible] [--audio] - start CGC's Pulp Fiction on this PC, on the rig's
# emulated BeagleBone I/O (pfshim.so), and return once it is in attract mode.
#
# <build> is a folder prepare.py made (a name under $CGCPF_CACHE or a path;
# default: the newest there).  Run as root; the game runs as the machine's user (uid 1000).
# Hidden and silent unless asked: the game's only picture is its HDMI output
# (the machine's service monitor), kept in a file (shot.sh); SDL plays sound
# into the dummy driver.  --visible opens a window on that file
# (../cgc_emu/cgcview.py; PAD_HIDDEN=1 wins), --audio plays the mix through a
# pipe (../cgc_emu/sound.sh; rigboard.sh keeps a hidden run silent),
# PAD_AUDIO_CTL=<json> its Volume / Mute.
#
# The machine's own Ubuntu 12.10 (the carved rootfs.img, read-only) is the
# game's root, under an overlay whose upper layer is this run's; its /tmp is
# $CGCPF_RIG/tmp, where the game writes z4.log (ours to read).  qemu-arm runs it (the
# kernel's binfmt entry); LD_PRELOAD=pfshim.so stands in for the display,
# the PRU and its playfield board, the FRAM, the cabinet's GPIO bus and
# /dev/mem.  pfball.py moves the balls.  The game's argument is its log
# level: CGCPF_LOGLEVEL (default 5, every proc and ball move in z4.log).
# Switches: sw.py.  Picture: shot.sh.  Stop: killgame.sh.
# CGCPF_SEED=<dir>: its files go into the overlay's upper layer, at the same
# paths in the machine's root (a rebuilt sound bank at home/ubuntu/pin/data/),
# so the game runs them over the stock image without a new cache.
# CGCPF_AUDIO_FILE=<path>: SDL's disk driver writes the game's sound mix there
# (raw s16 stereo at the game's rate) instead of the dummy driver.  Still
# muted: no speaker is ever opened.
# PAD_MODS=<folder>: its *.so load beside the shim, as the machine's startup.sh loads a card's
# own pad_mods/cgc_feed.so (PAD-2383); PAD_FEED_DIR=<folder> holds that library's scorefeed.cfg.
# The game then keeps this PC's network, or the score feed could reach nothing.
set -u
. "$(dirname "$0")/cgcpfpath.sh"
BUILD= VISIBLE=0 AUDIO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --visible) VISIBLE=1 ;;
        --audio) AUDIO=1 ;;
        -*) echo "run_game.sh: unknown option $1" >&2; exit 2 ;;
        *) BUILD=$1 ;;
    esac
    shift
done
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")
CGC=$CGCPF_TOOLS/../cgc_emu
TITLE=${PAD_TITLE:-Pulp Fiction (CGC)}
[ -z "$BUILD" ] && BUILD=$(ls -1td "$CGCPF_CACHE"/*/ 2>/dev/null | head -1)
case "$BUILD" in /*) ;; "") ;; *) BUILD=$CGCPF_CACHE/$BUILD ;; esac
BUILD=${BUILD%/}
[ -n "$BUILD" ] && [ -f "$BUILD/.ready" ] && [ -f "$BUILD/rootfs.img" ] ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.py)" >&2; exit 2; }
[ -f "$CGCPF_SHIM" ] || { echo "run_game.sh: no $CGCPF_SHIM (build.sh)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to the machine's user itself)" >&2; exit 2; }
# 32-bit ARM programs run through the kernel's binfmt table, which every WSL
# restart empties: the shared script puts the entry back (never over one that
# is there).
PAD_RIG="$CGCPF_TOOLS/../spike2_emu" bash "$CGCPF_TOOLS/../spike2_emu/docker/binfmt.sh" ||
    { echo "run_game.sh: this Linux cannot run 32-bit ARM programs (qemu-user-static)" >&2; exit 2; }
NAME=$(basename "$BUILD")
# the settings belong to the game, not to one build of its card: the name
# without prepare.py's key
NVNAME=$(sed -E 's/-[0-9a-f]{8}$//' <<< "$NAME")
# The machine's own account: ubuntu, uid 1000, gid 1001, the owner of
# /home/ubuntu/pin (mode 770) in the image.
UID_=1000; GID_=1001

bash "$CGCPF_TOOLS/killgame.sh" >/dev/null 2>&1

rm -rf "$CGCPF_RIG"
mkdir -p "$CGCPF_RIG"/{upper,work,root,io,lower,tmp}
[ -n "${CGCPF_SEED:-}" ] && cp -a "$CGCPF_SEED"/. "$CGCPF_RIG/upper/"
NV=$CGCPF_ROOT/nv$CGCPF_SLOT/$NVNAME
[ "${CGCPF_FRESH:-0}" = 1 ] && rm -rf "$NV"
mkdir -p "$NV"
cp "$CGCPF_SHIM" "$CGCPF_RIG/io/pfshim.so"
rig_clock "$CGCPF_RIG" padspeed_arm.so || exit 1    # the game's clock, which Rewind takes back with it
python3 "$CGCPF_TOOLS/sw.py" home               # balls home, the coin door shut
python3 "$CGC/cgcswitches.py" --rig cgcpf "$CGCPF_RIG" || echo "run_game.sh: no switch table" >&2
[ "$AUDIO" = 1 ] && mkfifo "$CGCPF_RIG/io/audio.fifo"
MODS= HOUSE= NONET=-n                              # $OWN in ENVS is ns.sh's: the card's own custom modes
for f in "${PAD_MODS:-/nonexistent}"/*.so; do
    [ -f "$f" ] && cp "$f" "$CGCPF_RIG/io/" || continue
    # the house rules' library (PAD-2815) works where the game sleeps, and padspeed.so answers a sleep itself
    [ "${f##*/}" = cgc_house.so ] && HOUSE=/pfrig/io/cgc_house.so: || MODS="$MODS:/pfrig/io/$(basename "$f")"
done
[ -f "${PAD_FEED_DIR:-/nonexistent}/scorefeed.cfg" ] && cp "$PAD_FEED_DIR/scorefeed.cfg" "$CGCPF_RIG/io/" && NONET=
# PAD-2616: the app's drawn room follows a run that has PAD's code
# (modes, or PAD_ROOM=1: the room's own Start); the feed's library says the moments, with the network still shut.
[ -f "$CGCPF_TOOLS/../spike2_emu/rig_room.sh" ] && . "$CGCPF_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$CGCPF_RIG"
if [ "${PAD_ROOM:-0}" = 1 ] || [ -n "$MODS" ]; then
    [ -f "$CGCPF_RIG/io/cgc_feed.so" ] || { cp "$CGC/cgc_feed.so" "$CGCPF_RIG/io/" && MODS="$MODS:/pfrig/io/cgc_feed.so"; }
    room_stage "$CGCPF_RIG" "$CGCPF_RIG/io" "$CGCPF_RIG/io/feed.log"
fi
# PAD-2754: what the game plays, for the app's Sound and video log
. "$CGCPF_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$CGCPF_RIG"
if [ -n "$PLAYLOG_ENV" ]; then
    PLAYLOG_ENV="PAD_PLAYLOG_FILE=/pfrig/played.jsonl"
    cp "$CGC/cgc_playlog.so" "$CGCPF_RIG/io/" && MODS="$MODS:/pfrig/io/cgc_playlog.so"
fi
chown -R "$UID_:$GID_" "$CGCPF_RIG/io" "$CGCPF_RIG/tmp" "$NV"
echo "$BUILD" > "$CGCPF_RIG/build"

ENVS="PATH=/usr/bin:/bin HOME=/home/ubuntu PF_RIG=/pfrig/io PF_NV=/pfnv PF_MODES=${CGCPF_MODES:-} \
PF_SHIMLOG=/pfrig/io/shim.log PAD_SPEED=/pfrig/padspeed LD_PRELOAD=${HOUSE}/pfrig/padspeed.so:/pfrig/io/pfshim.so\$OWN$MODS PAD_FEED_DIR=/pfrig/io PAD_FEED_LOG=/pfrig/io/feed.log \
SDL_AUDIODRIVER=dummy SDL_VIDEODRIVER=dummy PAD_HOUSE_DIR=/pfrig/io CGCPF_MARK=$CGCPF_RIG $PLAYLOG_ENV"
# The disk driver writes inside the chroot: the io folder is /pfrig/io there.
if [ "$AUDIO" = 1 ]; then
    # the pipe paces the game (no delay of SDL's own): its reader comes first
    ENVS="${ENVS/SDL_AUDIODRIVER=dummy/SDL_AUDIODRIVER=disk} SDL_DISKAUDIOFILE=/pfrig/io/audio.fifo SDL_DISKAUDIODELAY=0"
    CGCPF_MARK=$CGCPF_RIG setsid -f bash "$CGC/../cgc_emu/sound.sh" "$CGCPF_RIG/io/audio.fifo" "$CGCPF_RIG" \
        "$TITLE" "${PAD_AUDIO_CTL:-}" < /dev/null > "$CGCPF_RIG/audio.log" 2>&1
    for _ in $(seq 1 50); do grep -q ' fifo ' "$CGCPF_RIG/audio.log" && break; sleep 0.1; done
elif [ -n "${CGCPF_AUDIO_FILE:-}" ]; then
    ENVS="${ENVS/SDL_AUDIODRIVER=dummy/SDL_AUDIODRIVER=disk} SDL_DISKAUDIOFILE=/pfrig/io/audio.raw"
fi
R=$CGCPF_RIG/root
# ns.sh: the private mounts, then the game.  It records itself for
# killgame.sh.  The loop mount lives in this namespace only and goes (with
# its loop device) when the namespace does.
cat > "$CGCPF_RIG/ns.sh" <<EOF
echo \$\$ > $CGCPF_RIG/ns.pid
set -e
mount -o loop,ro "$BUILD/rootfs.img" $CGCPF_RIG/lower
mount -t overlay overlay -o lowerdir=$CGCPF_RIG/lower,upperdir=$CGCPF_RIG/upper,workdir=$CGCPF_RIG/work $R
mount -t tmpfs -o mode=755 tmpfs $R/dev
for d in null:1:3 zero:1:5 random:1:8 urandom:1:9 tty:5:0; do
    IFS=: read -r n a b <<< "\$d"; mknod -m 666 $R/dev/\$n c \$a \$b
done
mkdir -p $R/dev/shm $R/pfrig $R/pfnv
mount -t tmpfs tmpfs $R/dev/shm
mount -t proc proc $R/proc
mount --bind $CGCPF_RIG $R/pfrig
mount --bind $NV $R/pfnv
# the game's logs (z4.log, score.log): the image's /tmp holds the machine's
# last ones, root's, which the game could not reopen
mount --bind $CGCPF_RIG/tmp $R/tmp
# This runs pin itself, not the machine's startup.sh: a card written with custom modes has their line in there.
# Modes given to the rig (Try it) go in their place.
OWN=
[ -f $R/home/ubuntu/pin/pad_rules.so ] && [ ! -f $CGCPF_RIG/io/pad_rules.so ] \
    && grep -q '^\[.*export LD_PRELOAD=.*/pad_rules\.so' $R/home/ubuntu/startup.sh && OWN=:/home/ubuntu/pin/pad_rules.so
set +e
cd /
chroot --userspec=$UID_:$GID_ $R /usr/bin/env -i $ENVS /bin/sh -c \
    'cd /home/ubuntu/pin && exec ./pin ${CGCPF_LOGLEVEL:-5}' > $CGCPF_RIG/pin.out 2>&1
EOF
# Detached whole (setsid -f, stdin closed): a child of the wsl.exe that
# started this dies with it (tools/bof_emu learned it).  A private mount,
# pid, network, UTS and IPC namespace: the game sees no network (it only
# shows its IP) and cannot touch this PC's processes.
setsid -f env CGCPF_MARK="$CGCPF_RIG" unshare -m $NONET -u -i -p --fork --propagation private \
    bash "$CGCPF_RIG/ns.sh" < /dev/null > "$CGCPF_RIG/ns.out" 2>&1
setsid -f env CGCPF_MARK="$CGCPF_RIG" python3 -u "$CGCPF_TOOLS/pfball.py" \
    < /dev/null > "$CGCPF_RIG/ball.log" 2>&1

for _ in $(seq 1 100); do
    p=$(cgcpf_find_game) && { echo "$p" > "$CGCPF_RIG/game.pid"; break; }
    sleep 0.1
done
cgcpf_game_alive || { echo "run_game.sh: the game did not start:" >&2
    cat "$CGCPF_RIG/ns.out" "$CGCPF_RIG/pin.out" >&2 2>/dev/null; exit 1; }
[ "$VISIBLE" = 1 ] && DISPLAY=${CGC_DISPLAY:-:0} CGCPF_MARK=$CGCPF_RIG setsid -f \
    python3 -u "$CGC/cgcview.py" --rig cgcpf --slot "$CGCPF_SLOT" --title "$TITLE" \
    < /dev/null > "$CGCPF_RIG/view.log" 2>&1

# Up = the game loop runs and its state word says attract.  The first boot
# of a build reads ~600 MB of sound banks (a couple of minutes from C:).
LOG=$(cgcpf_log)
for i in $(seq 1 ${CGCPF_BOOT_S:-600}); do
    if grep -q "Starting pin_gameloop" "$LOG" 2>/dev/null && [ "$(cgcpf_state)" = 1 ]; then
        echo "Ready: $NAME, slot $CGCPF_SLOT (attract)"
        [ -n "${CGCPF_AUDIO_FILE:-}" ] && ln -sf "$CGCPF_RIG/io/audio.raw" "$CGCPF_AUDIO_FILE"
        cgcpf_rewind_on
        rigboard_post cgcpf "$CGCPF_SLOT" "$(cgcpf_game_pid)" "$NAME" "$TITLE" "$VISIBLE" "$AUDIO"
        exit 0
    fi
    cgcpf_game_alive || break
    sleep 1
done
echo "run_game.sh: the game did not reach attract:" >&2
tail -20 "$LOG" "$CGCPF_RIG/pin.out" "$CGCPF_RIG/ns.out" "$CGCPF_RIG/io/shim.log" >&2 2>/dev/null
exit 1
