#!/bin/bash
# watch.sh [minutes] - WATCH the emulated game in a real window.
#
#   wsl -e bash $RIG/watch.sh
#
# Opens a window on the Windows desktop (via WSLg) showing the emulated game
# running at 60 fps on the GPU. Close the window to stop everything.
#
# WHY THIS SCRIPT EXISTS SEPARATELY FROM runbridge.sh: runbridge.sh is built for
# timed measurement runs - it sleeps for N seconds and then kills. Watching needs
# the opposite: run until the human says stop. The stop signal here is the window
# closing, which padglhost turns into its normal SIGINT-equivalent shutdown.
#
# SAFETY, which matters more here than anywhere else in the rig because this is
# the one script meant to be run by hand and left running:
#   - orphaned guests spin at ~140% CPU forever and ignore polite signals, so
#     every exit path below ends in SIGKILL and then VERIFIES with alive.sh.
#   - the trap covers Ctrl-C, SIGTERM, the window closing, the host dying, and
#     the guest dying. Previously Ctrl-C leaked both processes, because both are
#     setsid'd into their own sessions and the script sat in `sleep`.
#   - a wall-clock cap still applies (default 30 min) as a backstop, so a
#     forgotten window cannot burn a core all night. Pass minutes to change it,
#     or 0 for no cap.
#   - `timeout` is deliberately NOT used anywhere: it signals only its direct
#     child, which here is a setsid wrapper, so the guest survives it.
set -u
. "$(dirname "$0")/padpath.sh"
# A card run in a container without SYS_ADMIN goes on in its own user
# namespace, where it may mount the card (padpath.sh, PAD-872). First, so the
# lease, the build and every helper below are the re-executed run's.
pad_card_ns "$0" "$@" || exit 1

# ★ RIG SLOTS (padpath.sh). A slot run boots from and builds into its own
# overlay rootfs, so that has to be up before the first build below - and when
# it is not, say how, rather than letting ensurebuild write into an empty
# mountpoint directory that the next `slot.sh up` would then hide.
pad_slot_ready || exit 1
# THE LEASE (riglock.sh): this slot is ours for the run, or the run does not
# start - another session's run in it is not ours to boot on top of.
pad_slot_use run || exit 1
mkdir -p "$PAD_LOGDIR" 2>/dev/null && pad_give_back "$PAD_LOGDIR"
# WHO this run is for, fixed once for the whole run and every child: every
# window it opens puts it in the title bar (pad_title_tag), and the board's
# run record carries it to the app and the triage dashboard.
: "${PAD_LABEL=$(pad_label)}"
export PAD_LABEL
PAD_TITLE_TAG=$(pad_title_tag)
export PAD_TITLE_TAG
if [ "$PAD_SLOT" != 0 ] || [ -n "$PAD_LABEL" ]; then
    echo "[watch] rig slot $PAD_SLOT${PAD_LABEL:+ for $PAD_LABEL}: $ROOT"
fi

# ★ A HIDDEN RUN (PAD-230): PAD_HIDDEN=1 puts NOTHING on the desktop. David,
# 2026-09-27: agent sessions' rigs popping game windows is "very disruptive";
# the triage dashboard's rig pill names the game instead.
#
# NOT the renderer's own no-window mode. padglhost without a window skips
# win_open(), and win_open() is where the coin door is shut and the trough is
# filled (the latching switches) - a windowless run would boot a DIFFERENT
# machine, 48V disabled and no balls. So the renderer gets a real window, on a
# private Xvfb nobody looks at, and the run is byte-for-byte the visible one.
# The Windows-side playfield window is simply not opened (PAD_PLAYFIELD=0).
# Pictures come from glshot.sh (the FBO, not a window grab); switches from
# padsw.py / swpoke.py - neither ever needed a window.
#
# ONE DISPLAY PER RIG, :70+N, started once and reused by later runs of the same
# rig (an idle Xvfb costs nothing). WSLg mounts /tmp/.X11-unix READ-ONLY, so
# Xvfb cannot make its socket file there and listens on the ABSTRACT socket
# only (libX11 tries that first, so clients never notice). That is also why the
# DISPLAY gate below passes a hidden run (pad_display_state says `hidden`): it
# looks for the socket FILE.
# Readiness is Xvfb's own -displayfd, not a probe tool the distro may lack.
#
# ★ THE DISPLAY MUST BE THIS DISTRO'S OWN XVFB (PAD-488; pad_hidden_display in
# padpath.sh). The WSL distros share one network namespace but not SysV IPC,
# and this used to reuse whatever Xvfb listened on :70+N - measured 2026-10-09,
# rigs 1-4's were PAD-Runtime's while the sweeps ran in Ubuntu, and every frame
# failed Mesa's shared-memory attach ("MESA: error: Failed to attach to x11
# shm") and was dropped. Another distro's display is passed over for :1070+N.
#
# UNSAID, A RUN FOR A TICKET OR A SESSION IS HIDDEN (PAD-309). David,
# 2026-10-01: "shouldn't the rigs always be headless (no window) when
# running?" - the rule was the sessions' to remember, and one that did not
# left a sounding game and its playfield on his desktop. A run with a label
# (pad_label: PAD_LABEL, the slot's holder, PAD_TICKET, a ticket branch) or
# on a rig of its own is hidden unless it says PAD_HIDDEN=0 (or
# PAD_VISIBLE=1). The app always says. An unlabelled run on rig 0 - David's
# own, from main - is seen, as before.
if [ -z "${PAD_HIDDEN:-}" ]; then
    if [ "${PAD_VISIBLE:-}" = 1 ]; then
        PAD_HIDDEN=0
    elif [ -n "$PAD_LABEL" ] || [ "$PAD_SLOT" != 0 ]; then
        PAD_HIDDEN=1
    else
        PAD_HIDDEN=0
    fi
fi
export PAD_HIDDEN
# PAD-811: where the game window goes (borderless, a monitor, full screen or
# a rectangle) is one file on the rig board, written by the app's Emulate tab
# and padvpx display, read live by padglhost. A hidden run's window is on a
# private display, so it never reads it.
if [ "$PAD_HIDDEN" = 0 ] && [ -z "${PAD_DISPLAY_CONF:-}" ]; then
    PAD_DISPLAY_CONF="$(pad_board_dir)/display.conf"
fi
export PAD_DISPLAY_CONF
if [ "$PAD_HIDDEN" = 1 ]; then
    if ! HID_N=$(pad_hidden_display "$PAD_SLOT"); then
        echo "[watch] PAD_HIDDEN=1: no private X display for rig $PAD_SLOT" \
             "(:$((70 + PAD_SLOT)) and up are other distros')" >&2
        exit 1
    fi
    if ! grep -qa "@/tmp/.X11-unix/X$HID_N\$" /proc/net/unix 2>/dev/null; then
        if ! command -v Xvfb >/dev/null 2>&1; then
            echo "[watch] PAD_HIDDEN=1 needs Xvfb, which is not installed:" >&2
            echo "[watch]   sudo apt-get install -y xvfb" >&2
            exit 1
        fi
        rm -f "/tmp/.X$HID_N-lock" 2>/dev/null
        HID_READY=$(mktemp)
        # An option goes BEFORE the display number (PAD-1826): JJP scripts
        # older than PAD-1803, still in other sessions' worktrees, run
        # `pkill -f "Xvfb :1"`, which matched "Xvfb :1071 ..." anywhere in a
        # command line and took this rig's screen with it.
        setsid Xvfb -nolisten tcp ":$HID_N" -screen 0 1920x1080x24 -ac \
            -displayfd 3 3>"$HID_READY" </dev/null >/dev/null 2>&1 &
        for i in $(seq 1 50); do [ -s "$HID_READY" ] && break; sleep 0.1; done
        if [ ! -s "$HID_READY" ]; then
            rm -f "$HID_READY"
            echo "[watch] PAD_HIDDEN=1: the private X display :$HID_N did not" \
                 "come up in 5 s" >&2
            exit 1
        fi
        rm -f "$HID_READY"
    fi
    export DISPLAY=":$HID_N"
    export PAD_PLAYFIELD=0
    # ★ AND THE HIDDEN WINDOW GETS ONE FRAME IN 30 (PAD-488). Nobody looks at
    # it: glshot.sh, the picture check and every sweep read the guest's FBO,
    # which the renderer fills for every frame either way. Presenting is the
    # letterbox blit and the swap, in software here (Xvfb has no DRI3, so no
    # GPU): Godzilla Pro 1.16 in attract, one rig, 40 s each, interleaved -
    # the renderer took 105-108% of a core presenting every frame, 74%
    # presenting none, 75-76% presenting one in 30. One in 30 keeps the window
    # a live picture, about once a second, for next to nothing. The game sees
    # nothing of it - a frame is acknowledged the same either way.
    # A caller who names PAD_GL_WIN_EVERY still wins (1 = every frame).
    export PAD_GL_WIN_EVERY=${PAD_GL_WIN_EVERY:-30}
    echo "[watch] hidden run: no windows on the desktop (private display" \
         "$DISPLAY, no playfield window; pictures with glshot.sh;" \
         "the window gets 1 frame in $PAD_GL_WIN_EVERY)"
fi

# ★ RIG-LOCAL EXTRA ENVIRONMENT (item 67). The app assembles the run's
# environment and has no field for "one more PAD_* knob", so an instrument
# that is armed by one (PAD_REG_HOOK, PAD_PEEK, PAD_PASS_HOOK, PAD_GL2_W...)
# had no way in from the Start button. `$PAD_HOME/.pad_env` (PAD_ENV_FILE to
# point elsewhere) is sourced here with every assignment exported, and named
# in the log so a run carrying one can never pass as a plain run. Delete the
# file to go back to a plain run.
# Per slot: an instrument armed for one session's slot must not ride along
# into another session's run.
PAD_ENV_FILE=${PAD_ENV_FILE:-${PAD_SLOTDIR:-$PAD_HOME}/.pad_env}
if [ -f "$PAD_ENV_FILE" ]; then
    set -a; . "$PAD_ENV_FILE"; set +a
    echo "[watch] EXTRA ENVIRONMENT from $PAD_ENV_FILE:" \
         "$(grep -v '^#' "$PAD_ENV_FILE" | grep . | tr '\n' ' ')"
fi
# ★ A SPIKE 3 CARD IS REFUSED HERE, BEFORE ensurebuild.sh (PAD-367, PAD-2186).
# Its partitions are LUKS2-encrypted, so cardmount.sh cannot mount it and a
# first run's guest build cannot extract it either: asked after ensurebuild,
# as it was, a fresh Mac box died in debugfs with a misleading "No such file
# or directory" and this line never showed. Reads only the MBR.
# PAD-2204: a replaced build lives in its folder's "older versions"
if [ -n "${PAD_CARD:-}" ] && [ ! -e "$PAD_CARD" ] && [ -e "$(dirname "$PAD_CARD")/older versions/$(basename "$PAD_CARD")" ]; then
    export PAD_CARD="$(dirname "$PAD_CARD")/older versions/$(basename "$PAD_CARD")"
fi
if [ -n "${PAD_CARD:-}" ] && pad_spike3_refuse "$PAD_CARD" watch; then
    exit 1
fi
. "$(dirname "$0")/ensurebuild.sh"
# ★ $PAD_HOME AND NOT $HOME, HERE AND FOR EVERY LOG PATH BELOW.
#
# padpath.sh's header states the rule and killgame.sh and alive.sh were both
# converted to it; this script - the one that CREATES all of those files - still
# had twenty-two uses of $HOME, and the two sides therefore disagreed about the
# same file the moment the two differed. killgame.sh kills
# `^tail -q -n 0 -F $PAD_HOME/padvid\.log` and this started one on
# `$HOME/padvid.log`.
#
# THEY DIFFER UNDER ELEVATION, WHICH IS HOW THE APP RUNS (item 13) AND HOW A
# LINUX DESKTOP REACHES THE SAME PLACE (`sudo`). Under sudo $HOME is /root, so
# every log went to /root - a 0700 directory - and then the helper drop below
# ran the readers of those logs as the DESKTOP USER, who cannot traverse it.
# The `cd` is the worst of them: a dropped helper inherits a working directory
# it cannot stat. Measured from a user's Ubuntu 26.04 log (PAD-182), where
# /root/padglhost.log and /root/padglhost.log.gpu were named as the place to
# look at a fault the reader had no way to read.
cd "$PAD_HOME"

# ---- WHAT RUNS IS BUILT, AND BUILT FROM THESE SOURCES ----------------------
#
# Both of these used to be assumed. The shim was rebuilt here from v0.113.0 and
# the renderer was not checked at all, which is how a user got
# `env: './padglhost': No such file or directory` ten seconds after Start said
# "Starting...". ensurebuild.sh holds the whole rule and the reasoning; it is
# sourced rather than copied so runbridge.sh gets the same answer.
#
# MISSING blocks the start, STALE never does. What is already built still runs
# the game, so a machine that cannot rebuild keeps its emulator; but a binary
# that was never built means no hardware or no picture at all, and starting the
# guest anyway just leaves a 140%-CPU process to kill.
#
# AND THAT IT RUNS. "The guest filesystem is there" and "a program can be
# started inside it" are different questions, and a user whose rootfs answered
# yes to the first and no to the second got `chroot: failed to run command
# '/bin/sh': No such file or directory` and then sixty seconds of waiting for a
# game that had already died. Asked BEFORE the shim and the renderer, because
# both build into a filesystem that has to work first.
pad_ensure_rootfs || exit 1
pad_ensure_guest_exec || exit 1
pad_ensure_shim || exit 1
pad_ensure_bridge || exit 1
# ★ ITEM 90 - IS THERE A MENU ON THIS CARD? DECIDED HERE, ONCE, AND EXPORTED.
#
# David, 2026-09-02: "i shouldn't have to check off 'boot selector' in the
# emulate tab. if it has multi-boot, i expect to see the multi-boot screen."
# So PAD_SELECT stopped being a flag someone has to set and became a
# three-way switch: UNSET asks the CARD, 1 forces the menu on, 0 forces it
# off. pad_select_wanted (padpath.sh) is the only reader of it and
# parts.py --multiboot is the only definition of "this card boots into a
# menu"; the answer is resolved to a plain 1 or 0 HERE and exported, so
# run_game.sh is handed the decision rather than making a second one.
#
# EARLY, AND ONCE. The probe is a handful of debugfs reads on the card's
# rootfs - a few hundred milliseconds - and it runs before anything is built,
# so a menu run has its selector gate below and a plain run never pays for
# one. No PAD_CARD means no probe at all (an extracted title under games/ has
# nothing to choose between).
#
# NOT `$(pad_select_wanted ...)`: the function answers in PAD_SELECT_WHY and
# PAD_SELECT_AUTO as well as in its exit status, and a command substitution
# would run it in a subshell where both of those die. PAD_SELECT_AUTO is the
# PROVENANCE - 1 when the card decided, 0 when a human did - and every gate
# below reads it to know whether a menu it cannot give is a refusal or a
# shrug. Exported, because run_game.sh has the same gates.
pad_select_wanted "${PAD_CARD:-}" && PAD_SELECT=1 || PAD_SELECT=0
export PAD_SELECT PAD_SELECT_AUTO
# ★ PAD-1279: A PAD TEST CARD IS ITS MENU. It carries no game: its selector
# stays in the TEST CARD menu until power-off, and the files it shows sit on
# its games partition under testcard/. cardmount.sh binds that as the title,
# run_game.sh hands the selector the card's own images.conf as it is, and the
# run lasts as long as the menu does. PAD_SELECT=0 cannot skip it: there is
# nothing else on the card to boot.
PAD_TESTCARD=0
if [ -n "${PAD_CARD:-}" ] && python3 "$RIG/parts.py" --testcard "$PAD_CARD" >/dev/null 2>&1; then
    PAD_TESTCARD=1
    PAD_SELECT=1
    echo "[watch] a PAD test card: its TEST CARD menu in the game window, no game (close the window to end)"
fi
export PAD_TESTCARD PAD_SELECT
SEL_WHY=${PAD_SELECT_WHY:-}   # `set -u` is on; the function always sets it
# WHAT IT DECIDED AND WHY, in one line, because "the menu did not come up" and
# "the menu came up and I did not want it" are both answered here. The words
# are pad_select_wanted's own - it is the only thing that knows whether the
# CARD or the caller decided, and a sentence rebuilt out here from the 1/0
# would eventually say "this card carries a menu" about an override.
if [ -n "${PAD_CARD:-}" ] || [ "${PAD_SELECT:-}" = 1 ]; then
    echo "[watch] boot selector: $SEL_WHY"
fi
# ★ A CARD MUST NEVER MAKE THE EMULATOR REFUSE TO START (2026-09-02).
#
# Every gate under PAD_SELECT below used to be fatal, and while PAD_SELECT
# meant "the user asked for a menu" that was right: giving them the primary
# without a word is the silent-fallback fault every gate in this script exists
# to stop. Since the CARD started answering that question, the same gates
# would kill a run nobody asked anything of - a rig without a cross compiler,
# a second games partition that will not mount - and a card that booted
# yesterday would simply not start today.
#
# So the rule became: a menu the CARD asked for degrades to no menu, out
# loud, and the game still boots; a menu a HUMAN asked for still refuses.
# PAD_SELECT_AUTO (padpath.sh, set beside the answer) is which. Returns 0
# when it has switched the menu off and the caller should carry on, 1 when
# the caller must fail - `pad_select_off "..." || exit 1` at every site.
pad_select_off() {
    if [ "${PAD_SELECT_AUTO:-}" = 1 ]; then
        echo "[watch] boot selector: $1" >&2
        echo "[watch]   the CARD asked for this menu, nobody typed" >&2
        echo "[watch]   PAD_SELECT=1, so this run boots the primary image" >&2
        echo "[watch]   without a menu rather than refusing to start." >&2
        PAD_SELECT=0
        export PAD_SELECT
        return 0
    fi
    echo "[watch] PAD_SELECT=1 was asked for, but $1" >&2
    echo "[watch]   PAD_SELECT=0 boots this card without a menu." >&2
    return 1
}
# ITEM 90: the boot selector, ONLY on a run that asked for it, and MISSING is
# fatal only for a run that ASKED - see pad_select_off above.
if [ "${PAD_SELECT:-}" = 1 ] && ! pad_ensure_select; then
    pad_select_off "this rig has no boot selector built and cannot build one" \
        || exit 1
fi

MINS=${1:-30}
LOG=${LOG:-$PAD_LOGDIR/gzwatch.log}
# FAIL NOW if it cannot be written, not at the game start 400 lines down. A bad
# LOG used to surface as one bash "No such file or directory" over a run that
# then looked normal forever: the start's `> "$LOG"` redirect failed, so the
# game simply never ran. macOS hit exactly this with a WSL home path handed
# into the container. `>>` on purpose - this is a writability probe, and the
# truncation stays where it always was, at the game start itself.
# A read-only Linux disk fails this probe too, and its cure is not LOG (PAD-816).
if pad_disk_readonly "$(dirname "$LOG")"; then
    pad_disk_readonly_say watch
    exit 1
fi
: >> "$LOG" || { echo "[watch] LOG=$LOG is not writable here - nothing would start. Fix or unset LOG." >&2; exit 1; }
HOSTLOG=$PAD_LOGDIR/padglhost.log
# The virtual playfield's own log, on the same rule as autoattract's and the
# ball feeder's: a helper that is started in the background writes somewhere a
# human can read afterwards. This one was the exception - both its streams went
# to /dev/null - and that is why "the playfield window never appeared" has never
# had an answer in any log on any machine (2026-08-11, james_bond_pro).
PFLOG=$PAD_LOGDIR/padplayfield.log
RING_HOST=$ROOT/dump/padgl
RING_GUEST=/dump/padgl
# The keyboard channel. Same host-path/guest-path split as the GL ring: the
# native renderer owns the window and so is the only thing that can see a key,
# the shim inside the emulated game is the only thing that can press a switch.
SW_HOST=$ROOT/dump/padsw
# Live LED state (padled.h): the shim decodes the insert boards' per-LED writes
# and publishes them here, so the virtual playfield needs no log and no
# PAD_NB_LOG - raising that quadruples the boot.
LED_HOST=$ROOT/dump/padled
LED_GUEST=/dump/padled
# VILLAIN VISION (padlcd.h, item 83): the lcdnode's display-id frames, decoded
# by the shim into a one-page block so the playfield's LCD panel needs no log.
# Only a title whose node directory declares an lcdnode gets a node id (below),
# so on every other title the shim publishes nothing.
LCD_HOST=$ROOT/dump/padlcd
LCD_GUEST=/dump/padlcd
SW_GUEST=/dump/padsw
# Audio: the guest writes PCM into a FIFO, a native ffmpeg drains it into WSLg's
# PulseAudio. Same host-path/guest-path split as the GL ring and the keyboard.
# Off unless PAD_AUDIO=1 (the app's Emulate tab), and never on a hidden run.
AUD_HOST=$ROOT/dump/audio.fifo
AUD_GUEST=/dump/audio.fifo
AUD_FMT_HOST=$ROOT/dump/audio.fmt
AUD_FMT_GUEST=/dump/audio.fmt
AUD_RATE=${PAD_AUDIO_RATE:-48000}   # fallback only; the guest reports the real one
# Video: the guest has no H.264 decoder at all, so the HOST decodes with ffmpeg
# and publishes raw I420 frames into a shared ring. Same split as the GL bridge
# and the audio player. PAD_VID=0 turns it off.
VID_HOST=$ROOT/dump/padvid
VID_GUEST=/dump/padvid
# PAD-2526 "Sharper videos": the bigger frames (padvidhd.h), in memory and never
# on the disk, and the note that tells padvidhost about them. The note sits
# beside the ring so a decoder restarted later (restorestate.sh) reads it too.
VID_HD_SHM=/dev/shm/padvidhd-${PAD_SLOT:-0}
VID_HD_NOTE=$ROOT/dump/vidhd
S=$RIG

# WAS THE RENDER SIZE ASKED FOR BY THE CALLER? Recorded before the default is
# applied, because `${PAD_GL_W:-1360}` cannot be asked again afterwards - the
# variable is set either way from here on. The one-screen cabinets' block far
# below needs to know the difference: a sweep that names a size by hand must
# get exactly what it asked for, and a title's reported panel must not silently
# overwrite it.
GL_WH_FROM_CALLER=0
if [ -n "${PAD_GL_W:-}${PAD_GL_H:-}" ]; then GL_WH_FROM_CALLER=1; fi
export PAD_GL_W=${PAD_GL_W:-1360}
export PAD_GL_H=${PAD_GL_H:-768}
# ★ WHICH DRIVER RENDERS THE GPU PATH, AND ONLY WHERE THAT DRIVER EXISTS.
#
# d3d12 is WSLg's GPU and nothing else's: Mesa's d3d12 gallium driver on top of
# libd3d12core.so out of /usr/lib/wsl/lib, which Windows injects into the VM.
# Inside WSL it has to be forced, because without it Mesa picks llvmpipe with a
# perfectly good GPU sitting there.
#
# NAMING IT ON A LINUX DESKTOP IS A GUARANTEED FAILURE (PAD-182). There is no
# /usr/lib/wsl/lib on a real machine, so the renderer cannot start, the run
# takes the software retry below, and every start costs ten seconds and two
# alarming paragraphs - on a box whose own driver (iris, radeonsi, amdgpu, zink)
# was the right answer and was never asked. Mesa's own choice IS the answer off
# WSL, so the variable is left alone there.
#
# A CALLER WHO NAMED ONE STILL WINS, on both platforms - that is what the `:-`
# has always meant, and it is how the GPU path can be asked for on a Linux
# desktop that wants a particular driver.
if [ "$IS_WSL" = 1 ]; then
    export GALLIUM_DRIVER=${GALLIUM_DRIVER:-d3d12}
fi
#: WHAT THE GPU PATH RENDERS ON, remembered so pad_gl_gpu() can put it back
#: EXACTLY after a software retry - "d3d12 by name" was right while d3d12 was
#: the only answer this script could give. `mesa-default` is not a driver, it is
#: the absence of a forced one; a PAD_ name so the cfg block far below prints it
#: without being told to, because a log that does not say which driver rendered
#: the run cannot be compared with any other run.
export PAD_GL_DRIVER=${GALLIUM_DRIVER:-mesa-default}

# WHICH GPU, because this machine has two and Mesa picks the wrong one.
#
# Measured 2026-08-06 with gpuprobe, which renders the game's actual workload
# and glFinish()es before it stops the clock:
#     default                              D3D12 (AMD Radeon(TM) Graphics)   1.096 ms/frame
#     MESA_D3D12_DEFAULT_ADAPTER_NAME=NVIDIA  D3D12 (NVIDIA GeForce RTX 5090)  0.026 ms/frame
# The desktop is a 4K 120 Hz display on the RTX 5090; the AMD part is an
# integrated Radeon driving no display at all. So the rig was rendering every
# frame on the iGPU - which has no VRAM and takes its bandwidth out of SYSTEM
# memory, i.e. out of everything else running on the machine - and the result
# then had to cross to the NVIDIA adapter to be shown. That is item 18's
# territory: a cost that no CPU counter can see, which is exactly the shape of
# a machine that "feels sluggish" while every throughput number says it is idle.
#
# A SUBSTRING of the adapter name.
#
# ★ PICKED AUTOMATICALLY INSIDE WSL (PAD-258), for every user, not only this
# machine: gpupick.py asks DXCore - the library Mesa's d3d12 itself enumerates
# with - for Windows' own HighPerformance ordering and names the first adapter.
# It prints nothing when there is only one hardware adapter (nothing to choose,
# Mesa left exactly as it was) or when DXCore cannot be asked, so the worst
# case is the behaviour every run had before. ~0.1 s.
#
# A CALLER WHO NAMED ONE STILL WINS, the same `:-` rule as GALLIUM_DRIVER above.
# PAD_GL_ADAPTER=default opts out of the pick and leaves Mesa's own choice.
# Laptops: the discrete GPU costs battery; Windows' own HighPerformance order is
# what picks it, the same GPU a game launched on that laptop would get.
if [ -z "${PAD_GL_ADAPTER:-}" ] && [ "$IS_WSL" = 1 ] \
        && [ "${GALLIUM_DRIVER:-}" = d3d12 ]; then
    PAD_GL_ADAPTER=$(python3 "$RIG/gpupick.py" 2>/dev/null)
    [ -n "$PAD_GL_ADAPTER" ] && echo "[watch] renderer GPU: $PAD_GL_ADAPTER (auto)"
fi
[ "${PAD_GL_ADAPTER:-}" = default ] && PAD_GL_ADAPTER=
if [ -n "${PAD_GL_ADAPTER:-}" ]; then
    export PAD_GL_ADAPTER MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER"
fi

# WHICH TITLE. PAD_GAME picks it; run_game.sh has the full rule and prints what
# it chose. Everything below that is per-title reads it from here.
# PAD_CARD runs a title straight off its card image with no extraction; the
# title name then comes from the card, so ask cardmount.sh rather than guess.
GAME=${PAD_GAME:-}
# Set below only when THIS run creates the card mount, so teardown unmounts what
# it mounted and leaves a card someone else mounted alone. DECLARED HERE, ABOVE
# the block that sets it: the first version of this initialised it down with the
# other teardown variables, which is BELOW this block, so every card run wiped
# its own answer and quietly left the mount behind. The symptom was the exact
# thing being fixed, which is a good way to waste a run.
CARD_MNT=""
# ITEM 90: the EXTRA games partitions a PAD_SELECT run mounts beside the
# first ($CARDS/<label>.pN), only those this run created - same rule as
# CARD_MNT, one entry per mount, unmounted in teardown the same way.
CARD_MNTS=()
if [ -n "${PAD_CARD:-}" ]; then
    if [ ! -f "$PAD_CARD" ]; then
        echo "[watch] The card image this run was started with" >&2
        pad_card_unseen "$PAD_CARD" watch
        exit 1
    fi
    # Keep the WHOLE output, not just the path: it is the only place that says
    # whether this run created the mount or joined one that already existed,
    # and teardown must not unmount a card someone else is using. The [card]
    # lines are republished because $(...) swallows them, and "which image, from
    # the cache or from D:" is worth having in the run log.
    CARD_OUT=$(bash "$S/cardmount.sh" "$PAD_CARD")
    printf '%s\n' "$CARD_OUT" | grep '^\[card\]'
    CARD_PATH=$(printf '%s\n' "$CARD_OUT" | tail -1)
    [ -d "$CARD_PATH" ] || { echo "[watch] could not mount $PAD_CARD" >&2; exit 1; }
    case "$CARD_OUT" in
        *"already mounted"*) CARD_MNT="" ;;
        *)                   CARD_MNT=$(dirname "$CARD_PATH") ;;
    esac
    GAME=$(basename "$CARD_PATH")
    # The video host reads clips itself, outside the chroot, so it needs the
    # card's real path - the title is not under spike2root/games at all.
    export PAD_CARD PAD_VID_ROOT="$CARD_PATH"
    # ★ ITEM 90: a multi-image card's OTHER games partitions, mounted HERE so
    # that THIS run owns them for teardown (run_game.sh rejoins them exactly
    # as it rejoins the first). The first games partition is the mount above
    # - parts.py's --games and the head of its --list-games are the same
    # partition (p3) by construction - so it is skipped rather than mounted
    # twice under a second name.
    # Both failures here are the CARD's - an images.conf that promises trees
    # this image does not carry, a partition fuse2fs will not open - so both
    # go through pad_select_off: a menu that cannot be mounted is no menu,
    # never a run that will not start. A `break` and not an exit, because the
    # partitions already mounted are this run's to tear down.
    if [ "${PAD_SELECT:-}" = 1 ] && [ "$PAD_TESTCARD" != 1 ]; then
        SEL_PARTS=$(python3 "$S/parts.py" --list-games "$PAD_CARD" 2>/dev/null | awk '{print $1}')
        [ -n "$SEL_PARTS" ] \
            || pad_select_off "no games partition on $PAD_CARD" || exit 1
    fi
    if [ "${PAD_SELECT:-}" = 1 ] && [ "$PAD_TESTCARD" != 1 ]; then
        _first=1
        for _p in $SEL_PARTS; do
            if [ -n "$_first" ]; then _first=""; continue; fi
            _out=$(bash "$S/cardmount.sh" "$PAD_CARD" --part "$_p")
            printf '%s\n' "$_out" | grep '^\[card\]'
            _path=$(printf '%s\n' "$_out" | tail -1)
            if [ ! -d "$_path" ]; then
                pad_select_off "partition $_p of $PAD_CARD could not be mounted" \
                    || exit 1
                break
            fi
            case "$_out" in
                *"already mounted"*) ;;
                *) CARD_MNTS+=("$(dirname "$_path")") ;;
            esac
        done
        unset _first _p _out _path
    fi
    if [ "${PAD_SELECT:-}" = 1 ] && [ "$PAD_TESTCARD" != 1 ]; then
        echo "[watch] boot selector: games partitions on this card:" \
             "$(printf 'p%s ' $SEL_PARTS)"
    fi
elif [ -n "${PAD_GAME_DIR:-}" ]; then
    # A title directory anywhere on disk, bind mounted the same way.
    GAME=$(basename "${PAD_GAME_DIR%/}")
    export PAD_GAME_DIR PAD_VID_ROOT="${PAD_GAME_DIR%/}"
fi
[ -z "$GAME" ] && { GAME=$(readlink "$ROOT/games/game" 2>/dev/null); GAME=${GAME%/game}; }
GAME=${GAME:-godzilla_pro}
export PAD_GAME="$GAME"

# PAD-301: THE MACHINE'S FRAME CADENCE. A Godzilla Premium 1.16 traced on David's machine built its
# display ~29 frames a second (its GPU needs two refreshes a frame; the game skips a build while the
# renderer is busy), and its frames change every other swap here too (eglshim.c, item 27's `0x60 1x60`).
# At this rig's old 60 Hz swap the game built every frame and a mode's full-screen clip that lost whole
# frames to the HUD on the machine looked clean here. So a Godzilla run swaps at the machine's cadence
# (eglshim.c PAD_SWAP_VBLANKS). The mode runtime logs a machine's rate once a minute ("frames: the
# game built ...").
# PAD-357: EVERY Spike 2 title, not only Godzilla. At the 60 Hz swap a 30 fps video frame was held for
# one swap, then two, alternately - visible judder on a user's slower PC (i5-3570K, WSL2) - and every
# Spike 2 title plays its video at that rate on the same hardware. A caller who names a value still wins.
if [ -z "${PAD_SWAP_VBLANKS:-}" ]; then
    export PAD_SWAP_VBLANKS=2
fi
# (rigbatch.sh asks for 4 - 15 pictures a second - for its hidden sweep jobs, PAD-488.)
[ -n "${PAD_SWAP_VBLANKS:-}" ] && echo "[watch] a swap takes ${PAD_SWAP_VBLANKS} refresh(es) of 60 Hz" \
    "(2 is the machine's frame cadence)"

# ★ THE BOARD'S RUN RECORD: "a run is up in slot N" for everyone who is not
# this process - riglock.sh list, the app's Emulate tab, the triage dashboard,
# the next session deciding whether a slot is free. The main loop touches it
# while the run lives; teardown (and killgame.sh) removes it. A record whose
# mtime stops moving is a run that died without either.
BOARD_RUN="$(pad_board_dir)/slot-$PAD_SLOT.run"
# The game's speed as the shim reports it (dump/padspeed, "x4.000 ..."; PAD-484), as a short number: 4, 0.5, 1
# when nothing was asked. The record carries it (PAD-649) so the rig pills on the triage dashboard and the
# Emulate tab say "4x" while a sweep runs sped up.
# Only THIS run's file counts: the previous run's is still there at start (the dump is cleaned further down), and
# the boot runs at 1x whatever the last run was asked - so a file older than this run reads as nothing.
pad_board_speed() {
    local f=$ROOT/dump/padspeed
    [ -f "$f" ] && [ "$(stat -c %Y "$f" 2>/dev/null || echo 0)" -ge "${BOARD_STARTED:-0}" ] || return 0
    sed -n 's/^x\([0-9.]*\).*/\1/p' "$f" 2>/dev/null | head -1 | awk '{ printf "%g", $1 + 0 }'
}
BOARD_SPEED=""
BOARD_STARTED=$(date +%s)
pad_board_run() {
    mkdir -p "$(dirname "$BOARD_RUN")" 2>/dev/null || return 0
    # a root run's board stays the human's: their plain-user takes write locks in it (riglock.sh, PAD-803)
    pad_give_back "$(dirname "$BOARD_RUN")"
    BOARD_SPEED=$(pad_board_speed); BOARD_SPEED=${BOARD_SPEED:-1}
    # "emu" and "audio" as every emulator's record has them (tools/rigboard.sh,
    # PAD-296); a hidden run is silent whatever PAD_AUDIO says (see below).
    printf '{"emu":"spike2","slot":%s,"game":"%s","label":"%s","distro":"%s","root":"%s","pid":%s,"started":%s,"hidden":%s,"audio":%s,"speed":%s}\n' \
        "$PAD_SLOT" "$GAME" "$PAD_LABEL" "${WSL_DISTRO_NAME:-$(uname -n)}" "$ROOT" "$$" \
        "$BOARD_STARTED" "$([ "$PAD_HIDDEN" = 1 ] && echo true || echo false)" \
        "$([ "$PAD_HIDDEN" != 1 ] && [ "${PAD_AUDIO:-0}" != 0 ] && echo true || echo false)" \
        "$BOARD_SPEED" > "$BOARD_RUN.tmp" 2>/dev/null \
        && mv -f "$BOARD_RUN.tmp" "$BOARD_RUN" 2>/dev/null
    return 0
}
pad_board_run
BOARD_BEAT=0

# THE GAME MUST OWN ITS NVRAM (item 111). The guest runs as this user (root
# only inside its own namespace), and an elevated rig step - a root selftest,
# a root-run build - leaves data/nv/<title> and nvram-<title>.bin owned by
# root, which the game cannot write. Beatles then exits within seconds with
# FATAL error 256 ("NVMigration: create_current_map_file created an invalid
# or mismatched file"), written only to /dump/debug_log.txt; other titles
# lose their settings and audits silently. Nothing in the run can repair it
# (root's files), so refuse with the one command that does.
#
# ★ REPAIRED FIRST, REFUSED ONLY IF THAT FAILS (PAD-1307). The cause is known
# and the cure is safe - give the rig user back what is under its own rig - so
# making the user do it in a shell was asking them to fix what they did not
# break. Root is reached WITHOUT ASKING: `sudo -n` where sudo needs no password
# (PAD's own Ubuntu user is set up that way), else WSL interop - `wsl.exe -u
# root` is root for any Windows user, no password, by design. Only files this
# user does not own are touched (-xdev: never into a mount below), and the log
# says how many. The card cache and the run records are included: the game
# never writes them, but a root-owned one stops cardmount and riglock in the
# same way. The refusal below is still the answer when no root could be had.
pad_root_noask() {
    [ "$(id -u)" = 0 ] && { "$@"; return; }
    if command -v sudo >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
        sudo -n "$@"; return
    fi
    [ -n "${WSL_DISTRO_NAME:-}" ] || return 1
    local w
    w=$(command -v wsl.exe 2>/dev/null || echo /mnt/c/Windows/System32/wsl.exe)
    [ -x "$w" ] || return 1
    timeout 120 "$w" -d "$WSL_DISTRO_NAME" -u root --cd / -e "$@" < /dev/null
}
if [ "$(id -u)" != 0 ]; then
    own_dirs=""
    for d in "$ROOT/data" "$ROOT/dump" "$PAD_HOME/cardcache" "$PAD_HOME/.pad-rig"; do
        [ -d "$d" ] && own_dirs="$own_dirs $d"
    done
    # shellcheck disable=SC2086
    if [ -n "$own_dirs" ] && [ -n "$(find $own_dirs -xdev ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
        # shellcheck disable=SC2086
        n=$(pad_root_noask find $own_dirs -xdev ! -user "$(id -u)" -print \
                -exec chown -h "$(id -u):$(id -g)" {} + 2>/dev/null | wc -l)
        if [ "${n:-0}" -gt 0 ]; then
            echo "[watch] gave $(id -un) back $n file(s) an elevated run had left to root (data, dump, card cache, run records)"
        else
            echo "[watch] files under the rig are owned by root and could not be given back (no sudo -n, no wsl.exe)" >&2
        fi
    fi
    nv_bad=""
    for p in "$ROOT/data/nv/$GAME" "$ROOT/data/nvram-$GAME.bin"; do
        [ -e "$p" ] || continue
        [ -O "$p" ] || { nv_bad="$nv_bad $p"; continue; }
        # THE FILES INSIDE, NOT ONLY THE FOLDER (PAD-259). The game writes its
        # own record files mode 000 and gets past that as root in its namespace
        # - which overrides permissions only on files this user owns. One
        # root-owned mode-000 00000008.crc32 left in LKRAM by an elevated run
        # was enough for FATAL 256 on james_bond_60th_le, under a folder this
        # check passed. Only a file the game cannot even READ is refused: a
        # root-owned but readable one has not been seen to stop a title.
        f=$(find "$p" ! -user "$(id -u)" ! -readable -print -quit 2>/dev/null)
        [ -n "$f" ] && nv_bad="$nv_bad $f"
    done
    if [ -n "$nv_bad" ]; then
        echo "[watch] REFUSING: this title's NVRAM is not owned by $(id -un):$nv_bad" >&2
        echo "[watch]   an elevated rig step left it to root, and the game cannot write it (Beatles" >&2
        echo "[watch]   exits with FATAL error 256 in seconds; other titles lose their settings)." >&2
        echo "[watch]   PAD could not reach root to give it back (sudo asks for a password, no wsl.exe)." >&2
        echo "[watch]   Fix: wsl -u root chown -R $(id -un):$(id -gn) $ROOT/data $ROOT/dump" >&2
        exit 1
    fi
fi

# ★ NO SECOND CLOCK-SETTER IN THIS DISTRO (PAD-1307, PAD-932). WSL keeps the
# guest clock on Windows time; systemd-timesyncd setting it from NTP as well
# fights that, and the clock has been seen running up to 2.5% fast - which is
# the clock PulseAudio paces the sound on, so the sound drifts and breaks up.
# WSL only (on a Linux desktop timesyncd IS the clock's keeper), only where
# systemd runs it; PAD_KEEP_TIMESYNC=1 keeps it. The app does the same for
# every running distro (core/timesync.py) - the clock is shared between them.
if pad_is_wsl && [ "${PAD_KEEP_TIMESYNC:-}" != 1 ] && [ -d /run/systemd/system ] \
        && command -v systemctl >/dev/null 2>&1 \
        && { systemctl is-active --quiet systemd-timesyncd \
             || systemctl is-enabled --quiet systemd-timesyncd 2>/dev/null; }; then
    if pad_root_noask systemctl disable --now systemd-timesyncd >/dev/null 2>&1; then
        echo "[watch] turned off systemd-timesyncd: it fights WSL's own clock and the sound drifts (PAD_KEEP_TIMESYNC=1 keeps it)"
    else
        echo "[watch] systemd-timesyncd is running and fights WSL's clock (sound can drift); no root to turn it off" >&2
    fi
fi

# UNPOPULATED NODES ARE PER TITLE, AND ARE NOW DERIVED FROM THE TITLE.
# The shim answers all 64 node addresses, so an absent board looks present, and
# slot 2 is the one board whose "registered" bit is board[+144] != 0 - a
# manufactured node 2 can never be suppressed and sits on Tech Alerts forever.
# Staying silent for it is the accurate behaviour, not a workaround.
#
# THIS USED TO BE `case "$GAME"` WITH ONE ENTRY (godzilla_pro|godzilla_le -> 2),
# so Godzilla cleared its Tech Alerts and every other title sat on one. That is
# what David hit on Jaws: "it got past the initial service screen, but said node
# 2 wasn't registered". The list was never Godzilla-specific in principle - it
# was just the only title anyone had measured - and the answer is in every
# title's own binary, so nodecensus.py reads it there. Same shape as mktables.py:
# derived from the title, nothing committed, nothing to add per title.
#
# It is asked with an EXPLICIT binary path because this runs BEFORE the game
# starts, so `dump/title` does not exist yet and gameinfo would fall back to the
# empty `games/<title>` stub that a card run bind-mounts over later.
#
# A title whose device table cannot be read silences NOTHING, which is the safe
# direction and is exactly what every non-Godzilla title did before: an extra
# board answering is a Tech Alert you can see, whereas silencing a board that IS
# populated loses its devices with no message at all. John Wick LE is the live
# example - it names connector 2a on 288 records, so its node 2 is real and a
# blanket "silence 2" would have cost it 288 devices while looking like a fix.
if [ -n "${CARD_PATH:-}" ]; then GAME_ELF="$CARD_PATH/game"
elif [ -n "${PAD_GAME_DIR:-}" ]; then GAME_ELF="${PAD_GAME_DIR%/}/game"
else GAME_ELF="$ROOT/games/$GAME/game"; fi

# ★ ITEM 51: THE TITLE'S NODE DIRECTORY, DERIVED BEFORE ANYTHING CONSUMES IT.
# Each game ELF statically declares its node ids and board types; nbdir.py
# reads that (validated to reproduce godzilla's measured claims exactly) and
# the shim answers the game's identity requests from the result instead of
# from godzilla's hard-coded table - which is what had star_wars looping
# "UPDATING NODE BOARD RUNTIME 12 / UPDATE FAILED" over attract: nodes
# 10/11/13/15 claimed as firmware-0.1.0 pinnodes it never had. Written
# tmp+mv so a failed derivation cannot half-write the file; failure keeps
# the shim's built-in fallback, which is exactly the pre-item-51 behaviour.
# IS THIS FIRMWARE STERN'S, OR ONE WE REWROTE? One line, every run, because a
# log cannot be re-read later for a fact nobody recorded. PAD-102 was chased
# against a rethemed card on the assumption custom content was involved (it was
# not - the stock image crashed the same way), and the reverse mistake costs
# more: a log from a card whose firmware PAD's blip-free patch rewrote, read as
# stock, sends the next pass hunting a Stern bug we introduced. Structural, no
# addresses - see gameinfo.firmware_provenance().
PROV=$(python3 "$RIG/gameinfo.py" --provenance "$GAME_ELF" 2>/dev/null)
[ -n "$PROV" ] && echo "[watch] firmware: $PROV"

# PAD-484: ANOTHER BUILD'S SWITCH LIST GOES BEFORE ANYTHING READS IT. The tables
# are kept per TITLE, and mktables refuses a list another build made (the
# jurassic_park_le lesson) - but only in its pass two, once this run's own dump
# is in, ~20 s into the boot, and its pass one cannot tell either (the run has
# not published dump/title yet). By then padglhost had latched the coin door
# and the trough on that build's ids, and autoattract and ballfeed had read
# them: Iron Maiden LE 1.18 after an older build is every id one off - Service
# Back pressed Headphone Detect, the check's Start was Tournament Start, "48V
# DISABLED", the feeder watching the wrong trough for the whole run. Without
# it the run is the title's first run on this rig (item 49): the platform ids,
# the playfield withheld until pass two writes this build's list. Asked with
# the explicit binary, as nbdir.py is below. Only an answer of "another
# build's" removes anything - a python that fails says nothing of the kind.
if [ -f "$GAME_ELF" ] && [ -f "$PAD_TABLES/$GAME/switch_list.txt" ]; then
    SWCUR=$(python3 "$RIG/mktables.py" --current --game "$GAME" --elf "$GAME_ELF" 2>/dev/null)
    # PAD-367: "an older reader's" is the same verdict for the same binary -
    # the list was derived before a reader fix and its ids may be one off.
    case "$SWCUR" in
        "switch list: another build's"*|"switch list: an older reader's"*)
            rm -f "$PAD_TABLES/$GAME/switch_list.txt" "$PAD_TABLES/$GAME/switch_xy.txt"
            echo "[watch] $GAME's cached switch list is ${SWCUR#switch list: } -" \
                 "removed; this run derives its own" ;;
    esac
fi

NBID="$PAD_TABLES/$GAME/node_ident.txt"
mkdir -p "$PAD_TABLES/$GAME" 2>/dev/null
NBID_FRESH=0
# --reuse: the derivation walks the binary's whole RW segment, which is 184.6 MB
# on rush_le (godzilla_le's ENTIRE binary is 8.0 MB) and 11.2 s of a start that
# has nothing else to do. The table records what it was built from - the ELF's
# name and size AND the hex firmware beside it, because PAD's own blip-free
# patch rewrites those - and is copied instead when that has not moved. Still
# FRESH: "derived from this title's own hexes" (item 82) is a fact about the
# source, not about the clock, and the key is the source. See nbdir.source_id().
if NBID_HOW=$(python3 "$RIG/nbdir.py" "$GAME_ELF" --hexdir "${GAME_ELF%/*}" \
        --reuse "$NBID" --out "$NBID.tmp" 2>/dev/null) \
        && grep -q '^node=' "$NBID.tmp"; then
    mv -f "$NBID.tmp" "$NBID"
    NBID_FRESH=1
    # WHICH START BUILT THIS TABLE, in the words of the one that printed the
    # line. A reader working out why a board claims what it claims should not
    # have to know that "derived" sometimes means "copied".
    if [ "$NBID_HOW" = reused ]; then
        echo "[watch] node identity: $(grep -c '^node=' "$NBID") boards from" \
             "$GAME's own node directory (unchanged since the last start -" \
             "same binary, same node firmware, so the table was not re-read)"
    else
        echo "[watch] node identity: $(grep -c '^node=' "$NBID") boards derived" \
             "from $GAME's own node directory"
    fi
else
    rm -f "$NBID.tmp" 2>/dev/null
    if [ -f "$NBID" ]; then
        echo "[watch] node identity: derivation failed; keeping the previous" \
             "run's table"
    else
        echo "[watch] node identity: derivation failed; the shim keeps its" \
             "built-in (godzilla) table"
    fi
fi
# ★ THE SECOND DISPLAY'S GEOMETRY IS THE BACKBOX'S, AND THAT IS READ OFF
# THE GAME (items 65 and 67, settled 2026-09-05 on mando_le). The render
# thread presents display 2 through a viewport of DISPLAY 0's size
# (0x4519f4 -> the glViewport at 0x45201c) while it builds display 2's FBO,
# ortho and presenter quad from display 2's own geometry - which only comes
# out whole when the two geometries are equal. Told 1280x800 (the fb2
# FB_SetTiming record display2.py reads), the topper lost 80 columns and 32
# rows; told 1360x768 it was complete. So the FB_SetTiming record is the
# PANEL's timing request, not the geometry EGL reports back, and eglshim's
# default - every display answers the backbox's size - is the game's own
# assumption. PAD_GL2_W/H from the caller still override for a sweep.
#
# ★ WHAT THE PANEL RECORD *IS* GOOD FOR IS THE WINDOW (item 65, peanuts'
# matrix 2026-09-07). The ruling above is about the geometry the GAME is told.
# The window it is shown in is a different question, and this rig was
# answering it with the same number - so a Mandalorian topper, a Star Wars
# playfield LCD and a Stranger Things projector all opened as a 1360x768 box,
# which is the shape of none of them. The title's own FB_SetTiming record is
# exactly the panel that render is scaled onto, and it agrees with what was
# reported from the machines:
#
#     mando_le         record fb2 1280x800   reported "should be 1280 x 800"
#     star_wars_le     record fb2  480x272   reported "expected: 480 x 272"
#     venom_le         record fb2  800x480   reported 480x800 - the same panel,
#                                            mounted in portrait (see below)
#     stranger_things  record fb2  848x480   reported 368x214
#
# So it is EXPORTED as a window size and never as the render size, and
# PAD_GL2_WIN_W/H is a separate pair from PAD_GL2_W/H for that reason alone.
# padglhost letterboxes the render into the window already, so this changes
# nothing the guest can see: the game is told the same thing it was told
# before, and the picture keeps its aspect.
#
# ★ IT IS THE TITLE'S OWN DECLARATION, NOT A TABLE. Item 65 carried five rows
# inferred from how big the content looked, with its own warning that a wrong
# table is worse than none - and stranger_things is why that warning was
# right: the number in the queue is 368x214 and the panel this title asks for
# is 848x480. Nothing here is committed per title, so a build that changes its
# panel says so itself.
#
# ORIENTATION IS NOT IN THE RECORD and is not guessed at here. venom_le's
# topper is a portrait-mounted panel whose timing record is its native
# landscape 800x480, so its window comes out the right SIZE and still on its
# side. Rotating it needs the direction measured off a frame, the way item 67
# measured the mirror, and that has not been done - see the queue.
if [ -f "$GAME_ELF" ]; then
    _d2all=$(python3 "$RIG/display2.py" "$GAME_ELF" 2>/dev/null)
    # BOTH OR NEITHER, and the caller still wins: a sweep that sets one of
    # them by hand gets exactly what it asked for, and a half-set pair is
    # never assembled out of one hand-typed number and one derived one.
    _d2w=$(python3 "$RIG/display2.py" "$GAME_ELF" --shell 2>/dev/null \
           | sed -n 's/^PAD_GL2_WIN_W=\([0-9]*\) .*/\1/p')
    _d2h=$(python3 "$RIG/display2.py" "$GAME_ELF" --shell 2>/dev/null \
           | sed -n 's/.* PAD_GL2_WIN_H=\([0-9]*\)$/\1/p')
    if [ -z "${PAD_GL2_WIN_W:-}${PAD_GL2_WIN_H:-}" ] \
            && [ -n "$_d2w" ] && [ -n "$_d2h" ]; then
        export PAD_GL2_WIN_W="$_d2w" PAD_GL2_WIN_H="$_d2h"
    fi
    if [ -n "${PAD_GL2_WIN_W:-}" ] && [ -n "${PAD_GL2_WIN_H:-}" ]; then
        echo "[watch] display 2: the game is told the backbox's size, which" \
             "its own present assumes; its WINDOW opens at the" \
             "${PAD_GL2_WIN_W}x${PAD_GL2_WIN_H} panel this title asks for" \
             "(panel timing records: ${_d2all:-none})"
    else
        echo "[watch] display 2: answered the backbox's size, which the" \
             "game's own present assumes (panel timing records:" \
             "${_d2all:-none})"
    fi
    # THE FACTS THE BINARY DOES NOT CARRY - the one-screen cabinets' panel and
    # venom_le's quarter turn. Reported from real machines, host side only, and
    # kept in display2.py beside the derived reading with the evidence for each;
    # see REPORTED_PANELS there for why these four lines are not the per-title
    # table this rig otherwise refuses to keep.
    # ★★ THE PANEL IS THE RENDER SIZE ON THESE THREE, NOT JUST THE WINDOW -
    # and getting that wrong is why the fix of 2026-09-07 did not fix them
    # (peanuts, 2026-09-08: "the screen resolution for Star Wars Home Edition,
    # Jurassic Park The Pin and James Bond 60th are still wrong").
    #
    # Display 2's lesson was the exact opposite one - there, the record is the
    # panel, the panel is the WINDOW, and the game must keep being told the
    # backbox's size because its own present() assumes it (item 67 measured
    # that by cropping mando_le's topper). Reading that lesson across to
    # display 0 was the mistake: a one-screen cabinet has no second display
    # and no viewport indirection, so nothing stands between what the game is
    # told and what it draws.
    #
    # WHAT THESE GAMES ACTUALLY DO, off the reporter's own screenshots
    # (star_wars_elg, jurassic_park_the_pin, 2026-08-30): they do NOT scale
    # their scene to the size they are handed. The Cycling Coil Test comes up
    # at its authored 800x480 in the TOP-LEFT of the 1360x768 framebuffer with
    # the rest black, and The Pin's Insider Connected badge - which belongs in
    # the bottom-right corner - sits at (0.57, 0.59) of the window, i.e. at
    # the corner of an 800x480 screen inside a 1360x768 one (800/1360 = 0.588,
    # 480/768 = 0.625). So a window at the panel size scales that whole mostly
    # black frame down and the picture ends up SMALLER in the same corner: the
    # complaint survives the fix, which is exactly what was reported.
    #
    # Told 800x480, the game fills it, because 800x480 is what the machine's
    # own panel tells it. This does reach the guest, which the rest of
    # REPORTED_PANELS deliberately does not - see display2.py, where the
    # argument for the exception is kept beside the evidence.
    #
    # WHICH FACT SETS WHICH KNOB is display2.reported_exports()'s answer, not
    # this loop's: it is the part with a decision in it, and it was got wrong
    # once already. What stays here is who WINS - a caller that named any of
    # these by hand keeps its own value, on every line, and PAD_GL_W/H needs
    # GL_WH_FROM_CALLER to say so because it is already set by now.
    _rep=$(python3 "$RIG/display2.py" --reported "$GAME" 2>/dev/null)
    for _kv in $_rep; do
        case "$_kv" in
            PAD_GL_W=*)      if [ "$GL_WH_FROM_CALLER" = 0 ]; then
                                 export PAD_GL_W=${_kv#*=}
                             fi ;;
            PAD_GL_H=*)      if [ "$GL_WH_FROM_CALLER" = 0 ]; then
                                 export PAD_GL_H=${_kv#*=}
                             fi ;;
            PAD_GL_WIN_W=*)  export PAD_GL_WIN_W=${PAD_GL_WIN_W:-${_kv#*=}} ;;
            PAD_GL_WIN_H=*)  export PAD_GL_WIN_H=${PAD_GL_WIN_H:-${_kv#*=}} ;;
            PAD_GL2_ROT=*)   export PAD_GL2_ROT=${PAD_GL2_ROT:-${_kv#*=}} ;;
            # A NEW KEY MUST NOT BE SILENTLY DROPPED. reported_exports() is
            # where a fact turns into a knob; if it grows one this loop does
            # not know, the run says so instead of quietly ignoring it.
            *) echo "[watch] screen: display2 reported '$_kv', which this" \
                    "script does not know how to set - ignored" ;;
        esac
    done
    if [ -n "${PAD_GL_WIN_W:-}" ]; then
        echo "[watch] screen: this cabinet has ONE screen and it is"              "${PAD_GL_WIN_W}x${PAD_GL_WIN_H} - reported from the machine, not"              "in the binary; the game renders at ${PAD_GL_W}x${PAD_GL_H}"
    fi
    if [ -n "${PAD_GL2_ROT:-}" ] && [ "${PAD_GL2_ROT}" != 0 ]; then
        echo "[watch] display 2: its panel is mounted a quarter turn"              "(${PAD_GL2_ROT} degrees clockwise), so its window is the panel"              "transposed and the picture is turned into it"
    fi
    unset _d2all _d2w _d2h _rep _kv
fi

# ★ THE TOPPER CAN BE TURNED OFF (asked for 2026-09-07: "it would be cool to
# have a toggle to enable/disable the topper"). A machine without the topper
# accessory is a real configuration - it is an extra on most of these titles -
# and on some of them it also takes the topper-exclusive modes out of the game.
# PAD_TOPPER=0 stops the second display's window ever opening, and (PAD-498)
# the node census below leaves the topper's own boards off the bus - until then
# the shim kept answering for them, so the game drove a topper the cabinet did
# not have and the virtual playfield listed Venom's node 12 with its 75 lights.
NB_TOPPER_ARG=
if [ "${PAD_TOPPER:-1}" = 0 ]; then
    export PAD_GL2_OFF=1
    NB_TOPPER_ARG=--no-topper
    echo "[watch] topper: OFF (PAD_TOPPER=0) - no second-display window," \
         "and no topper boards on the bus"
fi
# WHICH NODE IS THE lcdnode (item 83, batman's VILLAIN VISION = node 24).
# From the derived table so it is per-title and empty on titles without one -
# the shim publishes nothing when PAD_LCD_NODE is unset/0.
LCD_NODE=$(sed -n 's/^node=\([0-9]*\) type=lcdnode .*/\1/p' "$NBID" 2>/dev/null | head -1)
if [ -n "$LCD_NODE" ]; then
    echo "[watch] lcdnode: node $LCD_NODE drives this title's LCD insert"
    # NAME THE CLIPS (item 83). The bus names them by number; the card's own
    # scene file names them by episode and timecode, which is the only
    # independent check on the id->clip mapping there has ever been and the
    # only form a person can compare against a real Villain Vision. A table,
    # so it is derived here with the others rather than lazily by the panel.
    # ~0.2 s, skipped when it already exists; failure is not fatal - the
    # panel just shows ids, exactly as before this existed.
    # No chown: lcdnames writes 0644, and the panel only ever READS it.
    # ($DROP is not defined this early - it is set ~200 lines below, and
    # `set -u` would abort the run on it.)
    if [ ! -s "$PAD_TABLES/$GAME/lcd/names.txt" ]; then
        if python3 "$RIG/lcdnames.py" "$GAME" >/dev/null 2>&1; then
            echo "[watch] villain clips: $(wc -l < "$PAD_TABLES/$GAME/lcd/names.txt") named from the card's own scene file"
        fi
    fi
    # THE SET ITSELF (item 83): the same scene carries the TV sprite the
    # game draws around the clip, screen hole and all, so the panel can
    # show the card's own artwork instead of a drawn approximation.
    # ~10 s the first time (it decodes candidate textures), cached after;
    # failure is not fatal - the panel falls back to its drawing.
    if [ ! -s "$PAD_TABLES/$GAME/lcd/tvframe.png" ]; then
        if python3 "$RIG/lcdframe.py" "$GAME" >/dev/null 2>&1; then
            echo "[watch] villain set: TV artwork pulled from the card's scene textures"
        fi
    fi
    # THE ATTRACT CARD (item 83): the green BATMAN logo the real set opens
    # attract with is the card's only 1280x720 lcd texture; lcdlogo.py
    # derives it once and the panel interposes it when the wire's shape
    # says a game just ended. Failure is not fatal - no card, no interlude.
    if [ ! -s "$PAD_TABLES/$GAME/lcd/logo.png" ]; then
        if python3 "$RIG/lcdlogo.py" "$GAME" >/dev/null 2>&1; then
            echo "[watch] villain card: attract logo pulled from the card's scene textures"
        fi
    fi
    # THE STILL SET (item 83): the board holds one stored still per
    # command id and never plays video - measured from machine footage;
    # lcdstills.py carries the table and each entry's provenance. The
    # map's existence is what switches the panel to stills mode, so this
    # runs even when cached (it prints the mapped/pinned count).
    if python3 "$RIG/lcdstills.py" "$GAME" 2>/dev/null | grep -q mapped; then
        echo "[watch] villain stills: board still set derived ($GAME)"
    fi
fi
#
# THE NODE-BOARD OBJECT ARRAY'S BASE, derived from the game ELF. The shim reads
# board status and REGISTERS node 2 (dungeons_and_dragons_le ships its Cabinet
# Lights board with no device config, which Stern's registrar turns into a
# permanent "Not Registered" alert that blocks game start - see hwshim
# nb_reg_node2). The shim's own by-shape scan cannot find this array under QEMU
# guest_base (it hands /proc/self/maps HOST addresses to a guest-address deref,
# the +0x10000 trap), so the base is derived here from the ELF's own indexing
# idiom and passed explicitly. Empty for a title with no such array (the shim
# then behaves exactly as before). PAD_NB_OBJS set in the environment wins.
if [ -z "${PAD_NB_OBJS:-}" ]; then
    NB_OBJS_DERIVED=$(python3 "$RIG/nbobjs.py" "$GAME_ELF" 2>/dev/null)
    if [ -n "$NB_OBJS_DERIVED" ]; then
        export PAD_NB_OBJS="$NB_OBJS_DERIVED"
        echo "[watch] node board array: $NB_OBJS_DERIVED (derived from $GAME's" \
             "own board-indexing code)"
    fi
fi
#
# WHICH GAME VALIDATION ERROR IS UP (PAD-178). "Game validation error, Update
# SD card" is one banner for six checks, and a log that cannot say which one is
# up cost PAD-172 a deduction and PAD-178 a second report. valsite.py derives
# where this title keeps them (the validation module, and the sound bank's
# failed count) from its own code, the shim reports the raised ones by number
# (val_watch), and this line says whether the program the run USES can raise
# anything but the sound-bank count: an override set carries its own copy of
# the program, and that copy is the one that runs. Both set in the environment
# win, as with PAD_NB_OBJS; nothing derived = no line and no report.
if [ -z "${PAD_VAL_MOD:-}" ] && [ -z "${PAD_VAL_AUD:-}" ]; then
    VAL_RUN_ELF=""
    VAL_WHOSE=""
    if [ -n "${PAD_OVERRIDE_DIR:-}" ] && [ -f "$PAD_OVERRIDE_DIR/$GAME/game" ]; then
        VAL_RUN_ELF="$PAD_OVERRIDE_DIR/$GAME/game"
        VAL_WHOSE=" (the copy your edits bring)"
    fi
    VAL_SITES=$(python3 "$RIG/valsite.py" "$GAME_ELF" ${VAL_RUN_ELF:+"$VAL_RUN_ELF"} 2>/dev/null)
    if [ -n "$VAL_SITES" ]; then
        read -r VAL_MOD_D VAL_AUD_D VAL_TICK <<< "$VAL_SITES"
        export PAD_VAL_MOD="$VAL_MOD_D" PAD_VAL_AUD="$VAL_AUD_D"
        case "$VAL_TICK" in
        off)  VAL_WHAT="its validator is switched off (PAD's bypass), so the sound-bank count (#4) is the only one it can raise" ;;
        live) VAL_WHAT="its validator runs, so it checks the card's files as the machine does" ;;
        *)    VAL_WHAT="whether its validator runs could not be read" ;;
        esac
        echo "[watch] validation: the game program this run uses$VAL_WHOSE -" \
             "$VAL_WHAT; a GAME VALIDATION ERROR the game raises is named in this log"
    fi
fi
#
# THE SWITCH LIST IS PASSED TOO, as the fallback for a title whose device table
# cannot be parsed at all. star_wars_le is why: it yields ZERO device records,
# so the census declined and the title kept the fault - David's 2026-08-10
# recording is Star Wars sitting on `Check Node Board 2 : Not Registered`,
# flickering, unplayable. The switch list comes from the shim's own dump on a
# previous run of the title, so it needs no address and no binary parsing.
# nodecensus.silent_nodes() documents exactly how this weaker evidence could be
# wrong and why no known title trips it.
#
# ONE RUN FOR ALL THREE VALUES. This asked three times - --silent, then the
# report for the reason, then --silent-ff - and every one of them read the game
# binary from scratch. That is a second or two on an ordinary title and 20.4 s
# on rush_le, whose `.data` is 184.6 MB against godzilla_le's 8.0 MB WHOLE
# BINARY: 61 s of the 77 s that passed before Rush's game process started, for
# three copies of one answer. peanuts' matrix had it as "much longer than any
# other game to start" (2026-09-07) and it was, by a minute.
#
# --cache keeps the verdict next to the identity of every input that produced
# it - binary, switch list, node directory, and whether that directory was
# derived this run - so a second start of an unchanged card pays nothing. A
# verdict is NEVER served for inputs that differ: silencing a board that is
# really there loses its devices with no message at all, which is the failure
# nodecensus.py's header is mostly about. See nodecensus.cache_key().
#
# WHY, in the run's own log. The item that asked for this asked for the evidence
# as well as the decision, and a silenced board is invisible by construction -
# if it is ever wrong, this line is the only place that will say so.
#
# THE REASON IS ASKED FOR RATHER THAN ASSERTED. The first version of this line
# said "$GAME's own device table names no board there" whatever the evidence
# was, and printed exactly that for star_wars_le - whose device table does not
# read at all, and whose answer came from the switch list. A log line that
# names the wrong source is worse than one that names none, because the whole
# point of printing it is that a silenced board is otherwise invisible.
#
# PAD-498: with the Topper box off the cabinet has no topper boards either
# (nodecensus.topper_nodes), and that verdict is kept in its own file, so
# flipping the box back and forth does not re-read rush_le's 190 MB each time.
NB_VALUES=$(python3 "$RIG/nodecensus.py" --elf "$GAME_ELF" \
    --switches "$PAD_TABLES/$GAME/switch_list.txt" \
    --nodedir "$NBID" --nodedir-fresh "$NBID_FRESH" \
    --cache "$PAD_TABLES/$GAME/node_census${NB_TOPPER_ARG:+.notopper}.txt" \
    --values $NB_TOPPER_ARG 2>/dev/null)
NB_SILENT_DEFAULT=$(printf '%s\n' "$NB_VALUES" | sed -n 's/^silent=//p')
NB_WHY=$(printf '%s\n' "$NB_VALUES" | sed -n 's/^because=//p')
export PAD_NB_SILENT=${PAD_NB_SILENT:-$NB_SILENT_DEFAULT}
# WHICH SILENCED NODES STILL ANSWER THE ff STATUS POLL - PER NODE, not the
# item-52 everywhere. Measured 2026-08-22 on the Heisei card (godzilla_le):
# with its silenced node 2 answering `ff`, bring-up re-probed node 2's
# identity in 90-probe bursts every ~15 s until t=100 s, and the game sat on
# Tech Alerts - presses swallowed, no attract light show, the playfield
# saying "no emulator" - until the last burst gave up. Item 17's run 12
# (before the carve-out existed) is the control: every [nbsilent] train sat
# inside the first 20 s. So the census hands the shim only the nodes the
# carve-out was built for (the optional node4 class, stranger_things), and
# every other silenced node is totally silent again. 0 = none; 1 = every
# silenced node, kept as the A/B knob for exactly this comparison.
NB_FF_DEFAULT=$(printf '%s\n' "$NB_VALUES" | sed -n 's/^silent-ff=//p')
export PAD_NB_SILENT_FF=${PAD_NB_SILENT_FF:-${NB_FF_DEFAULT:-0}}
if [ -n "${PAD_NB_SILENT:-}" ]; then
    echo "[watch] node census: silencing node(s) $PAD_NB_SILENT on $GAME -" \
         "${NB_WHY:-reason unavailable}"
    case "$PAD_NB_SILENT_FF" in
        0) ;;
        1) echo "[watch] node census: ff status polls answered on EVERY" \
                "silenced node (PAD_NB_SILENT_FF=1, the A/B knob)" ;;
        *) echo "[watch] node census: ff status polls still answered on" \
                "node(s) $PAD_NB_SILENT_FF (optional node4 - item 52)" ;;
    esac
else
    echo "[watch] node census: silencing nothing on $GAME -" \
         "${NB_WHY:-reason unavailable}"
fi
# PAD-498: AND THE VIRTUAL PLAYFIELD IS TOLD WHICH BOARDS WENT WITH THE TOPPER,
# so it stops listing them - Foo Fighters' TOPPER HOME 1/2 switches sit on its
# node 12, and a switch on a board the cabinet does not have cannot be pressed.
# Written every start, removed when the topper is on, so a window never reads
# the previous run's answer.
NB_TOPPER_NODES=$(printf '%s\n' "$NB_VALUES" | sed -n 's/^topper=//p')
if [ -n "$NB_TOPPER_ARG" ] && [ -n "$NB_TOPPER_NODES" ]; then
    printf '%s\n' "$NB_TOPPER_NODES" > "$ROOT/dump/topper_off" 2>/dev/null
else
    rm -f "$ROOT/dump/topper_off" 2>/dev/null
fi

# ---- A CHECKPOINTABLE BOOT IS AN EXTRA, NOT A CONDITION OF STARTING -------
#
# THE FAULT THIS FIXES, reported 2026-08-11 against star_wars_le and
# iron_maiden_pro, both of which had run on that machine before:
#
#     [run] PAD_PIVOT needs a STATIC busybox at /bin/busybox
#     [watch] the game never started.
#
# Since v0.126.0 the app asks for PAD_PIVOT=1 on EVERY start, because that is
# the only shape criu can dump and the save-state controls are simply on. The
# pivot needs one thing an ordinary boot does not (pad_static_busybox, and see
# there for why), that thing is a package no machine has by default, and it
# was on NO prerequisite list - so the release that added save states took the
# emulator away from everyone who did not happen to have busybox-static.
#
# run_game.sh's answer to a pivot it cannot do is `exit 1`, which is right for
# a run that ASKED for one by hand. Here it is wrong: the boot this rig has
# always done still works perfectly, and losing an extra must not cost the
# whole run. So the request is withdrawn, out loud, and the run continues in
# the shape it had before item 13 existed. Withdrawn HERE, before the cfg dump
# below and before anything reads PAD_PIVOT, so the log names the shape that
# actually ran and the playfield does not offer Save/Load buttons that could
# only fail (see PF_STATES).
#
# THREE PROGRAMS ARE MISSABLE, NOT ONE, and each was found by a different
# user report in the same week. busybox-static (PAD-53) and pivot_root
# (PAD-54) are what the BOOT SHAPE needs; criu is what the boot shape is FOR -
# no Ubuntu publishes it at all, so every save-state script used to default to
# one developer's hand-built copy under /var/tmp. Miss any one and the Save and
# Load buttons appear over something that cannot work.
#
# pad_can_pivot() asks all three (padpath.sh). Which one is missing only
# decides what this SAYS, because the outcome is the same either way: run
# without save states, everything else untouched. Withdrawing is the safe
# direction - PAD-53 and PAD-54 are both the opposite fault, a gate that
# CLEARED a machine the run then refused, and that is what took a user's
# emulator away.
#
# THE REPAIR DIFFERS PER CAUSE, which is the whole reason this names them
# separately: apt fixes two of them and cannot fix the third, so a message that
# guessed would send a third of the users to a package that does not exist.
if [ -n "${PAD_PIVOT:-}" ] && ! pad_can_pivot; then
    echo "[watch] this run cannot be checkpointed, so save states are off:"
    if ! pad_static_busybox; then
        # busybox-static carries a pivot_root applet as well as the static
        # binary, so it repairs BOTH boot-shape halves at once.
        echo "[watch]   no static busybox here, which the boot shape needs"
        echo "[watch]   sudo apt install busybox-static"
    elif ! pad_pivot_root_cmd >/dev/null 2>&1; then
        # busybox IS installed and its applet was not found either, so telling
        # someone to install what they have is worse than saying nothing:
        # /usr/sbin/pivot_root comes from util-linux.
        echo "[watch]   this machine has no pivot_root"
        echo "[watch]   sudo apt install --reinstall util-linux"
    fi
    if ! pad_criu >/dev/null 2>&1; then
        echo "[watch]   there is no criu, which is what freezes the game."
        echo "[watch]   No Ubuntu packages it, so it is built once, from source:"
        if pad_is_wsl; then
            echo "[watch]   wsl -u root -e bash $RIG/getcriu.sh"
        else
            echo "[watch]   sudo bash $RIG/getcriu.sh"
        fi
    fi
    echo "[watch] starting WITHOUT them - nothing else about the run changes."
    unset PAD_PIVOT
fi

# ★ PAD-871: AND OFF WSL, CRIU MUST BE ALLOWED TO WORK HERE, not only present.
# WSL's own Linux has always let it; a Linux desktop or the Docker image is
# whatever kernel, seccomp filter and capabilities it was given, and the
# Docker image runs by default with none of what criu needs. Asked the way
# the Mac's box asks (docker/entrypoint.sh, PAD-835): a seccomp filter on
# this very process (criu cannot suspend the game's filter from under one),
# then `criu check` - and then a real freeze and thaw, because a container
# missing one right passed that check and failed the thaw (padpath.sh,
# pad_criu_roundtrip). Any one costs the save states and nothing else.
if [ -n "${PAD_PIVOT:-}" ] && ! pad_is_wsl && [ "$(id -u)" = 0 ]; then
    if ! grep -q '^Seccomp:[[:space:]]*0' /proc/self/status 2>/dev/null; then
        echo "[watch] save states are off for this run: it runs under a seccomp"
        echo "[watch]   filter, and the game cannot be frozen inside one. A"
        echo "[watch]   container needs --security-opt seccomp=unconfined; Docker"
        echo "[watch]   Desktop filters every container and cannot lift it."
        unset PAD_PIVOT
    elif ! _criu_said=$("$(pad_criu)" check 2>&1); then
        echo "[watch] save states are off for this run: this Linux will not let"
        echo "[watch]   criu freeze a running program (criu check said:)"
        printf '%s\n' "$_criu_said" | tail -n 3 | sed 's/^/[watch]     /'
        unset PAD_PIVOT
    elif ! _criu_said=$(pad_criu_roundtrip); then
        echo "[watch] save states are off for this run: criu could not freeze and"
        echo "[watch]   thaw a test program here (it said:)"
        printf '%s\n' "$_criu_said" | sed 's/^/[watch]     /'
        unset PAD_PIVOT
    fi
    unset _criu_said
fi

# ---- WHAT THIS RUN ACTUALLY IS, in the run's own log ----------------------
#
# REMAINING item 16 (replay a session from its log) was filed believing this
# already existed - "the launch line is logged verbatim with PAD_CARD=". It did
# not: nothing here has ever echoed its own configuration, and PAD_CARD appears
# in zero of the run logs on this disk. So a log recorded the INPUTS and not the
# machine they were delivered to, and replaying one meant remembering by hand
# which card and which flags produced it. The flags are half the experiment in
# this rig - PAD_VID_ALT_SIZE, PAD_SW_LATCH, PAD_NB_SILENT and PAD_COIL_PROBE
# each change what the run IS - and a run log that does not name them cannot be
# reproduced from, only read.
#
# Every PAD_* that is set, one per line so it greps and parses, plus the two
# things that are not environment variables. Values are printed raw: the only
# PAD_* that is ever a path is a card image, which is exactly what a replay
# needs to find again.
echo "[watch] cfg argv=$*"
echo "[watch] cfg GAME=$GAME"
echo "[watch] cfg MINS=$MINS"
# WHICH COPY OF THE RIG IS RUNNING. Not a detail any more: the emulator ships
# with the app, so a development machine has at least two - the installed one
# under Program Files and the repo - and they can differ. A log that does not
# name the one it came from cannot answer "was that the release or my working
# copy?", which is the same lesson as PAD_CARD one line down.
echo "[watch] cfg RIG=$RIG"
# GALLIUM_DRIVER and MESA_* are in here beside the PAD_* set because they
# decide WHICH GPU renders the run, which is as much "what this run IS" as any
# PAD_ flag - and a log that does not name the adapter cannot be replayed or
# compared. That is item 16's lesson applied the moment a second such variable
# appeared, rather than after it had cost a comparison.
for _v in $(set | sed -n 's/^\(PAD_[A-Z0-9_]*\|MESA_[A-Z0-9_]*\|GALLIUM_DRIVER\)=.*/\1/p' | sort -u); do
    eval "_val=\${$_v:-}"
    [ -n "$_val" ] && echo "[watch] cfg $_v=$_val"
done
unset _v _val

# ★ ROOT RUNS THE GUEST; THE DESKTOP USER RUNS EVERYTHING ELSE (item 13).
#
# A checkpointable guest has to be root: `unshare -r`'s unprivileged user
# namespace disables setgroups, and criu cannot restore a process into it
# ("Can't setgroups([7 gids]): -22"). Matching criu's own groups does NOT help,
# because the check happens INSIDE that namespace, where the user's gids are
# not mapped at all. So PAD_PIVOT sessions are launched as root.
#
# But root must NOT run the helpers, and this was measured the hard way: as
# root, padglhost cannot attach to the WSLg X server's shared memory - the log
# fills with "MESA: error: Failed to attach to x11 shm" and THE WINDOW IS
# BLACK - and the ring files come out root-owned, so the playfield says
# "dump/padled not readable". The display, audio and Windows-interop helpers
# all belong to the ordinary desktop user.
#
# So: as root, every helper is dropped back to that user, and the rings are
# created owned by them. The guest still reads and writes those rings because
# root ignores file permissions. Not root (an ordinary run) - nothing changes.
PAD_USER=${PAD_USER:-${SUDO_USER:-}}
if [ -z "$PAD_USER" ] && [ "$(id -u)" = 0 ]; then
    # ★ WHOEVER OWNS THE RIG'S HOME. NOT THE ROOTFS - THE ROOTFS ANSWERS ROOT
    # ON ANY MACHINE WHOSE FIRST RUN CAME FROM THE APP (PAD-119, C FB
    # 2026-09-08).
    #
    # This asked `stat -c %U "$ROOT"`, and $ROOT is the one directory in the
    # rig that a root run BUILDS ITSELF. ensurebuild.sh makes it and rootfs.sh
    # fills it with `debugfs rdump`, which as root restores the card's own
    # ownership - i.e. root. So on a machine where the app's Start was the
    # first thing ever to build the guest filesystem, this answered "root",
    # PAD_USER came out empty, DROP stayed 0, and the renderer ran as root
    # FOREVER AFTER: black window, "MESA: error: Failed to attach to x11 shm"
    # on repeat, every other counter healthy.
    #
    # AND THE BANNER BELOW THEN BLAMED THE WRONG THING. It says the cure is an
    # ordinary account plus `default=` in /etc/wsl.conf - which is right for a
    # root-default distro and useless here, because this distro already logs in
    # as an ordinary user. The reporter did all three commands, restarted WSL,
    # and got the same black window; his own log had `logs in as: home` from
    # the setup check and the root banner from here, in the same file.
    #
    # $PAD_HOME IS THE RIGHT QUESTION and the rest of the rig already asks it:
    # cardmount.sh, overrides.sh and buildselect.sh all hand their output back
    # to pad_give_back, which asks `stat -c %U "$PAD_HOME"` - $HOME until
    # PAD-182, where under sudo it named /root and handed nothing back.
    # padpath.sh's header states the rule this follows
    # - "ROOT IS ELEVATION, NOT OWNERSHIP: the rig belongs to a human's home" -
    # and PAD_HOME is that home, resolved there rather than guessed here. A
    # genuinely root-default distro still lands on /root, which root owns, so
    # PAD_USER stays empty and the banner below is still the right answer for
    # the machine it was written for.
    PAD_USER=$(stat -c %U "$PAD_HOME" 2>/dev/null)
    [ "$PAD_USER" = root ] && PAD_USER=""
    # The rootfs stays as the fallback: a rig whose home this shell cannot stat
    # but whose tree is plainly someone's is still theirs to run.
    if [ -z "$PAD_USER" ]; then
        PAD_USER=$(stat -c %U "$ROOT" 2>/dev/null)
        [ "$PAD_USER" = root ] && PAD_USER=""
    fi
fi

# ★ THE X SOCKET IS THE ORACLE, and the third place that had to be asked before
# the BLACK WINDOW went away (David, 2026-09-09, the PAD-Runtime distro).
#
# The block above is a ladder now, and this is the rung under it. PAD-119 made
# $PAD_HOME the first question, because the ROOTFS answers root on any machine
# whose first run came from the app; the rootfs stayed as its fallback. On the
# PAD-Runtime layout BOTH of those answer root - the rig lives on a shared
# volume, /mnt/wsl/paddata/spike2/spike2root, root-owned and 0755, and $PAD_HOME
# is /root - so PAD_USER still came out empty, the drop was still skipped, the
# renderer still ran as root and Mesa still could not attach to the X server's
# shared memory. Every counter read healthy: guest booted, clips decoded and
# handed over at 30.0/s, renderer 60.0 fps, and the picture oracle even said
# FIRST at frame 4, because it reads what was RENDERED and the loss is
# downstream of that. The only true line in the log was Mesa's.
#
# Neither directory ever knew the answer. The X SOCKET does, by construction: the
# renderer has to attach to the shared memory of the server behind
# $PAD_X11_DIR/XN, so the account owning that socket IS the account it must run
# as. That distro had a perfectly good `pad` user owning X0 all along.
#
# AND THE DROP IS PROVEN BEFORE IT IS TAKEN, which is what the refusal below was
# really protecting. A HOME=/root layout puts $ROOT under a 0700 directory the
# dropped helper cannot traverse, and trading a black window for a renderer that
# cannot open its ring is not a fix. So the candidate is TESTED - as that user,
# can it reach the ring directory and the socket - and only a user that passes
# is used. A candidate that fails leaves the message below, naming it.
pad_x_owner() {
    local sock
    sock=$(pad_x_socket 2>/dev/null) || sock=""
    if [ -z "$sock" ] || [ ! -e "$sock" ]; then
        # No usable $DISPLAY to parse: take whatever socket is actually there.
        for sock in "$PAD_X11_DIR"/X*; do [ -e "$sock" ] && break; done
    fi
    [ -e "$sock" ] || return 1
    stat -c %U "$sock" 2>/dev/null
}

pad_user_can_render() {
    local u=$1 sock
    [ -n "$u" ] && [ "$u" != root ] || return 1
    id -u "$u" >/dev/null 2>&1 || return 1
    sock=$(pad_x_owner_sock) || return 1
    runuser -u "$u" -- sh -c \
        'test -x "$1" && test -r "$1" && test -r "$2"' _ "$ROOT/dump" "$sock" \
        2>/dev/null
}

pad_x_owner_sock() {
    local sock
    sock=$(pad_x_socket 2>/dev/null) || sock=""
    if [ -z "$sock" ] || [ ! -e "$sock" ]; then
        for sock in "$PAD_X11_DIR"/X*; do [ -e "$sock" ] && break; done
    fi
    [ -e "$sock" ] && printf '%s\n' "$sock"
}

XOWNER_REFUSED=""
if [ -z "$PAD_USER" ] && [ "$(id -u)" = 0 ]; then
    XOWNER=$(pad_x_owner 2>/dev/null) || XOWNER=""
    if [ -n "$XOWNER" ] && [ "$XOWNER" != root ]; then
        if pad_user_can_render "$XOWNER"; then
            PAD_USER=$XOWNER
            echo "[watch] the rootfs is root-owned, so it could not name the" \
                 "desktop user; the X socket can, and does: helpers drop to" \
                 "$PAD_USER (tested: it can reach the ring and the socket)"
        else
            XOWNER_REFUSED=$XOWNER
        fi
    fi
fi
DROP=0
[ "$(id -u)" = 0 ] && [ -n "$PAD_USER" ] && DROP=1
as_user() {
    if [ "$DROP" = 1 ]; then runuser -u "$PAD_USER" -- "$@"; else "$@"; fi
}
# Every helper is started `setsid ... &`, and the pgid is what teardown kills.
# runuser must therefore go OUTSIDE setsid so the session leader is still the
# thing $! names: `runuser -u u -- setsid cmd`, not `setsid runuser ...`.
setsid_as_user() {
    if [ "$DROP" = 1 ]; then runuser -u "$PAD_USER" -- setsid "$@"; else setsid "$@"; fi
}
# ★ A HELPER THAT MUST SEE THE GAME RUNS AS THE GAME (PAD-484). pad_pids finds a
# slot's processes by the PAD_SLOT in their environment, and /proc/<pid>/environ
# is readable only by the process's own account and root - so a dropped helper
# reads a ROOT guest as "another account's = slot 0", which is right in slot 0
# and wrong in every other. Measured 2026-10-09: on all four slots
# padauto.log's last line was "[auto] the game is not running; nothing to do",
# so every rigbatch sweep (root, slots 1-4) waited out Tech Alerts until the
# game left it by itself - 97 s on Godzilla Pro 1.16, where a working
# autoattract presses ~15 s after the bus goes quiet. In slot 0 nothing changes.
setsid_as_seer() {
    if [ "$DROP" = 1 ] && [ "$PAD_SLOT" != 0 ]; then setsid "$@"; else setsid_as_user "$@"; fi
}
# IS THE PLAYFIELD PROCESS THERE? One definition, because there are now five
# places that ask - four in teardown and the post-start check - and this rig's
# standing rule is that two copies of one fact eventually disagree. `/init` is
# the WSL side of a Windows pythonw.exe reached through interop; `python3` is
# the same window on a Linux desktop, where it is an ordinary local process.
pf_up() { [ -n "$(pad_pids -f '^(/init|python3?) .*playfield\.py')" ]; }
# A Windows playfield process has no environment this side can read, so a slot
# >= 1 puts its slot on the window's COMMAND LINE (playfield.py ignores it; the
# Stop-Process filters here and in killgame.sh match on it). Slot 0's windows
# are the ones WITHOUT the marker, which is every window from before slots.
PF_SLOTARG=
PF_SLOTMATCH="-notlike '*--pad-slot=*'"
if [ "$PAD_SLOT" != 0 ]; then
    PF_SLOTARG="--pad-slot=$PAD_SLOT"
    PF_SLOTMATCH="-like '*--pad-slot=$PAD_SLOT*'"
fi
if [ "$(id -u)" = 0 ] && [ "$DROP" = 0 ]; then
    # ★ THE BLACK WINDOW, AND THE ONE CONFIGURATION THAT CAUSES IT.
    #
    # The block above says why root must not run the helpers: as root the
    # renderer cannot attach to the WSLg X server's shared memory, so the game
    # window OPENS AND STAYS BLACK. The drop dance exists to stop that, and it
    # is skipped in exactly one case - root with nobody to drop to, which is a
    # WSL whose DEFAULT USER IS ROOT. Then $HOME is /root, $ROOT is
    # /root/spike2root, it is root-owned, PAD_USER comes out empty, and this
    # runs the renderer as root without a word.
    #
    # REPORTED 2026-08-12 (PAD-63) AND IT COST THE WHOLE TICKET. The user got a
    # black game window beside a perfectly good playfield - the playfield is a
    # WINDOWS process on that machine, so it is the one thing root cannot spoil
    # - and his log was flawless everywhere else: card mounted, guest booted,
    # attract reached, his own clips decoded and handed over at 30.0/s, the
    # renderer at 40.9 fps over 4210 frames. Mesa says what is wrong
    # ("MESA: error: Failed to attach to x11 shm", carried to the app's pane
    # by the event filter as of this commit) but only in the renderer's own
    # log, and nothing said the run was in this state at all.
    #
    # NOT FATAL, for the reason the ffmpeg guard gives: the guest boots, the
    # sound plays, the switches and the playfield work, and a machine that is
    # one `adduser` away from a picture should not be refused.
    #
    # THE DROP IS NOW TAKEN AUTOMATICALLY WHEN IT IS PROVABLY SAFE (2026-09-09).
    # This paragraph used to say the opposite - that the X socket names the
    # desktop user, so guessing one is easy and wrong, because with HOME=/root
    # $ROOT lives under a 0700 /root the dropped helper cannot traverse. That
    # objection was about TRAVERSAL, not about the oracle, and it is now tested
    # instead of assumed: the block near PAD_USER asks the X socket who owns
    # the display and then checks, as that user, that it can actually reach the
    # ring. A user that passes is used and the run heals itself; one that fails
    # lands here and is NAMED. Reaching this text at all now means either there
    # is no desktop user, or there is one who cannot get to $ROOT.
  if [ -n "$XOWNER_REFUSED" ]; then
    # The self-heal found a candidate and would not use it. Say WHICH user and
    # why: "there is nobody to drop to" is now false here, and a message that
    # still said it would send the reader after the wrong fix entirely.
    echo "[watch] THE GAME WINDOW WILL BE BLACK, and there IS a desktop user:" >&2
    echo "[watch]   '$XOWNER_REFUSED' owns the X socket. The helpers were NOT" >&2
    echo "[watch]   dropped to it because it cannot reach $ROOT/dump, and that" >&2
    echo "[watch]   would trade a black window for a renderer that cannot open" >&2
    echo "[watch]   its ring. Make that path reachable by '$XOWNER_REFUSED'" >&2
    echo "[watch]   (a 0700 home in the way is the usual cause) and the next" >&2
    echo "[watch]   run heals itself." >&2
  else
    echo "[watch] THIS WSL RUNS AS ROOT, and its game window will be BLACK." >&2
    echo "[watch]   Everything else on this run is real - sound, switches, the" >&2
    echo "[watch]   playfield - but as root the renderer cannot attach to the X" >&2
    echo "[watch]   server's shared memory, so no picture reaches the window." >&2
    echo "[watch]   Nothing in the emulator can fix that from in here: it is" >&2
    echo "[watch]   which account this distro logs in as." >&2
    echo "[watch]   The cure, once, in a Windows terminal:" >&2
    echo "[watch]     wsl -u root adduser <name>" >&2
    echo "[watch]     wsl -u root usermod -aG sudo <name>" >&2
    echo "[watch]     wsl -u root sh -c 'printf \"[user]\\ndefault=<name>\\n\" >> /etc/wsl.conf'" >&2
    echo "[watch]   then 'Restart WSL...' on the Emulate tab and start again." >&2
    echo "[watch]   (A distro that already has an ordinary account needs only" >&2
    echo "[watch]   the last line.)" >&2
  fi
fi
if [ "$DROP" = 1 ]; then
    echo "[watch] running the guest as root, helpers as $PAD_USER"
    # Hand the log files back, or the NEXT ordinary run cannot truncate them:
    # `>` needs write permission on the FILE, and a root-owned 644 log in the
    # user's own home refuses it. That would break plain watch.sh runs after a
    # single PAD_PIVOT one, which is a nasty thing to leave behind.
    for f in "$LOG" "$HOSTLOG" "$PAD_LOGDIR/padvid.log" "$PAD_LOGDIR/padauto.log" \
             "$PAD_LOGDIR/padball.log" "$PAD_LOGDIR/padaudio.log" "$PAD_LOGDIR/padtables.log" \
             "$PAD_LOGDIR/padswx.log" "$PFLOG"; do
        [ -e "$f" ] || : > "$f" 2>/dev/null
        chown "$PAD_USER" "$f" 2>/dev/null
    done
    # ★ AND PROVE THE DROP REACHES WHAT THE HELPERS ACTUALLY RUN, before three
    # of them die on "Permission denied" and the log blames the GPU.
    #
    # The self-heal ladder above already tests a CANDIDATE it had to guess
    # ($ROOT/dump and the X socket - pad_user_can_render). A PAD_USER that
    # arrived from $SUDO_USER or the caller was never tested at all, and the two
    # things it needs beyond the ring are the RIG ITSELF (playaudio.sh,
    # padvidhost.py and every other helper are files in it) and the renderer.
    #
    # PAD-182, AND THE RIG COULD NOT HAVE GUESSED IT. An AppImage started with
    # `sudo` mounts itself at /tmp/.mount_XXXXXX with squashfuse AS ROOT, and
    # FUSE denies every account but the mounting one - so $RIG is unreadable by
    # precisely the desktop user these helpers are correctly dropped to. The
    # reporter's log had the audio player, the video host and both renderer
    # attempts each dying on Permission denied, and then
    #
    #     [watch] the software renderer died too, so this is not the
    #     [watch]   GPU: see /root/padglhost.log...
    #
    # which is true, unreadable by him, and the wrong half of the machine.
    #
    # NOT FATAL, and deliberately so: the guest, the card and the switches are
    # root's and all work. This names the fault and lets the run continue, the
    # same trade as the black-window banner above.
    for _p in "$RIG" "$PAD_GLHOST_BIN"; do
        [ -e "$_p" ] || continue
        runuser -u "$PAD_USER" -- test -r "$_p" 2>/dev/null && continue
        echo "[watch] $PAD_USER CANNOT READ $_p, and the helpers dropped to it" >&2
        echo "[watch]   must run what is in there - so expect the audio player," >&2
        echo "[watch]   the video host and the renderer to die on 'Permission" >&2
        echo "[watch]   denied' below. THAT IS NOT THE GPU and not the rig." >&2
        case "$_p" in
            /tmp/.mount_*)
                echo "[watch]   THIS APP IS RUNNING UNDER sudo. An AppImage mounts" >&2
                echo "[watch]   itself with FUSE as whoever started it, and FUSE" >&2
                echo "[watch]   locks that mount to that account - so root's copy" >&2
                echo "[watch]   of this rig is invisible to your own login." >&2
                echo "[watch]   Start the app NORMALLY, with no sudo: nothing the" >&2
                echo "[watch]   emulator does needs it." >&2
                ;;
            *)
                echo "[watch]   Make it readable by $PAD_USER (a 0700 directory in" >&2
                echo "[watch]   the way is the usual cause) and start again." >&2
                ;;
        esac
    done
    unset _p
fi

HOSTPG=""; GAMEPG=""; AUDPG=""; AUTOPG=""; VIDPG=""; EVTPG=""; TBLPG=""
BALLPG=""; KEEPPG=""
# PAD-204: WHO STOPS THE GAME FOR THE PAUSE KEY. With DROP=1 the guest is root
# and the renderer is not, so the renderer cannot SIGSTOP it - Pause did
# nothing on every install. pausekeep.py stays root and does it on request
# (padsw.h, stop_*); padglhost is told to ask it rather than kill() itself.
PAUSE_KEEPER=0
[ "$DROP" = 1 ] && PAUSE_KEEPER=1
# PAD_PIVOT run only: the guest logs to $ROOT/dump/game.out (its stdout points
# inside the container - see run_game.sh), so a tail folds that back into $LOG
# and every existing reader (autoattract, the [sw]/[segv] greps, gamestate)
# works unchanged. Empty on a normal run.
GAMEOUTTAIL=""
# NOTE: CARD_MNT is deliberately NOT reset here - it is set above, and this is
# below that. See the comment on its declaration.

teardown() {
    trap - INT TERM EXIT
    # EVERY HELPER BELOW IS KILLED, AND NONE OF THEM IS WAITED FOR - so none of
    # them belongs in bash's job table any more. Left there, each kill -9 comes
    # back as a "Killed" job notice that quotes the job's whole command line:
    # for the event feed that is the ENTIRE awk program with its comments, 90
    # lines in the app's log right after a crash report, and pausekeep.py came
    # back the same way (PAD-603, venom_le 0.95). kill -0 checks still work
    # on a disowned pid.
    disown -a 2>/dev/null
    echo
    echo "[watch] stopping..."
    rm -f "$BOARD_RUN" 2>/dev/null
    # the lease's idle clock starts now, not when the slot was taken
    touch -c "$(pad_board_dir)/slot-$PAD_SLOT.lock" 2>/dev/null
    # PAD-2281: what the game is set to, read while it is still up; `close`
    # below pairs it with the machine's memory for the next cold start
    [ -n "${WARM:-}" ] && warm settings
    [ -n "$GAMEPG" ] && kill -9 -"$GAMEPG" 2>/dev/null
    # The only two patterns that actually match the guest; see alive.sh for why
    # the rig's historic 'godzilla_pro/game' pattern never could.
    pad_pkill -9 -x game
    pad_pkill -9 -f arm-binfmt
    # The boot selector (item 90), in case the run ends while the menu is up:
    # arm-binfmt reaches it on WSL, its comm is the only handle elsewhere.
    pad_pkill -9 -x codeselect
    [ -n "${WARM:-}" ] && warm close
    # PAD_PIVOT runs exec qemu explicitly (no binfmt) and fold the guest log in
    # through a tail; kill it too. -F holds the file open forever otherwise.
    [ -n "$GAMEOUTTAIL" ] && kill -9 "$GAMEOUTTAIL" 2>/dev/null
    # SIGINT, THEN WAIT FOR IT, and only then SIGKILL. The old flat `sleep 1`
    # then SIGKILL fired whether or not the renderer was already on its way out,
    # and padglhost's shutdown now includes destroying its X windows so WSLg's
    # RAIL mirror sees them go (see the end of main() in padglhost.c). Killing
    # it in the middle of that is a plausible way to strand a window on the
    # desktop with nothing behind it. Escalation is still guaranteed, just no
    # longer premature - and it SAYS SO when it has to, because a renderer that
    # needs SIGKILL is a fact worth seeing rather than a silent 1 s wait.
    [ -n "$HOSTPG" ] && kill -INT -"$HOSTPG" 2>/dev/null
    pad_pkill -INT -x padglhost
    for _ in 1 2 3 4 5 6; do
        [ -n "$(pad_pids -x padglhost)" ] || break
        sleep 0.5
    done
    if [ -n "$(pad_pids -x padglhost)" ]; then
        echo "[watch] the renderer did not stop on SIGINT; killing it"
        [ -n "$HOSTPG" ] && kill -9 -"$HOSTPG" 2>/dev/null
        pad_pkill -9 -x padglhost
    fi
    pad_pkill -9 -f nodebus.py
    [ -n "$VIDPG" ] && kill -9 -"$VIDPG" 2>/dev/null
    pad_pkill -9 -f 'padvidhost.py'
    [ -n "$AUTOPG" ] && kill -9 -"$AUTOPG" 2>/dev/null
    pad_pkill -9 -f 'autoattract.sh'
    [ -n "${PFWATCHPID:-}" ] && kill "$PFWATCHPID" 2>/dev/null
    [ -n "$BALLPG" ] && kill -9 -"$BALLPG" 2>/dev/null
    pad_pkill -9 -f 'ballfeed[.]py'
    [ -n "${SPEEDPG:-}" ] && kill -9 -"$SPEEDPG" 2>/dev/null
    pad_pkill -9 -f 'padspeed[.]py --when-up'
    # PAD-204's root pause keeper. The guest is already SIGKILLed above, and
    # SIGKILL ends a stopped process too, so nothing is left frozen by this.
    [ -n "$KEEPPG" ] && kill -9 -"$KEEPPG" 2>/dev/null
    pad_pkill -9 -f 'pausekeep[.]py'
    pad_pkill -9 -x padrewind       # PAD-2547; its copies die with it
    # longplay.sh is started BESIDE a run rather than by it, so it has no pgid
    # here - but a leaked one keeps poking ramp optos, and it would do that
    # into the NEXT run. It watches the guest and exits on its own; this is the
    # backstop for when that check is the thing that broke.
    # Anchored the same way alive.sh counts it: an unanchored 'longplay.sh'
    # matches any shell with the name on its command line, and this one KILLS.
    pad_pkill -9 -f '^bash [^ ]*longplay\.sh'
    # $EVTPG is the awk at the END of the event pipeline (that is what $! means
    # for a pipeline); the tail at its head is caught by name. Both matter: an
    # orphaned tail -F never exits by itself.
    [ -n "$EVTPG" ] && kill -9 "$EVTPG" 2>/dev/null
    pad_pkill -9 -f "tail -q -n 0 -F "$PAD_LOGDIR/padvid"[.]log"
    # The background table builder, if this run started one. It sits in a poll
    # loop waiting for the guest to publish its switch table, so a run that
    # ends first leaves it with nothing to wait for. Added to alive.sh and
    # killgame.sh the same day, per this rig's own rule about anything a run
    # starts.
    [ -n "$TBLPG" ] && kill -9 -"$TBLPG" 2>/dev/null
    pad_pkill -9 -f 'mktables[.]py'
    [ -n "$AUDPG" ] && kill -9 -"$AUDPG" 2>/dev/null
    pad_pkill -9 -f 'playaudio.sh'
    # padrelay.py had NO pattern here and leaked twice on 2026-08-08, both
    # times in PAD_PIVOT sessions - runuser in setsid_as_user changes the
    # process-group topology, so the AUDPG group kill that catches it in an
    # ordinary run misses it there. A live relay also keeps the Windows
    # padplay.py connected forever; killing the relay closes the socket and
    # takes the player with it (measured - that is the relay's own teardown
    # design). alive.sh already counted both, which is how the leak was seen.
    pad_pkill -9 -f 'padrelay\.py'
    pad_pkill -9 -f '^ffmpeg .*audio\.fifo'
    # ...AND THE PLAYER MUST BE GONE BEFORE THIS SCRIPT IS (PAD-510). A game
    # that goes quiet (Godzilla's Heisei custom does, in attract) has the
    # player give up and playaudio.sh's loop restart it every ~36 s, so a
    # close often lands on a player still on its way out, and the relay's
    # end takes it seconds to see. If it is still there when this script
    # exits, its Windows process ends with the run but its WSL stub stays
    # behind for good, with nothing behind it (the playfield stub's story,
    # below): alive.sh counts it, and the app's one button says "Stop
    # emulator" for a run that has ended, until Stop. A tester met exactly
    # that, and it reproduced through the app on rig 1 twice, 60 s and
    # counting both times. playaudio.sh's EXIT trap would stop it, but the
    # SIGKILL above never runs a trap. So a moment for the polite exit, then
    # Windows first and the stub second: killing only the stub leaves the
    # Windows process, as with the playfield below.
    for _ in 1 2 3 4; do
        [ -n "$(pad_pids -f 'padplay\.py')" ] || break
        sleep 0.5
    done
    if [ -n "$(pad_pids -f 'padplay\.py')" ]; then
        echo "[watch] the sound player did not close itself; closing it"
        pad_is_wsl && pad_win_stop_player
        pad_pkill -9 -f 'padplay\.py'
    fi
    rm -f "$AUD_HOST" "$AUD_FMT_HOST"
    rm -f "$VID_HD_SHM" "$VID_HD_NOTE"      # up to 400 MB of memory
    # The LED block is the virtual playfield's liveness signal: it polls the
    # file and closes itself once a run it has seen is gone (playfield.py,
    # emu_gone). Removing it here is what makes closing the emulator window
    # close the playfield too. A new run recreates it before launching one.
    rm -f "$LED_HOST"
    # KEEP THE LCD RING (item 83). The block carries the last 64 cmd-f2
    # frames this node was sent, decoded or not, and it is the only record
    # of what the game actually asked the villain TVs to do. Deleting it
    # with the run meant every question about WHICH clip played WHEN needed
    # a fresh run to answer, and two mis-decodes shipped for want of exactly
    # this evidence. lcdring.py reads the copy. Magic-gated: a title with
    # no lcdnode leaves the block all-zero, and copying THAT would clobber
    # the last lcdnode run's transcript every time any other title ends.
    # killgame.sh carries this same stanza for the Stop/app-quit path,
    # which kills this script before this line can run.
    if [ -s "$LCD_HOST" ] && head -c 4 "$LCD_HOST" | grep -q PLCD; then
        cp -f "$LCD_HOST" "$ROOT/dump/padlcd.last" 2>/dev/null
        [ "$DROP" = 1 ] && chown "$PAD_USER" "$ROOT/dump/padlcd.last" 2>/dev/null
    fi
    rm -f "$LCD_HOST"

    # ...AND THEN VERIFY IT, because "it closes itself" was only ever true of
    # the WINDOW. The playfield is a Windows process reached through interop,
    # and its WSL-side stub outlived the window seven times over in one session
    # (oldest 2.5 h) while alive.sh reported the machine clean: once the stub's
    # interop Relay has died, the stub sits in poll() forever with nothing
    # behind it. Wait for the polite exit first - that is what lets it save its
    # window position (GONE_POLLS is ~2 s) - then kill what is left.
    #
    # AND KILLING THE STUB IS NOT ENOUGH. The two halves are NOT symmetric, both
    # directions measured 2026-08-05:
    #   kill the WINDOWS process -> the stub exits by itself. Clean.
    #   kill the STUB            -> the Windows process lives on. The playfield
    #                               window sat on the desktop with nothing
    #                               behind it, showing "no emulator" forever.
    # So the forced path asks Windows FIRST and only then sweeps the stub.
    # Matched on the SCRIPT PATH, never on the image name alone: killing every
    # pythonw.exe would take out whatever else the user is running.
    #
    # Both loops give the polite close a real chance (5 s, against the ~2 s
    # GONE_POLLS window) because it is worth having: the polite exit is what
    # saves the window position, and it is what usually happens. It failed in
    # one card run out of three, so this path is not theoretical.
    #
    # ...AND WHEN PAD OPENED THE WINDOW, NONE OF THIS APPLIES AND MUST NOT BE
    # "FIXED" TO. A window the app launched (PF_WINLAUNCH, above) has no
    # WSL-side stub to find, so the pgrep is correctly false - and the forced
    # path below is a powershell.exe call, which is INTEROP, i.e. the very
    # thing that was missing and sent the launch to the app in the first
    # place. Removing the LED block is what closes that window (it polls for
    # it), and the app holds the process handle for the case where it does
    # not. Whoever owns the launch owns the teardown.
    if [ "${PF_WINLAUNCH:-0}" != 1 ] && pf_up; then
        for _ in $(seq 1 10); do
            sleep 0.5
            pf_up || break
        done
        if pf_up; then
            echo "[watch] the playfield did not close itself; closing it the hard way"
            # `Name -like 'python*'` excludes THIS query: its own command line
            # contains the pattern string, so a CommandLine-only filter kills
            # the powershell.exe running it. Same self-match trap as pgrep.
            /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile \
              -Command "Get-CimInstance Win32_Process |
                        Where-Object { \$_.Name -like 'python*' -and
                                       \$_.CommandLine -like '*spike2_emu\playfield.py*' -and
                                       \$_.CommandLine $PF_SLOTMATCH } |
                        ForEach-Object { Stop-Process -Id \$_.ProcessId -Force }" \
              >/dev/null 2>&1
            pad_pkill -9 -f '^(/init|python3?) .*playfield\.py'
        fi
    fi

    # PAD-764: this boot's switch log, beside the NVRAM its start recorded
    # (runrec.py). The guest is gone, so the log is whole.
    [ "${PAD_RECORD:-1}" != 0 ] && python3 "$S/runrec.py" finish "$PAD_LOGDIR" 2>&1

    # The card mount, IF THIS RUN MADE IT. cardmount.sh setsid's fuse2fs on
    # purpose - a process-group kill used to take the mount out from under the
    # game it had just started, which the game reports as sitting at "Startup
    # In Progress" forever with no error anywhere - so no teardown has ever
    # reached one, and three were found orphaned in a single session. The
    # expensive part of a card boot is the local image CACHE, which is a file
    # and survives; remounting costs a fraction of a second. -z as the fallback
    # so a straggler holding a file cannot strand the mount for good.
    # It SAYS which way it went, always. The first version printed only on
    # success, and a run that quietly left a mount behind was then
    # indistinguishable from one that had no card at all - which is how the
    # leak being fixed here stayed invisible in the first place.
    # ONE body for every mount this run made (item 90 added the .pN ones):
    # the first games partition's, and each extra games partition's.
    unmount_card() {   # <mount dir>
        if mountpoint -q "$1" 2>/dev/null; then
            fusermount -u "$1" 2>/dev/null \
                || fusermount3 -u "$1" 2>/dev/null \
                || fusermount -uz "$1" 2>/dev/null
            rmdir "$1" 2>/dev/null
            if mountpoint -q "$1" 2>/dev/null; then
                echo "[watch] could NOT unmount the card at $1"
            else
                echo "[watch] unmounted the card"
            fi
        else
            echo "[watch] the card was already unmounted"
        fi
    }
    if [ -n "$CARD_MNT" ]; then
        unmount_card "$CARD_MNT"
    elif [ -n "${PAD_CARD:-}" ]; then
        echo "[watch] leaving the card mounted: it was mounted before this run"
    fi
    # ITEM 90: the extra games partitions of a multi-image card (PAD_SELECT),
    # each one owned by this run for exactly the reason CARD_MNT is.
    for _m in ${CARD_MNTS[@]+"${CARD_MNTS[@]}"}; do
        unmount_card "$_m"
    done
    sleep 0.5
    echo "--- what is still running (all must be 0) ---"
    bash "$S/alive.sh"
}
trap 'teardown; exit 130' INT TERM
trap 'teardown' EXIT

# ★ IS THERE A DISPLAY, AND CAN A CLIENT REACH IT? See pad_display_state in
# padpath.sh for what each word means and how the `masked` one happens. This
# used to be `[ -z "$DISPLAY" ]`, which passes on every WSLg machine whether or
# not the socket it names still exists - and the machine where it does not is
# the one that gets a run with no picture and no complaint.
#
# REPAIR BEFORE REFUSE, AND REFUSE BEFORE RUN. The renderer is started a few
# hundred lines below and everything after it takes ~15 s to boot; finding out
# there is no window then, from a Mesa message inside another log, is what this
# is here to stop.
case $(pad_display_state) in
    ok|remote|hidden) ;;
    none)
        # AN UNSET DISPLAY IS NOT ONE FAULT, and this used to name only the
        # rarest of them, in a sentence that invited the user to CREATE the
        # setting that causes it. A tester met this on 2026-08-12, went looking
        # for %USERPROFILE%\.wslconfig, HAD NO SUCH FILE, and set about writing
        # one: "I followed instructions online to create the .wslconfig text
        # file but unsure if I just dump those strings in there or what". The
        # only string this message had given him was guiApplications=false -
        # so one paste would have switched GUI apps OFF on a machine where they
        # were on, and this message would have caused the fault it describes.
        # A restart cured his.
        #
        # Hence the order and the wording: the cure that usually works first,
        # the settings file second and only as something to LOOK AT, said as
        # plainly as it can be said that there is nothing to add there. And
        # third the one that no amount of restarting fixes - a WSL too old to
        # have WSLg at all, which is not something anything in here can see.
        echo "[watch] DISPLAY is unset - WSLg is not available, so there is no window to open." >&2
        if [ "$IS_WSL" = 1 ]; then
            echo "[watch]   WSLg sets DISPLAY when the distro starts, so an unset one" >&2
            echo "[watch]   usually means this session came up without it. Restart WSL" >&2
            echo "[watch]   ('Restart WSL...' on the Emulate tab, or 'wsl --shutdown' in" >&2
            echo "[watch]   a Windows terminal), then start the emulator again." >&2
            echo "[watch]   If it comes back after that, GUI apps are switched off for" >&2
            echo "[watch]   this PC. That switch is %USERPROFILE%\\.wslconfig on the" >&2
            echo "[watch]   WINDOWS side, and it is OPTIONAL: no such file means GUI apps" >&2
            echo "[watch]   are ON, so there is nothing to put in one - do not create it." >&2
            echo "[watch]   Only if it already exists and says guiApplications=false," >&2
            echo "[watch]   change that word to true (or delete the line) and restart WSL." >&2
            echo "[watch]   A WSL too old to have WSLg at all does this too, and no" >&2
            echo "[watch]   restart cures that one: 'wsl --update' in a Windows terminal." >&2
        else
            echo "[watch]   Nothing here can open a window. Start the emulator from a" >&2
            echo "[watch]   desktop session, or point DISPLAY at one this machine can" >&2
            echo "[watch]   reach." >&2
        fi
        exit 1 ;;
    masked)
        # WSLg's socket is where WSL put it and something has mounted over the
        # copy libX11 opens. As root (the app's own launch) put it back and get
        # on with the run; otherwise print the one command that fixes it.
        if pad_display_repair; then
            echo "[watch] the X socket at $PAD_X11_DIR was hidden by another" \
                 "mount - WSLg's own copy is bound back over it for this" \
                 "session, so the game window can open."
        else
            echo "[watch] there is an X server, and this distro cannot see it:" >&2
            echo "[watch]   $DISPLAY resolves to $(pad_x_socket), which does not" >&2
            echo "[watch]   exist, while WSLg's own copy of it does. Something" >&2
            echo "[watch]   (systemd's /tmp is the usual one) is mounted over it." >&2
            echo "[watch]   Fix it for this session with:" >&2
            echo "[watch]     sudo $(pad_display_fix_cmd)" >&2
            exit 1
        fi ;;
    *)
        # nosocket. On WSL that is conclusive - a local DISPLAY is that socket
        # and nothing else - so stop and say so rather than boot a guest nobody
        # can see. On a Linux desktop the same reading is only PROBABLE (an X
        # server can be started in ways this rig has never met), and refusing a
        # machine that works is the worse mistake, so there it is a warning.
        echo "[watch] DISPLAY is $DISPLAY and there is no X server at" \
             "$(pad_x_socket)." >&2
        echo "[watch]   Nothing can open a window here: the game would run" \
             "with no picture at all." >&2
        if [ "$IS_WSL" = 1 ]; then
            echo "[watch]   'wsl --shutdown' and start the emulator again is" \
                 "the usual cure." >&2
            exit 1
        fi
        echo "[watch]   Continuing anyway - this is a Linux desktop, and its" \
             "X server may live somewhere this rig has not met." >&2 ;;
esac

# Disk guard. A single long run writes an unbounded trace log - one earlier
# session left 188 GB of them and took the WSL disk to 98% full, which is the
# kind of failure that shows up as something else entirely. Warn loudly rather
# than refuse, since a short run is fine even when space is tight.
FREE_G=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
if [ "${FREE_G:-999}" -lt 10 ]; then
    echo "[watch] WARNING: only ${FREE_G}G free on /. Run logs grow fast." >&2
    echo "[watch]   du -sh "$PAD_LOGDIR/gz"*.log   to see the worst offenders." >&2
fi

rm -f "$RING_HOST" "$SW_HOST"
# The key-bind export too (item 39): padglhost rewrites it once it is up, and
# a stale one from the LAST title would hand the playfield's key panel another
# game's switch ids for the seconds in between. Absent is the state the panel
# expects and polls through; wrong is the state nothing would notice.
rm -f "$ROOT/dump/padbinds"
# PAD-484: the game's speed as the shim last said it. A run nobody speeds up
# must read 1 (padpath.sh pad_speed), not the last run's x4.
rm -f "$ROOT/dump/padspeed"
# PAD-1845: a replay's random seed it never got to hand over (cut short before its game started). The next game
# to start takes the file, so left here it would give an ordinary run a replay's draws. A replay writes its own
# after this boot, once the game is in attract.
rm -f "$ROOT/dump/pad_replay_seed"
# And the ball feeder's status (PAD-134): the playfield's BALLS section shows
# its count and newest lines, and the LAST run's would read as this one's
# until the feeder says something.
rm -f "$ROOT/dump/padball"
# The guest opens the LED block O_RDWR and will NOT create it, so make it here.
# FOUR pages, zeroed: the shim stamps the magic once it maps it. It was one page
# until version 4 (padled.h), whose `seen` plane crossed 4096, and two until
# version 6, whose `hi` plane (a strip board's channels past its first 96,
# PAD-500) crossed 8192. The shim takes the size from the FILE rather than
# trusting this number - an old watch.sh against a new shim gets the version its
# file has room for instead of a SIGBUS on a missing page - but each plane only
# exists when the file is big enough, so this line is what turns them on.
rm -f "$LED_HOST"
dd if=/dev/zero of="$LED_HOST" bs=16384 count=1 status=none
# The LCD block, same contract (item 83).
rm -f "$LCD_HOST"
dd if=/dev/zero of="$LCD_HOST" bs=4096 count=1 status=none
# This session's identity. savestate copies it into the slot; restorestate
# compares to tell a SAME-SESSION load (renderer already holds the guest's GL
# world) from a CROSS-SESSION one (it holds none of it - the game plays but
# its artwork rebuilds only as new scenes are built, so the picture is
# incomplete until then). The warning it prints is the honest label for that.
cat /proc/sys/kernel/random/uuid > "$ROOT/dump/boot.id" 2>/dev/null || \
    date +%s%N > "$ROOT/dump/boot.id"
# The rings must belong to the DESKTOP user: the helpers that read and write
# them (padglhost, the playfield over \\wsl.localhost, padvidhost) run as that
# user, and a root-owned padled is exactly what made the playfield report
# "dump/padled not readable". The guest is root and ignores the permissions.
if [ "$DROP" = 1 ]; then
    chown "$PAD_USER" "$LED_HOST" 2>/dev/null
    chown "$PAD_USER" "$LCD_HOST" 2>/dev/null
    chown "$PAD_USER" "$ROOT/dump" 2>/dev/null
    # And the lib DIRECTORY itself, not its contents: modes/tryit.sh install puts
    # pad_mode.so in it as the desktop user, and a first root run that UNPACKED
    # the guest (PAD-140) or created it left the directory root-owned - so the
    # user's next Try it was refused with "lib belongs to root, not pad" after
    # a four-minute build. The guest is root and ignores who owns it.
    chown "$PAD_USER" "$ROOT/lib" 2>/dev/null
fi

# HOW LONG THIS WSL SESSION HAS BEEN UP, because it predicts a fault nothing
# here can detect.
#
# 2026-08-05: audio crackled through a whole afternoon and every instrument
# inside WSL said it was fine - the guest's PCM was clean, the sink's output
# was byte-faithful to it, and a pure sine captured off RDPSink.monitor was
# mathematically perfect (0 of 280490 samples off a sine) WHILE IT WAS AUDIBLY
# BREAKING UP in the room. The damage is in the WSLg -> Windows RDP audio hop,
# which is downstream of every microphone we have. `wsl --shutdown` fixed it
# instantly; the session had been up ~2 hours and had been fine that morning.
#
# So this CANNOT be a self-test - one would always pass. It is a risk hint and
# nothing more: print the session age, and say the magic words only once it is
# old enough to be a plausible suspect, so the next person who hears crackle
# reaches for the 20-second answer (tonetest.sh) instead of the whole
# afternoon. /proc/uptime is the VM's, shared by every distro.
#
# BOTH HALVES ARE ABOUT WSL, so both are said only there (PAD-182). On a Linux
# desktop this printed "WSL session up 1h 50m" about a machine with no WSL in
# it, and a long enough uptime then prescribed `wsl --shutdown` - a command that
# does not exist on that machine, for a WSLg audio hop it does not have. The
# uptime itself is still worth printing: it is the machine's, it costs nothing,
# and it is what dated a fault to before or after an app update (PAD-150).
if [ -r /proc/uptime ]; then
    UPS=$(cut -d. -f1 /proc/uptime)
    if [ "$IS_WSL" = 1 ]; then
        printf '[watch] WSL session up %dh %dm\n' $((UPS / 3600)) $(((UPS % 3600) / 60))
        if [ "$UPS" -gt 10800 ]; then
            echo "[watch] NOTE: WSLg audio can degrade on a long session. If sound" \
                 "crackles, it is almost certainly NOT the emulator - run" \
                 "tonetest.sh (20 s) to confirm, then 'wsl --shutdown'."
        fi
    else
        printf '[watch] session up %dh %dm\n' $((UPS / 3600)) $(((UPS % 3600) / 60))
    fi
fi

# ffmpeg IS BOTH HELPERS, so it is asked about ONCE, here, before either is
# started. padvidhost.py spawns it per clip (the guest's gstreamer-0.10 has no
# software H.264 element - its only h264 decoder is the i.MX6 hardware one, and
# there is no i.MX6 here) and playaudio.sh uses its `pulse` muxer because this
# distro ships no pulseaudio client tools at all.
#
# WITHOUT THE CHECK, ITS ABSENCE IS INVISIBLE UNTIL IT IS DEAFENING. Nothing
# below fails to START: the mmap gets created, so "video: host decoder up" is
# printed by a decoder that cannot decode, and the failure arrives instead as
# every clip in the game dying on
#
#     ch0 decode failed: [Errno 2] No such file or directory: 'ffmpeg'
#
# a hundred lines a second, each one blocking the guest's thread until the host
# acks, behind a window that is simply black. That is what a user sat in front
# of on 2026-08-08 (PAD-49) while the tab reported every prerequisite OK.
#
# It is a WARNING and not a stop, because the rest of the run is real - the
# guest boots, the playfield works and the keys work, which is worth having on
# a machine that is one apt away.
if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "[watch] NO ffmpeg IN THIS LINUX. The game decodes neither its video" \
         "nor its audio itself, so both are done out here - this run will show" \
         "a BLACK SCREEN where the picture goes, and be silent." >&2
    echo "[watch] Fix it once:  sudo apt install ffmpeg" >&2
    echo "[watch] (or Stop, then 'Set up emulator...' on the Emulate tab)" >&2
    # The existing degraded path, not a new one. Left running against a video
    # bridge it can never fill, the guest re-arms the same clip forever and
    # blocks on each one; telling it up front that there is no bridge costs the
    # same black screen without the storm.
    export PAD_VID=0
fi

# ★ A RIG IS SILENT UNLESS THE APP ASKED FOR SOUND (PAD-253). David,
# 2026-09-28: "there are rigs running and i hear their audio. we should NEVER
# unmute audio from rigs especially because the windows don't even open up."
# Sessions' runs are hidden and many, and every one of them used to play into
# the room, because this defaulted to on. Now only the app's Emulate tab opts
# in (PAD_AUDIO=1, beside its Volume / Mute); a terminal or a session wanting
# to hear a run says PAD_AUDIO=1 itself. A HIDDEN run is silent whatever it
# was asked - nobody is looking at it, so nobody should be hearing it.
# (bootcheck.sh / motorcheck.sh were already silent this way.) A session that
# must measure the player chain runs VISIBLE with PAD_AUDIO=1 and a private
# muted PAD_AUDIO_CTL - README.md, "Hearing the selector in the rig".
PAD_AUDIO=${PAD_AUDIO:-0}
if [ "$PAD_HIDDEN" = 1 ] && [ "$PAD_AUDIO" != 0 ]; then
    echo "[watch] hidden run: no sound either (PAD_AUDIO=$PAD_AUDIO ignored)"
    PAD_AUDIO=0
fi
export PAD_AUDIO

# Audio player first, so the FIFO exists before the game's first frame. It is
# started with its own session and killed in teardown like everything else.
if [ "$PAD_AUDIO" != 0 ]; then
    setsid_as_user bash "$S/playaudio.sh" "$AUD_HOST" "$AUD_RATE" 2 "$AUD_FMT_HOST" \
        > "$PAD_LOGDIR/padaudio.log" 2>&1 &
    AUDPG=$!
    for i in $(seq 1 40); do [ -p "$AUD_HOST" ] && break; sleep 0.05; done
    if [ -p "$AUD_HOST" ]; then
        echo "[watch] audio: $AUD_HOST -> pulse"
        export PAD_AUDIO_PLAY="$AUD_GUEST"
        export PAD_AUDIO_FMT="$AUD_FMT_GUEST"
    else
        echo "[watch] audio: player did not come up, continuing silent" >&2
        tail -3 "$PAD_LOGDIR/padaudio.log" >&2
    fi
fi

# PAD-2526: "0", or "<1080|2160> <scale> <store>" from the app's setting.
HD_SCALE=""
rm -f "$VID_HD_NOTE" "$VID_HD_SHM"
if [ "${PAD_VID:-1}" != 0 ]; then
    read -r HD_SIZE HD_BY HD_STORE < <(python3 "$S/hdvideo.py" --fb "${PAD_GL_W}x${PAD_GL_H}" \
        --conf "${PAD_HDVIDEO_CONF:-$(pad_board_dir)/hdvideo.conf}" 2>/dev/null)
    case "$HD_SIZE" in
        1080|2160)
            HD_SCALE=$HD_BY
            printf '%s\n' "$HD_SIZE" "$VID_HD_SHM" "$HD_STORE" > "$VID_HD_NOTE"
            chmod a+r "$VID_HD_NOTE" 2>/dev/null
            echo "[watch] sharper videos: ${HD_SIZE}p, the screen is drawn $HD_BY times the game's size" ;;
    esac
    rm -f "$VID_HOST"
    setsid_as_user python3 "$S/padvidhost.py" "$VID_HOST" > "$PAD_LOGDIR/padvid.log" 2>&1 &
    VIDPG=$!
    for i in $(seq 1 40); do [ -s "$VID_HOST" ] && break; sleep 0.05; done
    if [ -s "$VID_HOST" ]; then
        echo "[watch] video: host decoder up"
        export PAD_VID=1 PAD_VID_SHM="$VID_GUEST"
        # The RENDERER opens the same block, under its own path: the guest hands
        # it a byte offset for each video frame rather than 1.5 MB of pixels.
        VID_FOR_GL="$VID_HOST"
    else
        echo "[watch] video: host decoder did not come up, continuing without" >&2
        tail -3 "$PAD_LOGDIR/padvid.log" >&2
        export PAD_VID=0
    fi
fi

# PAD-509: YOUR EDITS GO ONTO THE LINUX DISK BEFORE THE WINDOW OPENS. run_game.sh
# stages the override set (overrides.sh) before it boots the game, which put the
# copy inside the time the game window sat black: a Godzilla set of 1,243 picture
# files is 523 MB over 9p, and the window stayed black for half a minute with
# nothing in the log to say why. Staged here first, its [ovr] lines say what it
# copies while there is no window yet, and run_game.sh's own call then finds the
# stage current. A failure is left for run_game.sh to report, as it always was.
if [ -n "${PAD_OVERRIDE_DIR:-}" ]; then
    bash "$S/overrides.sh" "$PAD_OVERRIDE_DIR" > /dev/null || true
fi

echo "[watch] starting renderer (it opens the game window; the picture arrives"
echo "[watch] with the guest's first frame, ~15 s later)"

# ★ THE RENDERER GETS A SECOND CHANCE, IN SOFTWARE (PAD-117).
#
# GALLIUM_DRIVER=d3d12 is set unconditionally at the top of this script, and
# until this ticket a renderer that could not start on it ENDED THE RUN - a
# bare `exit 1` with the guest never launched. That is the wrong trade twice
# over.
#
# A RUN IN SOFTWARE BEATS NO RUN: a headless Xvfb with GALLIUM_DRIVER=llvmpipe
# gave guest 57.1 fps, renderer 59.9 fps (README), and runbridge.sh has had a
# software mode since it was written. So the `exit 1` cost the whole run to
# protect something the run can do without.
#
# BUT IT IS NOT FREE, and this comment used to say it was "barely an
# optimisation" (PAD-497). David's own Godzilla runs, same card, same
# machine: on the RTX 5090 (Oct 7) the renderer used 7.5% of one core and the
# VM's load average was 2.6; in software (Oct 9) it used 120-200%, the game
# went from 25% to 43%, and the load average reached 10 on the VM's 10 cores.
# The renderer still counted 30 fps, but a screen recording of the King Kong
# mode showed 19 new pictures a second, with holds up to 200 ms: the window
# gets what is left of the CPU after llvmpipe, the guest and the video decode.
# So the retry stays, and every word it prints says what it costs, and
# $HOSTLOG.fallback tells status.sh - and so the Emulate tab - why.
#
# And the thing that kills the GPU path is usually not the emulator at all -
# pad_renderer_verdict's comment in padpath.sh has the measured case, a
# graphics library that Windows swapped underneath a running VM, which no
# amount of care in here could have survived and no user could have guessed
# from an ld.so assertion.
#
# So: try the GPU, and if the renderer is not alive a third of a second later,
# SAY WHY IN WORDS and then try again on Mesa's software rasteriser.
PAD_GL_MODE=gpu
pad_gl_software() {
    PAD_GL_MODE=sw
    # BOTH VARIABLES, on purpose: LIBGL_ALWAYS_SOFTWARE is what the DRI loader
    # reads and GALLIUM_DRIVER is what the gallium loader reads. Naming only
    # one leaves the other free to find the driver that just died - and this
    # script's own d3d12 export is still in the environment.
    export GALLIUM_DRIVER=llvmpipe LIBGL_ALWAYS_SOFTWARE=1
    # Meaningless without d3d12, and it would otherwise stay in the log as a
    # claim about which adapter rendered the run.
    unset MESA_D3D12_DEFAULT_ADAPTER_NAME
    # The cfg block far above already printed GALLIUM_DRIVER=d3d12. A log that
    # says d3d12 for a run that rendered in software cannot be compared with
    # any other run, which is the whole point of that block.
    echo "[watch] cfg GALLIUM_DRIVER=llvmpipe (software renderer)"
}

# ★ BACK TO THE GPU, the exact reverse of the function above (PAD-127).
#
# ONE CALLER AND IT IS THE UNHAPPY ONE: the software renderer would not start
# on a machine whose GPU renderer had already come up, so the best run still
# available is the GPU one, picture or no picture.
#
# $PAD_GL_DRIVER rather than the name d3d12, and rather than remembering what
# was replaced: the top of this script decides what the GPU path renders on -
# d3d12 inside WSL, the caller's own choice if they made one, and Mesa's own
# choice on a Linux desktop, where there is no d3d12 to go back TO (PAD-182).
# A caller who wanted software asked for it with PAD_GL_SOFTWARE and never
# reaches this function.
pad_gl_gpu() {
    PAD_GL_MODE=gpu
    unset LIBGL_ALWAYS_SOFTWARE
    # pad_gl_software unset the adapter; the pick at the top is still right.
    if [ -n "${PAD_GL_ADAPTER:-}" ]; then
        export MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER"
    fi
    if [ "$PAD_GL_DRIVER" = mesa-default ]; then
        unset GALLIUM_DRIVER
        echo "[watch] cfg GALLIUM_DRIVER=(unset - back on Mesa's own choice)"
    else
        export GALLIUM_DRIVER=$PAD_GL_DRIVER
        echo "[watch] cfg GALLIUM_DRIVER=$PAD_GL_DRIVER (back on the GPU)"
    fi
}

# ★ STOP A RENDERER THAT IS STILL RUNNING, so another can take its place.
#
# The death path needs nothing like this - its renderer is already gone - but
# the no-window retry below asks a LIVE padglhost to stand down, and two of
# them would fight over one ring path.
#
# SIGINT FIRST, AND WAIT FOR IT. padglhost's shutdown destroys its X windows so
# WSLg's RAIL mirror sees them go (the end of main() in padglhost.c says why
# that matters); a SIGKILL here would strand on the desktop exactly the ghost
# window this retry exists to remove. The escalation and its timing are
# teardown's, followed deliberately rather than invented - one rule for how
# this process is stopped.
pad_gl_stop() {
    [ -n "$HOSTPG" ] && kill -INT -"$HOSTPG" 2>/dev/null
    pad_pkill -INT -x padglhost
    for _ in 1 2 3 4 5 6; do
        [ -n "$(pad_pids -x padglhost)" ] || break
        sleep 0.5
    done
    if [ -n "$(pad_pids -x padglhost)" ]; then
        echo "[watch] the renderer did not stop on SIGINT; killing it" >&2
        [ -n "$HOSTPG" ] && kill -9 -"$HOSTPG" 2>/dev/null
        pad_pkill -9 -x padglhost
    fi
    HOSTPG=""
}

# PAD-357: AN OLDER CPU'S memcpy INTO THE GPU'S UPLOAD BUFFER. Every video
# frame goes up through glTexImage2D, and Mesa d3d12 copies it row by row into
# an upload buffer in GPU-mapped memory. On an i5-3570K (no AVX2) glibc picks
# `rep movsb` for that copy, which crawls on such memory: ~190 ms a frame, one
# core pinned, the renderer at 5 fps (a user's gdb backtraces were all inside
# that memcpy). Raising the rep movsb/stosb thresholds out of reach makes glibc
# use its vector copy instead: 35-41 fps on the same box. Only the renderer gets
# it, only on WSL's d3d12 path where it was measured, only on an x86 CPU without
# AVX2; a caller who exported GLIBC_TUNABLES keeps theirs. PAD-1302: one switch
# for it, the same as the BoF rig's (tools/bof_emu/run_game.sh): PAD_MEMCPY_TUNE=0
# never sets it, =1 sets it on any CPU.
GL_TUNABLES=${GLIBC_TUNABLES:-}
if [ -z "$GL_TUNABLES" ] && [ "${PAD_MEMCPY_TUNE:-}" = 1 ]; then
    GL_TUNABLES=glibc.cpu.x86_rep_movsb_threshold=0x40000000:glibc.cpu.x86_rep_stosb_threshold=0x40000000
    echo "[watch] cfg renderer GLIBC_TUNABLES=$GL_TUNABLES (PAD_MEMCPY_TUNE=1)"
elif [ -z "$GL_TUNABLES" ] && [ "$IS_WSL" = 1 ] && [ "${PAD_MEMCPY_TUNE:-}" != 0 ] \
        && grep -q '^flags.*\bsse2\b' /proc/cpuinfo 2>/dev/null \
        && ! grep -q '^flags.*\bavx2\b' /proc/cpuinfo 2>/dev/null; then
    GL_TUNABLES=glibc.cpu.x86_rep_movsb_threshold=0x40000000:glibc.cpu.x86_rep_stosb_threshold=0x40000000
    echo "[watch] cfg renderer GLIBC_TUNABLES=$GL_TUNABLES (no AVX2: vector memcpy for the upload buffer)"
fi

# ONE ATTEMPT. The ring is removed first so the wait below times THIS launch
# rather than finding the dead attempt's file and returning immediately.
pad_gl_try() {
    rm -f "$RING_HOST" "$SW_HOST"
    # Emptied here and then APPENDED to: pausekeep.py and padrewind write to the
    # same log, and a renderer holding its own offset wrote over their lines.
    : > "$HOSTLOG"
    # PAD_GL_LEGEND passes through UNSET (item 39): the Controls window is
    # retired - the playfield's key panel carries its content - and padglhost
    # only opens it on an explicit =1, so a caller who wants the old window
    # back exports that and nothing here overrides them.
    setsid_as_user env PAD_GL_WINDOW=1 PAD_GL_DUMP="${PAD_GL_DUMP:-}" \
               PAD_SW_SHM="$SW_HOST" PAD_GL_LEGEND="${PAD_GL_LEGEND:-}" \
               PAD_VID_SHM="${VID_FOR_GL:-}" PAD_PAUSE_KEEPER="$PAUSE_KEEPER" \
               PAD_GL_SCALE="${HD_SCALE:-}" PAD_VID_HD_SHM="$VID_HD_SHM" \
               ${GL_TUNABLES:+GLIBC_TUNABLES=$GL_TUNABLES} \
               "$PAD_GLHOST_BIN" "$RING_HOST" >> "$HOSTLOG" 2>&1 &
    # PADGL_DEBUG / PADGL_SEQ_* are NOT listed here on purpose: `env A=B cmd`
    # keeps the rest of the environment, so exporting them before watch.sh
    # already reaches padglhost, and naming them here would pass "" when they
    # are unset - which padglhost's atoi() reads as a real 0 and which would
    # silently switch the op-sequence window off.
    HOSTPG=$!

    for i in $(seq 1 100); do [ -s "$RING_HOST" ] && break; sleep 0.1; done
    # PAD-854: THE RING IS NOT THE DRIVER. It exists before the window and
    # the window before eglInitialize, and a d3d12 that the host refuses can
    # take a second or two to fail - after a ring-plus-0.3 s check had
    # already called it started. Wait for its "ready" line (or its death),
    # 15 s at most; pad_gl_wait_started in padpath.sh has the reported run.
    pad_gl_wait_started "$HOSTLOG" 150 pad_gl_alive
    sleep 0.3
    pad_gl_alive
}
pad_gl_alive() { [ -n "$(pad_pids -x padglhost)" ]; }

# PAD_GL_SOFTWARE=1 skips the GPU attempt altogether: for a machine known to
# fail it, and so the software path can be exercised deliberately rather than
# only by breaking a GPU.
#
# $HOSTLOG.fallback IS WRITTEN ONLY WHEN THE GPU WAS TRIED AND LOST (PAD-497):
# one word, the verdict, which status.sh hands the Emulate tab. A software run
# by request is not a fault and leaves none; a previous run's is removed here.
rm -f "$HOSTLOG.fallback"
if [ "${PAD_GL_SOFTWARE:-0}" = 1 ]; then
    echo "[watch] renderer: software by request (PAD_GL_SOFTWARE=1)"
    pad_gl_software
fi

# The kernel's GPU refusals so far, so the verdict can tell one THIS attempt
# caused from one hours old (pad_gpu_refusal_mark in padpath.sh).
GPU_MARK=$(pad_gpu_refusal_mark)
if ! pad_gl_try; then
    echo "[watch] the renderer died on startup:" >&2
    tail -20 "$HOSTLOG" >&2
    GL_VERDICT=$(pad_renderer_verdict "$HOSTLOG" "$GPU_MARK")
    pad_renderer_advice "$GL_VERDICT" >&2
    if [ "$PAD_GL_MODE" = gpu ]; then
        # KEEP THE GPU ATTEMPT'S LOG: the retry truncates $HOSTLOG, and those
        # lines are the only record of what the GPU path did.
        cp -f "$HOSTLOG" "$HOSTLOG.gpu" 2>/dev/null
        echo "[watch] TRYING THE RENDERER AGAIN IN SOFTWARE. The game runs the" >&2
        echo "[watch]   same, but drawing it without the GPU takes one to two" >&2
        echo "[watch]   CPU cores, and the game's videos stutter when the PC" >&2
        echo "[watch]   cannot spare them. The failed GPU attempt's log is" >&2
        echo "[watch]   kept at $HOSTLOG.gpu." >&2
        pad_gl_software
        if pad_gl_try; then
            echo "[watch] the renderer is up in SOFTWARE (llvmpipe)."
            echo "$GL_VERDICT" > "$HOSTLOG.fallback" 2>/dev/null
        else
            echo "[watch] the software renderer died too, so this is not the" >&2
            echo "[watch]   GPU: see $HOSTLOG and $HOSTLOG.gpu." >&2
            tail -20 "$HOSTLOG" >&2
            exit 1
        fi
    else
        exit 1
    fi
fi

# ★ A RENDERER THAT CAME UP WITH NO WINDOW GETS THE SAME SECOND CHANCE
# (PAD-127).
#
# PAD-117 gave the GPU path a retry in software, but only through a DEATH: the
# gate above is `if ! pad_gl_try`. A renderer that starts, cannot get a window
# surface out of the driver and carries on headless is ALIVE, so it walks
# straight past that gate - and that run keeps its guest, its sound and its
# playfield and loses its picture for the whole session. The only sign was one
# line in a log the user had no reason to open.
#
# REPORTED 2026-09-11, with a photograph of the Windows taskbar preview of a
# window that never painted: "whenever I do an update for PAD I get no video
# screen after the update. I do get the table fine" - the table being the
# virtual playfield, which under WSL is a Windows process and so is not
# affected by any of this - "a reboot, so far, always resolves it". A reboot
# restarts the VM, and restarting the VM is what re-lays the GPU libraries
# Windows injects into /usr/lib/wsl/lib; pad_renderer_verdict's comment in
# padpath.sh has the measured account of how those go stale underneath a VM
# that keeps running.
#
# IT IS THE SAME FAULT AND IT TAKES THE SAME CURE, and the trade that
# justified the first retry justifies this one: llvmpipe keeps the frame rate
# (59.9 fps headless), at one to two cores (PAD-497, above), and what that
# failed surface cost was the whole picture.
#
# ONLY FOR THE SURFACE CASE, which is what pad_headless_reason is for. A driver
# that would not give a surface for a window that EXISTS is worth asking a
# different driver about. An X display that could not be opened is not: no
# renderer can put a window on a server that is not there, and a second
# identical failure would cost the user another launch and another confusing
# line.
for _ in $(seq 1 30); do
    [ -n "$(pad_window_line "$HOSTLOG")" ] && break
    sleep 0.1
done
# THE SETTLE IS PART OF THE QUESTION, not politeness: the surface failure lands
# a few milliseconds AFTER the window is mapped, so a log read the instant the
# window line appears can still be reading the healthy half of the answer
# (pad_window_line's own comment has the ordering).
sleep 0.3
if [ "$PAD_GL_MODE" = gpu ] && \
        [ "$(pad_headless_reason "$HOSTLOG")" = surface ]; then
    echo "[watch] the renderer is UP BUT HAS NO WINDOW:" >&2
    pad_window_line "$HOSTLOG" | sed 's/^/[watch]   /' >&2
    # KEEP THE GPU ATTEMPT'S LOG, for the reason the death path keeps it: the
    # retry truncates $HOSTLOG and those lines are the only record of what the
    # GPU path did.
    cp -f "$HOSTLOG" "$HOSTLOG.gpu" 2>/dev/null
    echo "[watch] TRYING THE RENDERER AGAIN IN SOFTWARE. The window surface" >&2
    echo "[watch]   is the graphics driver's to give and this one would not" >&2
    echo "[watch]   give it; the software rasteriser is not asking that driver" >&2
    echo "[watch]   for anything. It takes one to two CPU cores, and the" >&2
    echo "[watch]   game's videos stutter when the PC cannot spare them. The" >&2
    echo "[watch]   failed GPU attempt's log is kept at $HOSTLOG.gpu." >&2
    pad_gl_stop
    pad_gl_software
    if pad_gl_try; then
        echo "[watch] the renderer is up in SOFTWARE (llvmpipe)."
        echo surface > "$HOSTLOG.fallback" 2>/dev/null
    else
        # GOING BACK IS THE RIGHT TRADE HERE, and it is the opposite of the
        # one the death path makes, because what is at stake is different.
        # There the GPU renderer was already dead and there was nothing to go
        # back to. Here it was alive and serving a run with a game, sound and
        # a playfield in it, and a run with no picture beats no run at all.
        echo "[watch] the software renderer did not start either; putting the" >&2
        echo "[watch]   GPU one back - a run with no picture is still a run." >&2
        tail -20 "$HOSTLOG" >&2
        pad_gl_stop
        pad_gl_gpu
        if ! pad_gl_try; then
            echo "[watch] and now neither of them will start; see $HOSTLOG" >&2
            echo "[watch]   and $HOSTLOG.gpu." >&2
            tail -20 "$HOSTLOG" >&2
            exit 1
        fi
    fi
fi
grep -aE 'window opened|GL |ring |ready' "$HOSTLOG" | head -4

# ★ DID THE WINDOW OPEN? SAY SO, HERE, IN THIS SCRIPT'S OWN OUTPUT.
#
# The renderer answers this itself and always has - "window opened WxH on
# DISPLAY=..." or one of two headless lines - but it answers into $HOSTLOG,
# which nobody reads and which the app's event feed did not forward. So the
# state a user reported on 2026-08-11 (playfield up, "emulator up", NO GAME
# WINDOW) looked from out here exactly like a healthy run, all the way to the
# end of it.
#
# THE TWO OUTCOMES ARE DIFFERENT PROBLEMS AND WANT DIFFERENT SENTENCES, which
# is the whole reason this is a verdict rather than another warning:
#
#   * headless - there is no window, and padglhost's own line says why. Nothing
#     out here has to guess.
#   * opened - the window EXISTS. If the desktop shows none, then what is
#     missing is WSLg's mirror of it, not the window, and that is one restart
#     away. Nothing inside this Linux can see the Windows desktop, so this is
#     the furthest the rig can honestly go - and it is far enough to point at
#     the right cure instead of at the emulator.
#
# The renderer creates the ring BEFORE it opens the window, so the wait above
# can be over a fraction of a second early; poll rather than assume, and take
# whichever line lands first. NEVER FATAL: a headless run still boots the
# guest, plays sound and answers the playfield, and taking that away over a
# window would be a worse trade than saying so plainly.
GLWIN=""
for i in $(seq 1 30); do
    GLWIN=$(pad_window_line "$HOSTLOG") && break
    sleep 0.1
done
# ...THEN ASK ONCE MORE, because the surface failure lands a few milliseconds
# AFTER the window is mapped (pad_window_line's own comment has the ordering).
# The log only grows, so the second answer is the better one whenever there is
# one at all.
sleep 0.3
GLLATE=$(pad_window_line "$HOSTLOG") && GLWIN=$GLLATE
case "$GLWIN" in
    *"window opened"*)
        echo "[watch] game window ${GLWIN#*window }"
        if [ "$PAD_HIDDEN" = 1 ]; then
            echo "[watch]   (hidden run: that window is on the private display" \
                 "and never reaches the desktop - by design)"
        else
        # TWO CURES, AND THE ORDER MATTERS. This used to name the WSL restart
        # alone, which is right only when the window is where a user could see
        # it. The other way a window that "opened" is nowhere on the desktop is
        # that it opened at a REMEMBERED POSITION off the screen - and a
        # restart does nothing at all for that, because the coordinates come
        # back out of ~/.pad_windows on the next run too. The renderer now
        # names that case itself ("[padglhost] window: ...", carried to this
        # pane by the event filter), so the cheap, reversible cure is offered
        # first and the restart second.
        echo "[watch]   (no game window on the desktop? Two causes, in the"
        echo "[watch]   order worth trying: it opened somewhere you cannot see"
        echo "[watch]   - Stop, then 'Reset windows' on the Emulate tab, which"
        echo "[watch]   forgets where the windows were; or WSLg is not"
        echo "[watch]   mirroring it - Stop, then 'Restart WSL...'.)"
        # A WINDOW THAT IS THERE AND BLACK IS A DIFFERENT FAULT and used to get
        # the same answer, which is only right half the time: a WSL restart
        # repaints a lost mirror and does nothing at all for a picture that is
        # black where it is drawn. The renderer now says which, so point at it
        # rather than guessing here - the line arrives a few seconds later, in
        # this same pane.
        echo "[watch]   (a window that IS there and stays BLACK? The"
        echo "[watch]   '[padglhost] picture:' line below says which half it"
        echo "[watch]   is - a picture here and none on the desktop is the"
        echo "[watch]   mirror again; no picture here is the game or the"
        echo "[watch]   renderer, and no restart touches that.)"
        fi ;;
    *headless*)
        echo "[watch] THE RENDERER HAS NO WINDOW, so this run will show no" \
             "picture at all." >&2
        echo "[watch]   $GLWIN" >&2
        echo "[watch]   The game itself still boots, the sound still plays and" >&2
        echo "[watch]   the virtual playfield still works - which is why this" >&2
        echo "[watch]   is worth saying out loud rather than leaving to look" >&2
        echo "[watch]   like a black screen." >&2
        echo "[watch]   DISPLAY=${DISPLAY:-(unset)}, display state:" \
             "$(pad_display_state)" >&2
        # THE BUTTON FIRST AND THE COMMAND SECOND, the order
        # pad_renderer_advice already uses: this text is read in the app's log
        # pane far more often than in a terminal, and the pane has the cure
        # sitting two buttons away from it.
        echo "[watch]   Stop, then 'Restart WSL...' on the Emulate tab - or" >&2
        echo "[watch]   'wsl --shutdown' in a Windows terminal - and start" >&2
        echo "[watch]   again is the usual cure." >&2 ;;
    *)
        echo "[watch] the renderer has not said whether its window opened;" \
             "see $HOSTLOG" >&2 ;;
esac

# PAD-204: the root half of the Pause key, on the runs that need one. NOT
# setsid_as_user - being root is its whole job. It waits for the renderer to
# map the switch block, exits when the renderer is gone, and resumes a game
# it froze before it goes. Its lines land in the renderer's log, which the
# event feed already follows. alive.sh and killgame.sh count it.
if [ "$PAUSE_KEEPER" = 1 ]; then
    setsid python3 "$S/pausekeep.py" "$SW_HOST" >> "$HOSTLOG" 2>&1 &
    KEEPPG=$!
fi

# PAD-2547: Rewind's helper. Root like the keeper above (it traces the game),
# its lines in the same log. alive.sh and killgame.sh count it.
pad_rewind_start "$(dirname "$SW_HOST")" "$HOSTLOG"

echo "[watch] starting $GAME (boot to the first picture takes ~15 s)"
# THE GUEST'S LAUNCH IS ONE FUNCTION (PAD-738) because there are two: the run's
# start, here, and Restart game, which boots the guest again INSIDE this session
# (reboot_game, below) so the game window and the virtual playfield stay open.
# Everything a start resets before the guest exists is reset again on a reboot.
launch_game() {
    # ★ PAD-764: EVERY BOOT IS RECORDED, SO IT CAN BE REPLAYED EXACTLY. The
    # switch log alone replayed David's session to the millisecond until the
    # game read what the machine remembered (the last place played, the
    # audits) and the rig remembered something else. So the title's NVRAM is
    # copied as the game is about to read it, into a folder of its own under
    # $PAD_LOGDIR/runs, and the boot's [sw] edges join it when it ends
    # (teardown, the next Restart game, or the next run's start as a backstop).
    # FIRST, before game.out goes below: the last boot's log is read from it.
    # replayrun.sh plays one back; PAD_RECORD=0 records nothing.
    if [ "${PAD_RECORD:-1}" != 0 ]; then
        PAD_CARD="${PAD_CARD:-}" python3 "$S/runrec.py" start "$PAD_LOGDIR" "$ROOT" "$GAME" "$LOG" \
            "${BOOT_KIND:-start}" 2>&1
    fi
    # PAD_PIVOT=1 boots a checkpointable guest (item 13). run_game.sh does the work;
    # here it only means the guest's log arrives at $ROOT/dump/game.out instead of
    # on stdout, so clear any stale copy before the run and fold the fresh one into
    # $LOG below. Nothing else about the launch changes.
    [ -n "${PAD_PIVOT:-}" ] && rm -f "$ROOT/dump/game.out"
    # ★ ITEM 90 - "A SELECTION IS IN PROGRESS", as a flag file, for the three
    # things below that must not read the selector phase as a dead game: the
    # start wait, the poll loop and autoattract's launch. Raised HERE, before
    # the launch, so there is no instant in which the menu is up and the flag
    # is not; cleared by this script when `pgrep -x game` first answers (the
    # selector's comm is codeselect on both launch paths, the game's is game on
    # both), or when run_game.sh is gone, or after SEL_WAIT seconds. The same
    # shape as loadgame.sh's dump/reloading, with a longer, configurable bound:
    # a human choosing takes as long as the countdown lets them.
    # PAD_SELECT_TIMEOUT is the selector's countdown (30 s unless told; 0 =
    # wait for ever); SEL_WAIT gives the game a minute on top of it to appear.
    # Removed on a plain run, so a stale flag from an aborted selector run can
    # never leak into the next start.
    #
    # THE BOUND RIDES THE SELECTOR'S LIFE, NOT THE CLOCK. The selector restarts
    # its countdown on every key press, so a player reading the menu can hold it
    # up for longer than any wall-clock figure - and a bound of SEL_WAIT from the
    # flag's own timestamp then called the selector-exit gap "the game exited"
    # and tore the session down under a live menu. So: while `pgrep -x
    # codeselect` finds the selector the flag's mtime is refreshed (touch), and
    # the flag only goes stale once the selector has been GONE for SEL_GAP
    # seconds with no game in its place (the exec gap is tens of milliseconds).
    # SEL_WAIT still bounds the phase BEFORE the selector has ever been seen (a
    # run_game.sh that never reaches it), and 0 still means wait for ever there;
    # sel_flag_stale() below is the one place that says all this.
    if [ "${PAD_SELECT:-}" = 1 ]; then
        SEL_TO=${PAD_SELECT_TIMEOUT:-30}
        case "$SEL_TO" in ''|*[!0-9]*) SEL_TO=30 ;; esac
        if [ "$SEL_TO" = 0 ]; then SEL_WAIT=0; else SEL_WAIT=$((SEL_TO + 60)); fi
        SEL_GAP=30; SEL_SEEN=""
        : > "$ROOT/dump/selecting"
    else
        rm -f "$ROOT/dump/selecting" "$ROOT/dump/vidroot"
    fi
    # PAD-170: the last run's edits, until run_game.sh binds this run's (if any).
    rm -f "$ROOT/dump/vidoverride"
    # 0 = the flag has outlived the selector: stop waiting on it. 1 = keep
    # waiting (and the selector is alive, or was seen alive less than SEL_GAP s
    # ago, or has not appeared yet and SEL_WAIT has not run out). Only ever
    # called under PAD_SELECT.
    sel_flag_stale() {
        local age bound
        if [ -n "$(pad_pids -x codeselect)" ]; then
            touch "$ROOT/dump/selecting" 2>/dev/null
            SEL_SEEN=1
            return 1
        fi
        age=$(( $(date +%s) - $(stat -c %Y "$ROOT/dump/selecting" 2>/dev/null || echo 0) ))
        if [ -n "$SEL_SEEN" ]; then bound=$SEL_GAP; else bound=$SEL_WAIT; fi
        [ "$bound" != 0 ] && [ "$age" -ge "$bound" ]
    }
    # THE GAME'S DEBUG LOG OUTLIVES THE RUN - one file per slot, appended by every
    # boot - so the exit report below reads only what THIS run wrote past here.
    # Without the mark it quoted a FATAL from a fortnight before and called a
    # segfault the game's own watchdog (PAD-603: venom_le 0.95's report named an
    # error 233 of 2026-10-16 and a DISPATCH TIMEOUT, on a run that crashed).
    DBG_MARK=$(stat -c %s "$ROOT/dump/debug_log.txt" 2>/dev/null || echo 0)
    run_debug_log() { tail -c +$((DBG_MARK + 1)) "$ROOT/dump/debug_log.txt" 2>/dev/null; }
    # PAD_MODE_SO AND PAD_CARD_MODES ARE NAMED ON THIS LINE ALTHOUGH `env` WOULD INHERIT THEM.
    # The first is how a launch brings a mode runtime of its own (the Emulate tab's override
    # set, the Modes tab's Try it); the second is the opt-out from the card's own modes
    # (modes/cardmodes.sh, called by run_game.sh). Both decide what gets preloaded into the
    # game, and a launch line that carries them only by accident is one `env -i` away from a
    # card that silently boots without its modes - tests/test_spike2_card_modes.py pins them.
    # Empty means unset to everything that reads them.
    setsid env PAD_THREAD_ENTRY=1 PAD_AUDIO_UNGATE=1 PAD_GL_BRIDGE="$RING_GUEST" \
               PAD_SW_SHM="$SW_GUEST" PAD_LED_SHM="$LED_GUEST" \
               PAD_LCD_SHM="$LCD_GUEST" PAD_LCD_NODE="${PAD_LCD_NODE:-$LCD_NODE}" \
               PAD_AUDIO_PLAY="${PAD_AUDIO_PLAY:-}" \
               PAD_AUDIO_FMT="${PAD_AUDIO_FMT:-}" \
               PAD_VID="${PAD_VID:-0}" PAD_VID_SHM="${PAD_VID_SHM:-}" \
               PAD_GAME="$GAME" PAD_CARD="${PAD_CARD:-}" PAD_GAME_DIR="${PAD_GAME_DIR:-}" \
               PAD_PIVOT="${PAD_PIVOT:-}" PAD_OVERRIDE_DIR="${PAD_OVERRIDE_DIR:-}" \
               PAD_PIVOT="${PAD_PIVOT:-}" PAD_SELECT="${PAD_SELECT:-0}" \
               PAD_SELECT_AUTO="${PAD_SELECT_AUTO:-0}" \
               PAD_MODE_SO="${PAD_MODE_SO:-}" PAD_CARD_MODES="${PAD_CARD_MODES:-}" \
               PAD_SOUNDLOG="${PAD_SOUNDLOG:-}" PAD_SOUNDLOG_STAGE="${PAD_SOUNDLOG_STAGE:-}" \
               bash "$RIG/run_game.sh" > "$LOG" 2>&1 &
    GAMEPG=$!
    # PAD-1225: a game setting that switches a mech off for good (batman's
    # TURNTABLE MOTOR DISABLED) is set back Off - the emulator's mechs cannot
    # break, and with it On the turntable never left the TV. It says so in the
    # game log; PAD_MECHGUARD=0 leaves the settings alone.
    # PAD-1487: PAD_LAUNCH_HOLD=1 (the Emulate tab's "Hold the ball in the
    # shooter lane") also holds TIMED PLUNGER at Off; the machine's own value
    # waits in PAD_ADJ_KEEP beside its NVRAM for the next run without it.
    PAD_GAME="$GAME" PAD_LAUNCH_HOLD="${PAD_LAUNCH_HOLD:-0}" PAD_ADJ_KEEP="$ROOT/data/padkeep-$GAME.json" \
        python3 "$RIG/mechguard.py" "$GAMEPG" >> "$LOG" 2>&1 < /dev/null &
    if [ -n "${PAD_PIVOT:-}" ] && { [ -z "$GAMEOUTTAIL" ] || ! kill -0 "$GAMEOUTTAIL" 2>/dev/null; }; then
        # -F retries until the guest creates the file a few seconds into the boot.
        # Direct (not a subshell) so $! is the tail itself and teardown's kill hits
        # it - a wrapping subshell would leave the tail holding the file forever.
        tail -F "$ROOT/dump/game.out" >> "$LOG" 2>/dev/null &
        GAMEOUTTAIL=$!
    fi
    # PAD-2281: beside the guest, start from the saved boot if this one would
    # be the same (a cold start only: Restart game has asked already), or save
    # this boot when it reaches attract.
    if [ -n "$WARM" ]; then
        if [ "${BOOT_KIND:-start}" = restart ]; then warm keep "$GAMEPG" boot & else warm keep "$GAMEPG" cold & fi
        echo $! > "$PAD_LOGDIR/padwarm.pid"      # PAD-2289: tryit.sh startmode waits for it
    fi
}
# PAD-2281: START FROM THE BOOT SAVED LAST TIME (warmstart.py). On a run with
# your edits that can be checkpointed; PAD_WARM=0 turns it off. Not with the
# boot selector: which game boots is chosen after this.
WARM=""
if [ -n "${PAD_OVERRIDE_DIR:-}" ] && [ -n "${PAD_PIVOT:-}" ] && ! [ "${PAD_SELECT:-}" = 1 ] \
        && [ "${PAD_WARM:-1}" != 0 ]; then
    WARM=1
fi
warm() { PAD_GAME="$GAME" PAD_HOME="$PAD_HOME" PAD_WARM_WATCH=$$ python3 "$S/warmstart.py" "$@" 2>> "$PAD_LOGDIR/padwarm.log"; }
[ -n "$WARM" ] && warm open
launch_game

# The virtual playfield: clickable switches, inserts lit from the wire.
#
# It has to run on WINDOWS - this WSL has no Python GUI toolkit at all (no
# tkinter, no gi/Gtk, no Qt) and installing one needs a sudo the rig does not
# have - but WSL can launch a Windows program through interop, so it still comes
# up by itself rather than being one more thing to remember. PAD_PLAYFIELD=0
# turns it off; set PAD_PF_PYTHON if python.exe is somewhere unusual.
#
# LAUNCH IT DIRECTLY, IN ITS OWN SESSION, AND DO NOT WAIT FOR IT. Every word of
# that is load-bearing and the first version got two of them wrong:
#
#   * NOT `cmd.exe /c start`. That combination HUNG FOREVER against pythonw.exe
#     and took the rest of this script with it - no autoattract, no wall-clock
#     backstop, and no teardown when the window closed, so a run could only be
#     stopped by hand. `start` returns promptly for a CONSOLE program because a
#     new console is allocated and the child inherits none of our handles;
#     pythonw.exe is a GUI-subsystem binary, gets no console, inherits the
#     interop pipe instead, and /init then waits for the pipe to close - which
#     it cannot until the playfield window is closed. Four leaked watch.sh trees
#     were sitting on that line before anyone noticed, because the symptom is a
#     script that looks like it is still starting up.
#   * pythonw.exe rather than python.exe, still: a GUI-subsystem interpreter is
#     what keeps a black console window from sitting beside the playfield. That
#     is the same property that broke `start`, so the two fixes are one choice.
#   * setsid, so the window is not in this script's process group and teardown's
#     group kills leave it alone. It talks to the rig only through dump/padled
#     (read) and swpoke.py (clicks), so it survives the game restarting under it.
#   * </dev/null and &, so nothing can block here again.
#
# PAD-484: THE TABLES ARE BUILT ON EVERY RUN; ONLY THE WINDOW IS PAD_PLAYFIELD'S.
# This whole block used to sit under PAD_PLAYFIELD, and a hidden run (every
# rigbatch sweep job) sets PAD_PLAYFIELD=0 - so a sweep never ran mktables, and
# the switch list a rig slot had cached for a TITLE stayed whichever build last
# ran there with a window. The jurassic_park_le refusal below (another build's
# list is re-derived from this run's own dump) never ran either. Iron Maiden LE
# 1.18 on a slot that had last shown an older build: every id one off, so
# autoattract's Service Back was Headphone Detect, the check's Start was
# Tournament Start, padglhost's coin-door latch held the wrong switch ("48V
# DISABLED / CLOSE COIN DOOR"), and "no game started after three tries". The
# device table was another build's too (no eject coil, so no ball feeder).
# Everything here but the window reads these files (plunge.py, swpoke.py,
# ballfeed.py, gamecheck.sh, padglhost's binds), so they are built whatever
# is shown.
# PAD-882: AND A VISIBLE RUN WITH NO PLAYFIELD WINDOW IS ONE TOO. The gate was
# "a window, or a hidden run", which left out exactly a Visual Pinball run
# (the game's screen on the desktop, the table as the playfield): a title
# never run any other way got no switch list, the controller matched none of
# the game's flipper rules (Jim-Beam: Start and the plunger worked, no flipper
# ever moved on Jaws or Black Knight) and found no service button. Every run.
if :; then
    # THE TABLES ARE BUILT FROM THE TITLE, HERE, RATHER THAN COMMITTED. See
    # mktables.py. Three of the four need nothing but the game binary, so the
    # window can open with artwork, inserts and coils on a title's very first
    # run; the switch list only exists once the game has published its own
    # table a few seconds in, so wait a bounded while for it. Cached per title
    # afterwards, so every later run of the same title skips all of this.
    #
    # THE GATE THIS REPLACES WAS `[ -d "$S/games/$GAME" ]`, and it is why Jaws
    # opened no window at all: `games/` held two titles with hand-made tables,
    # anything else was skipped, AND NOTHING WAS PRINTED. Whatever happens now,
    # something is said.
    # MEASURED, not guessed: the shim publishes the switch table about a MINUTE
    # into a run, not 25 s. A 25 s budget got it on one pass of four titles and
    # missed it on the next pass of two, which is the worst possible shape -
    # it looks like a property of the title. `[swfind] found the switch table`
    # in the run log is the moment being waited for.
    PF_WAIT=${PAD_PF_WAIT:-120}
    TBL_OUT=$(mktemp "${TMPDIR:-/tmp}/padtables.XXXXXX")
    echo "[watch] playfield tables for $GAME:"

    # PASS ONE: everything that needs no run at all - the artwork, the device
    # positions, the insert map. Fast, and cached after the first time.
    # PAD-551: --game and --dir name THIS run's title and where its files are.
    # dump/title still describes the previous run here, so without them a card
    # run of a title that was not the last one on this rig found no binary and
    # kept a device table from an older reader for good.
    MKT_ARGS=(--game "$GAME")
    [ -f "$GAME_ELF" ] && MKT_ARGS+=(--dir "${GAME_ELF%/*}")
    python3 "$RIG/mktables.py" "${MKT_ARGS[@]}" > "$TBL_OUT" 2>&1
    grep -v '^drawable=' "$TBL_OUT" | sed 's/^/[watch]   /'

    # ★ ITEM 49: PASS ONE JUST RAN AS ROOT ON A PIVOT RUN, AND PASS TWO RUNS
    # AS $PAD_USER - hand the tables tree over IN BETWEEN, or pass two cannot
    # write switch_list.txt into the per-title directory pass one created.
    # That exact deadlock is why james_bond_60th's first run never got its
    # switch table: mktables died on an uncaught PermissionError in
    # padtables.log, which nothing shows, and the dir stayed root-owned so
    # EVERY later run failed the same way (a poisoned cache, not a transient
    # miss - david could not even build it by hand without root). Recursive,
    # deliberately: it also heals any title dir an older run already
    # poisoned. Same drop-dance as $ROOT/dump and the log files above.
    # $TABLES, not a hardcoded path: every writer resolves the tree through
    # padpath's PAD_TABLES, so a machine that overrides it must have the
    # override healed, not the default nobody is using.
    if [ "$DROP" = 1 ]; then
        chown -R "$PAD_USER" "$TABLES" 2>/dev/null
    fi

    # PASS TWO IS WHERE THE WAIT GOES, AND WHETHER IT BLOCKS DEPENDS ON WHETHER
    # THERE IS ANYTHING TO LOOK AT MEANWHILE. Blocking always would delay the
    # window by a minute on every first run of a title; never blocking would
    # open an empty window for a title that has no artwork and no device table,
    # which is exactly what Led Zeppelin and Elvira are.
    if [ "${PAD_SELECT:-}" = 1 ]; then
        # ★ ITEM 90: HELD BACK until the boot selector has chosen, the same
        # shape as autoattract below. --wait is measured from mktables' own
        # start, and a menu phase longer than PF_WAIT ate the whole budget on
        # a title whose switch table is not cached yet. The wrapper waits for
        # dump/selecting to go (its age, bounded like everything else here),
        # then BECOMES mktables.py - exec, so $! is what teardown kills and the
        # 'mktables[.]py' patterns in alive.sh/killgame.sh see it throughout
        # (the wrapper's own command line carries the name). In the
        # background whether or not there is a drawing: a foreground wait
        # here would block this script through the menu phase, and the wait
        # loop further down is what tracks the selector.
        echo "[watch]   the switch table follows in the background, once the boot selector has chosen"
        setsid_as_user bash -c 'f=$1; b=$2; shift 2
            while [ -f "$f" ] && { [ "$b" = 0 ] || [ $(( $(date +%s) - $(stat -c %Y "$f" 2>/dev/null || echo 0) )) -lt "$b" ]; }; do
                sleep 1
            done
            exec python3 "$@"' _ "$ROOT/dump/selecting" "$SEL_WAIT" \
            "$RIG/mktables.py" "${MKT_ARGS[@]}" --log "$LOG" --wait "$PF_WAIT" > "$PAD_LOGDIR/padtables.log" 2>&1 &
        TBLPG=$!
    elif [ "${PAD_PLAYFIELD:-1}" = 0 ] || grep -q '^drawable=yes' "$TBL_OUT"; then
        # no window (a hidden run) has nothing to wait for, whatever it can draw
        if [ "${PAD_PLAYFIELD:-1}" = 0 ]; then
            echo "[watch]   no playfield window; the switch table follows in the background"
        else
            echo "[watch]   opening now; the switch table follows in the background"
        fi
        setsid_as_user python3 "$RIG/mktables.py" "${MKT_ARGS[@]}" --log "$LOG" --wait "$PF_WAIT" \
            > "$PAD_LOGDIR/padtables.log" 2>&1 &
        TBLPG=$!
    else
        echo "[watch]   nothing to draw yet - waiting for the game's own switch list"
        # as_user (item 49): on a pivot run this used to run as ROOT and
        # re-create switch_list.txt root-owned INSIDE the tree the chown
        # above just healed - the Led Zeppelin / Elvira shape re-poisoning
        # the cache one branch below the cure. Foreground and piped, so
        # as_user (plain runuser) rather than setsid_as_user: the output is
        # the [watch] pane's, and teardown has nothing to kill here.
        as_user python3 "$RIG/mktables.py" "${MKT_ARGS[@]}" --log "$LOG" --wait "$PF_WAIT" 2>&1 \
            | grep -v '^drawable=' | sed 's/^/[watch]   /'
    fi
    rm -f "$TBL_OUT"
fi
if [ "${PAD_PLAYFIELD:-1}" != 0 ]; then
    # TWO WAYS TO OPEN ONE WINDOW, AND WHICH ONE IS RIGHT IS A PROPERTY OF THE
    # MACHINE, NOT A PREFERENCE.
    #
    # On a Linux desktop the playfield is an ordinary local Tk process talking
    # to the same X server as the game, and that is all it should ever have
    # been. The elaborate path below it exists because THIS WSL HAS NO TK AT
    # ALL - no tkinter, no gi/Gtk, no Qt - and installing one needs a sudo the
    # rig does not have. Under WSL the window therefore runs as a WINDOWS
    # process reached through interop, which is why it needs a translated path,
    # WSLENV to carry anything at all, and pythonw.exe rather than python.exe.
    # Whether the playfield shows its Save/Load state controls. The app's
    # Emulate tab owns the user-facing toggle: toggle ON boots PAD_PIVOT=1
    # (the only checkpointable shape), so "pivot boot" IS the enable signal
    # and a hand-run PAD_PIVOT session keeps its buttons with no extra flag.
    # It rides the COMMAND LINE because the Windows-side window only sees
    # WSLENV-listed variables, and an argv is one less thing to keep in step.
    #
    # ...AND WHAT THE RUN TURNED OUT TO BE BEATS WHAT IT WAS ASKED TO BE. The
    # gate above withdraws a pivot this machine cannot do, but run_game.sh can
    # still be refused by the kernel at the pivot itself - and it now answers
    # that by booting the ordinary way rather than by dying. That run is up,
    # correct and NOT checkpointable, and this line is written after the guest
    # has started, so the log already says so if it happened. Buttons that can
    # only fail are the thing this flag exists to prevent; asking the log costs
    # one grep and covers the case no pre-flight can.
    PF_STATES=""
    if [ "${PAD_SAVESTATES:-${PAD_PIVOT:-0}}" = 1 ] &&
       ! grep -q '^\[run\] pivot_root failed' "$LOG" 2>/dev/null; then
        PF_STATES="--savestates"
    fi
    if [ "$IS_WSL" = 0 ]; then
        PF_PY=${PAD_PF_PYTHON:-python3}
        # THE WINDOW IS A WEB PAGE (2026-09-23): playfield.py needs nothing
        # but python3 itself, and pfweb.py picks how to show it - GTK WebKit
        # (the macOS container installs it; most Linux desktops have it),
        # else a Chromium-family browser's app window, else a browser tab.
        # So the only thing to check here is that python3 runs at all.
        if "$PF_PY" -c 'import json' >/dev/null 2>&1; then
            : > "$PFLOG" 2>/dev/null
            setsid_as_user "$PF_PY" "$RIG/playfield.py" "$GAME" $PF_STATES $PF_SLOTARG </dev/null >>"$PFLOG" 2>&1 &
            PF_LAUNCHED=1
            echo "[watch] virtual playfield window opening (PAD_PLAYFIELD=0 to skip)"
        else
            echo "[watch] $PF_PY does not run, so no playfield window." >&2
            echo "[watch]   set PAD_PF_PYTHON to a working python3" >&2
        fi
    else
        # ★ PAD-99: CHOSEN, NOT WHATEVER PATH HANDS OVER.
        #
        # This line used to be `PF_PY=${PAD_PF_PYTHON:-pythonw.exe}` and the
        # launch below asked PATH for it. With interop on, PATH here carries
        # WINDOWS' PATH, so `pythonw.exe` is whichever Python the user happened
        # to install - and dragonrr's was a python.org 3.13 with no Pillow, so
        # playfield.py died on its first artwork import. Game window, sound and
        # switches all fine; no playfield, and no reason visible anywhere he
        # was looking. PAD's own bundled Python has tkinter AND Pillow (it is
        # what the app draws itself with), it has been handed to this rig as
        # PAD_WINPYTHON since PAD-95, and running playfield.py with it by hand
        # opened the window first try. Nothing was missing but the CHOICE.
        #
        # pad_win_pf_python asks the same candidate list the sound path asks
        # (ours first, then the `py` launcher's, then PATH) and probes each one
        # for the two imports the window is drawn with. PAD_PF_PYTHON still
        # wins outright: an explicit answer is not something to second-guess.
        PF_PY=${PAD_PF_PYTHON:-$(pad_win_pf_python)}
        PF_BEST=1
        if [ -z "$PF_PY" ]; then
            # NOTHING HERE CAN DRAW IT - so launch the best there is anyway and
            # let it say why. The traceback lands in $PFLOG and the check after
            # the guest comes up prints it, which names the missing package to
            # the person who can install it. Silence is what this ticket was.
            PF_PY=$(pad_win_pf_python_any)
            PF_BEST=0
        fi
        # The rig's own path, as Windows sees it. `wslpath -w` is asked rather
        # than the answer being written down: the literal here named one user's
        # checkout on one machine's C: drive.
        PF_WIN=$(pad_win "$RIG/playfield.py")
        # The title goes on the COMMAND LINE, not in the environment: this is a
        # Windows process started through interop and only variables named in
        # WSLENV cross that boundary, which is one more thing to keep in step.
        #
        # PAD_ROOT and PAD_TABLES DO cross, through pad_export_win, and they
        # must: the playfield window is a Windows process that has to open files
        # inside WSL, and `/p` makes WSL translate each value into its
        # `\\wsl.localhost` form on the way. Without it the window has to shell
        # out to `wslpath` to work out where it is reading from - which it can,
        # but paying ~200 ms per question for something this side already knows
        # is silly.
        pad_export_win
        # PAD_PF_LOG reaches the playfield ONLY through WSLENV, same mechanism.
        # The measurement that produced the 30 fps number had to bypass watch.sh
        # entirely for want of this line.
        [ -n "${PAD_PF_LOG:-}" ] && \
            export WSLENV="${WSLENV:+$WSLENV:}PAD_PF_LOG/p"
        # The two fade knobs cross the same way (no /p - they are numbers, not
        # paths). Without these lines "tunes live with no rebuild" was only
        # true for a window started by hand on the Windows side.
        [ -n "${PAD_PF_FADE_UNIT_MS:-}" ] && \
            export WSLENV="${WSLENV:+$WSLENV:}PAD_PF_FADE_UNIT_MS"
        [ -n "${PAD_PF_FADE_MS:-}" ] && \
            export WSLENV="${WSLENV:+$WSLENV:}PAD_PF_FADE_MS"
        # PAD-204: the Emulate tab's volume / Mute file, so the window's status
        # bar moves the same knob. The app hands it over as a WINDOWS path
        # already, so no /p - the same crossing playaudio.sh makes for the
        # audio player.
        [ -n "${PAD_AUDIO_CTL:-}" ] && \
            export WSLENV="${WSLENV:+$WSLENV:}PAD_AUDIO_CTL"
        if [ -n "$PF_PY" ] && command -v "$PF_PY" >/dev/null 2>&1; then
            if [ "$PF_BEST" = 0 ]; then
                echo "[watch] no Windows Python on this PC has pywebview and"
                echo "[watch]   Pillow (PAD's own does), so the playfield opens"
                echo "[watch]   with $PF_PY as an Edge app window instead; if"
                echo "[watch]   no window appears, the reason is below."
            fi
            # TRUNCATE, then append: one run's log, not every run's. The window
            # is a Windows process here and its traceback would otherwise go
            # nowhere at all - pythonw.exe has no console to print one to.
            : > "$PFLOG" 2>/dev/null
            setsid_as_user "$PF_PY" "$PF_WIN" "$GAME" $PF_STATES $PF_SLOTARG </dev/null >>"$PFLOG" 2>&1 &
            PF_LAUNCHED=1
            # NAMED, not just announced (PAD-99). Which interpreter opened the
            # window is the fact that settles "I have no playfield" in one
            # paste, and the run said nothing about it for as long as the
            # answer was whatever PATH held.
            echo "[watch] virtual playfield window opening with $PF_PY"
            echo "[watch]   (PAD_PLAYFIELD=0 to skip)"
        else
            # ---- ASK THE APP TO OPEN IT, because it is a Windows process too.
            #
            # THE FAULT: a user's WSL has interop switched off (/etc/wsl.conf,
            # [interop] enabled=false), so this distro cannot execute a Windows
            # binary at all - and the playfield window is a Windows binary,
            # because this WSL has no Tk. His window could never open itself,
            # and all the rig could do was print a command for him to type
            # before every single run.
            #
            # THE ASYMMETRY THAT MAKES THIS WORK, and it is the whole point:
            # interop is LINUX -> WINDOWS. Windows -> Linux (`wsl.exe`) is
            # unaffected, so everything the window does once it is up - reading
            # dump/padled, running swpoke.py, asking wslpath - still works. It
            # is only the LAUNCH that cannot cross, and PAD is already standing
            # on the other side: it is a Windows process, running a Python that
            # has tkinter (it is drawing its own window with it). So the run
            # asks, and the app spawns it. Same for a machine whose interop is
            # fine but has no pythonw.exe on PATH - the branch is the same and
            # so is the answer.
            #
            # THE PATHS GO WITH IT, ALREADY TRANSLATED. The window needs the
            # rootfs and the tables directory in Windows form; WSLENV's `/p`
            # normally does that during the interop exec, which is precisely
            # the step not happening here. wslpath is an ordinary Linux binary
            # in the distro, so it answers with interop off.
            PF_WINLAUNCH=1
            echo "PAD_PLAYFIELD_WINDOWS_LAUNCH game=$GAME" \
                 "savestates=$([ -n "$PF_STATES" ] && echo 1 || echo 0)" \
                 "root=$(pad_win "$ROOT" 2>/dev/null)" \
                 "tables=$(pad_win "$TABLES" 2>/dev/null)" \
                 "slot=$PAD_SLOT"
            echo "[watch] this WSL cannot start a Windows program (interop is"
            echo "[watch]   off, or there is no Windows Python it can reach),"
            echo "[watch]   so PAD has been asked to open the playfield"
            echo "[watch]   window instead."
            echo "[watch]   Running watch.sh by hand? Open it yourself with:"
            echo "[watch]   pythonw tools\\spike2_emu\\playfield.py $GAME"
        fi
    fi
fi

# NO Windows-side window mover. padwinpos.py briefly restored positions with
# SetWindowPos and it made both windows UNDRAGGABLE: a programmatic move on a
# WSLg RAIL window happens behind the compositor's back, the X side and the
# Windows side then disagree about where the window is, and RAIL reasserts the
# stale position against every user drag. The script survives as a position
# RECORDER for diagnosis only. The restore fix has to move the window through
# X so the compositor owns it - see REMAINING item 5 in the handoff.

# Wait for the guest to actually EXIST before treating its absence as "it
# exited". run_game.sh has to set up a pty, a user/mount/PID namespace and a
# chroot before it execs the game, so qemu is not visible for a second or two -
# and polling immediately made the first version of this script declare "the
# game exited" 0.25 s in and kill a perfectly healthy run.
#
# ★ ITEM 90 - A HUMAN CHOOSING IS NOT A GAME THAT NEVER STARTED. On a
# PAD_SELECT run the selector is up first, for as long as the countdown
# lets the player think, and only then does run_game.sh exec the game. So
# the wait rides the dump/selecting flag: through the menu while
# run_game.sh's process is alive, until comm=game exists (the selector's
# comm is codeselect on both launch paths), for as long as the selector
# LIVES - sel_flag_stale() refreshes the flag while `pgrep -x codeselect`
# finds it, and gives up only once it has been gone SEL_GAP s with no game
# (or, before it ever appeared, after SEL_WAIT s; 0 = for ever). A player
# who keeps pressing keys keeps the countdown, and this wait, going.
# Under WSL's binfmt the selector itself satisfies pad_guest_up, so the
# 60 s loop below would break out early anyway; this block is what makes
# the macOS container (no arm-binfmt on the command line) behave the same,
# and what puts the selector's progress in this log. The loop below is
# untouched: once the flag is down it finds the game immediately.
if [ "${PAD_SELECT:-}" = 1 ]; then
    # The COUNTDOWN is not named here: it is the card's own `timeout=` unless
    # PAD_SELECT_TIMEOUT overrides it, and only run_game.sh has read the card
    # by now (its "[select] menu up: ... auto-boot in N s" lands in this same
    # log a moment later). $SEL_TO is this script's WAIT bound, which is a
    # different number and used to be printed as if it were the countdown.
    echo "[watch] boot selector: waiting for the choice (LEFT/RIGHT flipper" \
         "= arrows move, START = 1 or ACTION = Space boots)"
    while [ -f "$ROOT/dump/selecting" ]; do
        if [ -n "$(pad_pids -x game)" ]; then
            rm -f "$ROOT/dump/selecting"
            echo "[watch] boot selector: done; the game is starting"
            break
        fi
        if ! kill -0 "$GAMEPG" 2>/dev/null; then
            rm -f "$ROOT/dump/selecting"
            echo "[watch] boot selector: run_game.sh ended before the game started" >&2
            break
        fi
        if ! [ -n "$(pad_pids -x padglhost)" ]; then
            echo "[watch] the renderer died while the boot selector was up:" >&2
            tail -20 "$HOSTLOG" >&2
            exit 1
        fi
        if sel_flag_stale; then
            if [ -n "$SEL_SEEN" ]; then
                echo "[watch] boot selector: gone $SEL_GAP s and no game in its place; not waiting any longer" >&2
            else
                echo "[watch] boot selector: not up after $SEL_WAIT s; not waiting any longer" >&2
            fi
            break
        fi
        sleep 0.25
    done
fi
echo "[watch] waiting for the game to start..."
# 3 minutes: a loaded PC (load 20, PAD-1803) or a big card read from its raw image took more than the minute this
# used to give, and the run was called dead with the game still booting.
for i in $(seq 1 720); do
    pad_guest_up && break
    if ! [ -n "$(pad_pids -x padglhost)" ]; then
        echo "[watch] the renderer died while the game was starting:" >&2
        tail -20 "$HOSTLOG" >&2
        exit 1
    fi
    sleep 0.25
done
if ! pad_guest_up; then
    echo "[watch] the game never started. Last lines of its log:" >&2
    tail -20 "$LOG" >&2
    exit 1
fi

# THE CARD'S OWN MODES, SAID WHERE THE USER READS. run_game.sh asks the card whether it
# carries modes of our own and puts them in the guest (modes/cardmodes.sh); what it found
# is a "[modes] ..." line in $LOG, written in the run's first second - long before the
# event feed below starts listening (it tails from the END of $LOG, on purpose), so that
# feed can never carry it. This script's stdout is what the Emulate tab shows, so the
# lines are repeated here, once, now that the guest exists and they are certainly there.
# A card without modes wrote none, and this prints nothing.
grep -a '^\[modes\] ' "$LOG" 2>/dev/null

# DID THE PLAYFIELD WINDOW STAY UP? Asked HERE, and it is the whole of the
# answer to "starting Bond Pro was missing the keys window and playfield"
# (2026-08-11) - a report that arrived with a full run log in which not one
# line was about the playfield, because there was nothing anywhere to write
# one. The launch above is `... &` with both streams thrown away, so a window
# that died on its first line and a window the user closed looked identical,
# and the key list lives in that window since item 39 retired the Controls
# one: no window, no keys, no explanation.
#
# HERE, rather than at the launch, for two reasons. The guest is up, so the
# seconds this took are seconds the window had to fail in; and it costs no
# sleep of its own, which the launch site could not have avoided.
#
# NOT when PAD opened the window (PF_WINLAUNCH): that one has no WSL-side
# process to find and the app reports its own failures - the same asymmetry
# teardown documents at length. NOT when nothing was launched either.
#
# ...AND ASKED AGAIN UNTIL THE WINDOW SAYS IT IS UP (PAD-629). The guest is up
# a second or so after the launch on a fast PC, and a Windows window through
# interop is not even running its first line by then: its WSL-side stub
# answers pf_up, so a window that quit three seconds later - a traceback, or
# a "window already exists" exit - passed this check and the run log said
# nothing at all ("missing playfield", restart WSL, Reset windows, still
# missing). pfweb prints "pfweb: window up" once the window system has it;
# until that line or the process's end, a watcher keeps asking, and says
# which it was. Quiet when the run itself is ending: teardown closes it.
pf_said_why() {
    echo "[watch] the playfield window is not running - it started and stopped."
    if [ -s "$PFLOG" ]; then
        echo "[watch]   what it said (full log: $PFLOG):"
        tail -8 "$PFLOG" | sed 's/^/[watch]   /'
    else
        # An empty log is itself the finding: the interpreter never got as far
        # as running the script, so the fault is the LAUNCH, not the window.
        echo "[watch]   ...and wrote nothing, so $PF_PY never ran it. Open it"
        echo "[watch]   by hand to see why: $PF_PY <rig>/playfield.py $GAME"
    fi
    echo "[watch]   the game itself is unaffected."
}
PFWATCHPID=""
if [ "${PF_LAUNCHED:-0}" = 1 ]; then
    if ! pf_up; then
        pf_said_why
    else
        (
            _i=0; _n=$(( ${PAD_PF_WAIT:-60} * 2 ))
            while [ "$_i" -lt "$_n" ]; do
                if grep -aq '^pfweb: window up' "$PFLOG" 2>/dev/null; then
                    # PAD-924: up, but on a lower rung than its own window
                    # (pywebview's .NET would not load) - say which and why
                    grep -a '^pfweb: fell back' "$PFLOG" | head -3 |
                        sed 's/^pfweb: /[watch] playfield window /'
                    exit 0
                fi
                pf_up || break
                sleep 0.5
                _i=$((_i + 1))
            done
            pad_guest_up || exit 0
            if pf_up; then
                echo "[watch] the playfield window has not come up after $((_i / 2)) s."
                [ -s "$PFLOG" ] && tail -8 "$PFLOG" | sed 's/^/[watch]   /'
            else
                pf_said_why
            fi
        ) &
        PFWATCHPID=$!
    fi
fi

# Carry the game from Tech Alerts to attract mode without a human. It is a
# separate script and a separate process because it spends most of its life
# asleep waiting on the boot, and this loop must stay responsive to the window
# closing. It exits by itself when the game gets there, or when the game dies.
# The launch is a function because Restart game (PAD-738) boots the game again
# in this session, and a fresh boot meets Tech Alerts again just as this one.
launch_autoattract() {
    if [ "${PAD_SELECT:-}" = 1 ]; then
        # ★ ITEM 90: HELD BACK until the boot selector has chosen. autoattract
        # reads "the bus has gone quiet" as "the game is ready" and presses
        # Service Back - and while the menu is up the log IS quiet, so it
        # would spend its five presses on a menu that ignores them and have
        # none left for the Tech Alerts screen they exist for. The wrapper
        # waits for dump/selecting to go (by the flag's AGE - this script
        # refreshes it while the selector lives, so a long read of the menu
        # does not run the bound out; SEL_WAIT is the backstop for a flag
        # nobody is refreshing, 0 = for ever), then BECOMES autoattract.sh -
        # exec, so $! is the process teardown kills and alive.sh's
        # `autoattract\.sh` pattern sees it throughout (the wrapper's own
        # command line carries the name).
        setsid_as_seer bash -c 'f=$1; b=$2; shift 2
            while [ -f "$f" ] && { [ "$b" = 0 ] || [ $(( $(date +%s) - $(stat -c %Y "$f" 2>/dev/null || echo 0) )) -lt "$b" ]; }; do
                sleep 1
            done
            exec bash "$@"' _ "$ROOT/dump/selecting" "$SEL_WAIT" \
            "$S/autoattract.sh" "$LOG" > "$PAD_LOGDIR/padauto.log" 2>&1 &
    else
        setsid_as_seer bash "$S/autoattract.sh" "$LOG" > "$PAD_LOGDIR/padauto.log" 2>&1 &
    fi
    AUTOPG=$!
}
if [ "${PAD_AUTO_ATTRACT:-1}" != 0 ]; then
    launch_autoattract
    if [ "${PAD_SELECT:-}" = 1 ]; then
        echo "[watch] auto-advance on, held back until the boot selector has"
        echo "[watch] chosen; then it presses Service Back past Tech Alerts."
    else
        echo "[watch] auto-advance on: it will press Service Back until the game"
        echo "[watch] leaves Tech Alerts (PAD_AUTO_ATTRACT=0 to do it yourself)."
    fi
    # PAD-173: said here too, because the lines above are what the app's log
    # pane shows and the helper's own stand-down goes only to padauto.log.
    if pad_mains_lock; then
        echo "[watch] ...except on this run: a US machine on 50 Hz mains. The game"
        echo "[watch] refuses to run (THIS MACHINE WILL NOT OPERATE IN THIS COUNTRY),"
        echo "[watch] that is the screen this run was set to show, and nothing will"
        echo "[watch] press past it. Pick 60 Hz mains on the Emulate tab to play."
    fi
else
    # No helper this run, so no verdict from one: status.sh reads this file
    # for auto_result, and the LAST run's "mains lock" (PAD-173) or "past
    # Tech Alerts" would otherwise be reported about this one.
    : > "$PAD_LOGDIR/padauto.log" 2>/dev/null
fi

# THE SWITCH EXERCISER (item 59). The `CHECK SWITCH #n` rows on Tech Alerts are
# the game's own NO-USAGE audit, not a fault in this rig - on a machine nobody
# plays, the trough, the slingshots, the EOS switches and the shooter lane
# genuinely never move. A real machine clears them by being played; this works
# every safe switch once instead. MEASURED on godzilla_pro 2026-08-21: the
# switch-alert provider read `active=37`, an exercise took it to 0 and the glass
# said "No Technician Alerts", and the NEXT BOOT read 37 again - so it belongs
# here, on every boot, rather than being done once by hand.
#
# Backgrounded like autoattract, and for the same reason: it spends its first
# ~15 s asleep waiting on the boot, and this script must stay responsive to the
# window closing. It cannot disturb autoattract - swexercise.sh's header has
# that argument checked against all three of that script's predicates.
#
# ★ OPT-IN as of 2026-08-22, off by default - David: "we no longer need the
# 'clear alerts' function to automatically run every start up." The CHECK
# SWITCH rows are cosmetic (autoattract walks past them regardless), the
# playfield window's own "Clear switch alerts" button covers the case where they
# matter, and the boot-time pass costs every run ~100 tagged edges and a
# 12 s burst of switch pokes that lands mid-play on an attended boot -
# autoattract stands down for an operator, this could not. PAD_SW_EXERCISE=1
# brings the per-boot pass back; its edges carry source letter `x`, so
# `grep -v 'ms [+-][0-9]*x'` removes them from a measurement.
if [ "${PAD_SW_EXERCISE:-0}" = 1 ]; then
    setsid_as_user bash "$S/swexercise.sh" "$LOG" > "$PAD_LOGDIR/padswx.log" 2>&1 &
    echo "[watch] switch exerciser on: it clears the CHECK SWITCH tech alerts"
    echo "[watch] once the game's switch table is up (PAD_SW_EXERCISE=0 off)."
fi

# THE BALL FEEDER (item 21b). The game fires its trough eject coil and waits
# for a trough switch to change; until this existed nothing answered, so a
# ball only ever moved when a human ran plunge.py and multiball could not
# happen at all. It watches dump/padled's coil counter and drives the trough
# and shooter-lane switches, so it is the one helper that moves BALLS rather
# than pressing buttons - PAD_BALL_FEED=0 turns it off and hands that back to
# plunge.py.
#
# ITS OWN LOG, like autoattract's, and NOT $LOG. $LOG is the guest's, this
# script truncates it and three readers grep it (the [sw] and [segv] tails,
# gamestate.sh); item 38's second finding is a stray writer landing inside
# alive.sh's output and eating a label off its first line, which is the same
# class of thing. `[ball]` lines go to ~/padball.log and stay legible.
# A function because Restart game (PAD-738) starts it again: it reads the LED
# block's magic as "the run is up" and the coil counter as counting from this
# boot, and a reboot zeroes the one and starts the other over.
launch_ballfeed() {
    setsid_as_user python3 "$S/ballfeed.py" >> "$PAD_LOGDIR/padball.log" 2>&1 &
    BALLPG=$!
}
if [ "${PAD_BALL_FEED:-1}" != 0 ]; then
    : > "$PAD_LOGDIR/padball.log" 2>/dev/null
    launch_ballfeed
    echo "[watch] ball feed on: the game's own trough eject will be answered"
    echo "[watch] (PAD_BALL_FEED=0 to move balls by hand with plunge.py)."
fi

# ★ GAME SPEED (PAD-484). PAD_SPEED=k runs the game's clock k times the wall's
# once the game is up - a sweep's time goes on the game's own waiting (Tech
# Alerts, ball savers, a 30 s mode), not on the CPU, which a rig in a game uses
# half a core of. The boot stays at 1x: it is the CPU-bound part. padspeed.py
# waits for the first screen, asks the shim through the switch block, and exits;
# its own log says when. `padspeed.py <k>` changes it on a running game.
SPEEDPG=
if [ -n "${PAD_SPEED:-}" ] && [ "$PAD_SPEED" != 1 ]; then
    setsid_as_seer python3 -u "$S/padspeed.py" --when-up "$PAD_SPEED" > "$PAD_LOGDIR/padspeed.log" 2>&1 &
    SPEEDPG=$!
    echo "[watch] game speed: x$PAD_SPEED once the game is up (the boot runs at 1x;"
    echo "[watch] padspeed.py <k> changes it while it runs, padspeed.py 1 is real time)."
fi

# PAD_DOOR_OPEN=1 - boot with the coin door held OPEN, for servicing (item 43).
# This is a convenience, not a rendering fix any more: the video-side door
# gate is GONE (see gstvid.c's tombstone - the service pages pick their DMD
# dot mode on their own in the ASYNC preroll window, and they NEED their
# backdrop video working). Holding the door open from boot just means the
# service buttons are unlocked the moment the game is up. One early swhold is
# not enough: the rest-state writer forces the door shut once at guest start
# and the merge is last-edge-wins, so this loop re-asserts through the boot
# window. Close the door (click the door switch, or swhold.py <door-id> 1)
# when done - the id is PER TITLE (item 73): the wire is always node 0
# bit 23, the id is the title's own table index (godzilla 33, aerosmith 34,
# batman 36, munsters 198), so the loop below re-resolves it from the
# derived list on every pass and falls back to 33 only while no list
# exists yet.
if [ "${PAD_DOOR_OPEN:-0}" = 1 ]; then
    (
        # The gate only trusts an EDGE-established door state (see
        # pad_sw_level), so stamp CLOSED once and then hold OPEN - the 1->0
        # transition is what makes "open" a known fact rather than a fresh
        # block's meaningless zeros. Re-asserted through the boot window
        # because the writers are last-edge-wins and the playfield stamps
        # its own rest state when it comes up. Re-resolved per pass because
        # a first run's list arrives mid-loop, and an edge on a stale id
        # would hold some other switch (item 73).
        first=1
        for _i in $(seq 1 30); do
            if [ -f "$ROOT/dump/padsw" ]; then
                DOOR=33
                if [ -f "$TABLES/$GAME/switch_list.txt" ]; then
                    d=$(awk '!/^#/ && $3 == 0 && $4 == 23 { print $1; exit }' \
                        "$TABLES/$GAME/switch_list.txt")
                    [ -n "$d" ] && DOOR=$d
                fi
                if [ -n "$first" ]; then
                    setsid_as_user python3 "$S/swhold.py" "$DOOR" 1 >/dev/null 2>&1
                    first=
                fi
                setsid_as_user python3 "$S/swhold.py" "$DOOR" 0 >/dev/null 2>&1
            fi
            sleep 2
        done
    ) &
    echo "[watch] coin door held OPEN through boot (PAD_DOOR_OPEN=1):"
    echo "[watch] service buttons unlocked; close the door when done"
    echo "[watch] (swhold.py <id> 1 - the id is the title's node-0-bit-23 row)."
fi

# KEY EVENTS, on THIS script's stdout. The app's Emulate tab drains watch.sh's
# output into its log pane, and a terminal run shows the same thing - so the
# one place worth publishing "what is the run doing" is right here. The
# per-part logs stay complete on disk; this is a filtered live view of the
# handful of lines that mean something: clips starting and ending, the audio
# player coming up, bridge failures, and the game's own errors.
#
# The awk stays deliberately small: Radium repeats one error tens of times a
# second when something is wrong (14,837 identical lines in one run), so
# repeats collapse to the first sighting plus a count every 500th. fflush()
# after every print matters - awk into a pipe is block-buffered, and a "live"
# event feed that arrives four kilobytes at a time is not live.
#
# ★ PAD-186 (David, 2026-09-20: "i don't think we are properly logging switch
# edges in the logs at all"): THE fflush() IS NOT ENOUGH ON MAWK. Ubuntu's
# default awk - and so PAD-Runtime's - is mawk, and mawk block-buffers its
# INPUT from a pipe: it does not look at a line until ~8 KB have arrived, so
# every [sw]/[vid] line below sat in that buffer for minutes and then landed
# in the app's log pane in one burst, wall-clock-stamped minutes after the
# fact (30 s of edges all at 14:55:56, three minutes of them at 14:59:31).
# The shim had written every one of them into game.out instantly; the feed
# was late, not the recording. `-W interactive` is mawk's line-at-a-time mode
# for both reading and writing. gawk (David's older distro, which is why this
# never showed before) has no such problem and swallows -W interactive with a
# 0 exit, so the probe reads the VERSION line rather than trusting the flag.
case "$(awk -W version 2>&1 | head -n 1)" in
    mawk*) AWK="awk -W interactive" ;;
    *)     AWK="awk" ;;
esac
if [ "${PAD_EVENTS:-1}" != 0 ]; then
    # tr -d NULs before awk: loading a save can truncate-EXTEND the guest log
    # (restorestate.sh grows it back to the size criu recorded), and the hole
    # reads as one giant all-NUL "line" - 341,626 NULs in one [event] line on
    # 2026-08-09, which then froze the app's log pane at every startup.
    # stdbuf -oL because tr into a pipe is block-buffered, and a "live" event
    # feed that arrives four kilobytes at a time is not live (same reasoning
    # as the fflush after every print below).
    # PAD-1225: [motor] is where the machine sent its mechs and when they got
    # there (batman's turntable and crane, a jetpack, a building): a Bat Phone
    # report with the turntable facing away had no line that said whether the
    # game ever asked for the turn. The shim spends at most 400 a run.
    # [mechguard] is a mech-off game setting set back Off (mechguard.py).
    # Both are explained HERE, not inside the awk program: the tests hand that
    # program to awk as one argument, and Windows cuts a command line near 8 KB.
    tail -q -n 0 -F "$PAD_LOGDIR/padvid.log" "$PAD_LOGDIR/padaudio.log" \
                    "$PAD_LOGDIR/padglhost.log" "$LOG" 2>/dev/null \
        | stdbuf -oL tr -d '\000' | $AWK '
        /Radium Error/ {
            if (++n[$0] == 1 || n[$0] % 500 == 0)
                { printf "[event] %s (x%d)\n", $0, n[$0]; fflush() }
            next }
        /\[padvid / {
            if ($0 ~ /serving|superseded|did not answer|decode failed|cannot open|guest stopped|ffmpeg ended|unusable/)
                { print "[event] " $0; fflush() }
            next }
        /\[play\]/               { print "[event] " $0; fflush(); next }
        # PAD-1109: the relay to the player - attached, gone, the volume it
        # applies, and every 30 s what it sent and how loud. A Mac run that
        # was silent at 100% had every other counter healthy and nothing here
        # that said whether the sound left the box or reached a player.
        /\[padrelay\]/           { print "[event] " $0; fflush(); next }
        # PAD-456: a report of sound 20 s behind the picture came with no
        # line in the log that could say where it was held. The player now
        # says when it skipped to catch up and when its feed went dead, and
        # the guest says every 30 s how much it wrote and how far ahead.
        /\[padplay\] (queue stayed above|no data for)/ { print "[event] " $0; fflush(); next }
        /\[aud\] ---/            { print "[event] " $0; fflush(); next }
        # PAD-204: every Pause press says what happened to it - a pause that
        # did nothing used to leave no trace in the log the user can send
        /\[pause\]/              { print "[event] " $0; fflush(); next }
        /\[motor\]/              { print "[event] " $0; fflush(); next }
        /\[mechguard\]/          { print "[event] " $0; fflush(); next }
        # THE LINE THAT NAMES A BLACK WINDOW, and it is not ours: Mesa prints
        # it, into the renderer log, when the renderer is running as root and
        # cannot attach to the WSLg X server shared memory. The window opens,
        # every counter in the run reads healthy and no picture ever arrives.
        # It came a whole ticket late once (PAD-63) because nothing carried it
        # here. Collapsed like Radium: the log FILLS with it.
        /Failed to attach to x11 shm/ {
            if (++n[$0] == 1 || n[$0] % 500 == 0)
                { printf "[event] %s (x%d)\n", $0, n[$0]; fflush() }
            next }
        # `window:` joins `window opened` here for the same reason picture:
        # did - it is the renderer answering "where did the window go", and a
        # verdict nobody sees is a verdict that costs a ticket. It carries the
        # remembered position that was refused or ignored, and names the button
        # that clears it.
        # `display` carries the item 44 second-display lifecycle - opened,
        # targeted, closed-and-hidden, render target failed - every one of
        # which starts "[padglhost] display". The review caught these lines
        # missing from this alternation: a user would have seen "picture: d2
        # FIRST" with no second window on the desktop and no line saying why,
        # the exact PAD-63 gap the comments around this filter document.
        # (And no apostrophes in here, as those comments say: this text is
        # INSIDE the single-quoted awk program, and one of them ends it -
        # the first draft of THIS comment broke watch.sh at line 1328.)
        /\[padglhost\] (window opened|window:|video block|ring |UNKNOWN|picture:|display|a ball is waiting)/ \
                                 { print "[event] " $0; fflush(); next }
        # `picture:` IS THE SAME GAP ONE STEP FURTHER IN. The lines above cover
        # a window that never opened; a window that opens and stays BLACK was
        # invisible to this pane in exactly the same way, and it is the harder
        # of the two to reason about from outside (PAD-63, 2026-08-12: 4210
        # rendered frames, 28.4 video uploads/s, and a black window). The
        # picture oracle in the renderer names which half it is - see its
        # header in padglhost.c - and every one of its lines starts with the
        # word, so one pattern carries all four. (No apostrophes in here: this
        # comment is INSIDE the single-quoted awk program, and one of them ends
        # it - which is why the comments around it are written the same way.)
        # ...AND WHEN THERE IS NO WINDOW, WHICH IS THE ONE THAT WAS MISSING.
        # padglhost degrades to headless rather than dying (a broken X server
        # must not end a run that is otherwise fine), so its two explanations -
        # "XOpenDisplay failed ...; staying headless" and "eglCreateWindowSurface
        # failed ...; falling back to headless" - were the only record of a run
        # with no picture, in a log the app never showed. Matched anywhere in
        # the line because both put the word at the END of it.
        /\[padglhost\] .*headless/ { print "[event] " $0; fflush(); next }
        # [select] is the boot selector (item 90): the menu, the keys it saw,
        # the choice and any fallback - run_game.sh prints them into $LOG.
        /\[vid\]|\[card\]|\[select\]/ { print "[event] " $0; fflush(); next }
        # [swpend]/[swlatch] were silently dropped here until 2026-08-13 -
        # run 6 exported PAD_SW_PEND and got a console with zero swpend
        # lines, which read as "instrument dead" until this filter was
        # checked. Forward them like [sw]; they only exist when their env
        # vars are set, so a normal run pays nothing.
        /\[sw\] |\[tap\] |\[cabchg\]|\[swpend\] |\[swlatch\] / { print "[event] " $0; fflush(); next }
        # THE CRASH SIGNATURE needs its own pattern: the shim prints
        # "[segv] pc=..." in LOWER CASE and the /SEGV/ rule below is
        # case-sensitive, so the one line naming where a crash happened was
        # the one line that could not reach the app pane. Item 41 lost two
        # turtles_pro crashes to that gap - the pane showed qemu s bare
        # "uncaught target signal 11" and nothing that said where.
        /\[segv\]/               { print "[event] " $0; fflush(); next }
        # [printf] is the shim REFUSING a printf whose %s argument is not a
        # pointer (sword_of_rage_le, 2026-09-06): the one line that names the
        # format string and the caller of a crash the machine would have
        # taken, and the run goes on without it. Three lines per format.
        /\[printf\]/             { print "[event] " $0; fflush(); next }
        # [align] is the shim doing the kernel s alignment fixup for an
        # unaligned LDRD/STRD/LDM/STM (led_zeppelin_le, item 80). Budgeted at
        # the source - the first eight and every 4096th - so forwarding it is
        # free, and a title that needs it says so on the pane.
        /\[align\]/              { print "[event] " $0; fflush(); next }
        # [validation] names the GAME VALIDATION ERROR the game is raising, by
        # its number and the values Tech Alerts shows (hwshim val_watch,
        # PAD-178). One line per change, and none on a clean run.
        /\[validation\]/         { print "[event] " $0; fflush(); next }
        # [busmaster] is the game asking the CPU board bus master for bus
        # command 0x0d (PAD-603): one early build does, and this emulator
        # cannot answer it. One line a run, and it is why such a run ends.
        /\[busmaster\]/          { print "[event] " $0; fflush(); next }
        # PAD-441: the GL bridge saying a kind of object name came round, or
        # that every name of a kind is in use (and a picture will be wrong).
        # A few lines a session; the graphics-went-to-pieces report would
        # have named itself with these.
        /\[bridge\] .*(names came round|name is in use)/ \
                                 { print "[event] " $0; fflush(); next }
        /SEGV|Segmentation|FATAL/{ print "[event] " $0; fflush(); next }
    ' &
    EVTPG=$!
fi

if [ "$PAD_HIDDEN" = 1 ]; then
    echo "[watch] running HIDDEN. Stop with killgame.sh (PAD_SLOT=$PAD_SLOT)."
    echo "[watch] Pictures: glshot.sh. Switches: swpoke.py / padsw.py."
else
    echo "[watch] running. CLOSE THE WINDOW to stop (or press Ctrl-C here)."
    echo "[watch] CLICK the game window for keyboard play: arrows = flippers,"
    echo "[watch] 5 = coin, 1 = Start, F = launch the ball, Enter/-/= = service."
    echo "[watch] The playfield window lists every key."
fi
[ "$MINS" != 0 ] && echo "[watch] backstop: will stop by itself after $MINS min."

# ★ RESTART GAME REBOOTS THE GUEST, NOT THE SESSION (PAD-738). The Emulate tab's
# and the playfield bar's Restart game (PAD-735) used to be Stop and then Start,
# and Stop is the end of the session: the game window AND the virtual playfield
# closed, the card was prepared again, and both windows came back somewhere
# new. David expected what a machine does when you switch it off and on: the
# screen goes back to the boot. So restartgame.sh (as root) drops a request
# here and this loop does it in place - the shape loadgame.sh's restore already
# proved a session survives (dump/reloading): the guest goes, and a fresh one
# is launched exactly as the start launched it, while the renderer, the
# playfield, the sound player, the ball feeder and every ring they hold open
# stay. What the old guest left in those rings is put back to a fresh run's
# state first, each IN PLACE, because the windows have them mapped:
#   the GL world   - the renderer is handed an EMPTY journal to replay
#                    (glreplay.req), which deletes every texture, buffer and
#                    shader the old guest made. The new guest numbers its GL
#                    names from 1 again, and without the reset it would land on
#                    the old game's objects (and leak them on the GPU).
#   LED/LCD blocks - zeroed: a booting game has every light off, and the shim
#                    stamps its magic again on the first frame. The playfield
#                    reads "readable" as "the run is up", so it stays.
#   the video ring - its host restarted on a zeroed ring: a clip in flight was
#                    being served to a guest that is gone.
#   boot.id        - new, so a later save-state load does not take this
#                    renderer for one that still holds the save's GL world.
# The switch block is NOT reset: the balls are where they are, as on a machine.
# ONE FIELD OF IT IS (PAD-778): paused_ms, the time the OLD game spent frozen.
# hwshim takes it off every clock the game reads (PAD-204), and a new guest's
# shim reads 0 until it maps the block - so a total left from the old game
# stepped the new game's clocks BACKWARDS by every Pause of the session, a few
# seconds into its boot. After 37 s of Pause the restarted Godzilla sat on its
# splash with "48V DISABLED" flashing for ever: timers that never came due.
# A paused game is resumed first (the renderer would otherwise think the NEW
# game is the one it froze), and a sped-up one boots at 1x as every start does.
REBOOT_REQ=$ROOT/dump/reboot.req
rm -f "$REBOOT_REQ"
# PAD-2281: Restart game with edits that a saved boot can take: the edits are
# staged with the old game still up, then that boot is loaded in its place.
warm_restart() {
    [ -n "$WARM" ] || return 1
    bash "$S/overrides.sh" "$PAD_OVERRIDE_DIR" > /dev/null || return 1
    local rc=0
    echo $$ > "$PAD_LOGDIR/padwarm.pid"
    warm restart || rc=1
    rm -f "$PAD_LOGDIR/padwarm.pid"
    [ "$rc" = 0 ] || return 1
    if [ -n "$BALLPG" ]; then
        kill -9 -"$BALLPG" 2>/dev/null
        pad_pkill -9 -f 'ballfeed[.]py'
        launch_ballfeed
    fi
    echo "[watch] Restart game: the game is up"
}
reboot_game() {
    local i
    rm -f "$REBOOT_REQ"
    echo "[watch] Restart game: booting the game again (the game window and"
    echo "[watch]   the playfield stay open)"
    if [ -f "$SW_HOST" ]; then
        python3 - "$S" "$SW_HOST" <<'PY' 2>&1 | sed 's/^/[watch]   /'
import struct, sys, time
sys.path.insert(0, sys.argv[1])
import padsw
m = padsw.open_block(sys.argv[2])
if m is None:
    sys.exit(0)
if struct.unpack_from("<I", m, padsw.OFF_PAUSED)[0]:
    padsw.request_pause(m)
    for _ in range(60):
        if not struct.unpack_from("<I", m, padsw.OFF_PAUSED)[0]:
            break
        time.sleep(0.05)
    print("the game was paused; resumed it first")
if struct.unpack_from("<I", m, padsw.OFF_SPEED_REQ)[0] not in (0, 1000):
    padsw.request_speed(m, 1)
PY
    fi
    [ -n "$AUTOPG" ] && kill -9 -"$AUTOPG" 2>/dev/null
    pad_pkill -9 -f 'autoattract.sh'
    [ -n "${SPEEDPG:-}" ] && kill -9 -"$SPEEDPG" 2>/dev/null
    [ -n "$BALLPG" ] && kill -9 -"$BALLPG" 2>/dev/null
    pad_pkill -9 -f 'ballfeed[.]py'
    # the guest, as killgame.sh stops it: the pid namespace's init FIRST, or a
    # boot selector killed under it is read as a choice and starts a game
    pad_pkill -9 -f "^(setsid )?bash -s $ROOT "
    [ -n "$GAMEPG" ] && kill -9 -"$GAMEPG" 2>/dev/null
    pad_pkill -9 -x game
    pad_pkill -9 -f 'arm-binfmt|qemu-arm'
    pad_pkill -9 -x codeselect
    pad_pkill -9 -f nodebus.py
    for i in $(seq 1 40); do
        pad_guest_up || break
        sleep 0.25
    done
    if pad_guest_up; then
        echo "[watch] Restart game: the game did not stop; it is left running" >&2
        return 1
    fi
    # the GL world, emptied by the renderer itself (see restorestate.sh for the
    # two-phase claim/ok handshake this waits on)
    rm -f "$ROOT/dump/glreplay.ok"
    printf 'PJL1\0\0\0\0\0\0\0\0\0\0\0\0' > "$ROOT/dump/glreplay.bin"
    : > "$ROOT/dump/glreplay.req"
    for i in $(seq 1 100); do
        [ -e "$ROOT/dump/glreplay.req" ] || break
        sleep 0.1
    done
    for i in $(seq 1 100); do
        [ -e "$ROOT/dump/glreplay.ok" ] && break
        [ -e "$ROOT/dump/glreplay.bin" ] || break
        sleep 0.1
    done
    if [ -e "$ROOT/dump/glreplay.ok" ]; then
        echo "[watch]   the renderer let go of the old game's pictures"
    else
        echo "[watch]   NOTE: the renderer did not reset its GL world; the new boot" \
             "may draw over the old game's leftovers" >&2
    fi
    rm -f "$ROOT/dump/glreplay.req" "$ROOT/dump/glreplay.bin" "$ROOT/dump/glreplay.ok"
    dd if=/dev/zero of="$LED_HOST" bs=16384 count=1 conv=notrunc status=none
    dd if=/dev/zero of="$LCD_HOST" bs=4096 count=1 conv=notrunc status=none
    # paused_ms back to a fresh run's 0, now that no guest reads it (PAD-778,
    # the header above). The renderer only ever adds to it, in place.
    if [ -f "$SW_HOST" ]; then
        python3 - "$S" "$SW_HOST" <<'PY' 2>&1 | sed 's/^/[watch]   /'
import struct, sys
sys.path.insert(0, sys.argv[1])
import padsw
m = padsw.open_block(sys.argv[2])
if m is not None and struct.unpack_from("<I", m, padsw.OFF_PAUSED_MS)[0]:
    struct.pack_into("<I", m, padsw.OFF_PAUSED_MS, 0)
    print("the old game's paused time is cleared, so the new one's clock starts clean")
PY
    fi
    if [ -n "$VIDPG" ] && [ -f "$VID_HOST" ]; then
        kill -9 -"$VIDPG" 2>/dev/null
        pad_pkill -9 -f 'padvidhost.py'
        # never truncated: the renderer maps this file (restorestate.sh, the
        # video ring, has the crash that taught it)
        head -c "$(stat -c %s "$VID_HOST")" /dev/zero \
            | dd of="$VID_HOST" bs=4M iflag=fullblock conv=notrunc status=none
        setsid_as_user python3 "$S/padvidhost.py" "$VID_HOST" >> "$PAD_LOGDIR/padvid.log" 2>&1 &
        VIDPG=$!
        for i in $(seq 1 40); do
            [ "$(head -c 4 "$VID_HOST" | od -An -tx1 | tr -d ' ')" != 00000000 ] && break
            sleep 0.05
        done
    fi
    cat /proc/sys/kernel/random/uuid > "$ROOT/dump/boot.id" 2>/dev/null || \
        date +%s%N > "$ROOT/dump/boot.id"
    BOOT_KIND=restart launch_game
    for i in $(seq 1 240); do
        pad_guest_up && break
        [ "${PAD_SELECT:-}" = 1 ] && [ -f "$ROOT/dump/selecting" ] && break
        [ -n "$(pad_pids -x padglhost)" ] || break
        sleep 0.25
    done
    if [ "${PAD_AUTO_ATTRACT:-1}" != 0 ]; then
        launch_autoattract
    fi
    if [ -n "$BALLPG" ]; then
        launch_ballfeed
    fi
    if [ -n "${SPEEDPG:-}" ]; then
        setsid_as_seer python3 -u "$S/padspeed.py" --when-up "$PAD_SPEED" >> "$PAD_LOGDIR/padspeed.log" 2>&1 &
        SPEEDPG=$!
    fi
    echo "[watch] Restart game: the game is booting"
}

# Poll instead of `wait`: we must react to EITHER end dying, and to the wall
# clock, and `wait` on a setsid'd child cannot do that. 0.25 s is responsive
# without costing anything measurable.
END=0
[ "$MINS" != 0 ] && END=$(( $(date +%s) + MINS * 60 ))
while :; do
    # The board's heartbeat, every ~10 s (40 polls): cheap, and fresh enough
    # that a record 2 minutes stale can only be a run that died hard.
    BOARD_BEAT=$((BOARD_BEAT + 1))
    if [ "$BOARD_BEAT" -ge 40 ]; then
        BOARD_BEAT=0
        # rewritten when the game's speed changed (padspeed.py took it up), touched otherwise
        if [ -f "$BOARD_RUN" ] && [ "${BOARD_SPEED:-1}" = "$(s=$(pad_board_speed); echo "${s:-1}")" ]; then
            touch "$BOARD_RUN" 2>/dev/null
        else
            pad_board_run
        fi
    fi
    if ! [ -n "$(pad_pids -x padglhost)" ]; then
        # NOT "(window closed)" FOR EVERY WAY THE RENDERER CAN GO. This line
        # used to assert that, unconditionally, on nothing but "the process is
        # not there anymore" - so a renderer that DIED read in the log as a
        # human closing a window, and PAD-63's black-window report arrived with
        # exactly that sentence on the end of it, which is the one thing that
        # had to be established before anything else could be. padglhost says
        # why it is stopping ("window closed; stopping" / "window destroyed;
        # stopping"); when it said neither, say THAT and show its last words,
        # rather than putting it on the user.
        if grep -q 'window \(closed\|destroyed\); stopping' "$HOSTLOG" 2>/dev/null; then
            echo "[watch] renderer exited (window closed)."
        else
            echo "[watch] THE RENDERER STOPPED ON ITS OWN - it did not report" \
                 "a closed window, so this was not you closing it." >&2
            echo "[watch]   its last lines ($HOSTLOG):" >&2
            tail -3 "$HOSTLOG" 2>/dev/null | sed 's/^/[watch]   /' >&2
        fi
        break
    fi
    # A SAVE-STATE RELOAD IS NOT THE GAME EXITING (item 13). loadgame.sh kills
    # the guest and restores another one in its place, so for a second or two
    # there is no guest - and this loop used to call that "the game exited" and
    # tear the whole session down, taking the window with it. loadgame.sh raises
    # this flag before it kills and drops it when the restore is done, so the
    # session rides through. Bounded: if a reload wedges, the flag goes stale
    # and the loop stops waiting rather than hanging a dead session forever.
    if [ -f "$ROOT/dump/reloading" ]; then
        if [ "$(( $(date +%s) - $(stat -c %Y "$ROOT/dump/reloading" 2>/dev/null || echo 0) ))" -lt 120 ]; then
            sleep 0.25
            continue
        fi
        echo "[watch] a save-state reload has been in progress for 2 min; giving up on it."
        rm -f "$ROOT/dump/reloading"
    fi
    # PAD-738: Restart game, asked by restartgame.sh. The request is taken
    # (removed) first, which is that script's answer that a session has it.
    if [ -f "$REBOOT_REQ" ]; then
        rm -f "$REBOOT_REQ"
        warm_restart || reboot_game
        continue
    fi
    # A DEAD GUEST THAT IS STILL A PROCESS (led_zeppelin_le, item 80,
    # 2026-09-01). Under PAD_PIVOT the guest is pid 1 of its own pid namespace,
    # and a pid namespace's init cannot be killed from inside by a signal it has
    # no handler for. qemu ends a fatal guest fault by kill()ing itself - so
    # when the fault is one the shim did not catch, that kill is dropped, qemu
    # parks the faulting thread in sigsuspend() and every other thread stays
    # stopped: `uncaught target signal N` in game.out, `pgrep -x game` still
    # true, and this loop waiting on an exit that never comes. David watched a
    # black screen for 20 minutes. The line qemu prints IS the death notice,
    # so read it as one: stop the guest and fall into the exit report below.
    # Checked every 2 s on the tail of the file, not every 0.25 s on all of it.
    if [ $(( ${WEDGE_TICK:=0} % 8 )) = 0 ] && [ -f "$ROOT/dump/game.out" ] \
       && tail -c 65536 "$ROOT/dump/game.out" 2>/dev/null \
          | grep -aq 'qemu: uncaught target signal' && pad_guest_up; then
        echo "[watch] THE GUEST DIED BUT COULD NOT EXIT: qemu reports a fatal" \
             "signal in game.out, yet the process is still there - it is pid 1" \
             "of its pid namespace, where its own kill() is dropped. Stopping it."
        grep -a 'qemu: uncaught target signal' "$ROOT/dump/game.out" | tail -1 \
            | sed 's/^/[watch]   /'
        pad_pkill -9 -x game
        pad_pkill -9 -f 'arm-binfmt|qemu-arm'
        sleep 0.5
    fi
    WEDGE_TICK=$(( WEDGE_TICK + 1 ))
    # ★ ITEM 90 - THE SELECTOR-EXIT -> GAME-EXEC GAP is not the game exiting
    # either. Between codeselect leaving and run_game.sh exec'ing the game
    # there are some tens of milliseconds with no guest at all (and in the
    # macOS container the whole selector phase reads that way, comm being
    # codeselect and no arm-binfmt on its command line). The same flag the
    # start wait rode carries this loop through it - normally the start wait
    # has already cleared it, and this is the backstop for the case where it
    # gave up - until comm=game exists, while run_game.sh is alive, for as
    # long as the selector lives and SEL_GAP s past it (sel_flag_stale(),
    # which refreshes the flag while `pgrep -x codeselect` finds it).
    if [ "${PAD_SELECT:-}" = 1 ] && [ -f "$ROOT/dump/selecting" ]; then
        if [ -n "$(pad_pids -x game)" ]; then
            rm -f "$ROOT/dump/selecting"
            echo "[watch] boot selector: done; the game is up"
        elif kill -0 "$GAMEPG" 2>/dev/null && ! sel_flag_stale; then
            sleep 0.25
            continue
        else
            echo "[watch] boot selector: giving up on it (run_game.sh gone, or the selector left $SEL_GAP s ago with no game)"
            rm -f "$ROOT/dump/selecting"
        fi
    fi
    if ! pad_guest_up; then
        echo "[watch] the game exited. Last lines of its log:"
        tail -5 "$LOG"
        # THE CRASH REPORT LIVES IN game.out AND THE PANE CAN MISS IT: the
        # tail -F feeding $LOG is killed at stop, so a [segv] report written
        # in the guest's last moment is on disk but never forwarded - on
        # 2026-09-01 a james_bond_le crash printed a full register dump and
        # the pane showed only ExchangeData noise, which read as "no report
        # at all". The report is small and bounded (3 header prints max),
        # so on any exit, surface it from the authoritative file directly.
        # ONLY A PAD_PIVOT GUEST WRITES game.out, and only that run clears it
        # first; any other run finds one left behind by whatever ran in this
        # slot before (PAD-603 quoted a stale one), and its own [segv] lines
        # went straight into $LOG, which the event feed already carried.
        if [ -n "${PAD_PIVOT:-}" ]; then GUESTLOG=$ROOT/dump/game.out; else GUESTLOG=$LOG; fi
        if [ -n "${PAD_PIVOT:-}" ] && grep -aq '\[segv\]' "$GUESTLOG" 2>/dev/null; then
            echo "[watch] the guest left a crash report in game.out:"
            grep -a '\[segv\]' "$GUESTLOG" | grep -av scenebytes | head -40
        fi
        # A SCENE FILE THE GAME COULD NOT READ, BY NAME (PAD-159) - see
        # pad_scenefail_report. A PAD_PIVOT guest writes to game.out, any
        # other straight into $LOG.
        if [ -n "${PAD_PIVOT:-}" ]; then
            pad_scenefail_report "$ROOT/dump/game.out" "${PAD_OVERRIDE_DIR:-}" "$GAME"
        else
            pad_scenefail_report "$LOG" "${PAD_OVERRIDE_DIR:-}" "$GAME"
        fi
        # A CLEAN EXIT HAS ITS REASON IN THE GAME'S OWN DEBUG LOG, NOT OURS (item
        # 111): the game's FATAL routine writes "** FATAL: error N (text)." to
        # /dump/debug_log.txt and exit(4)s, and the pane showed only the VPU
        # firmware noise. Beatles died that way for a fortnight - error 256,
        # NVMigration could not create its map file, because an elevated run
        # had left data/nv/beatles owned by root. The lines carry the game's own
        # clock; the last ones are this run's when the game just exited.
        if run_debug_log | grep -aq 'FATAL'; then
            echo "[watch] the game's own debug log ($ROOT/dump/debug_log.txt) holds FATAL lines from this run; the last:"
            run_debug_log | grep -a 'FATAL' | tail -2 | cut -c1-200
        fi
        grep -a '^\[exit\] status' "$LOG" 2>/dev/null | grep -av 'child process' | tail -1
        # EXIT 5 IS THE GAME'S OWN WATCHDOG (PAD-200): main() waits on its
        # dispatch loop with a 10 s timeout and, when nothing arrives, writes
        # "GAME EXIT DISPATCH TIMEOUT" to the debug log and exits 5 - a
        # machine reboots there. The pane showed ExchangeData noise and the
        # bare status, which read as a crash with no reason.
        if run_debug_log | tail -3 | grep -aq 'GAME EXIT DISPATCH TIMEOUT'; then
            echo "[watch] the game stopped responding for 10 s and its own watchdog ended it (GAME EXIT DISPATCH TIMEOUT in its debug log). A machine would reboot here."
        fi
        # PAD-603: A REQUEST ONLY A REAL CPU BOARD CAN ANSWER. hwshim prints
        # the [busmaster] line the first time the game sends the bus master
        # command 0x0d; nothing here can answer it, so whatever the
        # crash above looks like, this is the reason, and it is said in
        # words a user can act on: a later build of the same game does not
        # ask. Read from this run's guest log (see [segv] above).
        if grep -aqs '\[busmaster\] the game asked' "$GUESTLOG"; then
            echo "[watch] THIS GAME CODE NEEDS AN ANSWER ONLY A REAL MACHINE CAN GIVE: it asked the CPU board for a calculation (bus command 0x0d) that the emulator cannot do, and it cannot run without the answer. Later code versions of this game do not ask for it - use one of those."
        fi
        break
    fi
    if [ "$END" != 0 ] && [ "$(date +%s)" -ge "$END" ]; then
        echo "[watch] ${MINS} min backstop reached."
        break
    fi
    sleep 0.25
done

grep -aE 'fps|stopped' "$HOSTLOG" | tail -3
