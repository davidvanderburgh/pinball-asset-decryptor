#!/bin/bash
# Launch the JJP game in the jail.  This is the launch that WORKS as of
# 2026-08-19: it reaches a live, stable game process with the dongle attached.
#
# WHAT IT DELIBERATELY DOES NOT DO.  It does not use the image's own
# scripts/rungame.sh.  That script is a `while true` supervisor that reboots the
# machine on exit codes 42/68/69 - fine on a cabinet, wrong here, where "reboot"
# would mean the WSL distro.  We run the game directly and let watch.sh decide
# what an exit code means.  The environment below is exactly what rungame.sh
# exports, minus the reboots.
#
# EXIT CODES (from the image's own rungame.sh case table):
#     1 dongle missing   42 net/delta update   43 settings restore
#    44 setting changed  68 maintenance reboot (hostname set)
#    69 maintenance reboot  127 exe not found  254 escape pressed
#   255 unexpected exit   137 SIGKILL (ours - it was still running)
#
# 68 IS NORMAL ON A FIRST RUN, and this script now handles it.  The golden disk
# ships a Guns N' Roses hostname; on first boot the game renames itself
# (WONKA-<n>) and asks to be restarted.  A FRESH JAIL IS A FIRST BOOT EVERY
# TIME, because the overlay's upper layer starts empty - so without the restart
# loop below the game appears to die instantly with an empty log, which is
# exactly how this presented.  Restarts are bounded (JJP_MAX_RESTARTS) so a
# genuine crash loop cannot spin forever.
#
# We deliberately do NOT use the image's own scripts/rungame.sh, which answers
# 42/68/69 by rebooting the machine - here that would mean the WSL distro.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "run" || exit 75

[ "$(id -u)" = "0" ] || { echo "run_game.sh: must run as root" >&2; exit 2; }
mountpoint -q "$JJP_JAIL" || { echo "run_game.sh: jail not mounted; run jail.sh" >&2; exit 3; }

DETACH=0; CAP=""
while [ $# -gt 0 ]; do
    case "$1" in
        --detach) DETACH=1 ;;
        --cap) shift; CAP="$1" ;;      # seconds; SIGKILL after.  Native x86-64,
                                       # so a bounded run is safe here (unlike
                                       # the Spike 2 qemu rig, where `timeout`
                                       # leaks 140%-CPU processes forever).
        *) echo "unknown arg: $1" >&2; exit 64 ;;
    esac
    shift
done

# The hardware shim is opt-in.  Set JJP_SHIM=1 (build it first with build.sh)
# to give the game a fake set of playfield boards it can read switches from.
# Without it the game still runs - missing boards are non-fatal - it just never
# sees a switch close.
SHIM_ENV=""
if [ "${JJP_SHIM:-0}" = "1" ]; then
    SO=${JJP_SHIM_SO:-/var/tmp/jjphwshim.so}
    if [ ! -f "$SO" ]; then
        echo "run_game.sh: JJP_SHIM=1 but $SO is missing; run build.sh" >&2
        exit 5
    fi
    # The .so must be reachable from INSIDE the jail.
    cp -f "$SO" "$JJP_JAIL/tmp/jjphwshim.so"
    SHIM_ENV='export LD_PRELOAD=/tmp/jjphwshim.so'
    [ -n "${JJP_SHIM_DEBUG:-}" ] && SHIM_ENV="$SHIM_ENV; export JJP_SHIM_DEBUG=1"
fi

# The JJP mode SDK runtime (PAD-1335/1337, jjpmodes.c), opt-in: JJP_MODS_SO=<path>
# and JJP_MODS_DIR=<folder of title.cfg + *.mode>.  Both are copied into the
# jail as /tmp/padmodes/jjpmodes.so + /tmp/padmodes/modes/ - the layout a
# PAD-written install ISO puts at $JJPEDIR/padmodes - and preloaded beside the
# hardware shim.  Its log goes to /jjpe/temp/jjpmodes.log inside the jail.
# An image that carries the SDK itself (scripts/padmodes.sh, written by
# mkjjpmodes.py) needs neither: the RUN below sources that hook exactly where
# the machine's rungame.sh does.  JJP_MODS_SO wins over an image's own copy.
MODS_ENV=
if [ -n "${JJP_MODS_SO:-}" ]; then
    [ -f "$JJP_MODS_SO" ] || { echo "run_game.sh: JJP_MODS_SO=$JJP_MODS_SO is missing" >&2; exit 5; }
    rm -rf "$JJP_JAIL/tmp/padmodes"; mkdir -p "$JJP_JAIL/tmp/padmodes/modes"
    cp -f "$JJP_MODS_SO" "$JJP_JAIL/tmp/padmodes/jjpmodes.so"
    if [ -n "${JJP_MODS_DIR:-}" ]; then
        [ -d "$JJP_MODS_DIR" ] || { echo "run_game.sh: JJP_MODS_DIR=$JJP_MODS_DIR is not a folder" >&2; exit 5; }
        # its folders too (sounds/, clips/), as the install disc carries them (mkjjpmodes.py, PAD-2134)
        cp -rf "$JJP_MODS_DIR"/. "$JJP_JAIL/tmp/padmodes/modes/" 2>/dev/null
        # PAD-2616: how the app's drawn room knows this title's jackpots, when the folder's own lines do not say
        if [ -f "${JJP_MODS_ROOM:-}" ] && ! grep -q '^jackpot ' "$JJP_JAIL/tmp/padmodes/modes/scorefeed.cfg" 2>/dev/null; then
            { echo; cat "$JJP_MODS_ROOM"; } >> "$JJP_JAIL/tmp/padmodes/modes/scorefeed.cfg"
        fi
    fi
    MODS_ENV='export PADMODES_RIG=1; export JJP_MODS_DIR=/tmp/padmodes/modes; export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }/tmp/padmodes/jjpmodes.so"'
    # PAD-2392: the Modes tab watches the Blocks modes run (blkwatch.sh): its own builds of them play for this
    # start, and keep what they say in padmodes/blk
    if [ -n "${JJP_MODS_WATCH:-}" ] && [ -f "$JJP_MODS_WATCH/watch.id" ]; then
        cp -f "$JJP_MODS_WATCH"/*.so "$JJP_JAIL/tmp/padmodes/modes/" 2>/dev/null
        # PAD-2665: a mode the bot tries with another clock, which is in its .mode
        [ -d "$JJP_MODS_WATCH/trial" ] && cp -f "$JJP_MODS_WATCH/trial"/*.mode "$JJP_JAIL/tmp/padmodes/modes/"
        mkdir -p "$JJP_JAIL/tmp/padmodes/blk"; cp -f "$JJP_MODS_WATCH/watch.id" "$JJP_JAIL/tmp/padmodes/blk/"
        MODS_ENV="$MODS_ENV; export PAD_BLK_DIR=/tmp/padmodes/blk"
    fi
    # PAD-1817: no mode card here, so no build.json beside the modes for the
    # input trace to name the version from; it reads the image's instead
    GAMEVER=$(jjp_version)
    [ -n "$GAMEVER" ] && MODS_ENV="$MODS_ENV; export PAD_GAME_VERSION='$GAMEVER'"
    # proof runs only: start a game mode from a switch (jjpmodes.c, test_hook)
    [ -n "${JJP_MODS_TEST_GAMEMODE:-}" ] && MODS_ENV="$MODS_ENV; export JJP_MODS_TEST_GAMEMODE='$JJP_MODS_TEST_GAMEMODE' JJP_MODS_TEST_SWITCH='${JJP_MODS_TEST_SWITCH:-}'"
    # ...and end it from another (PAD-1354; passed into the game since PAD-1512)
    [ -n "${JJP_MODS_TEST_END_SWITCH:-}" ] && MODS_ENV="$MODS_ENV; export JJP_MODS_TEST_END_SWITCH='$JJP_MODS_TEST_END_SWITCH'"
    # PAD-1515: the game's own screen: where a census goes, and the load probe
    [ -n "${JJP_MODS_SCREEN_DIR:-}" ] && MODS_ENV="$MODS_ENV; export JJP_MODS_SCREEN_DIR='$JJP_MODS_SCREEN_DIR'"
    [ -n "${JJP_MODS_SCREEN_PROBE:-}" ] && MODS_ENV="$MODS_ENV; export JJP_MODS_SCREEN_PROBE='$JJP_MODS_SCREEN_PROBE'"
    # proof runs only: log what a lamp_pattern puts (PAD-1508)
    [ -n "${JJP_MODS_TRACE_LAMPS:-}" ] && MODS_ENV="$MODS_ENV; export JJP_MODS_TRACE_LAMPS=1"
    # PAD-2469: the score as it changes, in the input trace, for a video of a replay
    [ -n "${JJP_TRACE_SCORES:-}" ] && MODS_ENV="$MODS_ENV; export JJP_TRACE_SCORES=1"
fi
# PAD-1985: the model the game comes up as, whatever the key says: JJP_MODEL =
# se | le | ce.  A lent key is one model's (David's Godfather key is an LE's),
# and an LE leaves a Collector's Edition's cabinet border and topper "Not Used".
# The mode runtime answers the game's model question (jjpmodes.c,
# model_override), so a run without modes preloads it with none: it then only
# logs the game's events.  An image with modes of its own keeps its own runtime
# and is handed JJP_MODEL.
if [ -n "${JJP_MODEL:-}" ]; then
    case "$JJP_MODEL" in
        se|le|ce|SE|LE|CE|1|2|3) ;;
        *) echo "run_game.sh: JJP_MODEL=$JJP_MODEL is not se, le or ce" >&2; exit 5 ;;
    esac
    if [ -z "$MODS_ENV" ] && [ ! -r "$JJP_JAIL$JJPEDIR/scripts/padmodes.sh" ]; then
        MODEL_SO=${JJP_MODEL_SO:-$JJP_BASE/jjpmodes_model.so}
        if [ ! -s "$MODEL_SO" ] || [ "$HERE/jjpmodes.c" -nt "$MODEL_SO" ]; then
            JJP_MODS_SO="$MODEL_SO" bash "$HERE/buildmods.sh" >/dev/null \
                || { echo "run_game.sh: JJP_MODEL=$JJP_MODEL needs the mode runtime, and buildmods.sh failed" >&2; exit 5; }
        fi
        rm -rf "$JJP_JAIL/tmp/padmodes"; mkdir -p "$JJP_JAIL/tmp/padmodes/modes"
        cp -f "$MODEL_SO" "$JJP_JAIL/tmp/padmodes/jjpmodes.so"
        MODS_ENV='export PADMODES_RIG=1; export JJP_MODS_DIR=/tmp/padmodes/modes; export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }/tmp/padmodes/jjpmodes.so"'
    fi
    MODS_ENV="${MODS_ENV:+$MODS_ENV; }export JJP_MODEL='$JJP_MODEL'"
    echo "[rig] model: JJP_MODEL=$JJP_MODEL"
fi
# PAD-2616: the app's drawn room follows a run that has PAD's code
[ -f "$HERE/../spike2_emu/rig_room.sh" ] && . "$HERE/../spike2_emu/rig_room.sh" || { room_clear() { :; }; room_stage() { :; }; room_again() { :; }; }
room_clear "$JJP_JAIL"
if [ -f "$JJP_JAIL/tmp/padmodes/jjpmodes.so" ] && [ -n "$MODS_ENV" ] && [[ "$MODS_ENV" == *padmodes/modes* ]]; then
    room_stage "$JJP_JAIL" "$JJP_JAIL/tmp/padmodes/modes" "$JJP_JAIL/jjpe/temp/jjpmodes.log"
elif [ -r "$JJP_JAIL$JJPEDIR/scripts/padmodes.sh" ]; then        # the card's own
    room_stage "$JJP_JAIL" "$JJP_JAIL$JJPEDIR/padmodes/modes" "$JJP_JAIL/jjpe/temp/jjpmodes.log"
fi
rm -f "$JJP_JAIL/jjpe/temp/jjpmodes.log" "$JJP_JAIL/jjpe/temp/pad_input_trace.log" "$JJP_JAIL/jjpe/temp/pad_input_trace.log.1"

# PAD-1805: a replay of a machine's game boots with that machine's settings, audits
# and scores (Grab logs' perm.tar, unpacked): JJP_PERM_SEED=<folder>.  The rig's own
# /jjpe/perm is kept in JJP_PERM_SAVE (once: a second replay does not save the first
# one's seed over it); jjpreplayrun.sh puts it back when the replay ends.
if [ -n "${JJP_PERM_SEED:-}" ]; then
    [ -d "$JJP_PERM_SEED" ] || { echo "run_game.sh: JJP_PERM_SEED=$JJP_PERM_SEED is not a folder" >&2; exit 5; }
    PERM_SAVE=${JJP_PERM_SAVE:-/var/tmp/jjp_perm_before_replay.tar}
    mkdir -p "$JJP_JAIL/jjpe/perm"
    [ -f "$PERM_SAVE" ] || tar cf "$PERM_SAVE" -C "$JJP_JAIL/jjpe" --exclude=perm/lost+found perm
    find "$JJP_JAIL/jjpe/perm" -mindepth 1 -maxdepth 1 ! -name lost+found -exec rm -rf {} +
    cp -a "$JJP_PERM_SEED"/. "$JJP_JAIL/jjpe/perm/"
fi

# PAD multi-boot (item 117).  JJP_SELECT is the three-way switch padpath.sh
# documents; it rides into the chroot as an export so the RUN can read it.
# JJP_SELECT_LOG=1 makes the hook hand the selector `--log /jjpe/temp/jjpselect.log`
# (PADSELECT_SELECT_LOG, the same knob the hook's tests use): a scripted run
# waits for that log's `menu:` line before it pokes a button, because a poke
# that lands while the menu is still starting is simply lost - the first run
# of 2026-09-13 recorded no choice for exactly that reason.
# The graphics card (PAD-1955, jjpgpu.sh): the image's own Mesa draws on it when a check
# inside the jail, on this run's display, says it can.  Otherwise nothing is set and the
# game draws in software, as it always did.  PAD_JJP_GPU=0 turns it off.
GPU_NOTE=$(JJP_DISPLAY="$JJP_DISPLAY" bash "$HERE/jjpgpu.sh" 2>&1 >"$JJP_LOG_DIR/jjp_gpu.env")
GPU_ENV=$(cat "$JJP_LOG_DIR/jjp_gpu.env" 2>/dev/null); rm -f "$JJP_LOG_DIR/jjp_gpu.env"
GPU_NOTE=$(printf '%s' "$GPU_NOTE" | tail -1 | tr -cd 'A-Za-z0-9 :,.()/_=-')      # it is echoed inside the run's own shell
echo "${GPU_NOTE:-drawing: software}"
SELECT_ENV="export JJP_SELECT='${JJP_SELECT:-}'"
if [ -n "${JJP_SELECT_LOG:-}" ]; then
    SELECT_ENV="$SELECT_ENV; export PADSELECT_SELECT_LOG=/jjpe/temp/jjpselect.log"
    rm -f "$JJP_JAIL/jjpe/temp/jjpselect.log"
fi
# JJP_SELECT_DUMP=1 (item 120): the menu also writes everything it mixes to
# /jjpe/temp/jjpselect.mix.raw (s16le 44100 Hz stereo, the selector's
# --audio-dump) - how a proof run hears the move sound follow the Volume+/-
# buttons on a MUTED rig, where the sink itself is the null device.
if [ -n "${JJP_SELECT_DUMP:-}" ]; then
    SELECT_ENV="$SELECT_ENV; export PADSELECT_AUDIO_DUMP=/jjpe/temp/jjpselect.mix.raw"
    rm -f "$JJP_JAIL/jjpe/temp/jjpselect.mix.raw"
fi

# NO GLOBAL sync() (PAD-1340).  The game's NVRAM and scene-preload threads call
# libc sync() (syscall 162) after they write.  Under WSL2 sync(2) is GLOBAL: it
# also flushes the virtiofs mounts of the Windows drives, waits on the Windows
# side (ksys_sync -> fuse_sync_fs -> request_wait_answer) and never returns.
# The thread sits in D state, SIGKILL cannot finish it, the run is left as a
# zombie whose PulseAudio stream stays open, and only `wsl --shutdown` clears
# it.  PAD-1337 left nine of them on 2026-11-15, and every later run queued
# behind them in super_lock.  The Spike 2 rig's no-op sync (pad_nosync.c, the
# same source) built for x86-64 and preloaded for EVERY process in the jail via
# its /etc/ld.so.preload (the overlay's upper layer: the image is never
# written), so the game's scripts' `sync` is covered too.  syncfs()/fsync() are
# left alone, and they are all the NVRAM's durability needs on a tmpfs upper.
# It ships built, and so does pad_xslot.so below (PAD-2706); a changed source is compiled.
. "$HERE/../spike2_emu/prebuilt.sh"
jjp_shipped() {         # <group> <file> <destination>
    pad_prebuilt_ok "$HERE/prebuilt" "$1" && pad_prebuilt_put "$HERE/prebuilt" "$2" "$3"
}
jjp_nosync() {
    local src="$HERE/../spike2_emu/pad_nosync.c" so="${JJP_NOSYNC_SO:-/var/tmp/pad_nosync_x86_64.so}"
    if [ ! -f "$so" ] || [ "$src" -nt "$so" ]; then
        jjp_shipped nosync pad_nosync.so "$so" || {
            gcc -std=gnu17 -fno-stack-protector -fPIC -shared -O2 -nostdlib \
                -Wl,-soname,pad_nosync.so -o "$so.tmp" "$src" && mv -f "$so.tmp" "$so"; } || {
            echo "run_game.sh: WARNING - could not build $so; the game's sync() can wedge this run" >&2
            return 0; }
    fi
    install -m 0755 "$so" "$JJP_JAIL/lib/pad_nosync.so"
    touch "$JJP_JAIL/etc/ld.so.preload"
    grep -qx /lib/pad_nosync.so "$JJP_JAIL/etc/ld.so.preload" \
        || echo /lib/pad_nosync.so >> "$JJP_JAIL/etc/ld.so.preload"
}
jjp_nosync

# THE GAME'S SPEED (PAD-2376), replays and the Modes tab's bot (a watch.fast beside its modes, PAD-2579): JJP_SPEED=1 preloads ../replay/padspeed.so into the game, whose control
# block is <jail>/tmp/padspeed (../replay/replayclock.py). The other programs of the jail keep the wall's time - the
# licence daemon above all.
SPEED_ENV=""
# THE SOUND AND VIDEO LOG (PAD-2754): PAD_PLAYLOG=1 puts the listener (jjpplaylog.c) into the game. Its list is
# <jail>/tmp/padplay/played.jsonl, which ../ap_emu/playtail.py follows. It is never compiled here: a build against this
# Linux could keep the game from starting on an image's older C library.
PLOG_ENV=""
rm -rf "$JJP_JAIL/tmp/padplay"
if [ "${PAD_PLAYLOG:-0}" = 1 ] && mkdir -p "$JJP_JAIL/tmp/padplay"; then
    . "$HERE/../ap_emu/playlog.sh"; . "$HERE/../spike2_emu/prebuilt.sh"
    playlog_begin "$JJP_JAIL/tmp/padplay"
    if pad_prebuilt_ok "$HERE/prebuilt" playlog \
        && pad_prebuilt_put "$HERE/prebuilt" jjpplaylog.so "$JJP_JAIL/tmp/padplay/jjpplaylog.so"; then
        PLOG_ENV='export PAD_PLAYLOG_FILE=/tmp/padplay/played.jsonl'
    else
        playlog_off "$JJP_JAIL/tmp/padplay" "The listener that comes with PAD is missing, so nothing can be listed."
    fi
fi
rm -f "$JJP_JAIL/tmp/padspeed"
[ -n "${JJP_MODS_WATCH:-}" ] && [ -f "$JJP_MODS_WATCH/watch.fast" ] && JJP_SPEED=1
if [ "${JJP_SPEED:-0}" = 1 ]; then
    install -m 0755 "$HERE/../replay/padspeed_x86_64.so" "$JJP_JAIL/lib/padspeed.so" \
        && python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import replayclock; replayclock.make(sys.argv[2])' \
            "$HERE/../replay" "$JJP_JAIL/tmp/padspeed" \
        && SPEED_ENV="export PAD_SPEED=/tmp/padspeed PAD_SPEED_GOT=1 PAD_SPEED_EXE=/game PAD_S3_SPEED_LOG=${PAD_S3_SPEED_LOG:-}"
fi

# NO REBOOTS FROM THE GAME (PAD-1349).  The game's own scripts reboot the
# machine when they are done: hotfix.sh (the Update USB screen's hot fix),
# waitforusbremoval.sh, factoryreset.pl.  In the jail reboot/poweroff/halt/
# shutdown are links to systemctl, which must never get a chance to reach this
# WSL distro.  Each is replaced, in the overlay's upper layer only, by a note in
# /jjpe/temp/rig_reboot.log; a proof restarts the game itself where the machine
# would have rebooted.
jjp_noreboot() {
    local b f
    for b in reboot poweroff halt shutdown; do
        f="$JJP_JAIL/usr/sbin/$b"
        grep -qs "PAD rig: no reboots" "$f" && continue
        rm -f "$f"
        printf '#!/bin/sh\n# PAD rig: no reboots from the game (run_game.sh, PAD-1349)\necho "$(date "+%%F %%T") %s $*: asked for, not done on the rig" >> /jjpe/temp/rig_reboot.log\nexit 0\n' "$b" > "$f"
        chmod 0755 "$f"
    done
}
jjp_noreboot

# A RIG SLOT'S DISPLAY (PAD-2071).  The game must see DISPLAY=:1 (H0027 on any
# other number), and rig 0 has :1: so a slot's X server runs on its own number
# (JJP_NESTED, :1N1) and pad_xslot.so, preloaded for everything in the slot's
# jail, turns the game's connect to display 1 into one to that server.  The
# game's boards are its own too: jjpslotdev.sh gives the run a private /dev.
GAME_DISPLAY=$JJP_DISPLAY
LAUNCH="unshare -m --propagation private"
SHM_ENV=
if [ "$JJP_SLOT" -gt 0 ]; then
    jjp_xslot() {
        local src="$HERE/pad_xslot.c" so="${JJP_XSLOT_SO:-/var/tmp/pad_xslot_x86_64.so}" n
        if [ ! -f "$so" ] || [ "$src" -nt "$so" ]; then
            jjp_shipped xslot pad_xslot.so "$so" || {
                gcc -std=gnu17 -fno-stack-protector -fPIC -shared -O2 -nostdlib \
                    -Wl,-soname,pad_xslot.so -o "$so.tmp.$$" "$src" -lc && mv -f "$so.tmp.$$" "$so"; } || {
                echo "run_game.sh: could not build $so - a slot's game has no display of its own" >&2
                return 1; }
        fi
        install -m 0755 "$so" "$JJP_JAIL/lib/pad_xslot.so" || return 1
        n=${JJP_DISPLAY##*:}; n=${n%%.*}
        echo "$n" > "$JJP_JAIL/etc/pad_xslot"
        # The slot's own licence daemons live in a network namespace of their
        # own (dongle.sh), and the game must sit beside them: through a relay
        # it stopped with exit 255.  Abstract X sockets do not cross network
        # namespaces, so the game's X goes to a socket FILE in the jail's /tmp
        # ("net" in /etc/pad_xslot), and socat carries it to the slot's X.
        if [ -e "/run/netns/$(jjp_lm_ns)" ]; then
            jjp_xbridge_stop
            mkdir -p "$JJP_JAIL/tmp/.padx" && chmod 1777 "$JJP_JAIL/tmp/.padx" || return 1
            local d
            for d in 0 1; do
                rm -f "$JJP_JAIL/tmp/.padx/X$d"
                setsid socat "UNIX-LISTEN:$JJP_JAIL/tmp/.padx/X$d,fork,mode=0777" \
                    "ABSTRACT-CONNECT:/tmp/.X11-unix/X$((n - 1 + d))" </dev/null >/dev/null 2>&1 &
                echo $! >> "$JJP_SLOT_DIR/x.bridge"
            done
            for d in 1 2 3 4 5 6 7 8 9 10; do
                [ -S "$JJP_JAIL/tmp/.padx/X1" ] && break; sleep 0.2
            done
            [ -S "$JJP_JAIL/tmp/.padx/X1" ] || { echo "run_game.sh: the slot's X bridge did not start (socat)" >&2; return 1; }
            echo "$n net" > "$JJP_JAIL/etc/pad_xslot"
            LAUNCH="nsenter --net=/run/netns/$(jjp_lm_ns) $LAUNCH"
        fi
        touch "$JJP_JAIL/etc/ld.so.preload"
        grep -qx /lib/pad_xslot.so "$JJP_JAIL/etc/ld.so.preload" \
            || echo /lib/pad_xslot.so >> "$JJP_JAIL/etc/ld.so.preload"
        echo "[rig] slot $JJP_SLOT: the game's display :1 is the slot's X server :$n"
    }
    jjp_xslot || exit 5
    GAME_DISPLAY=:1
    LAUNCH="$LAUNCH bash $HERE/jjpslotdev.sh $JJP_JAIL ${JJP_DEV_PREFIX:-pad$JJP_SLOT} --"
    SHM_ENV="export JJP_SHM_NAME='$JJP_SHM_NAME'"
fi

# MUTED UNLESS ASKED (PAD-1340).  audio.sh's PAD_AUDIO=0 null asound.conf was
# not enough: Allegro's autodetect tries PulseAudio BEFORE ALSA, and with
# PULSE_SERVER pointing at WSLg and the desktop cookie in the jail it reached
# the speakers directly - every hidden PAD-1337 run played Guns N' Roses on
# David's speakers.  A muted run now gets a Pulse server that does not exist and
# no cookie, so Allegro falls through to ALSA's null device, and any
# allegro5.cfg an earlier audible run left (driver=pulseaudio, which does NOT
# fall back) is removed.  PAD_AUDIO=1 (the app's Emulate JJP tab) is unchanged.
if [ "${PAD_AUDIO:-0}" = "1" ]; then
    RUN_PULSE=$JJP_PULSE
else
    RUN_PULSE=unix:/nonexistent/pad-muted
    rm -f "$JJP_JAIL/root/.config/pulse/cookie" "$JJP_JAIL$JJPEDIR/$(jjp_title)/allegro5.cfg"
    echo "run_game.sh: audio MUTED (PAD_AUDIO=1 to hear it)"
fi

RUN='
  export JJPEDIR='"$JJPEDIR"'
  . $JJPEDIR/setenv.sh
  export GAMENAME
  export GAMEDIR=$JJPEDIR/$GAMENAME
  export PAD_JJP_EMU=1
  export DISPLAY='"$GAME_DISPLAY"'
  '"$SHM_ENV"'
  export PULSE_SERVER='"$RUN_PULSE"'
  export HOME=/root
  '"$SHIM_ENV"'
  '"$MODS_ENV"'
  '"$SPEED_ENV"'
  '"$PLOG_ENV"'
  '"$SELECT_ENV"'
  '"$GPU_ENV"'
  echo "[rig] '"${GPU_NOTE:-drawing: software}"'"
  # PAD custom modes (PAD-1337): the hook a mode install ISO adds to rungame.sh,
  # sourced at the same point (after runonce.sh, before the game loop).  It
  # exports LD_PRELOAD for ./game.  A rig run with JJP_MODS_SO set skips it.
  if [ -z "${PADMODES_RIG:-}" ] && [ -r $JJPEDIR/scripts/padmodes.sh ]; then
    . $JJPEDIR/scripts/padmodes.sh
    echo "[rig] image hook padmodes.sh: LD_PRELOAD=$LD_PRELOAD"
  fi
  # PAD multi-boot (item 117): the hook root A carries on a multi-boot install
  # (padselect.sh, item 115), run at the point the machine'"'"'s rungame.sh runs it -
  # display up, before ./game - and in the mount namespace of THIS run (the
  # unshare -m below), so its binds die with the run.  BEFORE the cd: a shell
  # already sitting in $GAMEDIR would keep the old directory under the bind and
  # ./game would be image 0 whatever the menu said.  JJP_SELECT: unset = ask the
  # image, 1 = insist on the menu, 0 = skip it.
  if [ "${JJP_SELECT:-}" != "0" ] && [ -x $JJPEDIR/scripts/padselect.sh ]; then
    $JJPEDIR/scripts/padselect.sh
  elif [ "${JJP_SELECT:-}" = "1" ]; then
    echo "[rig] JJP_SELECT=1 but this image carries no $JJPEDIR/scripts/padselect.sh"
    exit 9
  fi
  echo "[rig] game tree: $(findmnt -n -o SOURCE,OPTIONS $GAMEDIR 2>/dev/null || echo "$GAMEDIR (no bind: image 0)")"
  cd $GAMEDIR
  # The Sound and video log listens last of all, so it is told what really plays (PAD-2754)
  [ -z "${PAD_PLAYLOG_FILE:-}" ] || export LD_PRELOAD="${LD_PRELOAD:+$LD_PRELOAD }/tmp/padplay/jjpplaylog.so"
  [ -z "${PAD_SPEED:-}" ] || export LD_PRELOAD="/lib/padspeed.so${LD_PRELOAD:+ $LD_PRELOAD}"
  n=0
  while [ $n -lt '"${JJP_MAX_RESTARTS:-6}"' ]; do
    ./game
    rc=$?
    case "$rc" in
      # 43/44/68 are "exit and be restarted" - a settings restore, a changed
      # setting, or the once-per-fresh-jail hostname reboot.  Restart, bounded.
      #
      # We do NOT try to detect a closed window and skip the restart here.  An
      # earlier attempt checked for the display socket inside the chroot and got
      # it wrong - the Xephyr :1 socket is not where the check looked, so a
      # perfectly normal exit-68 was read as "window closed" and the game was
      # never restarted, leaving a black screen.  It is also unnecessary:
      # closing the window makes the game lose its X server and exit 1 (an X I/O
      # error), which falls through to the "*" case and stops - and even a true
      # loop is capped by JJP_MAX_RESTARTS.
      #
      # SAY THE CODE in "*".  It used to exit silently, so a game that died the
      # moment it started left a log ending at "[rig] game tree:" and a tab
      # saying Stopped, with nothing anywhere to say why (David, 2026-09-13).
      43|44|68) n=$((n+1)); echo "[rig] game exit $rc - restarting ($n)" ;;
      # PAD-1959: Restart game (restartgame.sh) leaves this flag and then ends
      # the game, so the window, boards, sound and key stay up and only the
      # game boots again, as switching the machine off and on does.  Asked for,
      # so it does not count towards JJP_MAX_RESTARTS.
      *) if [ -e /tmp/pad_restart.req ]; then
           rm -f /tmp/pad_restart.req
           echo "[rig] game exit $rc - Restart game asked for, starting it again"
           continue
         fi
         echo "[rig] game exit $rc - not a restart code, stopping"; exit $rc ;;
    esac
  done
  echo "[rig] too many restarts; giving up"
  exit 1
'

# H0007 - "Sentinel key not found" - turned into a message that says what is
# ACTUALLY wrong, which is not always what it first looks like.
#
# H0007 COVERS TWO DIFFERENT FAULTS and they need opposite fixes:
#
#   * the key is not this TITLE's.  JJP keys are per-title: the envelope's AES
#     key differs per game and a key carries only its own title's crypto, so a
#     Wonka key H0007s on Godfather even though both present the same vendor
#     code and Feature 0.  Fix: plug in the right key.
#   * the key is fine but the LICENCE DAEMON cannot read it - a usbipd
#     passthrough that enumerated but that hasplmd never picked up.  Fix: the
#     key plumbing, and no amount of swapping keys helps.
#
# This used to report the first unconditionally, and on 2026-08-20 that cost an
# hour: it said "WRONG KEY ... plug in the GunsNRoses key" while the truth was
# that the daemon could see NO key at all - every title failed the same way,
# including the one whose key was plugged in.  The key was healthy (its USB
# descriptors read back 0529:0001 "Sentinel HL"), it simply never reached
# hasplmd.  So: report what can be checked, and name the way to tell them apart.
# key_visible() lives in padpath.sh - watch.sh needs the same answer to decide
# whether a retry can possibly help, and two scripts with their own idea of
# "is the key there" is exactly the split this rig has been bitten by before.
report_wrong_key() {
    grep -q 'H0007\|Sentinel key not found' "$JJP_GAME_LOG" 2>/dev/null || return 1
    if ! key_visible; then
        echo "NO KEY: $(jjp_title) exited because no Sentinel key is visible inside WSL."
        echo "  The key is not passed through (or the passthrough dropped).  From Windows:"
        echo "      usbipd attach --wsl --hardware-id $JJP_HASP_VIDPID"
        return 0
    fi
    echo "KEY NOT ACCEPTED: $(jjp_title) could not open the plugged-in Sentinel key."
    echo "  The key IS visible in WSL ($JJP_HASP_VIDPID), so this is one of two things:"
    echo "    1. it is ANOTHER TITLE's key - JJP keys are per-title; or"
    echo "    2. the licence daemon never picked it up, which no key swap will fix."
    echo "  Tell them apart - the Admin Control Center lists what the daemon can see:"
    echo "      curl -s http://127.0.0.1:1947/_int_/devices.html | grep -ci 'sentinel hl'"
    echo "  An EMPTY key list means (2), the plumbing.  Re-attach it from Windows:"
    echo "      usbipd detach --busid <N> && usbipd attach --wsl --busid <N>"
    echo "  and if that does not take, 'wsl --shutdown' and start the rig again."
    return 0
}

# KEY CHECK ONLY (PAD-2216, JJP_PROBE=1): "which game does this key open?".
# watch.sh runs the game just long enough to see the key verdict, and each
# answer is one machine line the Emulate tab's "Find the key's game" reads:
#   PROBE: accepted <title>   the game ran past its key check
#   PROBE: refused <title>    KEY NOT ACCEPTED: another title's key
#   PROBE: nokey              no key in WSL at all, so no title can answer
#   PROBE: failed <title> <why>
probe_on() { [ "${JJP_PROBE:-0}" = "1" ]; }
probe_say() { probe_on && echo "PROBE: $*"; return 0; }
probe_refused() {
    if key_visible; then probe_say "refused $(jjp_title)"; else probe_say "nokey"; fi
}

# The run gets a mount namespace of its OWN (unshare -m, private propagation):
# the multi-boot hook bind-mounts the chosen game tree over root A's and masks
# JJP's updater, and those mounts must vanish with the run instead of piling up
# in the host's table where unjail.sh would have to hunt them down.  Nothing the
# rig does from outside changes: the jail's own mounts were made in the host
# namespace and are inherited; only what the run adds is private.  status.sh
# asks about the bind from INSIDE the namespace (nsenter on the leader's pid).
NS=$LAUNCH

: > "$JJP_GAME_LOG"
if [ "$DETACH" = "1" ]; then
    setsid $NS chroot "$JJP_JAIL" /bin/bash -c "$RUN" >>"$JJP_GAME_LOG" 2>&1 &
    echo $! > "$JJP_PID_FILE"

    # WATCH the first few seconds instead of a flat `sleep 3` then one check.
    # Two things end this wait early, and both matter to the GUI:
    #
    #   * an H0007 - the plugged-in key does not decrypt THIS title.  A Sentinel
    #     key is per-title, so a Wonka key on Guns N' Roses prints H0007 at the
    #     very first envelope call (before the game touches boards or a display)
    #     and exits.  We fail fast with exit 7 and the WRONG KEY message the
    #     instant it appears - typically ~1 s - instead of waiting a flat 3 and
    #     then only noticing if the process already happened to be gone.
    #   * the game actually coming up - reported the moment it is up rather than
    #     after a fixed delay.
    #
    # "Up for two consecutive checks" avoids a race: a wrong-key game exists for
    # a heartbeat before it H0007s, and we must not read that heartbeat as a
    # healthy launch.  The window is bounded (JJP_LAUNCH_WAIT) so a genuine wedge
    # still returns.
    up=0
    for _ in $(seq 1 "${JJP_LAUNCH_WAIT:-12}"); do
        sleep 1
        if report_wrong_key; then
            probe_refused
            exit 7
        fi
        # A live MENU counts as up: on a multi-boot image the run sits in
        # jjpselect for up to the conf's timeout before a game process exists.
        if [ "$(jjp_game_count)" != "0" ] || [ "$(jjp_select_count)" != "0" ]; then
            up=$((up + 1))
            [ "$up" -ge 2 ] && break
        else
            up=0
        fi
    done
    if [ "$up" -lt 2 ]; then
        # No H0007, but the game is not staying up either - it exited for some
        # other reason (see the exit-code table above).  Surface the log tail
        # rather than claiming a launch that did not happen.
        echo "run_game.sh: the game did not stay up and did not report a key error."
        tail -n 6 "$JJP_GAME_LOG" 2>/dev/null | sed 's/^/  game: /'
        # A game that asked to be restarted (the first-boot hostname exit 68,
        # a settings restore) got past the envelope: its code ran, so the key
        # opened it.  Only the probe reads it that way.
        if probe_on && grep -q '^\[rig\] game exit \(43\|44\|68\) - restarting' "$JJP_GAME_LOG" 2>/dev/null; then
            probe_say "accepted $(jjp_title)"
            exit 0
        fi
        probe_say "failed $(jjp_title) the game did not stay up"
        exit 8
    fi
    if probe_on; then
        # Up, and no H0007 yet.  The verdict comes at the first envelope
        # call, about a second in; hold a few seconds more so a slow one is
        # still read as the refusal it is.
        for _ in $(seq 1 "${JJP_PROBE_HOLD:-4}"); do
            sleep 1
            if report_wrong_key; then
                probe_refused
                exit 7
            fi
        done
        probe_say "accepted $(jjp_title)"
        exit 0
    fi
    echo "launched detached; pid=$(cat "$JJP_PID_FILE") procs=$(jjp_game_count) selector=$(jjp_select_count)"
    # JJP's game is always on a window (Xephyr, or WSLg's :0); audio.sh set
    # the sound from PAD_AUDIO.
    rigboard_post jjp "$JJP_SLOT" "$(cat "$JJP_PID_FILE")" "$(jjp_title)" "${PAD_TITLE:-}" 1 "${PAD_AUDIO:-0}"
    echo "log: $JJP_GAME_LOG"
else
    if [ -n "$CAP" ]; then
        setsid timeout -s KILL "$CAP" $NS chroot "$JJP_JAIL" /bin/bash -c "$RUN" >>"$JJP_GAME_LOG" 2>&1
    else
        setsid $NS chroot "$JJP_JAIL" /bin/bash -c "$RUN" >>"$JJP_GAME_LOG" 2>&1
    fi
    rc=$?
    report_wrong_key || true
    echo "EXIT CODE: $rc"
fi
