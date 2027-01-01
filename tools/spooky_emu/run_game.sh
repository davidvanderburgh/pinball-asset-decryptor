#!/bin/bash
# run_game.sh <build> [--visible] [--audio]
#
# Start a Spooky Warden-era game (spktitles.py: Beetlejuice, Scooby-Doo,
# Texas Chainsaw Massacre, Evil Dead, Looney Tunes) on this PC, on the rig's
# emulated Warden board (spkwarden.py).  <build> is a folder prepare.sh made
# (a name under $SPK_CACHE or a path).  Run as root; it drops to $SPK_USER
# itself.  Returns once the game reached attract mode (or it died).
#
#   --visible    draw on the WSLg desktop instead of the slot's hidden Xvfb
#                display (the default: windows popping up are disruptive;
#                shot.sh shows a hidden run)
#   --audio      play sound through WSLg's PulseAudio (default: no audio
#                device - the game runs silent).  PAD_AUDIO_CTL (the app's
#                audio_ctl.json, a WSL path) makes its level follow the
#                app's Volume / Mute, live (spkvol.py)
#
# The game sees the machine's /game in a private mount namespace.  /game
# itself is $NV/game (SPK_MACHINE=1: $SPK_GAME_DIR), kept between runs,
# because that is where the games keep settings, audits and high scores - each in folders of its own
# choosing (code/config, audits, game_settings...).  Bound over it:
#   /game/code/uptest   the game, hard-linked into $SPK_RIG/game (the game
#                       writes marker files beside itself, never the cache)
#   /game/code/assets   its media, for the titles that keep it apart
#                       (Texas Chainsaw, Evil Dead)
#   /game/logs, /game/tmp, /game/media, /game/backup, /game/update  per run
# and its own hostname ("pad-rig-<slot>"): Beetlejuice is in its built-in
# VIRTUAL mode unless the hostname says "haunted-mansion".  The other titles
# have no such mode, so the machine's root and power commands they shell
# out to (sudo, unlock-root, reboot, avrdude, timedatectl...) are no-ops
# first on the game's PATH, logged to $SPK_RIG/shell.log.
# Switches: sw.py.  Picture: shot.sh.  Stop: killgame.sh.
#
# SPK_MACHINE=1 (machine_sim.sh, the multi-boot proof, PAD-980): the game is
# INSTALLED in /game ($SPK_GAME_DIR/code/...) the way a machine's own update
# install leaves it, and nothing is bound over /game/code - one file system,
# as on the cabinet, so the multi-boot launcher's renames between /game/code
# and /game/pad are the machine's.  <build> still names the stock build the
# title's rig settings come from.  SPK_GAME_DIR is the proof's own folder,
# never the slot's settings: the launcher keeps the stock game whole in
# /game/pad/b0 (5 GB for Beetlejuice), and in the settings folder that stayed
# for good (PAD-1755: 17.8 GB in nv1).  A plain run clears such an install
# from its own settings folder.
set -u
. "$(dirname "$0")/spkpath.sh"
# PAD_SAVES=1: a run that can be saved, in a container of its own (PAD-2523)
box_wanted && exec bash "$SPK_TOOLS/../xbox_emu/box.sh" spooky run_game.sh "$@"
ARGS=("$@")             # a start again on the CPU runs this script again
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
case "$BUILD" in /*) ;; "") ;; *) BUILD=$SPK_CACHE/$BUILD ;; esac
[ -n "$BUILD" ] && { [ -x "$BUILD/main.x86_64" ] || [ -x "$BUILD/uptest/main.x86_64" ]; } ||
    { echo "run_game.sh: not a prepared build: ${BUILD:-<none>} (prepare.sh)" >&2; exit 2; }
[ -f "$SPK_SHIM" ] || { echo "run_game.sh: no $SPK_SHIM (build.sh)" >&2; exit 2; }
AUDIO=$(rigboard_audio "$VISIBLE" "$AUDIO")
[ "$(id -u)" = 0 ] || { echo "run_game.sh: run as root (it drops to $SPK_USER itself)" >&2; exit 2; }
[ -n "$SPK_USER" ] || { echo "run_game.sh: no ordinary user account to run the game as" >&2; exit 2; }

# Which game: prepare.sh wrote it; a cache from before it did is Beetlejuice.
TITLE=$(cat "$BUILD/.pad_title" 2>/dev/null || echo bj)
tget() { python3 "$SPK_TOOLS/spktitles.py" get "$TITLE" "$1"; }
ENGINE=$(tget engine); LAYOUT=$(tget layout)
SPK_TITLE_KEY=$TITLE; SPK_ATTRACT=$(tget attract); SPK_ATTRACT_IN=$(tget attract_in)
FACTORY=$(tget factory_defaults)
[ -n "$ENGINE" ] || { echo "run_game.sh: unknown title $TITLE" >&2; exit 2; }

bash "$SPK_TOOLS/killgame.sh" >/dev/null 2>&1

rm -rf "$SPK_RIG"
G=$SPK_RIG/game
mkdir -p "$SPK_RIG"/{logs,tmp,media,backup,update,bin,lib}
# The shim and the Godot titles' libXinerama stub are loaded from this slot's
# folder, never from the rig's: an installed app's rig is /mnt/c/Program
# Files/..., and both the launch line below (word-split) and LD_PRELOAD
# itself (a space-separated list) break a path at its spaces - env ran
# "Files/Pinball" and the game never started (PAD-313).
cp "$SPK_SHIM" "$SPK_RIG/spkshim.so"
cp "$SPK_TOOLS"/lib/* "$SPK_RIG/lib/" 2>/dev/null
cp -al "$(realpath "$BUILD")" "$G"
UPTEST=$G; [ "$LAYOUT" = code ] && UPTEST=$G/uptest
# Settings, audits, high scores and the game's home outlive a run, as on a
# machine: per slot and title, outside the rig dir.  SPK_FRESH=1 starts over.
NV=$SPK_ROOT/nv$SPK_SLOT/$TITLE
[ "${SPK_FRESH:-0}" = 1 ] && rm -rf "$NV"
# /game: the slot's settings folder; a machine run's own install folder
GD=$NV/game
if [ "${SPK_MACHINE:-0}" = 1 ]; then
    GD=${SPK_GAME_DIR:?run_game.sh: SPK_MACHINE=1 needs SPK_GAME_DIR, a folder for the install}
    gd_real=$(realpath -m "$GD"); nv_root=$(realpath -m "$SPK_ROOT")/nv
    if [ "${gd_real#"$nv_root"}" != "$gd_real" ]; then
        echo "run_game.sh: SPK_GAME_DIR $GD is in a slot's settings folder: install into the proof's own folder" >&2
        exit 2
    fi
else
    # PAD-1755: a multi-boot proof install left in the settings folder (the
    # launcher's pad/ with the stock game whole, or an update not yet booted).
    # A plain run binds the game over code/uptest and code/assets, so nothing
    # of it is ever used here; the settings, audits and scores stay.
    if [ -d "$GD/pad" ] || [ -e "$GD/code/uptest/main.x86_64" ] || [ -e "$GD/code/uptest/.update_file" ]; then
        echo "run_game.sh: removing a multi-boot proof install from $GD ($(du -shx "$GD/pad" "$GD/code/uptest" "$GD/code/assets" "$GD/backup" 2>/dev/null | awk '{print $1}' | paste -sd+))"
        rm -rf --one-file-system "$GD/pad" "$GD/backup" "$GD/code/uptest" "$GD/code/assets"
    fi
fi
CFG=$GD/code/config
mkdir -p "$CFG" "$GD/audits" "$NV/home"
# An update's config/ (light and asset lists) is the game's, fresh each time.
[ -d "$G/config" ] && cp -a "$G/config/." "$CFG/"
# A machine leaves the factory with its defaults saved (service menu); a
# fresh Beetlejuice settings folder without them stops attract behind a
# "FACTORY DEFAULT SETTINGS HAVE NOT BEEN SAVED" dialog.  {} = the build's own.
[ -n "$FACTORY" ] && [ ! -f "$CFG/$FACTORY" ] && echo '{}' > "$CFG/$FACTORY"
# Files a machine leaves the factory with, from the update's own defaults
# (spktitles "seed": <in /game>:<in the update>).  Halloween without its
# highscores.config writes one from its defaults and then dies syncing it
# through a board it has not opened yet; the file it leaves (vanity awards
# "null") kills every later start too, so that one is replaced.
for s in $(tget seed); do
    dst=$GD/${s%%:*}; src=$G/${s#*:}
    { [ ! -s "$dst" ] || grep -qx null "$dst"; } && [ -f "$src" ] && cp "$src" "$dst"
done
# Scooby-Doo compares ~/.profile with its own and reboots to install it.
[ -f "$UPTEST/_profile" ] && cp "$UPTEST/_profile" "$NV/home/.profile"
chown -R "$SPK_USER": "$NV"
[ "$GD" = "$NV/game" ] || chown -R "$SPK_USER": "$GD"
# sync too (PAD-1387): /game here is the rig's scratch copy, and a sync(1) on
# WSL's shared kernel hangs for good while one superblock never answers (the
# sync wedge) - Scooby-Doo then never gets past "bash command: sync".
for c in sudo unlock-root lock-root reboot shutdown poweroff halt systemctl \
         avrdude timedatectl hwclock swaymsg xrandr wpctl sync; do
    printf '#!/bin/sh\necho "$(date +%%T) %s $*" >> %s/shell.log\nexit 0\n' \
        "$c" "$SPK_RIG" > "$SPK_RIG/bin/$c"
done
# The cabinet's kernel, for a game that picks its PC model by it.
UNAME=$(tget uname)
[ -n "$UNAME" ] && printf '#!/bin/sh\n[ "$*" = -r ] && echo %s && exit 0\nexec /bin/uname "$@"\n' \
    "$UNAME" > "$SPK_RIG/bin/uname"
chmod 755 "$SPK_RIG"/bin/*
echo "$BUILD" > "$SPK_RIG/build"
echo "$TITLE" > "$SPK_RIG/title"
touch "$(realpath "$BUILD")/used"            # the Cache window's "Last played"
echo "$VISIBLE" > "$SPK_RIG/visible"
chown -R "$SPK_USER": "$SPK_RIG"

# The board first: the games open /dev/WARDEN once at start, then retry.
# At real-time priority: Beetlejuice gives each serial write 20 ms, and while
# it loads (or draws on llvmpipe) it has every core busy; an ordinary-priority
# board that misses its turn makes the game reset its board link and stop
# reacting to switches (PAD-266).  The board sleeps in select(), so this
# costs nothing when idle.  Plain nice where chrt is refused.
PRIO="nice -n -10"
chrt -r 10 true 2>/dev/null && PRIO="chrt -r 10"
setsid -f env SPK_MARK="$SPK_RIG" SPK_TITLE="$TITLE" $PRIO runuser -u "$SPK_USER" -- \
    python3 -u "$SPK_TOOLS/spkwarden.py" "$SPK_RIG" < /dev/null > "$SPK_RIG/warden.out" 2>&1
for _ in $(seq 1 50); do [ -s "$SPK_RIG/warden.tty" ] && break; sleep 0.1; done
TTY=$(cat "$SPK_RIG/warden.tty" 2>/dev/null)
[ -n "$TTY" ] || { echo "run_game.sh: the board did not come up:" >&2; cat "$SPK_RIG/warden.out" >&2; exit 1; }
# The virtual playfield's table (the AP window's format; spkswitches.py).
SPK_TITLE=$TITLE python3 "$SPK_TOOLS/spkswitches.py" "$SPK_RIG" || echo "run_game.sh: no switches.json - the virtual playfield will not open" >&2

# The cabinet's screen is 1920x1080; on the desktop a window that size
# would cover it, so a visible run draws at 1280x720 (the games scale).
W=1920; H=1080
if [ $VISIBLE = 1 ]; then
    DISP=${DISPLAY:-:0}
    W=1280; H=720
else
    DISP=$SPK_DISPLAY
    setsid -f Xvfb -nolisten tcp "$DISP" -screen 0 1920x1080x24 $(box_fb "$SPK_RIG") \
        < /dev/null > "$SPK_RIG/xvfb.log" 2>&1
    for _ in $(seq 1 50); do [ -e "/tmp/.X11-unix/X${DISP#:}" ] && break; sleep 0.1; done
    pgrep -xf "Xvfb -nolisten tcp $DISP .*" | head -1 > "$SPK_RIG/xvfb.pid"
fi
echo "$DISP" > "$SPK_RIG/display"
echo "${W}x${H}" > "$SPK_RIG/window"

if [ $AUDIO = 1 ] && [ -S "$SPK_PULSE" ]; then
    AUDIO_ENV="PULSE_SERVER=unix:$SPK_PULSE"; GODOT_AUDIO=PulseAudio
elif [ -n "${PAD_BOX:-}" ]; then      # a run that can be saved: into the box's pipe (PAD-2523)
    AUDIO_ENV="PULSE_SERVER=unix:/nonexistent SDL_AUDIODRIVER=alsa ALSA_CONFIG_PATH=$PAD_BOX/asound.conf"; GODOT_AUDIO=ALSA
else
    AUDIO_ENV="PULSE_SERVER=unix:/nonexistent SDL_AUDIODRIVER=dummy"; GODOT_AUDIO=Dummy
    if [ -n "${SPK_CLIP:-}" ]; then      # PAD-2469: still muted, kept for a video of a replay
        . "$SPK_TOOLS/clipsound.sh"
        clip_sound alsa "$SPK_RIG" "$SPK_USER" "$SPK_CLIP" || exit 1
        AUDIO_ENV="PULSE_SERVER=unix:/nonexistent SDL_AUDIODRIVER=alsa $CLIP_ENV"; GODOT_AUDIO=ALSA
        : > "$SPK_RIG/clip.on"
    fi
fi

LIBS=
if [ "$ENGINE" = godot ]; then
    # Godot 4.1 will not start without a libXinerama (xinerama_stub.c).
    ldconfig -p | grep -q 'libXinerama\.so\.1 ' || LIBS="LD_LIBRARY_PATH=$SPK_RIG/lib"
    # The project asks for Vulkan (Forward+); the compatibility renderer
    # runs on Mesa's OpenGL (the GPU through d3d12, below, or llvmpipe).
    # Its log is stdout.
    RUN="./main.x86_64 --rendering-method gl_compatibility --rendering-driver opengl3 \\
    --windowed --resolution ${W}x${H} --position 0,0 --max-fps 60 \\
    --audio-driver $GODOT_AUDIO >> $SPK_RIG/player.log 2>&1"
else
    RUN="./main.x86_64 -logFile $SPK_RIG/player.log -screen-fullscreen 0 \\
    -screen-width $W -screen-height $H -force-glcore"
fi

# The renderer.  Mesa's llvmpipe (software, on the CPU) was the default and
# drew the game at a crawl on the desktop.  WSL gives Linux the Windows GPU
# (/dev/dxg + /usr/lib/wsl/lib/libd3d12.so) and Mesa's d3d12 driver renders
# OpenGL on it - on WSLg's desktop and on a hidden Xvfb alike.  SPK_GL=
# llvmpipe forces the CPU.  Mesa does NOT fall back by itself: with d3d12
# named and a GPU it cannot use, every GL context is refused ("glx: failed
# to create drisw screen", X_GLXCreateContext BadValue) and the game dies
# before attract - so a start that died that way runs again on llvmpipe
# (PAD-917, the end of this script).  The frame rate: Mesa's HUD samples
# it, draws nothing (GALLIUM_HUD_VISIBLE=false) and appends it to
# $SPK_RIG/hud/fps; status.sh reports the latest.
GL=${SPK_GL:-auto}
if [ "$GL" = auto ]; then
    GL=llvmpipe
    [ -e /dev/dxg ] && [ -e /usr/lib/wsl/lib/libd3d12.so ] && GL=d3d12
fi
echo "$GL" > "$SPK_RIG/gl"
# What a refused GL context leaves in the logs (Mesa/X for Unity, Godot's own).
SPK_GL_REFUSED='glx: failed|X_GLXCreateContext|libGL error|Unable to create .*context|Your video card drivers seem not to support'
mkdir -p "$SPK_RIG/hud"; chown "$SPK_USER": "$SPK_RIG/hud"
GL_ENV="GALLIUM_DRIVER=$GL GALLIUM_HUD=fps GALLIUM_HUD_VISIBLE=false GALLIUM_HUD_PERIOD=1 GALLIUM_HUD_DUMP_DIR=$SPK_RIG/hud"
# WHICH GPU (PAD-1881): d3d12 renders on DXCore's adapter 0, which on a machine
# with an integrated GPU as well as a discrete one is often the integrated one
# (David's Radeon iGPU beside the RTX 5090). gpupick.py names the fast one, as
# Spike 2, Spike 3 and Barrels of Fun do; it prints nothing with one adapter.
# PAD_GL_ADAPTER names another, PAD_GL_ADAPTER=default keeps Mesa's own pick.
# The name has spaces and GL_ENV is pasted into ns.sh below: quoted there.
if [ "$GL" = d3d12 ]; then
    ADAPTER=${PAD_GL_ADAPTER:-$(python3 "$SPK_TOOLS/../spike2_emu/gpupick.py" 2>/dev/null)}
    ADAPTER=${ADAPTER//\'/}
    [ "$ADAPTER" = default ] && ADAPTER=
    [ -n "$ADAPTER" ] && GL_ENV="$GL_ENV MESA_D3D12_DEFAULT_ADAPTER_NAME='$ADAPTER'" \
        && echo "[spooky] rendering on the $ADAPTER"
fi
# libd3d12 lives in /usr/lib/wsl/lib; it joins $LIBS (a Godot title's
# libXinerama stub folder may already be there) - one LD_LIBRARY_PATH.
if [ "$GL" = d3d12 ]; then
    if [ -n "$LIBS" ]; then LIBS="$LIBS:/usr/lib/wsl/lib"; else LIBS="LD_LIBRARY_PATH=/usr/lib/wsl/lib"; fi
fi

# PAD-1309: the multi-boot launcher puts padmenu.so in front of the game (BACK held 3 s (Hold BACK, back_hold=)
# restarts the machine into the menu).  A real reboot from the rig is never right, so every
# run hands it a stand-in that leaves $SPK_RIG/tmp/padmenu.restart (/game/tmp in the run).
# SPK_MENU_SO=<padmenu.so> with SPK_MENU_PROTO=warden|pinotaur and SPK_MENU_SWITCH=<n>
# tries the object on any title (no launcher in the way).
printf '#!/bin/sh\n: > /game/tmp/padmenu.restart\n' > "$SPK_RIG/padmenu_reboot"
chmod 755 "$SPK_RIG/padmenu_reboot"
rm -f "$SPK_RIG/tmp/padmenu.restart"
MENU_PRE=""
MENU_ENV="CODESELECT_REBOOT=$SPK_RIG/padmenu_reboot"
if [ -n "${SPK_MENU_SO:-}" ] && [ -f "$SPK_MENU_SO" ]; then
    cp -f "$SPK_MENU_SO" "$SPK_RIG/padmenu.so" && chmod 755 "$SPK_RIG/padmenu.so"
    MENU_PRE="$SPK_RIG/padmenu.so:"
    MENU_ENV="$MENU_ENV PADMENU_PROTO=${SPK_MENU_PROTO:-warden} PADMENU_SWITCH=${SPK_MENU_SWITCH:-94}"
    echo "run_game.sh: holding BACK ($SPK_MENU_PROTO switch $SPK_MENU_SWITCH) 5 s asks for a restart"
fi

# PAD-1417: custom modes.  The update's own launch line (sway_config, i3_config: the line
# that starts main.x86_64) is what a machine runs, so an LD_PRELOAD on it (a PAD-written
# update: env LD_PRELOAD=/game/code/uptest/pad/padunity.so) is preloaded here too - the run
# is the update's.  SPK_PAD_OVERLAY=<folder> (the Modes tab's Try it) puts that folder at
# the run's uptest/pad and preloads its padunity.so the same way, without a new update.
# SPK_PADMODES_PORT=1 has the runtime write the title's port report to logs/padmodes_port.json.
LAUNCH_PRE=""
for cfg in "$UPTEST/sway_config" "$UPTEST/i3_config"; do
    [ -f "$cfg" ] || continue
    line=$(grep -E '^[[:space:]]*exec[[:space:]].*main\.x86_64' "$cfg" | head -1)
    [ -n "$line" ] || continue
    LAUNCH_PRE=$(printf '%s\n' "$line" | tr ' ' '\n' | sed -n 's/^LD_PRELOAD=//p' | head -1)
    break
done
if [ -n "${SPK_PAD_OVERLAY:-}" ] && [ -f "$SPK_PAD_OVERLAY/padunity.so" ]; then
    rm -rf "$UPTEST/pad"          # a modes build's pad/ is hard-linked to the cache: unlink, never write through
    cp -r "$SPK_PAD_OVERLAY" "$UPTEST/pad" && chmod -R a+rX "$UPTEST/pad"
    LAUNCH_PRE=/game/code/uptest/pad/padunity.so
    echo "run_game.sh: Try it: $SPK_PAD_OVERLAY as uptest/pad"
elif [ -n "${SPK_PAD_OVERLAY:-}" ] && [ -f "$SPK_PAD_OVERLAY/pad_modes.gd" ]; then
    # PAD-1419: the Godot title (Looney Tunes).  Its runtime is one more autoload that
    # override.cfg beside main.x86_64 names, as an update PAD wrote carries it.
    rm -rf "$UPTEST/pad" "$UPTEST/override.cfg"
    cp -r "$SPK_PAD_OVERLAY" "$UPTEST/pad" && chmod -R a+rX "$UPTEST/pad"
    printf '[autoload]\n\nPadModes="*/game/code/uptest/pad/pad_modes.gd"\n' > "$UPTEST/override.cfg"
    chmod a+r "$UPTEST/override.cfg"
    echo "run_game.sh: Try it: $SPK_PAD_OVERLAY as uptest/pad, override.cfg loads pad_modes.gd"
fi
# PAD-2616: the app's drawn room follows a run that has PAD's code (Try it's, or an update's own)
[ -f "$SPK_TOOLS/../spike2_emu/rig_room.sh" ] && . "$SPK_TOOLS/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$SPK_RIG"
if [ -f "$UPTEST/pad/padunity.so" ]; then
    room_stage "$SPK_RIG" "$UPTEST/pad/modes" "$SPK_RIG/logs/padunity.log"
elif [ -f "$UPTEST/pad/pad_modes.gd" ]; then
    # staged only with a scorefeed.cfg (mkspkmodes.py)
    [ -f "$UPTEST/pad/pad_lights.gd" ] || install -m 644 "$SPK_TOOLS/modes/godot/pad_lights.gd" "$UPTEST/pad/pad_lights.gd"
    room_stage "$SPK_RIG" "$UPTEST/pad/modes" "$SPK_RIG/tmp/pad_modes.log"
fi
. "$SPK_TOOLS/../replay/clock.sh"
# PAD-2754: what the game plays, for the app's Sound and video log
. "$SPK_TOOLS/../ap_emu/playlog.sh"
playlog_begin "$SPK_RIG"
[ "$ENGINE" = godot ] && playlog_gd "$SPK_RIG" "$UPTEST/override.cfg"
PLAYLOG_PRE=""
if [ "$ENGINE" != godot ] && [ -n "$PLAYLOG_ENV" ]; then
    if playlog_so "$SPK_RIG" unity; then PLAYLOG_PRE="$PLAYLOG_SO:"
    else playlog_off "$SPK_RIG" "The listener for this game could not be built."; fi
fi
[ "$ENGINE" = godot ] && replay_steps "$UPTEST/override.cfg"
[ -f "$UPTEST/override.cfg" ] && grep -q 'pad_modes.gd' "$UPTEST/override.cfg"     && echo "run_game.sh: override.cfg adds PAD's mode runtime (pad/pad_modes.gd)"
[ -n "$LAUNCH_PRE" ] && echo "run_game.sh: the launch line preloads $LAUNCH_PRE" && LAUNCH_PRE="$LAUNCH_PRE:"
PADMODES_ENV=""
rm -rf "$SPK_RIG/blk"
if [ -n "${SPK_PAD_OVERLAY:-}" ] && [ -f "$SPK_PAD_OVERLAY/watch.id" ]; then
    # PAD-2392: the Modes tab watches these blocks run (blkwatch.sh)
    mkdir -p "$SPK_RIG/blk"; cp -f "$SPK_PAD_OVERLAY/watch.id" "$SPK_RIG/blk/"; chown -R "$SPK_USER": "$SPK_RIG/blk"
    PADMODES_ENV="PAD_BLK_DIR=$SPK_RIG/blk"
fi
[ "${SPK_PADMODES_PORT:-0}" = 1 ] && PADMODES_ENV="$PADMODES_ENV PADMODES_PORT=/game/logs/padmodes_port.json"

# PAD-2376: a machine game's replay runs the game on its own clock (speed, pause, jump)
replay_clock "$SPK_RIG" "$(basename "${RUN%% *}")"
[ "$ENGINE" != godot ] || box_godot

cat > "$SPK_RIG/ns.sh" <<EOF
hostname pad-rig-$SPK_SLOT
mkdir -p /game && mount --bind "$GD" /game || exit 1
mkdir -p /game/code/uptest /game/code/assets /game/logs /game/tmp /game/media \\
    /game/backup /game/update /game/vosk
if [ "${SPK_MACHINE:-0}" != 1 ]; then
    mount --bind "$UPTEST" /game/code/uptest
    [ -d "$G/assets" ] && [ "$LAYOUT" = code ] && mount --bind "$G/assets" /game/code/assets
fi
for d in logs tmp media backup update; do mount --bind "$SPK_RIG/\$d" /game/\$d; done
chown "$SPK_USER": /game /game/code /game/vosk
cd /game/code/uptest || exit 1
exec runuser -u $SPK_USER -- env -i PATH=$SPK_RIG/bin:/usr/local/bin:/usr/bin:/bin \\
    HOME=$NV/home USER=$SPK_USER LANG=C.UTF-8 DISPLAY=$DISP $AUDIO_ENV \\
    SPK_MARK=$SPK_RIG LP_NUM_THREADS=${SPK_LP_THREADS:-4} $GL_ENV \\
    SPK_WARDEN=$TTY LD_PRELOAD=$PLAYLOG_PRE${PACK_PRE:-}$CLOCK_PRE$MENU_PRE$LAUNCH_PRE$SPK_RIG/spkshim.so ${PACK_ENV:-} $MENU_ENV $PADMODES_ENV $PLAYLOG_ENV $CLOCK_ENV $LIBS \\
    $RUN
EOF
# Detached whole (setsid -f, stdin closed): a child of runuser dies with the
# wsl.exe that started this (tools/bof_emu learned it).
# (its own hostname too; in a container of its own that is given, and criu takes only one)
UTS=-u; [ -z "${PAD_BOX:-}" ] || UTS=
setsid -f unshare -m $UTS --propagation private bash "$SPK_RIG/ns.sh" \
    < /dev/null > "$SPK_RIG/game.out" 2>&1
# The app's Volume / Mute, live, as on the AP rig: spkvol.py holds this
# slot's stream at the level in the control file every Emulate tab writes.
# It waits for the game, and ends with it.
if [ $AUDIO = 1 ] && [ -n "${PAD_AUDIO_CTL:-}" ] && [ -S "$SPK_PULSE" ]; then
    setsid -f python3 "$SPK_TOOLS/spkvol.py" --ctl "$PAD_AUDIO_CTL" --rig "$SPK_RIG" --pulse "unix:$SPK_PULSE" \
        < /dev/null >> "$SPK_RIG/spkvol.log" 2>&1
fi
for _ in $(seq 1 50); do
    p=$(spk_slot_pids | while read -r q; do grep -q main.x86_64 /proc/$q/cmdline 2>/dev/null && echo $q; done | head -1)
    [ -n "$p" ] && { echo "$p" > "$SPK_RIG/game.pid"; break; }
    sleep 0.1
done

# Up = attract mode started (spk_attract: the game's log says so, or for
# Looney Tunes the board's).  Loading several GB of media takes a while on a
# spinning disk.
for i in $(seq 1 3000); do
    spk_attract && break
    [ "$i" -gt 100 ] && ! spk_game_alive && break
    sleep 0.1
done
if spk_game_alive && spk_attract; then
    echo "Ready: $(basename "$BUILD"), slot $SPK_SLOT, display $DISP"
    # the rig folder rides the record (PAD-952): a Visual Pinball table's
    # controller finds the board's vpxhw.state there (spkbridge.py)
    RIGBOARD_ROOT=$SPK_RIG rigboard_post spooky "$SPK_SLOT" "$(spk_game_pid)" "$(basename "$BUILD")" "${PAD_TITLE:-$(tget name)}" "$VISIBLE" "$AUDIO"
    # The playfield window's keys in the game's own window too (PAD-313),
    # except the keys the game already acts on there (spktitles own_keys):
    # on the desktop (PAD_GAMEKEYS=1 forces it on a hidden run, for tests).
    # It ends with the game.
    if [ "${PAD_GAMEKEYS:-$VISIBLE}" = 1 ]; then
        setsid -f python3 -u "$SPK_TOOLS/../ap_emu/gamekeys.py" --display "$DISP" \
            --mark "SPK_MARK=$SPK_RIG" --sock "$SPK_RIG/ctl.sock" \
            --pidfile "$SPK_RIG/game.pid" --table "$SPK_RIG/switches.json" \
            --skip "$(tget own_keys 2>/dev/null)" \
            < /dev/null > "$SPK_RIG/gamekeys.log" 2>&1
    fi
elif [ "$GL" = d3d12 ] && [ "${SPK_GL:-auto}" = auto ] && ! spk_game_alive &&
     grep -qsE "$SPK_GL_REFUSED" "$SPK_RIG/player.log" "$SPK_RIG/game.out"; then
    # The GPU path refused a GL context (PAD-917: Evil Dead and Ultraman on
    # a PC whose d3d12 would not start, every start "exit 6").  The GPU is
    # only faster; the CPU still plays.  Once: SPK_GL=llvmpipe is no "auto".
    echo "run_game.sh: the GPU renderer (d3d12) would not start on this PC; starting again on the CPU (llvmpipe):" >&2
    grep -hsE "$SPK_GL_REFUSED" "$SPK_RIG/player.log" "$SPK_RIG/game.out" | head -n 3 >&2
    bash "$SPK_TOOLS/killgame.sh" >/dev/null 2>&1
    SPK_GL=llvmpipe exec bash "$SPK_TOOLS/run_game.sh" "${ARGS[@]}"
else
    echo "run_game.sh: the game did not reach attract:" >&2
    # each log on its own: `tail -20 a b` is refused outright ("option used
    # in invalid context") and printed nothing at all (PAD-313)
    for f in "$SPK_RIG/player.log" "$SPK_RIG/warden.log" "$SPK_RIG/warden.out" \
             "$SPK_RIG/game.out"; do
        [ -s "$f" ] && { echo "--- $(basename "$f")"; tail -n 20 "$f"; }
    done >&2
    exit 1
fi
