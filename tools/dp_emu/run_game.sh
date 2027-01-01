#!/bin/bash
# run_game.sh <build> [--version V] [--visible] [--audio]
#
# Start a Dutch Pinball game (The Big Lebowski) on this PC, on the game's own
# simulated P-ROC: `./start fakepinproc dev`.  <build> is a folder
# prepare.py made (a name under $DP_CACHE or a path).  Run as root; it drops
# to $DP_USER itself.  Returns once the game's window is up (or it died).
#
#   --version V  run <build>/V instead of the build's `version`
#   --visible    draw on the WSLg desktop instead of the slot's hidden Xvfb
#                display (the default: windows popping up are disruptive;
#                shot.sh shows a hidden run)
#   --audio      play sound through WSLg's PulseAudio (default: SDL's disk
#                writer into /dev/null - the game refuses to load its sounds
#                with no audio device at all)
#
# The game runs in $DP_RIG/game, a hard-linked copy of the build laid out
# as on the machine (assets/, <version>/, version, serial, temp/): it writes
# its database, run.log and restart marker there, never into the cache.
# Switches: sw.py / dpctl.py.  Picture: shot.sh.  Stop: killgame.sh.
# The app runs watch.sh, which prepares the build and calls this.
set -u
. "$(dirname "$0")/dppath.sh"
# PAD_SAVES=1: a run that can be saved, in a container of its own (PAD-2523)
box_wanted && exec bash "$DP_TOOLS/../xbox_emu/box.sh" dp run_game.sh "$@"
BUILD=${1:-}; shift 2>/dev/null || true
VER=""; VISIBLE=0; AUDIO=0
while [ $# -gt 0 ]; do
    case "$1" in
        --version) VER=${2:-}; shift ;;
        --visible) VISIBLE=1 ;;
        --audio) AUDIO=1 ;;
        *) echo "run_game.sh: unknown option $1" >&2; exit 2 ;;
    esac
    shift
done
case "$BUILD" in /*) ;; "") ;; *) BUILD=$DP_CACHE/$BUILD ;; esac
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")
# Alice's Adventures in Wonderland is a native program on a root of its own.
if [ "$(cat "$BUILD/kind" 2>/dev/null)" = aaiw ]; then
    ARGS=()
    [ $VISIBLE = 1 ] && ARGS+=(--visible)
    [ $AUDIO = 1 ] && ARGS+=(--audio)
    exec bash "$DP_TOOLS/run_aaiw.sh" "$BUILD" "${ARGS[@]}"
fi
[ -n "$BUILD" ] && [ -d "$BUILD/assets" ] || { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.py)" >&2; exit 2; }
[ -n "$VER" ] || VER=$(cat "$BUILD/version")
[ -x "$BUILD/$VER/start" ] || { echo "run_game.sh: $BUILD has no version $VER" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $DP_USER itself)" >&2; exit 2; }
[ -n "$DP_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }

# The input shim, put in place again when its source is newer.  It ships built
# (PAD-2706); a changed source is compiled.
if [ ! -f "$DP_SHIM" ] || [ "$DP_TOOLS/dpinput.c" -nt "$DP_SHIM" ]; then
    mkdir -p "$DP_ROOT"
    [ -f "$DP_TOOLS/../spike2_emu/prebuilt.sh" ] && . "$DP_TOOLS/../spike2_emu/prebuilt.sh" || pad_prebuilt_ok() { return 1; }
    if pad_prebuilt_ok "$DP_TOOLS/prebuilt" input; then
        pad_prebuilt_put "$DP_TOOLS/prebuilt" dpinput.so "$DP_SHIM"
    else
        gcc -shared -fPIC -O2 -Wall -o "$DP_SHIM.new" "$DP_TOOLS/dpinput.c" -ldl -lpthread \
            && mv "$DP_SHIM.new" "$DP_SHIM"
    fi || { echo "run_game.sh: cannot build dpinput.so" >&2; exit 3; }
fi

# PAD-2616: the app's drawn room follows a run that has PAD's code
[ -f "$DP_TOOLS/../spike2_emu/rig_room.sh" ] && . "$DP_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$DP_RIG"
bash "$DP_TOOLS/killgame.sh" >/dev/null 2>&1

dp_clear_rig || exit 3
G=$DP_RIG/game
mkdir -p "$G/temp"
cp -al "$(realpath "$BUILD/assets")" "$G/assets"
cp -al "$BUILD/$VER" "$G/$VER"
# the settings and high scores are the rig's own copy: the game writes in place, through the links into the cache
rm -rf "$G/$VER/database"; cp -a "$BUILD/$VER/database" "$G/$VER/database"
# PAD-2376: a replay's machine settings (DP_SETTINGS=<a folder in database/'s form)
if [ -n "${DP_SETTINGS:-}" ] && [ -d "$DP_SETTINGS" ]; then
    cp -rf "$DP_SETTINGS/." "$G/$VER/database/" && echo "run_game.sh: the settings of $DP_SETTINGS"
fi
# A zero-byte sound stops the game at boot (pygame cannot load it); one
# fan-modded image carries one.  Stand a second of silence in for it, in
# the rig's copy only.
find "$G" -name '*.wav' -size 0 | while read -r f; do
    rm -f "$f"
    ffmpeg -loglevel error -f lavfi -i anullsrc=r=44100:cl=stereo -t 1 -c:a pcm_s16le "$f"
    echo "$(date +%T) silenced empty ${f#$G/}" >> "$DP_RIG/rig.log"
done
: > "$G/serial"
echo "$VER" > "$G/version"
# Every switch gets a key (the shipped map has a dozen): the rig's
# keyboard.yaml gains one line per machine.yaml switch; switches.json is
# the table sw.py, dpctl.py and the switch window read.
python3 "$DP_TOOLS/dpswitches.py" "$G/$VER" "$DP_RIG/switches.json" >> "$DP_RIG/rig.log" \
    || { echo "run_game.sh: could not read the build's switch table" >&2; exit 3; }
mkfifo "$DP_RIG/input" "$DP_RIG/switches"           # keys; a replay's switch changes (dpreplay.py)
echo "$BUILD" > "$DP_RIG/build"
echo "$VER" > "$DP_RIG/ver"
echo "$VISIBLE" > "$DP_RIG/visible"
chown -R "$DP_USER": "$DP_RIG"

if [ $VISIBLE = 1 ]; then
    DISP=${DISPLAY:-:0}
    # a frame to drag it by, near the top left (dpinput.c)
    WIN_ENV="DPEMU_FRAME=1 SDL_VIDEO_WINDOW_POS=40,40"
else
    WIN_ENV=""
    DISP=$DP_DISPLAY
    setsid -f Xvfb -nolisten tcp "$DISP" -screen 0 1920x1080x24 -noreset $(box_fb "$DP_RIG") \
        < /dev/null > "$DP_RIG/xvfb.log" 2>&1
    dp_wait_display "$DISP" || { echo "run: the hidden display $DISP did not come up" >&2; cat "$DP_RIG/xvfb.log" >&2; exit 3; }
    pgrep -xf "Xvfb -nolisten tcp $DISP .*" | head -1 > "$DP_RIG/xvfb.pid"
fi
echo "$DISP" > "$DP_RIG/display"

if [ $AUDIO = 1 ] && [ -S /mnt/wslg/PulseServer ]; then
    AUDIO_ENV="SDL_AUDIODRIVER=pulse PULSE_SERVER=unix:/mnt/wslg/PulseServer"
elif [ -n "${PAD_BOX:-}" ]; then      # a run that can be saved: into the box's pipe (PAD-2523)
    AUDIO_ENV="SDL_AUDIODRIVER=alsa ALSA_CONFIG_PATH=$PAD_BOX/asound.conf"
else
    # no delay is named: the silent driver then keeps time as a sound card does (PAD-2489: a caption stays while its
    # callout plays)
    AUDIO_ENV="SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=/dev/null"
    if [ -n "${PAD_CLIP:-}" ]; then      # PAD-2376: still muted, kept for a video of a recorded game
        . "$(dirname "$0")/../spooky_emu/clipsound.sh"
        clip_sound alsa "$DP_RIG" "$DP_USER" "$PAD_CLIP" || exit 1
        AUDIO_ENV="SDL_AUDIODRIVER=alsa $CLIP_ENV"
    fi
fi

# Detached whole (setsid -f OUTSIDE runuser, stdin closed): a child of
# runuser dies with the wsl.exe that started this (tools/bof_emu learned it).
# PAD-1677: PADVM_DIR=<folder> plays a video mode in the game: tools/padvm/padvm_py.so goes in front of the input
# shim and, at the game's first screen flip, runs the folder's padvm_proc.py in the game's own Python (the runtime:
# buttons, flippers, ball, play, picture, score). The folder (plugins/dp/video_modes.py's) is copied into the rig,
# the game's own user's: $DP_RIG/vm.
VM_PRE=""
VM_ENV=""
if [ -n "${PADVM_DIR:-}" ] && [ -d "$PADVM_DIR" ]; then
    rm -rf "$DP_RIG/vm"; cp -r "$PADVM_DIR" "$DP_RIG/vm"; chown -R "$DP_USER" "$DP_RIG/vm"
    cp -f "${PADVM_SO:-$DP_TOOLS/../padvm/padvm_py.so}" "$DP_RIG/padvm_py.so" && chmod 755 "$DP_RIG/padvm_py.so"
    VM_PRE="$DP_RIG/padvm_py.so:"
    VM_ENV="PADVM_DIR=$DP_RIG/vm"
    echo "run_game.sh: video mode folder $DP_RIG/vm (from $PADVM_DIR)"
fi
# PAD-2155: PADMODES_DIR=<mode folder> (title.cfg + *.mode) plays custom modes in the game: the same pad/vm the
# Multi-boot update puts on the machine (mkdpmulti.py --modes): padvm_proc.py (run by padvm_py.so) loads
# padmodes_dp.py beside it, which puts the shared mode runtime (padmodes_proc.py) into the game. The modes go in
# vm/modes; the log is vm/padmodes.log. PADMODES_PORT=1 also writes the title's port report to vm/padmodes_port.json.
# PAD-2427: a watched Try it (watch.id beside the modes or in the folder above, the tab's pad/) has its Blocks modes keep
# their files in $DP_RIG/blk, where blkwatch.sh reads them. Made anew at every start.
rm -rf "$DP_RIG/blk"
if [ -n "${PADMODES_DIR:-}" ] && [ -d "$PADMODES_DIR" ]; then
    [ -n "$VM_ENV" ] || { rm -rf "$DP_RIG/vm"; mkdir -p "$DP_RIG/vm"; }
    _T="$DP_TOOLS/.."
    cp -f "$_T/padvm/padvm_proc.py" "$_T/proc_modes/padmodes_dp.py" "$_T/spooky_emu/modes/proc/padmodes_proc.py" \
        "$_T/spooky_emu/modes/proc/padvideo_proc.py" "$_T/spooky_emu/modes/proc/padblocks_proc.py" "$_T/spooky_emu/modes/proc/padcode_proc.py" "$_T/spooky_emu/modes/proc/padmix_proc.py" "$_T/spooky_emu/modes/proc/padhold_proc.py" "$_T/spooky_emu/modes/proc/padown_proc.py" "$_T/spooky_emu/modes/proc/padlights_proc.py" "$_T/spooky_emu/modes/proc/padchat_proc.py" "$_T/spooky_emu/modes/proc/padapiav.py" "$_T/spooky_emu/modes/proc/padcaptions.py" "$DP_RIG/vm/"
    # PAD-2492: a mode's video mode: the engine it plays in
    ls "$PADMODES_DIR"/*.vmcfg >/dev/null 2>&1 &&
        cp -f "$_T/../pinball_decryptor/core/video_mode/engine/prebuilt/libpadvm.so" "$DP_RIG/vm/"
    rm -rf "$DP_RIG/vm/modes"; cp -r "$PADMODES_DIR" "$DP_RIG/vm/modes"
    rm -f "$DP_RIG/vm/padmodes.log" "$DP_RIG/vm/padmodes_port.json" "$DP_RIG/vm/padmodes_panel.json"
    room_stage "$DP_RIG" "$DP_RIG/vm/modes" "$DP_RIG/vm/padmodes.log"
    chown -R "$DP_USER" "$DP_RIG/vm"
    cp -f "${PADVM_SO:-$DP_TOOLS/../padvm/padvm_py.so}" "$DP_RIG/padvm_py.so" && chmod 755 "$DP_RIG/padvm_py.so"
    VM_PRE="$DP_RIG/padvm_py.so:"
    VM_ENV="PADVM_DIR=$DP_RIG/vm"
    [ -n "${PADMODES_PORT:-}" ] && VM_ENV="$VM_ENV PADMODES_PORT=$DP_RIG/vm/padmodes_port.json"
    for _w in "$PADMODES_DIR/watch.id" "$PADMODES_DIR/../watch.id"; do
        [ -f "$_w" ] || continue
        mkdir -p "$DP_RIG/blk"; chmod 777 "$DP_RIG/blk"
        cp "$_w" "$DP_RIG/blk/watch.id"
        VM_ENV="$VM_ENV PAD_BLK_DIR=$DP_RIG/blk"
        break
    done
    echo "run_game.sh: custom modes $DP_RIG/vm/modes (from $PADMODES_DIR), log $DP_RIG/vm/padmodes.log"
fi
# PAD-2754: what the game plays, for the app's Sound and video log: the same way in as a mode's
. "$DP_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$DP_RIG"
if [ -n "$PLAYLOG_ENV" ]; then
    mkdir -p "$DP_RIG/playlog" && cp "$DP_TOOLS/../proc_modes/padplaylog.py" "$DP_RIG/playlog/"
    PLAYLOG_ENV="$PLAYLOG_ENV PAD_PLAYLOG_PY=$DP_RIG/playlog"
    if [ -n "$VM_ENV" ]; then
        { echo; cat "$DP_TOOLS/../proc_modes/padplaylog_dp.py"; } >> "$DP_RIG/vm/padvm_proc.py"
    else
        cp "$DP_TOOLS/../proc_modes/padplaylog_dp.py" "$DP_RIG/playlog/padvm_proc.py"
        cp -f "${PADVM_SO:-$DP_TOOLS/../padvm/padvm_py.so}" "$DP_RIG/padvm_py.so" && chmod 755 "$DP_RIG/padvm_py.so"
        VM_PRE="$DP_RIG/padvm_py.so:"
        VM_ENV="PADVM_DIR=$DP_RIG/playlog"
    fi
    chmod -R a+rX "$DP_RIG/playlog"
    VM_ENV="$VM_ENV $PLAYLOG_ENV"
fi
. "$DP_TOOLS/../replay/clock.sh"
replay_clock "$DP_RIG" "fakepinproc"
[ -n "$CLOCK_ENV" ] && VM_ENV="$VM_ENV $CLOCK_ENV PAD_SWITCH_FEED=$DP_RIG/switches"
[ -n "${PAD_TRACE_SCORES:-}" ] && VM_ENV="$VM_ENV PAD_TRACE_SCORES=$PAD_TRACE_SCORES"
chown "$DP_USER" "$DP_RIG"/padspeed* 2>/dev/null
cd "$G/$VER" || exit 3
# shellcheck disable=SC2086
setsid -f runuser -u "$DP_USER" -- env -i \
    PATH=/usr/local/bin:/usr/bin:/bin HOME="$DP_RIG" USER="$DP_USER" LANG=C.UTF-8 \
    DISPLAY="$DISP" $AUDIO_ENV $WIN_ENV DPEMU_LABEL="${PAD_LABEL:-PAD}" \
    DPEMU_FIFO="$DP_RIG/input" DPEMU_LOG="$DP_RIG/rig.log" $VM_ENV LD_PRELOAD="$CLOCK_PRE$VM_PRE$DP_SHIM" \
    ./start fakepinproc dev < /dev/null > "$DP_RIG/game.out" 2>&1

# The PyInstaller bootloader re-executes itself: the game is the child whose
# working folder is ours.  Its first window means it is up.
for _ in $(seq 1 600); do
    grep -q '^video:' "$DP_RIG/rig.log" 2>/dev/null && break
    grep -q 'start returned' "$DP_RIG/game.out" 2>/dev/null && break   # the bootloader's exit line
    sleep 0.1
done
for p in $(pgrep -f '^\./start(\.game)? fakepinproc'); do
    [ "$(readlink "/proc/$p/cwd")" = "$G/$VER" ] && echo "$p" && break
done > "$DP_RIG/game.pid"
if dp_game_alive && grep -q '^video:' "$DP_RIG/rig.log"; then
    echo "Ready: $(basename "$BUILD") $VER, slot $DP_SLOT, display $DISP ($(grep '^video:' "$DP_RIG/rig.log" | tail -1 | cut -d' ' -f2))"
    rigboard_post dp "$DP_SLOT" "$(dp_game_pid)" "$(basename "$BUILD")" "${PAD_TITLE:-}" "$VISIBLE" "$AUDIO"
else
    echo "run_game.sh: the game did not come up:" >&2
    tail -20 "$DP_RIG/game.out" >&2
    exit 1
fi
