#!/bin/bash
# run_game.sh [<build>] [--visible] [--audio] - start a Pinball 2000 game on this PC, in the Encore emulator.  <build>
# is a folder prepare.sh made (a name under $P2K_CACHE or a path; default: the newest there).  Run as root; the
# emulator runs as $P2K_USER.  Returns once the game is in attract mode (or died).
#
# Hidden and silent unless asked.  --visible opens the emulator's own window, which also takes the keyboard (keys.json
# lists the keys; PAD_HIDDEN=1 wins).  --audio plays the game's sound through a pipe (cgc_emu/sound.sh; rigboard.sh
# keeps a hidden run silent), PAD_AUDIO_CTL=<json> is its Volume / Mute.  P2K_AUDIO_FILE=<path> writes the sound to
# that file instead (raw s16 stereo 48 kHz, still muted): proofs of what it plays.
#
# The emulator has a mount and network namespace of its own: nothing goes out.  Beside it ballminder.py keeps the
# balls and works the switches.  The machine's memory is $P2K_NV/<game>, which is kept: P2K_FRESH=1 starts over.
# A game update in the build is installed on top of the chips.  It stays in that memory, so each update has its own
# ($P2K_NV/<game>-<version>): a zip without one plays the game in its chips.
set -u
. "$(dirname "$0")/p2kpath.sh"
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
[ -z "$BUILD" ] && BUILD=$(ls -1td "$P2K_CACHE"/*/ 2>/dev/null | head -1)
case "$BUILD" in /*) ;; "") ;; *) BUILD=$P2K_CACHE/$BUILD ;; esac
BUILD=${BUILD%/}
[ -n "$BUILD" ] && [ -f "$BUILD/.complete" ] ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.sh)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $P2K_USER itself)" >&2; exit 2; }
[ -n "$P2K_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }
QEMU=$(python3 "$P2K_TOOLS/encore.py" "$P2K_ROOT" | sed -n 's/^emulator=//p')
[ -n "$QEMU" ] || { echo "run_game.sh: no emulator (encore.py)" >&2; exit 2; }
GAME=$(cat "$BUILD/game")
NAME=$(p2k_title "$GAME")     # read from the chips, so surer than the file name the app goes by
NV=$P2K_ROOT/nv$P2K_SLOT/$GAME
MACHINE=pinball2000,game=$GAME,roms-dir=$BUILD
UPDATE=$(cat "$BUILD/$GAME/update.txt" 2>/dev/null)
if [ -n "$UPDATE" ]; then
    NV=$NV-$UPDATE
    MACHINE+=,update=$(echo "$BUILD/$GAME/update"/*)
fi
MACHINE+=,savedata-dir=$NV

bash "$P2K_TOOLS/killgame.sh" >/dev/null 2>&1
rm -rf --one-file-system "$P2K_RIG"
[ "${P2K_FRESH:-0}" = 1 ] && rm -rf "$NV"
mkdir -p "$P2K_RIG" "$NV"
echo "$BUILD" > "$P2K_RIG/build"
echo "$GAME" > "$P2K_RIG/title"
echo "$NAME" > "$P2K_RIG/name"
echo "$VISIBLE" > "$P2K_RIG/visible"
touch "$BUILD/.used"
python3 "$P2K_TOOLS/ballminder.py" --write-keymap "$P2K_RIG/keys.yaml" "$GAME" &&
    python3 "$P2K_TOOLS/ballminder.py" --write-table "$P2K_RIG/switches.json" "$GAME" || exit 1
mkfifo "$P2K_RIG/lpt"
SOUND=()
if [ "$AUDIO" = 1 ]; then
    mkfifo "$P2K_RIG/audio.fifo"
    # through ALSA: SDL's own file driver (2.30) refuses to write into a pipe
    python3 "$P2K_TOOLS/../pbio_emu/pbioaudio.py" --fifo "$P2K_RIG/audio.fifo" --rig "$P2K_RIG" \
        --conf "$P2K_RIG/asound.conf" && echo "pcm.null { type null }" >> "$P2K_RIG/asound.conf" || exit 1
    SOUND=(SDL_AUDIODRIVER=alsa "ALSA_CONFIG_PATH=$P2K_RIG/asound.conf")
elif [ -n "${P2K_AUDIO_FILE:-}" ]; then
    : > "$P2K_RIG/audio.raw"
    ln -sf "$P2K_RIG/audio.raw" "$P2K_AUDIO_FILE"
    SOUND=(SDL_AUDIODRIVER=disk "SDL_DISKAUDIOFILE=$P2K_RIG/audio.raw")
else
    SOUND=(SDL_AUDIODRIVER=dummy)
fi
if [ "$VISIBLE" = 1 ]; then
    SOUND+=(SDL_VIDEODRIVER=x11 "DISPLAY=${P2K_DISPLAY:-:0}")
else
    SOUND+=(SDL_VIDEODRIVER=dummy)
fi
chown -R "$P2K_USER": "$NV" "$P2K_RIG" 2>/dev/null

if [ "$AUDIO" = 1 ]; then               # the relay first: the emulator waits for somebody to read the pipe
    P2K_MARK=$P2K_RIG setsid -f bash "$P2K_TOOLS/../cgc_emu/sound.sh" "$P2K_RIG/audio.fifo" "$P2K_RIG" \
        "$NAME" "${PAD_AUDIO_CTL:-}" < /dev/null > "$P2K_RIG/audio.log" 2>&1
    for _ in $(seq 1 50); do grep -q ' fifo ' "$P2K_RIG/audio.log" && break; sleep 0.1; done
fi

# ---- the ball minder first: the emulator waits for a reader of its trace
P2K_MARK=$P2K_RIG setsid -f setpriv --reuid "$P2K_USER" --regid "$P2K_USER" --clear-groups \
    python3 "$P2K_TOOLS/ballminder.py" "$GAME" "$P2K_RIG" < /dev/null > "$P2K_RIG/minder.log" 2>&1

# ---- the game.  Detached whole (setsid -f, stdin closed), so it outlives the wsl.exe that started this.
cd "$P2K_RIG" || exit 1
setsid -f unshare -m -n --propagation private \
    setpriv --reuid "$P2K_USER" --regid "$P2K_USER" --clear-groups \
    env P2K_MARK="$P2K_RIG" HOME="$P2K_RIG" LD_LIBRARY_PATH="$P2K_TOOLS/prebuilt" "${SOUND[@]}" \
    P2K_SCREENSHOT_DIR="$P2K_RIG" P2K_DCS_ENGINE=adsp-hybrid-thread P2K_DCS_AUDIO=1 \
    P2K_DCS_SOUND_FLASH="$BUILD/$GAME/28f800.rom" P2K_LPT_DEVICE=emulated P2K_LPT_INPUT=physical \
    P2K_LPT_TRACE_FILE="$P2K_RIG/lpt" P2K_SWITCH_KEYMAP="$P2K_RIG/keys.yaml" P2K_SPEED_TARGET_PERCENT=100 \
    P2K_NO_AUTO_UPDATE=1 P2K_NO_UART_STDERR=1 \
    "$QEMU" -name "$NAME" -M "$MACHINE" -no-reboot -m 16 \
    -nic none -display sdl -rtc base=localtime \
    -serial unix:"$P2K_RIG/uart",server=on,wait=off -qmp unix:"$P2K_RIG/qmp",server=on,wait=off \
    -monitor unix:"$P2K_RIG/mon",server=on,wait=off \
    -audio driver=sdl,out.frequency=48000,out.channels=2,out.format=s16 \
    < /dev/null > "$P2K_RIG/game.out" 2>&1
for _ in $(seq 1 50); do
    p=$(p2k_find_game)
    [ -n "$p" ] && { echo "$p" > "$P2K_RIG/game.pid"; break; }
    sleep 0.1
done

# ---- the Sound and video log (PAD-2754), for the app: what the game tells its sound board, read beside it
. "$P2K_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$P2K_RIG"
if [ -n "$PLAYLOG_ENV" ]; then
    if [ -f "$BUILD/$GAME/28f800.rom" ]; then
        # as root: nobody else may read another program's memory
        P2K_MARK=$P2K_RIG setsid -f python3 "$P2K_TOOLS/playlog.py" "$P2K_RIG" "$BUILD/$GAME/28f800.rom" \
            < /dev/null > "$P2K_RIG/playlog.log" 2>&1
    else
        playlog_off "$P2K_RIG" "This game plays without sound: its zip has no copy of the sound board's 28F800 chip."
    fi
fi
fail() { echo "run_game.sh: $1:" >&2; tail -n 20 "$P2K_RIG/game.out" "$P2K_RIG/minder.log" >&2 2>/dev/null; exit 1; }
p2k_game_alive || fail "the emulator did not start"

# ---- up to attract mode
python3 "$P2K_TOOLS/ballminder.py" --wait "$P2K_RIG" 180 || {
    p2k_game_alive || fail "the emulator stopped while the game started"
    fail "the game did not reach attract mode"
}
sleep 6                         # "TESTING...": it tries its coils first, and takes no Start until that is done
p2k_game_alive || fail "the emulator stopped while the game started"
touch "$P2K_RIG/ready"
echo "Ready: $(basename "$BUILD")${UPDATE:+, game update $UPDATE}, slot $P2K_SLOT"
rigboard_post p2k "$P2K_SLOT" "$(p2k_game_pid)" "$(basename "$BUILD")" "$NAME" "$VISIBLE" "$AUDIO"
