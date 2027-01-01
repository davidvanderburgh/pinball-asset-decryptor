#!/bin/bash
# run_game.sh [<build>] [--visible] [--audio] - start Tales of the Arabian Nights on this PC, under qemu-aarch64, on
# the rig's stand-in machine (totan_shim.c).  <build> is a folder prepare.sh made (a name under $PED_CACHE or a path;
# default: the newest there).  Run as root; the game runs as $PED_USER.  Returns once the game is in attract mode (or
# died).
#
# Hidden and silent unless asked: the game draws into a file ($PED_RIG/fb, shot.sh makes a picture of it).  --visible
# opens a window on that file (cgcview.py; PAD_HIDDEN=1 wins), --audio plays the game's sound through a pipe
# (cgc_emu/sound.sh; rigboard.sh keeps a hidden run silent), PAD_AUDIO_CTL=<json> is its Volume / Mute.
# PED_AUDIO_FILE=<path> writes the sound to that file instead (raw s16 stereo, still muted): proofs of what it plays.
#
# The program looks for things at fixed places (/etc/BAZAAAR/version.json, /dev/dri/card*, its own folder), so it gets a
# root folder of its own, $PED_RIG/root, in a mount and network namespace of its own: nothing on this Linux is
# touched, and nothing goes out.  Its folder there, /home/pi/pp, is $PED_NV, which is kept: PED_FRESH=1 starts over.
# On blank memory the game opens in its service menu, as a new machine does; this script leaves it with Escape.
# PAD_MODS=<folder>: its `pp` is played instead of the build's (Try it).
set -u
. "$(dirname "$0")/pedpath.sh"
# PAD_SAVES=1: a run that can be saved, in a container of its own (PAD-2523)
box_wanted && exec bash "$PED_TOOLS/../xbox_emu/box.sh" pedretti run_game.sh "$@"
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
[ -z "$BUILD" ] && BUILD=$(ls -1td "$PED_CACHE"/*/ 2>/dev/null | grep -v '~project' | head -1)
case "$BUILD" in /*) ;; "") ;; *) BUILD=$PED_CACHE/$BUILD ;; esac
BUILD=${BUILD%/}
[ -n "$BUILD" ] && [ -f "$BUILD/.complete" ] ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.sh)" >&2; exit 2; }
[ -f "$PED_LIBS/totan_shim.so" ] || { echo "run_game.sh: no totan_shim.so (build_rig.py)" >&2; exit 2; }
[ -n "$PED_QEMU" ] || { echo "run_game.sh: no qemu-aarch64-static" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $PED_USER itself)" >&2; exit 2; }
[ -n "$PED_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }
NAME=${PAD_TITLE:-$PED_TITLE}

bash "$PED_TOOLS/killgame.sh" >/dev/null 2>&1

# ---- the game's folder: what it keeps stays, what the update brings is laid in again
[ "${PED_FRESH:-0}" = 1 ] && rm -rf "$PED_NV"
mkdir -p "$PED_NV"
rm -rf "$PED_NV/pp" "$PED_NV/andata"
cp -al "$BUILD/update/andata" "$PED_NV/andata" || exit 1
MODS=
if [ -n "${PAD_MODS:-}" ] && [ -f "$PAD_MODS/pp" ]; then
    cp "$PAD_MODS/pp" "$PED_NV/pp" && MODS=1
else
    cp -al "$BUILD/update/pp" "$PED_NV/pp"
fi
chmod 755 "$PED_NV/pp" 2>/dev/null

# ---- its root folder
rm -rf --one-file-system "$PED_RIG"
R=$PED_RIG/root
mkdir -p "$R"/{dev/dri,dev/shm,proc,tmp,lib,usr/bin,etc/BAZAAAR,home/pi/pp,mnt,pad}
cp "$PED_LIBS"/sys/*.so.* "$PED_LIBS/totan_shim.so" "$R/lib/"
# the game's clock, which Rewind takes back with it
rig_clock "$PED_RIG" ../pedretti_emu/prebuilt/padspeed.so && mv "$PED_RIG/padspeed.so" "$R/lib/" || exit 1
# one library under four names: the program asks for each, and gets the same one
for l in libSDL2-2.0.so.0 libdrm.so.2 libqrencode.so.4 libscorbit_sdk.so.2; do ln -s totan_shim.so "$R/lib/$l"; done
cp "$PED_QEMU" "$R/usr/bin/qemu-aarch64-static"
cp "$BUILD/update/version.json" "$R/etc/BAZAAAR/"
for n in null zero random urandom; do : > "$R/dev/$n"; done
for c in 0 1; do ln -s /pad/fb "$R/dev/dri/card$c"; done
: > "$PED_RIG/fb"; : > "$PED_RIG/events"
mkfifo "$PED_RIG/ctl"
echo "$BUILD" > "$PED_RIG/build"
echo TOTAN > "$PED_RIG/title"
echo "$MODS" > "$PED_RIG/mods"
cp "$BUILD/names.json" "$PED_RIG/names.json"
touch "$BUILD/.used"
python3 "$PED_TOOLS/../cgc_emu/cgcswitches.py" --rig pedretti "$PED_RIG" || echo "run_game.sh: no switch table" >&2
SOUND=
if [ "$AUDIO" = 1 ]; then
    mkfifo "$PED_RIG/audio.fifo"
    SOUND=/pad/audio.fifo
elif [ -n "${PAD_BOX:-}" ]; then         # a run that can be saved: into the box's pipe (PAD-2523)
    : > "$PED_RIG/audio.fifo"
    SOUND=/pad/audio.fifo
elif [ -n "${PED_AUDIO_FILE:-}" ]; then
    : > "$PED_RIG/audio.raw"
    ln -sf "$PED_RIG/audio.raw" "$PED_AUDIO_FILE"
    SOUND=/pad/audio.raw
fi
# PAD-2754: what the game plays, for the app's Sound and video log (totan_shim.c, heard())
. "$PED_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$PED_RIG"
chown -R "$PED_USER": "$PED_NV" "$PED_RIG" 2>/dev/null
chmod 1777 "$R/tmp" "$R/mnt" "$R/dev/shm"

if [ "$AUDIO" = 1 ]; then               # the relay first: the game's sound is thrown away until a reader is there
    PED_MARK=$PED_RIG setsid -f bash "$PED_TOOLS/../cgc_emu/sound.sh" "$PED_RIG/audio.fifo" "$PED_RIG" \
        "$NAME" "${PAD_AUDIO_CTL:-}" < /dev/null > "$PED_RIG/audio.log" 2>&1
    for _ in $(seq 1 50); do grep -q ' fifo ' "$PED_RIG/audio.log" && break; sleep 0.1; done
fi

# ---- the game.  Detached whole (setsid -f, stdin closed), so it outlives the wsl.exe that started this.
cat > "$PED_RIG/ns.sh" <<EOF
R=$R
for n in null zero random urandom; do mount --bind /dev/\$n \$R/dev/\$n || exit 1; done
mount --bind $PED_NV \$R/home/pi/pp || exit 1
mount --bind $PED_RIG \$R/pad || exit 1
${PAD_BOX:+mount --bind "$PAD_BOX/audio.fifo" \$R/pad/audio.fifo || exit 1}
mount -t proc proc \$R/proc || exit 1
${PAD_BOX:+exec }python3 "$PED_TOOLS/jail.py" \$R $(id -u "$PED_USER") $(id -g "$PED_USER") $PED_RIG "$SOUND" ${PLAYLOG_ENV:+/pad/played.jsonl}
EOF
# process numbers of its own too: Rewind gives a thread that has ended since its number back
NS="unshare -m -n -p --fork --propagation private"
[ -z "${PAD_BOX:-}" ] || NS=        # its container is namespace enough
setsid -f $NS bash "$PED_RIG/ns.sh" < /dev/null > "$PED_RIG/game.out" 2>&1
for _ in $(seq 1 50); do
    p=$(ped_find_game)
    [ -n "$p" ] && { echo "$p" > "$PED_RIG/game.pid"; break; }
    sleep 0.1
done
fail() { echo "run_game.sh: $1:" >&2; tail -n 20 "$PED_RIG/shim.log" "$PED_RIG/game.out" >&2 2>/dev/null; exit 1; }
ped_game_alive || fail "the game did not start"
[ "$VISIBLE" = 1 ] && DISPLAY=${PED_DISPLAY:-:0} PED_MARK=$PED_RIG setsid -f \
    python3 -u "$PED_TOOLS/../cgc_emu/cgcview.py" --rig pedretti --slot "$PED_SLOT" --title "$NAME" \
    < /dev/null > "$PED_RIG/view.log" 2>&1

# ---- up to attract mode
tap() { echo "sys 0 $1 1" > "$PED_RIG/ctl"; sleep 0.15; echo "sys 0 $1 0" > "$PED_RIG/ctl"; }
for _ in $(seq 1 300); do
    [ -s "$PED_RIG/state" ] && break
    ped_game_alive || fail "the game stopped while it started"
    sleep 0.1
done
[ -s "$PED_RIG/state" ] || fail "the game's loop did not start"
up=0
for i in $(seq 1 100); do
    ped_attract && { up=1; break; }
    ped_game_alive || break
    sleep 0.5
    # blank memory: the game sits in its service menu until Escape
    if [ "$i" -gt 5 ] && [ $((i % 4)) = 2 ]; then
        echo "in the service menu: Escape" >> "$PED_RIG/shim.log"
        tap 4
    fi
done
[ $up = 1 ] || fail "the game did not reach attract mode"
sleep 2                         # it takes no Start in the first moment of its attract mode
[ -n "${PAD_BOX:-}" ] || ped_rewind_on          # (a box has its own: xbox_emu/box.sh)
echo "Ready: $(basename "$BUILD"), slot $PED_SLOT"
rigboard_post pedretti "$PED_SLOT" "$(ped_game_pid)" "$(basename "$BUILD")" "$NAME" "$VISIBLE" "$AUDIO"
