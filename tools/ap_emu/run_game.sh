#!/bin/bash
# run_game.sh <build> [--visible] [--audio]
#
# Start an American Pinball game on this PC, on the game's own FakePinPROC
# and pySDL2 desktop display (py/aprun.py).  <build> is a folder prepare.py
# made (a name under $AP_CACHE or a path).  Run as root; it drops to
# $AP_USER itself.  Returns once the game's run loop is going (or it died).
#
#   --visible    draw on the WSLg desktop instead of the slot's hidden Xvfb
#                display (the default: windows popping up are disruptive;
#                shot.sh shows a hidden run)
#   --audio      play sound through WSLg's PulseAudio (default: SDL's disk
#                writer into /dev/null - the game still opens its mixer)
#                PAD_AUDIO_CTL (the app's audio_ctl.json, a WSL path) makes
#                its level follow the app's Volume / Mute, live (apvol.py)
#
# PAD_TITLE (the game's name, "Legends of Valhalla") and PAD_LABEL (whose
# run, "PAD-292") title a visible run's windows "<label> - <title>".
#
# The game runs in $AP_RIG/game, a hard-linked copy of the build (it writes
# its audits, settings and logs there, never into the cache), seen by the
# game at its machine path /game/<machine_dir> in a private mount namespace
# (the code reaches for /game/houdini/assets/..., /game/local_config/), so
# several slots can each have their own /game.
# Switches: sw.py.  Picture: shot.sh.  Stop: killgame.sh.
set -u
. "$(dirname "$0")/appath.sh"
# PAD_SAVES=1: a run that can be saved, in a container of its own (PAD-2523)
box_wanted && exec bash "$AP_TOOLS/../xbox_emu/box.sh" ap run_game.sh "$@"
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
case "$BUILD" in /*) ;; "") ;; *) BUILD=$AP_CACHE/$BUILD ;; esac
[ -n "$BUILD" ] && [ -f "$BUILD/launcher" ] || { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.py)" >&2; exit 2; }
[ -x "$AP_PY/bin/python2" ] || { echo "run_game.sh: no $AP_PY (setup.sh)" >&2; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $AP_USER itself)" >&2; exit 2; }
[ -n "$AP_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }

bash "$AP_TOOLS/killgame.sh" >/dev/null 2>&1
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")

# PAD-2616: the app's drawn room follows a run that has PAD's code
[ -f "$AP_TOOLS/../spike2_emu/rig_room.sh" ] && . "$AP_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$AP_RIG"
rm -rf "$AP_RIG"
G=$AP_RIG/game
mkdir -p "$AP_RIG/local_config"
cp -al "$(realpath "$BUILD")" "$G"
LAUNCHER=$(cat "$BUILD/launcher")
# Which Python: the bytecode says (2.7's magic is 03f3; Galactic Tank
# Force's 2026 build is 3.14, 2b0e, and ships its sources too).
GPY=$AP_PY/bin/python2
if [ "$(find "$BUILD" -maxdepth 3 -name '*.pyc' -print -quit | xargs -d '\n' head -c 2 | od -An -tx1 | tr -d ' ')" != 03f3 ]; then
    GPY=$AP_PY3/bin/python3
fi
[ -x "$GPY" ] || { echo "run_game.sh: no $GPY (setup.sh)" >&2; exit 2; }
MDIR=$(cat "$BUILD/machine_dir" 2>/dev/null || "$AP_PY/bin/python2" "$AP_TOOLS/py/machinedir.py" "$BUILD")
LSUB=$(dirname "$LAUNCHER")                 # "." or the game folder (oktoberfest)
# Houdini's launcher installs `codeupdate`/`dumplogs` into /usr/bin and
# writes /etc/osversion when both sit beside it (a one-time OS update);
# the rig's copy goes without them.
rm -f "$G/$LSUB/codeupdate" "$G/$LSUB/dumplogs"
# procgame reads ../local_config/config.yaml first (from the folder it runs
# in); on the machine that is /game/local_config, the settings folder.
# The game RUNS in the folder that holds its assets/ (asset paths are
# relative to it), which is not always the launcher's: Galactic Tank Force's
# launcher.py sits above tank/, which has assets/ and a copy of config/.
ADIR=$G/$LSUB
if [ ! -d "$ADIR/assets" ]; then
    for d in "$G"/*/; do [ -d "$d/assets" ] && { ADIR=${d%/}; break; }; done
fi
# PAD-2375: ...unless the launcher moves there by itself (Tank before 26.07:
# os.chdir("./tank")): then the game starts beside the launcher.
CDIR=$ADIR
grep -qE '^os\.chdir\(' "$G/$LAUNCHER" && CDIR=$G/$LSUB
# An A/V-controller title's launcher sets USING_AVCONTROLLER to "1" (below);
# Legends of Valhalla's sets it to "0" and draws itself.
AVC=0; grep -qE "USING_AVCONTROLLER['\"]\] *= *['\"]1" "$G/$LAUNCHER" && AVC=1
AP_AVC=$AVC AP_VISIBLE=$VISIBLE "$AP_PY/bin/python2" "$AP_TOOLS/py/mkconfig.py" "$G/$LSUB" \
    "$ADIR/../local_config/config.yaml" "$AP_PY/lib" "$ADIR" > "$AP_RIG/rig.log"
# procgame is already read by the time such a launcher moves: the settings it finds from here are the same ones.
if [ "$CDIR" != "$ADIR" ]; then
    mkdir -p "$AP_RIG/local_config"; cp "$ADIR/../local_config/config.yaml" "$AP_RIG/local_config/config.yaml"
fi
mkfifo "$AP_RIG/input"
echo "$BUILD" > "$AP_RIG/build"
touch "$BUILD/used"                         # the Cache window's "Last played"
echo "$VISIBLE" > "$AP_RIG/visible"
echo "${PAD_TITLE:-}" > "$AP_RIG/title"
echo "${PAD_LABEL:-PAD} - ${PAD_TITLE:-$(basename "$BUILD")}" > "$AP_RIG/window_title"
# PAD-2376: a replay's machine settings (AP_SETTINGS=<a folder in local_config's form); config.yaml stays the rig's
if [ -n "${AP_SETTINGS:-}" ] && [ -d "$AP_SETTINGS" ]; then
    tar -C "$AP_SETTINGS" --exclude=./config.yaml -cf - . | tar -C "$AP_RIG/local_config" -xf - \
        && echo "run_game.sh: the settings of $AP_SETTINGS"
fi
mkdir -p "$AP_RIG/logs"                     # the runtime's record of each game (pad_input_trace)
. "$AP_TOOLS/../replay/clock.sh"
replay_clock "$AP_RIG" "aprun.py|/apiav"
chown -R "$AP_USER": "$AP_RIG"

if [ $VISIBLE = 1 ]; then
    DISP=${DISPLAY:-:0}
else
    DISP=$AP_DISPLAY
    # -noreset: Xvfb otherwise resets when its last client goes, and a
    # connection arriving meanwhile fails (tools/dp_emu learned it).
    # 2720x1560: Barry-O's BBQ Challenge's 800x480 HUD sits at 1920,1080
    # (its screens.json), beside and below the 1920x1080 main screen.
    setsid -f Xvfb -nolisten tcp "$DISP" -screen 0 2720x1560x24 -noreset $(box_fb "$AP_RIG") \
        < /dev/null > "$AP_RIG/xvfb.log" 2>&1
    for _ in $(seq 1 50); do [ -e "/tmp/.X11-unix/X${DISP#:}" ] && break; sleep 0.1; done
    pgrep -xf "Xvfb -nolisten tcp $DISP .*" | head -1 > "$AP_RIG/xvfb.pid"
fi
echo "$DISP" > "$AP_RIG/display"

AV_SOUND=""
if [ $AUDIO = 1 ] && [ -S /mnt/wslg/PulseServer ]; then
    # No shared memory with WSLg's PulseAudio: it runs in WSLg's own distro,
    # whose /dev/shm this one cannot see, and the envs' libpulse (no memfd)
    # then fails the whole connection ("shm_open() failed" -> "Could not
    # connect to PulseAudio", and SkeletonGame refuses to start).
    echo 'enable-shm = no' > "$AP_RIG/pulse-client.conf"
    AUDIO_ENV="SDL_AUDIODRIVER=pulse PULSE_SERVER=unix:/mnt/wslg/PulseServer PULSE_CLIENTCONFIG=$AP_RIG/pulse-client.conf"
elif [ -n "${PAD_BOX:-}" ]; then      # a run that can be saved: into the box's pipe (PAD-2523)
    AUDIO_ENV="SDL_AUDIODRIVER=alsa ALSA_CONFIG_PATH=$PAD_BOX/asound.conf"
    if [ $AVC = 1 ]; then
        # an A/V title's sound is apiav's, whose SDL has no ALSA: it writes
        # the pipe itself (box.sh: at its own rate); the game's Python is mute
        AUDIO_ENV="SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=/dev/null"
        AV_SOUND="SDL_AUDIODRIVER=disk SDL_AUDIO_DRIVER=disk SDL_DISKAUDIOFILE=$PAD_BOX/audio.fifo SDL_AUDIO_DISK_OUTPUT_FILE=$PAD_BOX/audio.fifo SDL_AUDIO_DISK_TIMESCALE=0"
    fi
else
    # no delay is named: the silent driver then keeps time as a sound card does (PAD-2489: a caption stays while its
    # callout plays)
    AUDIO_ENV="SDL_AUDIODRIVER=disk SDL_DISKAUDIOFILE=/dev/null"
    if [ -n "${PAD_CLIP:-}" ]; then      # PAD-2376: still muted, kept for a video of a recorded game
        . "$(dirname "$0")/../spooky_emu/clipsound.sh"
        if [ $AVC = 1 ]; then            # apiav's own sound, bare floats (see above)
            clip_sound sdl "$AP_RIG" "$AP_USER" "$PAD_CLIP" "44100 2 f32" || exit 1
            F=$AP_RIG/pad_audio.fifo
            AV_SOUND="SDL_AUDIODRIVER=disk SDL_AUDIO_DRIVER=disk SDL_DISKAUDIOFILE=$F SDL_AUDIO_DISK_OUTPUT_FILE=$F SDL_AUDIO_DISK_TIMESCALE=0"
        else
            clip_sound alsa "$AP_RIG" "$AP_USER" "$PAD_CLIP" || exit 1
            AUDIO_ENV="SDL_AUDIODRIVER=alsa $CLIP_ENV"
        fi
    fi
fi

# /game as the machine has it, private to this run: the build at
# /game/<machine_dir>, the rig's settings folder at /game/local_config, and
# procgame's fallback font folder (/game/houdini/assets/dmd/fonts, in every
# title's framework) from the title's own fonts when it is not Houdini.
# The empty /game on the host is only a mount point.
mkdir -p /game
GM=/game/$MDIR
PYP=$AP_TOOLS/py:$GM/$LSUB:$GM
[ -d "$G/ApiLib" ] && PYP=$PYP:$GM/ApiLib
FONTS=""
if [ "$MDIR" != houdini ]; then
    # Every AP machine's OS image was made on a Houdini, so that folder is
    # there whatever the title; its fonts are not in the other titles'
    # packages.  The title's own Courier/Impact when it has them, else
    # DejaVu Sans (setup.sh) standing in - it only draws fallback text.
    FONTS=$AP_RIG/fonts
    mkdir -p "$FONTS"
    for f in Courier.ttf Impact.ttf; do
        src=$(find "$G" -maxdepth 5 -type f -name "$f" -path '*assets*' | head -1)
        if [ -n "$src" ]; then cp "$src" "$FONTS/$f"; else cp "$AP_PY/fonts/DejaVuSans.ttf" "$FONTS/$f"; fi
        # ...and the framework's first try is assets/dmd/fonts/ in the folder
        # it runs in (Hot Wheels' launcher moves into hotWheels/): the rig's
        # copy gets them in every game folder that has assets/.
        for d in "$G/$LSUB" "$G"/*/; do
            [ -d "$d/assets" ] || continue
            mkdir -p "$d/assets/dmd/fonts"
            [ -e "$d/assets/dmd/fonts/$f" ] || { cp "$FONTS/$f" "$d/assets/dmd/fonts/$f"; chown -R "$AP_USER": "$d/assets/dmd/fonts"; }
        done
    done
    chown -R "$AP_USER": "$FONTS"
fi
# The A/V-controller titles (Hot Wheels on): the launcher sets
# USING_AVCONTROLLER and the game draws and plays nothing itself - it sends
# commands over localhost TCP to AP's native `apiav`, which the machine's
# xinitrc starts first: `apiav -d <game>/assets -x &` in the game folder.
# apiav's GStreamer/SDL2 come from their own env ($AP_AV, setup.sh).
AV=""; AV_PRELOAD=""
if [ $AVC = 1 ] && [ -x "$G/apiav" ]; then
    AV="$GM/apiav -d $GM${ADIR#$G}/assets -x"
    echo 1 > "$AP_RIG/av"
    # The game reaches it at localhost:16726, fixed: one A/V title at a time
    # across all slots.  (A network namespace per slot would lift that, but
    # PAD-Runtime's /tmp/.X11-unix is WSLg's read-only mount, so Xvfb serves
    # only on its abstract socket, which a network namespace cannot see.)
    if awk '$4 == "0A" && $2 ~ /:4156$/ {f=1} END {exit !f}' /proc/net/tcp; then
        echo "run_game.sh: another slot's apiav holds port 16726 (one A/V title at a time)" >&2
        exit 9          # watch.sh passes it on: the app says why
    fi
    # apquit.so: closing an apiav window ends it (apiav ignores SDL's close
    # events; apquit.c).  It ships built (PAD-2706); a changed source is
    # compiled here, once, against the env's SDL headers.
    QUIT=$AP_ROOT/apquit.so
    if [ ! -f "$QUIT" ] || [ "$AP_TOOLS/apquit.c" -nt "$QUIT" ]; then
        [ -f "$AP_TOOLS/../spike2_emu/prebuilt.sh" ] && . "$AP_TOOLS/../spike2_emu/prebuilt.sh" || pad_prebuilt_ok() { return 1; }
        if pad_prebuilt_ok "$AP_TOOLS/prebuilt" quit; then
            pad_prebuilt_put "$AP_TOOLS/prebuilt" apquit.so "$QUIT"
        else
            gcc -shared -fPIC -O2 -I"$AP_AV/include" -o "$QUIT" "$AP_TOOLS/apquit.c" -ldl \
                || echo "run_game.sh: could not build apquit.so - an apiav window's X will do nothing" >&2
        fi
    fi
    [ -f "$QUIT" ] && AV_PRELOAD="LD_PRELOAD=$QUIT" || AV_PRELOAD=""
fi
# PAD-1677: PADVM_DIR=<folder> plays a video mode in the game: tools/padvm/padvm_py.so is preloaded into the
# game's Python and runs the folder's padvm_proc.py there (the runtime: buttons, flippers, ball, play, picture,
# score), from the folder plugins/ap/video_modes.py builds, copied into the rig as the game's user's: $AP_RIG/vm.
VM_ENV=""
[ -n "$CLOCK_SO" ] && VM_ENV="LD_PRELOAD=$CLOCK_SO"
if [ -n "${PADVM_DIR:-}" ] && [ -d "$PADVM_DIR" ]; then
    rm -rf "$AP_RIG/vm"; cp -r "$PADVM_DIR" "$AP_RIG/vm"; chown -R "$AP_USER": "$AP_RIG/vm"
    cp -f "${PADVM_SO:-$AP_TOOLS/../padvm/padvm_py.so}" "$AP_RIG/padvm_py.so" && chmod 755 "$AP_RIG/padvm_py.so"
    VM_ENV="PADVM_DIR=$AP_RIG/vm LD_PRELOAD=$CLOCK_PRE$AP_RIG/padvm_py.so"
    echo "run_game.sh: video mode folder $AP_RIG/vm (from $PADVM_DIR)"
fi
# PAD-2155: PADMODES_DIR=<folder> (the Modes tab's pad/ folder: the runtime and the modes) plays custom modes in the
# game the way the machine does: the folder goes beside the launcher as pad/, and the launcher gets the loader its
# game-code package carries (tools/proc_modes/procloader.py), in the rig's copy only (the hard link is broken first).
# PADMODES_PORT=1 has the runtime write the title's port report to $AP_RIG/padmodes_port.json.
# PAD-2427: a watched Try it (watch.id beside the modes) has its Blocks modes keep their files in $AP_RIG/blk, where
# blkwatch.sh reads them. Made anew at every start.
# PAD-2754: PAD_PLAYLOG=1 writes down what the game plays (the app's Sound and video log): py/aprun.py puts the hook in
. "$AP_TOOLS/playlog.sh"
playlog_begin "$AP_RIG"
if [ -n "$PLAYLOG_ENV" ]; then
    mkdir -p "$AP_RIG/playlog"
    cp "$AP_TOOLS/../proc_modes/padplaylog.py" "$AP_RIG/playlog/"
    chown -R "$AP_USER": "$AP_RIG/playlog"
    PLAYLOG_ENV="$PLAYLOG_ENV PAD_PLAYLOG_PY=$AP_RIG/playlog"
fi
MODES_ENV=""
rm -rf "$AP_RIG/blk"
if [ -n "${PADMODES_DIR:-}" ] && [ -d "$PADMODES_DIR" ]; then
    LDIR=$(dirname "$G/$LAUNCHER")
    rm -rf "$LDIR/pad"; cp -r "$PADMODES_DIR" "$LDIR/pad"; chown -R "$AP_USER": "$LDIR/pad"
    room_stage "$AP_RIG" "$LDIR/pad/modes" "$AP_RIG/padmodes.log"
    python3 "$AP_TOOLS/../proc_modes/procloader.py" "$G/$LAUNCHER" && chown "$AP_USER": "$G/$LAUNCHER"
    MODES_ENV="PAD_MODES_LOG=$AP_RIG/padmodes.log PAD_INPUT_TRACE=$AP_RIG/logs/pad_input_trace"
    [ -n "${PAD_TRACE_SCORES:-}${PAD_CLIP:-}" ] && MODES_ENV="$MODES_ENV PAD_TRACE_SCORES=1"     # the score a video shows
    # PAD-2492: a mode's video mode on an apiav title is played and drawn in apiav, as its update has it
    if [ -n "$AV" ] && ls "$LDIR/pad/vm/"*.vmcfg >/dev/null 2>&1; then
        PADIN="$GM${LDIR#$G}/pad"
        AV_PRELOAD="LD_PRELOAD=$PADIN/padvm_pbio.so${AV_PRELOAD:+:${AV_PRELOAD#LD_PRELOAD=}} PADVM_DIR=$PADIN/vm"
    fi
    # PAD-2497: themes on an apiav title: apiav starts on the saved theme's files, as its update has it
    if [ -n "$AV" ] && [ -f "$LDIR/pad/avtheme.sh" ]; then
        AV="/bin/sh $GM${LDIR#$G}/pad/avtheme.sh $GM${LDIR#$G}/pad $AV"
    fi
    if [ -f "$PADMODES_DIR/watch.id" ]; then
        mkdir -p "$AP_RIG/blk"; chmod 777 "$AP_RIG/blk"
        cp "$PADMODES_DIR/watch.id" "$AP_RIG/blk/watch.id"
        MODES_ENV="$MODES_ENV PAD_BLK_DIR=$AP_RIG/blk"
    fi
    echo "run_game.sh: custom modes in $LDIR/pad (from $PADMODES_DIR)"
fi
[ "${PADMODES_PORT:-0}" = 1 ] && MODES_ENV="$MODES_ENV PADMODES_PORT=$AP_RIG/padmodes_port.json"
if [ -n "$PLAYLOG_ENV" ] && [ -n "$AV" ] && playlog_so "$AP_RIG"; then     # apiav plays by itself: listened to there
    AV_PRELOAD="LD_PRELOAD=$PLAYLOG_SO${AV_PRELOAD:+:${AV_PRELOAD#LD_PRELOAD=}} PAD_PLAYLOG_FILE=$AP_RIG/played.jsonl PAD_PLAYLOG_OPENS=1"
fi
if [ -n "$CLOCK_SO" ]; then                 # apiav draws the films: on the same clock, or they part from the game
    case "$AV_PRELOAD" in
        *LD_PRELOAD=*) AV_PRELOAD=${AV_PRELOAD/LD_PRELOAD=/LD_PRELOAD=$CLOCK_PRE} ;;
        *) AV_PRELOAD="LD_PRELOAD=$CLOCK_SO $AV_PRELOAD" ;;
    esac
fi
cat > "$AP_RIG/ns.sh" <<EOF
mount -t tmpfs -o mode=755 tmpfs /game || exit 1
mkdir -p "$GM" /game/local_config
mount --bind "$G" "$GM"
mount --bind "$AP_RIG/local_config" /game/local_config
if [ -n "$FONTS" ]; then
    mkdir -p /game/houdini/assets/dmd/fonts
    mount --bind "$FONTS" /game/houdini/assets/dmd/fonts
fi
RUN="runuser -u $AP_USER -- env -i PATH=$(dirname "$GPY"):/usr/local/bin:/usr/bin:/bin HOME=$AP_RIG USER=$AP_USER LANG=C.UTF-8 DISPLAY=$DISP $AUDIO_ENV $CLOCK_ENV AP_LOG=$AP_RIG/rig.log AP_TITLE_FILE=$AP_RIG/window_title${AP_WIRE_LOG:+ AP_WIRE_LOG=$AP_WIRE_LOG}"
if [ -n "$AV" ]; then
    cd "$GM${ADIR#$G}" || exit 1
    \$RUN $AV_SOUND LD_LIBRARY_PATH=$AP_AV/lib GST_PLUGIN_SYSTEM_PATH=$AP_AV/lib/gstreamer-1.0 \\
        GST_REGISTRY=$AP_RIG/gst-registry.bin AP_FIFO=$AP_RIG/input $AV_PRELOAD $AV > "$AP_RIG/apiav.out" 2>&1 &
    sleep 2
fi
cd "$GM${CDIR#$G}" || exit 1
\$RUN PYTHONPATH="$PYP" PYSDL2_DLL_PATH="$AP_PY/lib" \\
    AP_FIFO="$AP_RIG/input" AP_PIDFILE="$AP_RIG/game.pid" $VM_ENV $MODES_ENV $PLAYLOG_ENV \\
    "$GPY" -u "$AP_TOOLS/py/aprun.py" "$(realpath --relative-to="$CDIR" "$G/$LAUNCHER")" &
# The game and apiav go together: when either ends - the game's window X
# (aprun.py quits on it), apiav's window closed, a crash - the other is
# stopped, so no window of the run is left behind (PAD-292).
GAME=\$!
if [ -n "$AV" ]; then
    PAD_SLOT=$AP_SLOT . "$AP_TOOLS/appath.sh"
    # apiav.pad: a PAD video mode package's apiav behind its starting script (PAD-1677)
    while kill -0 \$GAME 2>/dev/null && pgrep -f '^$GM/apiav(\.pad)? ' >/dev/null; do sleep 1; done
    for p in \$(ap_slot_pids); do kill -TERM \$p 2>/dev/null; done
fi
wait \$GAME
EOF
# Detached whole (setsid -f, stdin closed): a child of runuser dies with the
# wsl.exe that started this (tools/bof_emu learned it).
setsid -f unshare -m --propagation private bash "$AP_RIG/ns.sh" \
    < /dev/null > "$AP_RIG/game.out" 2>&1
# The app's Volume / Mute, live: apvol.py holds this slot's streams (the
# game's, apiav's) at the level in the control file every Emulate tab writes.
# It waits for the game, and ends with it.
if [ $AUDIO = 1 ] && [ -n "${PAD_AUDIO_CTL:-}" ] && [ -S /mnt/wslg/PulseServer ]; then
    setsid -f python3 "$AP_TOOLS/apvol.py" --ctl "$PAD_AUDIO_CTL" --rig "$AP_RIG" \
        --pactl "$AP_AV/bin/pactl" --client-conf "$AP_RIG/pulse-client.conf" \
        < /dev/null >> "$AP_RIG/apvol.log" 2>&1
fi

# Up = its run loop started (aprun.py logs it; the window comes first).  A
# big title loads its assets for a minute or more before that.
for i in $(seq 1 3000); do
    grep -q '^[0-9:]* run_loop' "$AP_RIG/rig.log" && break
    # gone = its start script ended too: a busy PC can take longer than this to get to the game
    [ "$i" -gt 50 ] && ! ap_game_alive && ! pgrep -f "^bash $AP_RIG/ns.sh" >/dev/null && break
    sleep 0.1
done
if ap_game_alive && grep -q '^[0-9:]* run_loop' "$AP_RIG/rig.log"; then
    echo "Ready: $(basename "$BUILD") (/game/$MDIR), slot $AP_SLOT, display $DISP$([ -n "$AV" ] && echo ", apiav")"
    rigboard_post ap "$AP_SLOT" "$(ap_game_pid)" "$(basename "$BUILD")" "${PAD_TITLE:-}" "$VISIBLE" "$AUDIO"
else
    echo "run_game.sh: the game did not come up:" >&2
    tail -20 "$AP_RIG/game.out" >&2
    exit 1
fi
