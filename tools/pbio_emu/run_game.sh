#!/bin/bash
# run_game.sh <build> [--visible] [--audio]
#
# Start a Pinball Brothers I/O-board title (pbiotitles.py: Alien) on this PC,
# on the rig's emulated I/O board (pbioboard.py).  <build> is a folder
# prepare.sh made (a name under $PBIO_CACHE or a path).  Run as root.
# Returns once the game reached attract mode (or it died).
#
#   --visible   draw on the WSLg desktop instead of the slot's hidden Xvfb,
#               in a window with a title bar that moves and resizes
#               (pbioshim.so: PBIO_WINDOWED=1 forces it on a hidden run)
#   --audio     play the game's sound through WSLg's PulseAudio (default:
#               none - SDL's dummy driver).  The game's SDL 1.2 speaks ALSA
#               only, so the chroot's ALSA writes into a FIFO and
#               pbioaudio.py plays it; with PAD_AUDIO_CTL (the app's
#               audio_ctl.json, a WSL path) it follows the app's Volume /
#               Mute, live
#
# The machine is a PC running Buildroot Linux: pinprog (the game: rules,
# lamps, sound, the I/O boards on USB serial) and vidprog (SDL2 +
# GStreamer: the 1366x768 LCD and the 800x480 "Airlock" LCD beside it, one
# X screen 2166x768) talking over TCP port 5555.  The rig runs both in a
# chroot of the machine's own root partition - its libraries, as shipped -
# with the update layers over it (overlayfs), in private mount and network
# namespaces: port 5555 is fixed, so each slot has its own loopback, and its
# hidden Xvfb runs inside that namespace.
#
#   /dev/ttyACM0, /dev/ttyUSB0   the board's two ptys (pbioboard.py)
#   /game/<title>/nvram          $PBIO_NV/<title>, kept between runs
#                                (PBIO_FRESH=1 starts over from the image's)
#   /mnt/log                     $PBIO_RIG: pinprog.log, vidprog.log
#   date -s, hwclock, reboot, the init scripts, firmware-update.sh
#                                logging no-ops ($PBIO_RIG/shell.log), and the
#                                game runs without CAP_SYS_TIME / SYS_BOOT
set -u
. "$(dirname "$0")/pbiopath.sh"
# PAD_SAVES=1: a run that can be saved, in a container of its own (PAD-2523)
box_wanted && exec bash "$PBIO_TOOLS/../xbox_emu/box.sh" pbio run_game.sh "$@"
BUILD=${1:-}; shift 2>/dev/null || true
VISIBLE=0; AUDIO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --visible) VISIBLE=1 ;;
        --audio) AUDIO=1 ;;
        *) echo "run_game.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done
case "$BUILD" in /*) ;; "") ;; *) BUILD=$PBIO_CACHE/$BUILD ;; esac
[ -n "$BUILD" ] && [ -f "$BUILD/layers" ] ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.sh)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root" >&2; exit 2; }
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")

TITLE=$(cat "$BUILD/title")
tget() { python3 "$PBIO_TOOLS/pbiotitles.py" get "$TITLE" "$1"; }
DIR=$(tget dir)
[ -n "$DIR" ] || { echo "run_game.sh: unknown title $TITLE" >&2; exit 2; }

bash "$PBIO_TOOLS/killgame.sh" >/dev/null 2>&1
# a previous run's mounts live in its own namespace; only files are left
# PAD-2616: the app's drawn room follows a run that has PAD's code
[ -f "$PBIO_TOOLS/../spike2_emu/rig_room.sh" ] && . "$PBIO_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$PBIO_RIG"
rm -rf "$PBIO_RIG"
mkdir -p "$PBIO_RIG"/{upper,work,root}
export PBIO_MARK=$PBIO_RIG

# The layers, top first; the OS image must be mounted (prepare.sh did, but
# not since WSL last restarted)
LOWER=
while read -r L; do
    [ -n "$L" ] || continue
    case "$L" in
        */mnt) [ -f "$(dirname "$L")/root.img" ] && { mkdir -p "$L"
               mountpoint -q "$L" || mount -o loop,ro "$(dirname "$L")/root.img" "$L"; } ;;
    esac
    [ -d "$L/game" ] || { echo "run_game.sh: layer missing: $L (prepare.sh again)" >&2; exit 2; }
    touch "$(dirname "$L")/.used"       # the Cache window's "last used"
    LOWER=${LOWER:+$LOWER:}$L
done < "$BUILD/layers"

# nvram (settings, audits, high scores): per slot and title
NV=${PBIO_NV_DIR:-$PBIO_NV/$TITLE}     # a replay has settings of its own (replayrig.sh, PAD-2376)
[ "${PBIO_FRESH:-0}" = 1 ] && rm -rf "$NV"
if [ ! -d "$NV" ]; then
    mkdir -p "$NV"
    IFS=: read -ra LS <<< "$LOWER"
    for L in "${LS[@]}"; do
        if [ -d "$L/game/$DIR/nvram" ]; then cp -a "$L/game/$DIR/nvram/." "$NV/"; break; fi
    done
fi

# The machine's root and power commands are no-ops (logged), shadowing the
# image's in the run's own upper layer.
U=$PBIO_RIG/upper
mkdir -p "$U/usr/bin" "$U/usr/sbin" "$U/sbin" "$U/etc/init.d"
stub() {    # <path in the root>
    cat > "$U$1" <<'EOF'
#!/bin/sh
echo "$(date '+%H:%M:%S' 2>/dev/null) $0 $*" >> /mnt/log/shell.log
exit 0
EOF
    chmod 755 "$U$1"
}
for p in /usr/sbin/hwclock /sbin/hwclock /sbin/reboot /sbin/poweroff /sbin/halt \
         /usr/bin/firmware-update.sh /etc/init.d/S03vidprog /etc/init.d/S11vidprog \
         /etc/init.d/S02pinprog /usr/bin/sysinfo.sh; do stub "$p"; done
# date: reading it is fine, setting it is not
cat > "$U/usr/bin/date" <<'EOF'
#!/bin/sh
case " $* " in *" -s "*|*" --set"*)
    echo "$(/bin/busybox date '+%H:%M:%S') date $*" >> /mnt/log/shell.log; exit 0 ;; esac
exec /bin/busybox date "$@"
EOF
chmod 755 "$U/usr/bin/date"

# vidprog's window on the desktop (moves, resizes, scales) and its frame
# rate, by pbioshim.so - built for the machine's glibc (build.sh)
mkdir -p "$U/usr/lib"
cp "$PBIO_TOOLS/pbioshim.so" "$U/usr/lib/pbioshim.so"
WINDOWED=${PBIO_WINDOWED:-$VISIBLE}
# SDL's own software renderer, not OpenGL: with no GPU in the chroot, GL is
# Mesa's softpipe (the image's swrast_dri.so, built without LLVM), which held
# Alien's screens to ~9 frames a second at a whole core; the software
# renderer draws the same picture at 60 for a fifth of one (PAD-322)
RENDER=${PBIO_RENDER:-software}

# Sound: the chroot's ALSA default writes 48 kHz stereo into a FIFO in
# /mnt/log, and pbioaudio.py (here, outside the chroot, marked as this
# slot's) plays it at the app's Volume / Mute
if [ "$AUDIO" = 1 ]; then
    mkdir -p "$U/etc"
    python3 "$PBIO_TOOLS/pbioaudio.py" --fifo /mnt/log/audio.fifo --rig "$PBIO_RIG"         --conf "$U/etc/asound.conf"
    mkfifo -m 666 "$PBIO_RIG/audio.fifo"
    CTLARG=()
    [ -n "${PAD_AUDIO_CTL:-}" ] && CTLARG=(--ctl "$PAD_AUDIO_CTL")
    setsid python3 -u "$PBIO_TOOLS/pbioaudio.py" --fifo "$PBIO_RIG/audio.fifo"         --rig "$PBIO_RIG" --name "${PAD_TITLE:-Pinball Brothers}" "${CTLARG[@]}"         < /dev/null > "$PBIO_RIG/pbioaudio.log" 2>&1 &
    echo $! > "$PBIO_RIG/audio.pid"
    # the relay holds the FIFO open before the game may open it: an ALSA
    # open of a FIFO with no reader would block the game's start
    for _ in $(seq 1 50); do grep -q '^.* fifo ' "$PBIO_RIG/pbioaudio.log" 2>/dev/null && break; sleep 0.1; done
    SDLAUDIO=alsa
elif [ -n "${PAD_BOX:-}" ]; then        # a run that can be saved: into the box's pipe (PAD-2523)
    mkdir -p "$U/etc"
    python3 "$PBIO_TOOLS/pbioaudio.py" --fifo /mnt/log/audio.fifo --rig "$PBIO_RIG" --conf "$U/etc/asound.conf"
    mkfifo -m 666 "$PBIO_RIG/audio.fifo"
    SDLAUDIO=alsa
elif [ -n "${PAD_CLIP:-}" ]; then       # PAD-2376: still muted, kept for a video of a recorded game
    . "$PBIO_TOOLS/../spooky_emu/clipsound.sh"
    mkdir -p "$U/etc"
    clip_sound sdl "$PBIO_RIG" root "$PAD_CLIP" "48000 2" || exit 1
    python3 "$PBIO_TOOLS/pbioaudio.py" --fifo /mnt/log/pad_audio.fifo --rig "$PBIO_RIG" --conf "$U/etc/asound.conf"
    SDLAUDIO=alsa
else
    SDLAUDIO=dummy
fi

# PAD-2376: a replay's clock, for the two programs (which see the rig's folder as /mnt/log) and the board alike
. "$PBIO_TOOLS/../replay/clock.sh"
CLOCK_IN=/mnt/log replay_clock "$PBIO_RIG" prog
CLOCK_ARGS=()
[ -n "$CLOCK_PRE" ] && CLOCK_ARGS=("$PBIO_RIG/padspeed")

# The board
PBIO_TITLE=$TITLE setsid python3 "$PBIO_TOOLS/pbioboard.py" "$PBIO_RIG" ${CLOCK_ARGS[@]+"${CLOCK_ARGS[@]}"} \
    > "$PBIO_RIG/board.out" 2>&1 < /dev/null &
echo $! > "$PBIO_RIG/board.pid"
for _ in $(seq 1 50); do [ -f "$PBIO_RIG/usb.tty" ] && break; sleep 0.1; done
[ -f "$PBIO_RIG/usb.tty" ] || { echo "run_game.sh: the board did not start (board.out)" >&2; exit 1; }
ACM=$(cat "$PBIO_RIG/acm.tty"); USB=$(cat "$PBIO_RIG/usb.tty")
# the virtual playfield's table (pbpf.py --rig pbio reads it; status.sh
# names it), in Predator's format (pbioswitches.py)
python3 "$PBIO_TOOLS/pbioswitches.py" "$PBIO_RIG" "$TITLE" && chmod 644 "$PBIO_RIG/switches.json"

if [ "$VISIBLE" = 1 ]; then DISP=:0; else DISP=$PBIO_DISPLAY; fi
echo "$DISP" > "$PBIO_RIG/display"
echo "$VISIBLE" > "$PBIO_RIG/visible"
echo "$TITLE" > "$PBIO_RIG/title"
echo "$BUILD" > "$PBIO_RIG/build"
# the X screen: Alien's two LCDs side by side (1366x768 + the 800x480
# Airlock), ABBA's one 1920x1080 LCD
SCREEN=$(tget screen); SCREEN=${SCREEN:-2166x768}
VIDARGS=$(tget vidargs)
echo "$SCREEN" > "$PBIO_RIG/window"

# PAD-1677: PADVM_DIR=<folder> plays a video mode in the game: tools/padvm/padvm_pbio.so is preloaded into
# pinprog (the buttons, the coils, start and end) and vidprog (the engine and the screen), both reading the
# folder the app built (plugins/pb/video_modes.py), copied into the rig: /mnt/log/vm in the machine's root.
VM_PIN=""
VM_VID=""
rm -rf "$PBIO_RIG/blk"
if [ -n "${PADVM_DIR:-}" ] && [ -d "$PADVM_DIR" ]; then
    rm -rf "$PBIO_RIG/vm"; cp -r "$PADVM_DIR" "$PBIO_RIG/vm"; chmod -R a+rwX "$PBIO_RIG/vm"
    rm -f "$PBIO_RIG/vm/padvm.log"
    room_stage "$PBIO_RIG" "$PBIO_RIG/vm" "$PBIO_RIG/vm/padvm.log"
    cp -f "${PADVM_SO:-$PBIO_TOOLS/../padvm/padvm_pbio.so}" "$PBIO_RIG/padvm_pbio.so"
    VM_PIN="LD_PRELOAD=/mnt/log/padvm_pbio.so PADVM_DIR=/mnt/log/vm "
    [ -n "${PAD_CLIP:-}" ] && VM_PIN="${VM_PIN}PAD_TRACE_SCORES=1 "     # the score a video shows
    VM_VID="/mnt/log/padvm_pbio.so:"
    # PAD-2392: a watched Blocks mode (the Modes tab's Try it) says in here which block runs
    if [ -f "$PBIO_RIG/vm/watch.id" ]; then
        mkdir -p "$PBIO_RIG/blk"; chmod 777 "$PBIO_RIG/blk"; cp -f "$PBIO_RIG/vm/watch.id" "$PBIO_RIG/blk/watch.id"
        VM_PIN="${VM_PIN}PAD_BLK_DIR=/mnt/log/blk "
    fi
    echo "run_game.sh: video mode folder $PBIO_RIG/vm (from $PADVM_DIR)"
fi
if [ -n "$CLOCK_PRE" ]; then
    case "$VM_PIN" in
        *LD_PRELOAD=*) VM_PIN="$CLOCK_ENV ${VM_PIN/LD_PRELOAD=/LD_PRELOAD=$CLOCK_PRE}" ;;
        *) VM_PIN="$CLOCK_ENV LD_PRELOAD=$CLOCK_SO " ;;
    esac
fi
# PAD-2754: what the two programs play, for the app's Sound and video log
. "$PBIO_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$PBIO_RIG"
PLAYLOG_PRE=""
if [ -n "$PLAYLOG_ENV" ]; then
    PLAYLOG_ENV="PAD_PLAYLOG_FILE=/mnt/log/played.jsonl"
    if playlog_so "$PBIO_RIG"; then
        PLAYLOG_PRE=/mnt/log/padplaylog.so:
        case "$VM_PIN" in
            *LD_PRELOAD=*) VM_PIN="$PLAYLOG_ENV ${VM_PIN/LD_PRELOAD=/LD_PRELOAD=$PLAYLOG_PRE}" ;;
            *) VM_PIN="$PLAYLOG_ENV LD_PRELOAD=/mnt/log/padplaylog.so $VM_PIN" ;;
        esac
    else playlog_off "$PBIO_RIG" "The listener for this game could not be built."; fi
fi
R=$PBIO_RIG/root
cat > "$PBIO_RIG/inner.sh" <<EOF
# in private mount + network namespaces (run_game.sh)
set -u
python3 -c "import socket,fcntl,struct; fcntl.ioctl(socket.socket(), 0x8914, struct.pack('16sh', b'lo', 0x41))"
mount -t overlay overlay -o lowerdir=$LOWER,upperdir=$U,workdir=$PBIO_RIG/work $R || exit 1
# (boxwarm.py notes what the game opens on it: wait until it does)
if [ -f "${PAD_BOX:-/nonexistent}/watching" ]; then
    touch ${PAD_BOX:-}/overlay
    for i in \$(seq 1 100); do [ -f ${PAD_BOX:-}/overlay.ok ] && break; sleep 0.05; done
fi
mount -t proc proc $R/proc
mount -t tmpfs tmpfs $R/tmp
mount -t tmpfs tmpfs $R/run
mount -t tmpfs -o mode=755 tmpfs $R/dev
if [ -n "${PAD_BOX:-}" ]; then
    # in a container that is saved: device nodes of its own, and the board's
    # two ports as links into the container's terminals
    while read -r d a b; do mknod -m 666 $R/dev/\$d c \$a \$b; done <<< "null 1 3
zero 1 5
full 1 7
random 1 8
urandom 1 9
tty 5 0"
else
for d in null zero random urandom tty full; do touch $R/dev/\$d; mount --bind /dev/\$d $R/dev/\$d; done
fi
mkdir -p $R/dev/pts $R/dev/shm $R/mnt/log $R/tmp/.X11-unix
if [ -n "${PAD_BOX:-}" ]; then
    mount --bind /dev/pts $R/dev/pts
    ln -s ${ACM#/dev/} $R/dev/ttyACM0
    ln -s ${USB#/dev/} $R/dev/ttyUSB0
else
touch $R/dev/ttyACM0 $R/dev/ttyUSB0
mount --bind $ACM $R/dev/ttyACM0
mount --bind $USB $R/dev/ttyUSB0
fi
mount --bind $PBIO_RIG $R/mnt/log
if [ -n "${PAD_BOX:-}" ]; then mount --bind "${PAD_BOX:-}/audio.fifo" $R/mnt/log/audio.fifo; fi
mkdir -p $R/game/$DIR/nvram
mount --bind $NV $R/game/$DIR/nvram
if [ $VISIBLE = 1 ]; then
    mount --bind /tmp/.X11-unix $R/tmp/.X11-unix
else
    Xvfb -nolisten tcp $DISP -screen 0 ${SCREEN}x24 $(box_fb "$PBIO_RIG") > $PBIO_RIG/xvfb.log 2>&1 &
    echo \$! > $PBIO_RIG/xvfb.pid
    sleep 1
fi
export DISPLAY=$DISP SDL_AUDIODRIVER=$SDLAUDIO HOME=/root TERM=linux
DROP=-sys_time,-sys_boot,-sys_module,-sys_rawio,-mknod
setpriv --bounding-set \$DROP chroot $R /bin/sh -c 'cd /game/$DIR && ${VM_PIN}exec ./pinprog -o /mnt/log/pinprog.log' \
    > $PBIO_RIG/pinprog.out 2>&1 < /dev/null &
PIN=\$!
echo \$PIN > $PBIO_RIG/game.pid
# vidprog, restarted as the machine's init script does if it dies
(
    while kill -0 \$PIN 2>/dev/null; do
        sleep 1
        setpriv --bounding-set \$DROP chroot $R /bin/sh -c 'cd /game/$DIR && $CLOCK_ENV $PLAYLOG_ENV LD_PRELOAD=$PLAYLOG_PRE$CLOCK_PRE${VM_VID}/usr/lib/pbioshim.so ${VM_VID:+PADVM_DIR=/mnt/log/vm }PBIO_WINDOWED=$WINDOWED PBIO_SCREEN=$SCREEN PBIO_FPS_LOG=/mnt/log/fps.log SDL_RENDER_DRIVER=$RENDER exec ./vidprog $VIDARGS -o /mnt/log/vidprog.log' \
            >> $PBIO_RIG/vidprog.out 2>&1 < /dev/null &
        echo \$! > $PBIO_RIG/vidprog.pid
        echo \$PIN \$! > $PBIO_RIG/game.pids
        wait \$!
    done
) &
wait \$PIN
kill \$(cat $PBIO_RIG/vidprog.pid 2>/dev/null) 2>/dev/null
[ -f $PBIO_RIG/xvfb.pid ] && kill \$(cat $PBIO_RIG/xvfb.pid) 2>/dev/null
EOF
# (a container that is saved has namespaces of its own already)
NS=(unshare -m -n --propagation private)
[ -z "${PAD_BOX:-}" ] || NS=()
setsid ${NS[@]+"${NS[@]}"} bash "$PBIO_RIG/inner.sh" pbio_ns \
    > "$PBIO_RIG/inner.log" 2>&1 < /dev/null &
echo $! > "$PBIO_RIG/ns.pid"

for _ in $(seq 1 60); do [ -f "$PBIO_RIG/game.pid" ] && break; sleep 0.25; done
# attract: the board handshake, the tongue calibration (Alien), self-test
for _ in $(seq 1 240); do
    pbio_attract && break
    pbio_game_alive || break
    sleep 0.5
done
if ! pbio_game_alive; then
    echo "run_game.sh: the game exited (pinprog.log, pinprog.out, inner.log)" >&2
    tail -5 "$PBIO_RIG/pinprog.log" >&2 2>/dev/null
    exit 1
fi
if pbio_attract; then
    rigboard_post pbio "$PBIO_SLOT" "$(pbio_game_pid)" "$(basename "$BUILD")" "${PAD_TITLE:-$(tget name)}" "$VISIBLE" "$AUDIO"
    # The playfield window's keys in the game's own window too (PAD-313's
    # listener, as on Predator's rig): on the desktop (PAD_GAMEKEYS=1 forces
    # it on a hidden run, inside the slot's network namespace where its
    # Xvfb is).  It ends with the game.
    if [ "${PAD_GAMEKEYS:-$VISIBLE}" = 1 ]; then
        pbio_in_net setsid -f python3 -u "$PBIO_TOOLS/../ap_emu/gamekeys.py" --display "$DISP" \
            --mark "PBIO_MARK=$PBIO_RIG" --sock "$PBIO_RIG/ctl.sock" \
            --pidfile "$PBIO_RIG/game.pid" --table "$PBIO_RIG/switches.json" \
            < /dev/null > "$PBIO_RIG/gamekeys.log" 2>&1
    fi
    echo "attract"
    exit 0
fi
echo "run_game.sh: no attract mode in 120 s (pinprog.log)" >&2
exit 1
