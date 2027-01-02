#!/bin/bash
# run_game.sh [<build>] [--visible] [--audio] - start a Chicago Gaming WPC remake on this PC, under
# qemu-arm, on the rig's emulated hardware (cgcshim.so).  <build> is a
# folder prepare.sh made (a name under $CGC_CACHE or a path; default: the
# newest there).  Run as root; the game runs as $CGC_USER.  Returns once the
# game reached attract mode (or died).
#
# Hidden and silent unless asked: the game draws into a file ($CGC_RIG/fb,
# shot.sh makes a picture of it) and SDL's dummy audio driver takes its sound.
# --visible opens a window on that file (cgcview.py; PAD_HIDDEN=1 wins),
# --audio plays the mix through a pipe (sound.sh; rigboard.sh keeps a hidden
# run silent), PAD_AUDIO_CTL=<json> its Volume / Mute.
#
# The machine runs /home/debian/emumm/emumm from its own folder (it opens
# ../emumm/appdata/rom/... and ./cgc.so relative to it; Cactus Canyon's
# /home/debian/pin/pin, /opt/pin/pin on 1.1.7, opens ./ccdata/...).
# Here that folder is $CGC_RIG/home/emumm, the build hard-linked, with the files the game
# writes linked to this slot's kept copies in $CGC_NV (the FRAM, CGC's
# adjustments samadj.bin, the clock offset); CGC_FRESH=1 starts over.  The
# game logs to /tmp/z4.log (pin: /tmp/z5.log), so it gets a private /tmp
# ($CGC_RIG/tmp).
#
# A fresh FRAM makes the Williams ROM restore factory settings and wait for
# the operator; run_game.sh presses ENTER, then ESCAPE until attract, as an
# operator would, until a run of this slot and title has reached attract
# once ($CGC_NV/.attract).
# CGC_PRELOAD=<lib.so>[:...] goes in front of the shim, as the machine's launch.sh
# preloads a card's own mods (PAD-1676: a video mode; ramdump.so).  The build's
# own pad_mods/*.so are loaded as its launch.sh would, and PAD_MODS=<folder>
# adds that folder's *.so (Try it), in place of the card's of the same name.
# A multi-boot card (PAD-2514: pad_boot beside the game's folder) goes through its
# own start.sh, as at power-up: the menu, then the version chosen.  It is ready
# once the menu is up; the rest is then waited for in the background
# (--after-menu).  CGC_NO_MENU=1, or a Try it (PAD_MODS), plays the first version
# at once, on settings of its own.
# SAVE STATES (PAD-2502): with criu here the game runs in a root of its own
# (cgcpath.sh, cgc_root_mounts), which cgcsavestate.sh can freeze.  --load <folder>
# puts such a state back instead of booting (cgcrestorestate.sh unpacks one and
# asks for it).  PAD_WARM=1 (the app's Launch) keeps the state of the game as its
# last boot reached attract, and starts from that when the card's edits allow it
# (cgcwarm.py).  A multi-boot card, and a run with a developer's CGC_PRELOAD,
# CGC_AUDIO_FILE, CGC_STRACE or score feed, runs as it always did: no saving.
# CGC_SILENT_PIPE=1: the sound goes through the pipe as in an audible run, to a
# reader that throws it away (silence.py), so a state of a hidden run is the same.
# Switches: sw.py.  Picture: shot.sh.  Stop: killgame.sh.
set -u
. "$(dirname "$0")/cgcpath.sh"
BUILD= VISIBLE=0 AUDIO=0 AFTER_MENU=0 LOAD=
while [ $# -gt 0 ]; do
    case "$1" in
        --visible) VISIBLE=1 ;;
        --audio) AUDIO=1 ;;
        --after-menu) AFTER_MENU=1 ;;
        --load) LOAD=${2:-}; shift ;;
        -*) echo "run_game.sh: unknown option $1" >&2; exit 2 ;;
        *) BUILD=$1 ;;
    esac
    shift
done
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")
[ -z "$BUILD" ] && BUILD=$(ls -1td "$CGC_CACHE"/*/ 2>/dev/null | head -1)
case "$BUILD" in /*) ;; "") ;; *) BUILD=$CGC_CACHE/$BUILD ;; esac
BUILD=${BUILD%/}
[ -n "$BUILD" ] && [ -f "$BUILD/.complete" ] ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.sh)" >&2; exit 2; }
[ -f "$CGC_SHIM" ] || { echo "run_game.sh: no $CGC_SHIM (build.sh)" >&2; exit 2; }
[ -n "$CGC_QEMU" ] || { echo "run_game.sh: no qemu-arm-static" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $CGC_USER itself)" >&2; exit 2; }
[ -n "$CGC_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }

TITLE=$(cat "$BUILD/.pad_title")
PROG=$(cat "$BUILD/.pad_program")
case "$PROG" in emumm|pin) ;; *) echo "run_game.sh: $TITLE runs $PROG, which this rig does not drive" >&2; exit 4 ;; esac

MULTI=0
[ -f "$BUILD/pad_boot/start.sh" ] && [ "${CGC_NO_MENU:-0}" != 1 ] && [ -z "${PAD_MODS:-}" ] && MULTI=1
G=$CGC_RIG/home/$PROG
NV=$CGC_ROOT/nv$CGC_SLOT/$TITLE
[ $MULTI = 1 ] && NV=$CGC_ROOT/nv$CGC_SLOT/$(basename "$BUILD").multi
SAVE=0
[ $MULTI = 0 ] && [ -n "$CGC_CRIU" ] && [ -x /usr/bin/setpriv ] && case "$CGC_QEMU" in /usr/*) SAVE=1 ;; esac
[ -n "${CGC_PRELOAD:-}${PAD_FEED_DIR:-}${PAD_FEED_LOG:-}${CGC_AUDIO_FILE:-}" ] || [ "${CGC_STRACE:-0}" = 1 ] && SAVE=0
[ $SAVE = 0 ] && [ -n "$LOAD" ] && { echo "run_game.sh: saves are off for this run" >&2; exit 2; }
# as the game sees its own folders
[ $SAVE = 1 ] && V_BUILD=$I_BUILD V_RIG=$I_RIG V_NV=$I_NV || V_BUILD=$BUILD V_RIG=$CGC_RIG V_NV=$NV
NAME=${PAD_TITLE:-$(python3 "$CGC_TOOLS/cgctitles.py" get "$TITLE" title)}
if [ $AFTER_MENU = 0 ]; then            # ---- to the end of the launch

bash "$CGC_TOOLS/killgame.sh" >/dev/null 2>&1

rm -rf "$CGC_RIG"
mkdir -p "$CGC_RIG/home" "$CGC_RIG/tmp"
cp -al "$(realpath "$BUILD/$PROG")" "$G"
[ "${CGC_FRESH:-0}" = 1 ] && rm -rf "$NV" "$(cgc_boot_dir "$TITLE")"
mkdir -p "$NV"
keep_files() {      # <game folder> <kept folder> [<the kept folder, as the game sees it>]
    local f v=${3:-$2}
    mkdir -p "$2"
    # the custom modes' settings page writes this one, on a game that had none
    [ -f "$2/pad_settings.cfg" ] || [ -f "$1/pad_settings.cfg" ] || : > "$2/pad_settings.cfg"
    for f in samadj.bin host_clock_offset.bin pad_settings.cfg; do
        [ -f "$2/$f" ] || { [ -f "$1/$f" ] && cp "$1/$f" "$2/$f"; }
        rm -f "$1/$f"
        [ -f "$2/$f" ] && ln -s "$v/$f" "$1/$f"
    done
}
keep_files "$G" "$NV" "$V_NV"
if [ $MULTI = 1 ]; then
    B=$CGC_RIG/home/pad_boot
    cp -al "$(realpath "$BUILD/pad_boot")" "$B"
    mkdir -p "$NV/pad_boot_nv"
    rm -rf "$B/nv"                      # a built card has an empty one
    ln -s "$NV/pad_boot_nv" "$B/nv"
    for v in "$B"/*/"$PROG"; do
        [ -f "$v" ] && v=$(dirname "$v") && keep_files "$v" "$NV/$(basename "$v")"
    done
fi
# The ROM's switch / coil names and the ball model, from this checkout's
# tables (prepare.sh's copies in the build are what the card was checked with)
ROM=$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import cgctitles; print(cgctitles.find_rom(sys.argv[2]) or "")'     "$CGC_TOOLS" "$G")
python3 "$CGC_TOOLS/cgcroms.py" "$ROM" --json > "$CGC_RIG/rom_names.json" &&
    python3 "$CGC_TOOLS/cgctitles.py" rignames "$TITLE" "$CGC_RIG/rom_names.json" > "$CGC_RIG/names.json" &&
    python3 "$CGC_TOOLS/cgctitles.py" balls "$TITLE" "$CGC_RIG/rom_names.json" > "$CGC_RIG/balls" ||
    cp "$BUILD/.pad_balls" "$CGC_RIG/balls"
# CGC_BALLS=<line>: try a ball model by hand (developers), the title's ignored
[ -n "${CGC_BALLS:-}" ] && echo "$CGC_BALLS" > "$CGC_RIG/balls"
# The shim, from a path with no space in it (LD_PRELOAD splits at spaces, and
# the app may be installed in a folder that has one, PAD-313)
cp "$CGC_SHIM" "$CGC_RIG/cgcshim.so"
rig_clock "$CGC_RIG" padspeed_arm.so || exit 1      # the game's clock, which Rewind takes back with it
mkfifo "$CGC_RIG/ctl"
# The mode libraries, copied for the same reason: PAD_MODS's, then the ones the
# card's own launch.sh (Cactus Canyon: service.sh) puts in LD_PRELOAD: video
# modes from pad_mods/, custom modes from beside the program
mkdir "$CGC_RIG/mods"
for f in "${PAD_MODS:-/nonexistent}"/*.so; do [ -f "$f" ] && cp "$f" "$CGC_RIG/mods/"; done
card_mods() {       # <game folder> <where to>
    local m
    mkdir -p "$2"
    for m in $(cat "$1/launch.sh" "$1/service.sh" 2>/dev/null | grep LD_PRELOAD |
               grep -oE '(pad_mods/)?pad_[A-Za-z0-9_.-]*\.so' | sort -u); do
        [ -f "$1/$m" ] && [ ! -f "$2/${m##*/}" ] && cp "$1/$m" "$2/"
    done
}
preload_of() {      # <folder of libraries>: the LD_PRELOAD with them in front
    local f l=${CGC_PRELOAD:-}
    for f in "$1"/*.so; do [ -f "$f" ] && [ "${f##*/}" != cgc_house.so ] && l="$f${l:+:$l}"; done
    echo "$l"
}
card_mods "$G" "$CGC_RIG/mods"
# The house rules' library (PAD-2815) works where the game sleeps, and padspeed.so answers a sleep itself: it goes first
HOUSE=; [ -f "$CGC_RIG/mods/cgc_house.so" ] && HOUSE=$CGC_RIG/mods/cgc_house.so:
# PAD-2616: the app's drawn room follows a run that has PAD's code
# (its modes, its score feed, or PAD_ROOM=1: the room's own Start); the feed's library says the moments.
# Its folder is this rig's own, so the card's lights are not told what an emulator does unless PAD_FEED_DIR asks.
[ -f "$CGC_TOOLS/../spike2_emu/rig_room.sh" ] && . "$CGC_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$CGC_RIG"
ROOM_ENV=
if [ "${PAD_ROOM:-0}" = 1 ] || compgen -G "$CGC_RIG/mods/*.so" >/dev/null; then
    [ -f "$CGC_RIG/mods/cgc_feed.so" ] || cp "$CGC_TOOLS/cgc_feed.so" "$CGC_RIG/mods/"
    mkdir "$CGC_RIG/tmp/pad_room"
    ROOM_CFG=${PAD_FEED_DIR:-$G/pad_mods}/scorefeed.cfg
    [ -f "$ROOM_CFG" ] && cp "$ROOM_CFG" "$CGC_RIG/tmp/pad_room/"
    room_stage "$CGC_RIG" "$CGC_RIG/tmp/pad_room" "${PAD_FEED_LOG:-$CGC_RIG/tmp/pad-feed.log}"
    ROOM_ENV="PAD_FEED_DIR=/tmp/pad_room PAD_FEED_LOG=${PAD_FEED_LOG:-/tmp/pad-feed.log}"
fi
# PAD-2754: what the game plays, for the app's Sound and video log: one more library, on every image of the card
. "$CGC_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$CGC_RIG"
if [ -n "$PLAYLOG_ENV" ]; then
    PLAYLOG_ENV="PAD_PLAYLOG_FILE=$V_RIG/played.jsonl"
    mkdir -p "$CGC_RIG/playlog" && cp "$CGC_TOOLS/cgc_playlog.so" "$CGC_RIG/playlog/"
    CGC_PRELOAD=$CGC_RIG/playlog/cgc_playlog.so${CGC_PRELOAD:+:$CGC_PRELOAD}
fi
FIRST_PRELOAD=$(preload_of "$CGC_RIG/mods")
if [ $MULTI = 1 ]; then
    mkdir "$CGC_RIG/preload"
    echo "$FIRST_PRELOAD" > "$CGC_RIG/preload/$(cat "$B/first")"
    for v in "$B"/*/"$PROG"; do
        [ -f "$v" ] || continue
        v=$(dirname "$v"); n=$(basename "$v")
        card_mods "$v" "$CGC_RIG/mods.$n"
        preload_of "$CGC_RIG/mods.$n" > "$CGC_RIG/preload/$n"
    done
    cp "$B/pad_boot.so" "$CGC_RIG/pad_boot.so"
fi
CGC_PRELOAD=$FIRST_PRELOAD
: > "$CGC_RIG/events"
echo "$BUILD" > "$CGC_RIG/build"
echo "$TITLE" > "$CGC_RIG/title"
touch "$(realpath "$BUILD")/.used"
python3 "$CGC_TOOLS/cgcswitches.py" "$CGC_RIG" || echo "run_game.sh: no switch table" >&2
chown -R "$CGC_USER": "$CGC_RIG" "$NV"
chmod 1777 "$CGC_RIG/tmp"

# The last boot's state, or the one asked for, in place of a boot
SOUND=dummy; [ "$AUDIO" = 1 ] || [ "${CGC_SILENT_PIPE:-0}" = 1 ] && SOUND=pipe
WARM=0 WARMLOAD=0
warm_env() { env CGC_RIG="$CGC_RIG" CGC_SLOT="$CGC_SLOT" CGC_SAVES="$CGC_SAVES" CGC_QEMU="$CGC_QEMU" \
    CGC_SHIM="$CGC_SHIM" CGC_USER="$CGC_USER" "$@"; }
warm() { warm_env python3 "$CGC_TOOLS/cgcwarm.py" "$1" "$BUILD" "$TITLE" "$NV" $SOUND; }
warm_behind() { warm_env setsid -f python3 "$CGC_TOOLS/cgcwarm.py" "$1" "$BUILD" "$TITLE" "$NV" $SOUND < /dev/null > /dev/null 2>&1; }
if [ $SAVE = 1 ] && [ "${PAD_WARM:-0}" = 1 ] && [ -z "$LOAD" ] && [ -z "${PAD_MODS:-}" ] && [ -z "${CGC_BALLS:-}" ]; then
    WARM=1
    [ -f "$NV/.attract" ] && [ "${PAD_WARM_FAILED:-0}" = 0 ] && warm open &&
        WARMLOAD=1 LOAD=$CGC_RIG.load
fi
if [ -n "$LOAD" ]; then                 # the files the frozen game has open, as they were
    rm -f "$CGC_RIG/padspeed" "$CGC_RIG/padspeed.so"
    tar -C "$CGC_RIG" -xf "$LOAD/rigfiles.tar" || exit 1
    rm -f "$CGC_RIG/played.jsonl"       # that run's list; this run has its own
    if [ -n "$PLAYLOG_ENV" ]; then
        playlog_begin "$CGC_RIG"
        tar -tf "$LOAD/rigfiles.tar" playlog/cgc_playlog.so > /dev/null 2>&1 ||
            playlog_off "$CGC_RIG" "This save was made without the log. Start the game from the beginning to see what it plays."
    fi
    SOUND=$(sed -n 's/^sound //p' "$LOAD/restore.env")
    [ "$SOUND" = pipe ] && [ ! -p "$CGC_RIG/audio.fifo" ] && mkfifo "$CGC_RIG/audio.fifo"
    # The settings memory comes back too.  When the service menu was used since
    # this save was made, the last boot kept no longer fits it
    [ $WARMLOAD = 1 ] || cmp -s "$LOAD/nv/service" "$NV/service" ||
        { [ ! -e "$LOAD/nv/service" ] && [ ! -e "$NV/service" ]; } || printf x >> "$NV/service"
    [ $WARMLOAD = 1 ] || for f in fram.bin samadj.bin host_clock_offset.bin pad_settings.cfg; do
        [ -f "$LOAD/nv/$f" ] && cp "$LOAD/nv/$f" "$NV/$f"
    done
    chown -R "$CGC_USER": "$CGC_RIG" "$NV"
    [ "$SOUND" = pipe ] || AUDIO=0      # it was saved without a sound output
elif [ "$SOUND" = pipe ] && [ ! -p "$CGC_RIG/audio.fifo" ]; then
    mkfifo "$CGC_RIG/audio.fifo"; chown "$CGC_USER": "$CGC_RIG/audio.fifo"
fi

ENVS="PATH=/usr/bin:/bin HOME=$V_RIG/home USER=$CGC_USER LANG=C \
CGC_MARK=$CGC_RIG CGC_FB=$V_RIG/fb CGC_CTL=$V_RIG/ctl CGC_STATE=$V_RIG/state \
CGC_EVENTS=$V_RIG/events CGC_LOG=$V_RIG/shim.log CGC_NV=$V_NV/fram.bin \
CGC_SERVICE=$V_NV/service CGC_TRACE=${CGC_TRACE:-0} PAD_SPEED=$V_RIG/padspeed"
# CGC_AUDIO_FILE=<path>: the game's mixed sound goes to that file instead of
# nowhere (SDL's disk driver: raw PCM, still muted), for proofs of what it
# plays (PAD-2095).  CGC_STRACE=1: qemu logs the program's system calls to
# game.out (which files it opens).
if [ "$AUDIO" = 1 ]; then
    # the pipe paces the game (no delay of SDL's own): its reader comes first
    ENVS="$ENVS SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=$V_RIG/audio.fifo SDL_DISKAUDIODELAY=0"
    CGC_MARK=$CGC_RIG setsid -f bash "$CGC_TOOLS/../cgc_emu/sound.sh" "$CGC_RIG/audio.fifo" "$CGC_RIG" \
        "$NAME" "${PAD_AUDIO_CTL:-}" < /dev/null > "$CGC_RIG/audio.log" 2>&1
    for _ in $(seq 1 50); do grep -q ' fifo ' "$CGC_RIG/audio.log" && break; sleep 0.1; done
elif [ "$SOUND" = pipe ]; then          # nobody is to hear it, but the game waits for a reader
    ENVS="$ENVS SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=$V_RIG/audio.fifo SDL_DISKAUDIODELAY=0"
    CGC_MARK=$CGC_RIG setsid -f python3 "$CGC_TOOLS/silence.py" "$CGC_RIG" < /dev/null > "$CGC_RIG/audio.log" 2>&1
elif [ -n "${CGC_AUDIO_FILE:-}" ]; then
    ENVS="$ENVS SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=$CGC_AUDIO_FILE SDL_DISKAUDIODELAY=${CGC_AUDIO_DELAY:-21}"
else
    ENVS="$ENVS SDL_AUDIODRIVER=dummy"
fi
# PAD-2383: the score feed's library (cgc_feed.c) reads its settings and writes its log here
[ -n "${PAD_FEED_DIR:-}" ] && ENVS="$ENVS PAD_FEED_DIR=$PAD_FEED_DIR"
[ -n "${PAD_FEED_LOG:-}" ] && ENVS="$ENVS PAD_FEED_LOG=$PAD_FEED_LOG"
[ -n "${ROOM_ENV:-}" ] && ENVS="$ENVS $ROOM_ENV"
[ -n "$PLAYLOG_ENV" ] && ENVS="$ENVS $PLAYLOG_ENV"
# The remote buttons' library (PAD-2513, cgc_buttons.c) and the house rules' (PAD-2815, cgc_house.c) keep their files in
# this rig's folder, which the game sees as its /tmp, not in this PC's /dev
ENVS="$ENVS PAD_BUTTONS_DIR=${PAD_BUTTONS_DIR:-/tmp} PAD_HOUSE_DIR=${PAD_HOUSE_DIR:-/tmp}"
[ "${CGC_STRACE:-0}" = 1 ] && ENVS="$ENVS QEMU_STRACE=1"
# ns.sh: a private /tmp for the game's z4.log, then the game.  Detached
# whole (setsid -f, stdin closed): a child of runuser dies with the wsl.exe
# that started this (tools/bof_emu learned it).
LAUNCH="runuser -u $CGC_USER -- env -i $ENVS CGC_BALLS=\"$(cat "$CGC_RIG/balls")\""
if [ $MULTI = 1 ]; then
    # the card's own start.sh, as root (it lays the version over the game's
    # folder), with the two places it starts a program run under qemu here
    cat > "$CGC_RIG/boot.sh" <<EOF
menu_run() {
    cd $G || return
    $LAUNCH PAD_BOOT="\$PAD_BOOT" \${PAD_BOOT_FINISH:+PAD_BOOT_FINISH=1} \\
        $CGC_QEMU -L $BUILD/sysroot -E LD_PRELOAD=${HOUSE}$CGC_RIG/padspeed.so:$CGC_RIG/pad_boot.so:$CGC_RIG/cgcshim.so ./$PROG
}
play() {
    p=\$(cat "$CGC_RIG/preload/\${V:-\$FIRST}" 2>/dev/null || cat "$CGC_RIG/preload/\$FIRST")
    touch $CGC_RIG/playing
    cd $G || exit 1
    exec $LAUNCH $CGC_QEMU -L $BUILD/sysroot -E LD_PRELOAD=${HOUSE}$CGC_RIG/padspeed.so:\${p:+\$p:}$CGC_RIG/cgcshim.so ./$PROG
}
EOF
    cat > "$CGC_RIG/ns.sh" <<EOF
echo \$\$ > $CGC_RIG/ns.pid
mount --bind $CGC_RIG/tmp /tmp || exit 1
CGC_MARK=$CGC_RIG PAD_BOOT_RIG=$CGC_RIG/boot.sh exec dash $B/start.sh
EOF
elif [ $SAVE = 1 ]; then
    # the game is the first process of a namespace of its own, and nothing it
    # has open lies outside its root: what criu needs to freeze it
    { cgc_root_script "$CGC_RIG/root"
      cgc_root_mounts "$BUILD" "$NV" | while read -r in out; do
          echo "mount --bind \"$out\" .$in || exit 97"
      done
      cat <<EOF
mount -t proc proc proc || exit 97
for fd in 3 4 5 6 7 8 9 10 11 12; do eval "exec \$fd>&-"; done
pivot_root . old && cd / && umount -l /old && cd $V_RIG/home/$PROG || exit 97
exec setpriv --reuid $(id -u "$CGC_USER") --regid $(id -g "$CGC_USER") --clear-groups env -i $ENVS CGC_BALLS="$(cat "$CGC_RIG/balls")" \
    $CGC_QEMU -L $V_BUILD/sysroot -E LD_PRELOAD=${HOUSE/$CGC_RIG/$V_RIG}$V_RIG/padspeed.so:${CGC_PRELOAD:+${CGC_PRELOAD//$CGC_RIG/$V_RIG}:}$V_RIG/cgcshim.so ./$PROG \
    < /dev/null > $V_RIG/game.out 2>&1
EOF
    } > "$CGC_RIG/ns.sh"
else
cat > "$CGC_RIG/ns.sh" <<EOF
echo \$\$ > $CGC_RIG/ns.pid
mount --bind $CGC_RIG/tmp /tmp || exit 1
cd $G || exit 1
exec $LAUNCH \
    $CGC_QEMU -L $BUILD/sysroot -E LD_PRELOAD=${HOUSE}$CGC_RIG/padspeed.so:${CGC_PRELOAD:+$CGC_PRELOAD:}$CGC_RIG/cgcshim.so ./$PROG
EOF
fi
launch() {
    if [ $SAVE = 1 ]; then
        touch "$CGC_RIG/game.out"; chown "$CGC_USER": "$CGC_RIG/game.out"
        setsid -f unshare -m -p -T -f --propagation private setsid bash "$CGC_RIG/ns.sh" \
            < /dev/null > "$CGC_RIG/ns.out" 2>&1
    else
        setsid -f unshare -m --propagation private bash "$CGC_RIG/ns.sh" \
            < /dev/null > "$CGC_RIG/game.out" 2>&1
    fi
}
if [ -n "$LOAD" ]; then
    if ! bash "$CGC_TOOLS/cgcthaw.sh" "$LOAD" "$BUILD" "$NV"; then
        [ $WARMLOAD = 1 ] || exit 1
        # the boot it should have saved: from scratch, nothing of the state kept
        echo "Booting: the saved boot would not load."
        rm -rf "$CGC_RIG.load"
        exec env PAD_WARM_FAILED=1 bash "$CGC_TOOLS/run_game.sh" "$BUILD" \
            $([ "$VISIBLE" = 1 ] && echo --visible) $([ "$AUDIO" = 1 ] && echo --audio)
    fi
else
    launch
    [ $WARM = 1 ] && warm_behind look
fi
for _ in $(seq 1 50); do
    p=$(cgc_find_game)
    # the menu's program ends and the version's follows: start.sh's shell is there for both
    [ -n "$p" ] && [ $MULTI = 1 ] && p=$(cat "$CGC_RIG/ns.pid")
    [ -n "$p" ] && { echo "$p" > "$CGC_RIG/game.pid"; break; }
    sleep 0.1
done
cgc_game_alive || { echo "run_game.sh: the game did not start:" >&2; cat "$CGC_RIG/ns.out" "$CGC_RIG/game.out" "$CGC_RIG/shim.log" >&2 2>/dev/null; exit 1; }
[ "$VISIBLE" = 1 ] && DISPLAY=${CGC_DISPLAY:-:0} CGC_MARK=$CGC_RIG setsid -f \
    python3 -u "$CGC_TOOLS/cgcview.py" --rig cgc --slot "$CGC_SLOT" --title "$NAME" \
    < /dev/null > "$CGC_RIG/view.log" 2>&1

if [ -n "$LOAD" ]; then                 # running again: its frames go on
    f0=$(sed -n 's/^frames //p' "$CGC_RIG/state" 2>/dev/null) ok=0
    for _ in $(seq 1 100); do
        f=$(sed -n 's/^frames //p' "$CGC_RIG/state" 2>/dev/null)
        [ -n "$f" ] && [ "$f" -gt $((${f0:-0} + 5)) ] && { ok=1; break; }
        cgc_game_alive || break
        sleep 0.1
    done
    [ $ok = 1 ] || { echo "run_game.sh: the state came back but the game stands still" >&2; exit 1; }
    [ $WARMLOAD = 1 ] && warm_behind loaded
    rm -rf "$CGC_RIG.load"
    cgc_rewind_on
    echo "Ready: $(basename "$BUILD"), slot $CGC_SLOT"
    rigboard_post cgc "$CGC_SLOT" "$(cgc_game_pid)" "$(basename "$BUILD")" "$NAME" "$VISIBLE" "$AUDIO"
    exit 0
fi

fi                                      # ---- the end of the launch
FRESH=0; [ -f "$NV/.attract" ] || FRESH=1

if [ $MULTI = 1 ] && [ $AFTER_MENU = 0 ]; then
    for _ in $(seq 1 600); do
        [ -f "$CGC_RIG/playing" ] && break
        grep -q '^menu up' "$CGC_RIG/home/pad_boot/log.txt" 2>/dev/null && break
        cgc_game_alive || { echo "run_game.sh: the boot menu did not come up:" >&2
                            tail -20 "$CGC_RIG/home/pad_boot/log.txt" "$CGC_RIG/game.out" >&2; exit 1; }
        sleep 0.1
    done
    [ "$VISIBLE" = 1 ] && set -- --visible || set --
    [ "$AUDIO" = 1 ] && set -- "$@" --audio
    setsid -f bash "$CGC_TOOLS/run_game.sh" --after-menu "$BUILD" "$@" < /dev/null > "$CGC_RIG/after_menu.log" 2>&1
    echo "Ready: the boot menu of $(basename "$BUILD"), slot $CGC_SLOT"
    rigboard_post cgc "$CGC_SLOT" "$(cgc_game_pid)" "$(basename "$BUILD")" "$NAME" "$VISIBLE" "$AUDIO"
    exit 0
fi
if [ $AFTER_MENU = 1 ]; then            # the version chosen, once it runs
    while [ ! -f "$CGC_RIG/playing" ]; do cgc_game_alive || exit 1; sleep 0.2; done
    for _ in $(seq 1 50); do
        p=$(cgc_find_game)
        [ -n "$p" ] && { echo "$p" > "$CGC_RIG/game.pid"; break; }
        sleep 0.1
    done
fi

# Up = attract mode: the game drives its lamps (they are all off while it
# boots, restores factory settings or sits in the service menu).
lamps_on() { grep -q '^lamps ' "$CGC_RIG/state" 2>/dev/null && ! grep -q '^lamps 0000000000000000$' "$CGC_RIG/state"; }
# pin (Cactus Canyon) drives a few lamps from the moment its output tables
# load, long before attract: there, up = the board at rest and the lamps
# moving (a lamp show), not merely some lit
if [ "$PROG" = pin ]; then
    first_lamps=
    lamps_on() {
        local l
        grep -q '^idle 1$' "$CGC_RIG/state" 2>/dev/null || return 1
        l=$(sed -n 's/^lamps //p' "$CGC_RIG/state" 2>/dev/null)
        [ -n "$l" ] && [ "$l" != 0000000000000000 ] || return 1
        [ -z "$first_lamps" ] && { first_lamps=$l; return 1; }
        [ "$l" != "$first_lamps" ]
    }
fi
tap() { echo "$1 1" > "$CGC_RIG/ctl"; sleep 0.2; echo "$1 0" > "$CGC_RIG/ctl"; }
up=0
for i in $(seq 1 600); do
    lamps_on && { up=1; break; }
    cgc_game_alive || break
    # a fresh FRAM: FACTORY SETTINGS RESTORED waits for the operator
    if [ $FRESH = 1 ] && [ "$i" = 400 ]; then
        echo "fresh settings: ENTER, then ESCAPE until attract" >> "$CGC_RIG/shim.log"
        tap "sys 0 7"; sleep 3
        for _ in $(seq 1 12); do
            tap "sys 0 4"
            # short looks, so the count below starts when the lamps really did
            for _ in $(seq 1 25); do lamps_on && break 2; sleep 0.2; done
        done
    fi
    sleep 0.1
done
# Some ROMs ignore Start for a while after their lamps run (Monster Bash: 795
# to 803 frames, warm or on fresh settings, however long the boot took); the
# title's ready_frames waits that out from the lamps on, so a Start pressed
# once this returns is taken
frames_now() { sed -n 's/^frames //p' "$CGC_RIG/state" 2>/dev/null; }
READY_FRAMES=$(python3 "$CGC_TOOLS/cgctitles.py" get "$TITLE" ready_frames)
if [ $up = 1 ] && [ -n "$READY_FRAMES" ]; then
    lit=$(frames_now)
    for _ in $(seq 1 1200); do
        f=$(frames_now)
        [ "${f:-0}" -ge $((${lit:-0} + READY_FRAMES)) ] && break
        cgc_game_alive || { up=0; break; }
        sleep 0.1
    done
fi
if [ $up = 1 ]; then
    touch "$NV/.attract"
    # before anybody plays: a press made while it is being saved would be in it
    [ $AFTER_MENU = 0 ] && [ $WARM = 1 ] && [ $FRESH = 0 ] &&
        warm keep
    cgc_rewind_on
    echo "Ready: $(basename "$BUILD"), slot $CGC_SLOT"
    rigboard_post cgc "$CGC_SLOT" "$(cgc_game_pid)" "$(basename "$BUILD")" \
        "$NAME" "$VISIBLE" "$AUDIO"
else
    echo "run_game.sh: the game did not reach attract:" >&2
    tail -20 "$CGC_RIG/shim.log" "$CGC_RIG/tmp/z4.log" "$CGC_RIG/tmp/z5.log" "$CGC_RIG/game.out" >&2 2>/dev/null
    exit 1
fi
