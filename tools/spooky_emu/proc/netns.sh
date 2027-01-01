#!/bin/bash
# netns.sh - run_game.sh's inside half, run by `unshare --net --mount` as
# root: bring up the namespace's own loopback, bind the rig's /game, start
# the hidden display, Alice Cooper's Unity player, then the game as
# $SPP_USER, and wait.  Writes unity.pid / game.pid (host pids; killgame.sh
# stops them) and ns.pid.
set -u
# lo starts down in a new network namespace (no `ip` in PAD-Runtime).
python3 - <<'PY'
import fcntl, socket, struct
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
IFF_UP, IFF_LOOPBACK, IFF_RUNNING = 0x1, 0x8, 0x40
fcntl.ioctl(s, 0x8914, struct.pack("16sH14x", b"lo", IFF_UP | IFF_LOOPBACK | IFF_RUNNING))  # SIOCSIFFLAGS
PY
mount --bind "$SPP_RIG/game" /game || exit 3
echo $$ > "$SPP_RIG/ns.pid"
if [ "${SPP_XVFB:-0}" = 1 ]; then
    [ -z "${PAD_BOX:-}" ] || mkdir -p "$SPP_RIG/fbx"
    # -noreset with the multi-boot's launcher (PAD-980): its menu is the server's first
    # client, and a server that resets when its last client leaves cut off the game's player
    # connecting just then (XIO fatal IO error) - a cabinet's X session stays up between them
    Xvfb -nolisten tcp "$DISPLAY" -screen 0 "${SPP_SCREEN}x24" -nocursor ${SPP_MACHINE_LAUNCH:+-noreset} ${PAD_BOX:+-fbdir "$SPP_RIG/fbx"} \
        < /dev/null > "$SPP_RIG/xvfb.log" 2>&1 &
    echo $! > "$SPP_RIG/xvfb.pid"
    for _ in $(seq 1 50); do grep -q "@/tmp/.X11-unix/X${DISPLAY#:}\$" /proc/net/unix && break; sleep 0.1; done
fi

E=$SPP_PY
# PAD-1309: the multi-boot launcher puts padmenu_proc.py (as sitecustomize) first on the game's
# PYTHONPATH: EXIT held 3 s (Hold BACK, back_hold=) restarts the machine into the menu.  A real reboot from the rig is
# never right, so every run hands it a stand-in that leaves $SPP_RIG/padmenu.restart.
# SPP_MENU_PY=<a folder holding that sitecustomize.py> tries it on any title.
printf '#!/bin/sh\n: > %s/padmenu.restart\n' "$SPP_RIG" > "$SPP_RIG/padmenu_reboot"
chmod 755 "$SPP_RIG/padmenu_reboot"
rm -f "$SPP_RIG/padmenu.restart"
run_as() {      # <log> <cmd...>: as $SPP_USER, env built from scratch
    local log=$1 blk=; shift
    [ -f "$SPP_RIG/blk/watch.id" ] && blk=$SPP_RIG/blk      # PAD-2392: a watched Try it
    # shellcheck disable=SC2086
    runuser -u "$SPP_USER" -- env -i ${blk:+PAD_BLK_DIR="$blk"} ${CLOCK_SO:+LD_PRELOAD="$CLOCK_SO"} ${CLOCK_ENV:-} ${PLAYLOG_ENV:-} \
        PATH="$SPP_RIG/bin:$E/bin:/usr/local/bin:/usr/bin:/bin" HOME="$SPP_RIG" USER="$SPP_USER" LANG=C.UTF-8 \
        DISPLAY="$DISPLAY" SDL_AUDIODRIVER="${SDL_AUDIODRIVER:-}" \
        SDL_DISKAUDIOFILE="${SDL_DISKAUDIOFILE:-}" ${SDL_DISKAUDIODELAY:+SDL_DISKAUDIODELAY="$SDL_DISKAUDIODELAY"} \
        PULSE_SERVER="${PULSE_SERVER:-}" PULSE_CLIENTCONFIG="${PULSE_CLIENTCONFIG:-}" \
        SPP_VISIBLE="${SPP_VISIBLE:-0}" \
        LD_LIBRARY_PATH="$E/lib" PYSDL2_DLL_PATH="$E/lib" \
        PYTHONPATH="${SPP_MENU_PY:+$SPP_MENU_PY:}$SPP_STUB:$SPP_SITE" CODESELECT_REBOOT="$SPP_RIG/padmenu_reboot" PROC_EMU_FPGA="$PROC_EMU_FPGA" SPP_LOG="$SPP_RIG/rig.log" SPP_OSFILES="${SPP_OSFILES:-}" \
        SPP_BALLS="${SPP_BALLS:-}" PROC_EMU_CTL="${PROC_EMU_CTL:-}" SPK_MARK="$SPP_RIG" \
        PYGAME_HIDE_SUPPORT_PROMPT=1 PADMODES_PORT="${SPP_PADMODES_PORT:-}" \
        PAD_TRACE_SCORES="${PAD_TRACE_SCORES:-}" \
        "$@" < /dev/null > "$log" 2>&1 &
    echo $!
}

# What the game shells out to on the machine (unlock-root, lock-root, sync,
# reboot, killall, lsblk...) that must not reach this PC: logging no-ops
# first on its PATH.
mkdir -p "$SPP_RIG/bin"
# sync was named above but missing here (PAD-1387): on WSL's shared kernel a
# sync(1) can hang for good (the sync wedge) and the game with it.
for c in unlock-root lock-root reboot shutdown killall hwclock timedatectl mount umount sync; do
    printf '#!/bin/sh\necho "$(date +%%T) %s $*" >> %s/shell.log\n' "$c" "$SPP_RIG" > "$SPP_RIG/bin/$c"
    chmod 755 "$SPP_RIG/bin/$c"
done

# THE MULTI-BOOT'S LAUNCHER (machine_sim.sh, PAD-980), where the machine's start script runs
# it: the menu on this display, the buttons through dpprocsw on a real libpinproc over the
# Big Lebowski rig's fake P3-ROC (SPP_MSIM_SHIM, presses on SPP_MSIM_FIFO), the chosen build
# moved into the game's folder - and then the game starts below, the rig's own way.
if [ -n "${SPP_MACHINE_LAUNCH:-}" ]; then
    : > "$SPP_RIG/launcher.running"
    runuser -u "$SPP_USER" -- env -i PATH="$SPP_RIG/bin:/usr/local/bin:/usr/bin:/bin" HOME="$SPP_RIG" \
        USER="$SPP_USER" LANG=C.UTF-8 DISPLAY="$DISPLAY" PADSELECT_START=: \
        AAIW_PROC_CHIP=p3 DPEMU_FIFO="$SPP_MSIM_FIFO" DPEMU_LOG="$SPP_RIG/shim.log" \
        PADSELECT_PROCSW_PRELOAD="$SPP_MSIM_SHIM" LD_LIBRARY_PATH="$SPP_MSIM_LIB" \
        bash "$SPP_MACHINE_LAUNCH" < /dev/null > "$SPP_RIG/launcher.out" 2>&1
    echo "launcher exit $?" >> "$SPP_RIG/launcher.out"
    # launcher.running stays until the game's pid is written (below): run_game.sh's wait
    # would otherwise give up in the seconds between the menu and the game's start
fi
cd "/game/$SPP_DIR" || exit 3
if [ -n "$SPP_UNITY" ]; then
    # Alice Cooper: the Unity player draws the screen and listens on :9999;
    # the game dials it once, at start, and dies if nobody answers.
    # Full screen fills the hidden display; on a desktop (a visible run) it
    # would cover everything, so there it is a window (PAD-405).
    FULL=1; [ "${SPP_VISIBLE:-0}" = 1 ] && FULL=0
    run_as "$SPP_RIG/unity.out" "./$SPP_UNITY" -force-glcore -screen-fullscreen "$FULL" \
        -screen-width "${SPP_SCREEN%x*}" -screen-height "${SPP_SCREEN#*x}" \
        -logfile "$SPP_RIG/player.log" > "$SPP_RIG/unity.rpid"
    for _ in $(seq 1 600); do
        grep -q ':270F ' /proc/net/tcp && break      # 9999, listening
        sleep 0.1
    done
fi
run_as "$SPP_RIG/game.out" "$E/bin/python2.7" -u "$SPP_TOOLS/spprun.py" "$SPP_LAUNCH" > "$SPP_RIG/game.rpid"
sleep 0.5
# runuser's child is the process that matters.
for n in unity game; do
    [ -f "$SPP_RIG/$n.rpid" ] || continue
    r=$(cat "$SPP_RIG/$n.rpid"); c=$(pgrep -P "$r" | head -1)
    echo "${c:-$r}" > "$SPP_RIG/$n.pid"
done
rm -f "$SPP_RIG/launcher.running"
wait
