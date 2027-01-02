#!/bin/bash
# The whole launch, in the one order that works.  The GUI calls this and
# nothing else, so the sequence lives HERE and not in a Python panel.
#
# Order matters, and each step is a thing that was learned the hard way:
#
#   0. tools    - what the rig needs from this Linux, installed if missing
#   1. mount    - ISO -> read-only game filesystem (cached; usually a no-op)
#   2. jail     - overlayfs so a run can never write to the image
#   3. dongle   - register the Sentinel key the way udev would, start the
#                 daemons.  WITHOUT THIS THE GAME PRINTS H0007 AND EXITS 1:
#                 the key is not a check, it decrypts the code.
#   4. audio    - point ALSA at WSLg's PulseAudio; WSL has no sound card
#   5. cuse     - REAL /dev/jjp* devices.  An LD_PRELOAD shim cannot work on
#                 this binary (the envelope resolves libc itself), so the
#                 boards have to exist as far as the kernel is concerned.
#   6. display  - a nested X server at the game's native size, so it does not
#                 fullscreen to a 4K desktop and fall back to software GL
#   7. game     - detached; status.sh is how the GUI watches it
#
# Steps 3-6 are all optional in the sense that the game still starts without
# them - it just starts wrong (no sound, no switches, 4K llvmpipe) - so each
# one warns rather than aborting, except the dongle, which is fatal.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)

# Export the ISO BEFORE sourcing padpath, and before spawning any child script,
# so watch.sh and every step (jail, dongle, boards, game) derive the SAME
# JJP_BASE from it.  Otherwise padpath falls back to the last-mounted title and
# a fresh Godfather launch runs against Wonka's directory.
JJP_ISO=${JJP_ISO:-${1:-}}
export JJP_ISO
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "run" || exit 75

[ "$(id -u)" = "0" ] || { echo "watch.sh: must run as root (wsl -u root)" >&2; exit 2; }

ISO=$JJP_ISO
step() { echo "== $* =="; }

# KEY CHECK ONLY (PAD-2216, JJP_PROBE=1): start this image's game just long
# enough to see whether the plugged-in key opens it, then stop everything.
# run_game.sh prints the answer as one "PROBE: ..." line.  Hidden, silent, no
# boot menu (both images of a multi-boot install are one game, so image 0
# answers for the card), no switch matrix, and no retry: a refusal is the
# answer here, not a fault.  Display and boards stay: without them the game
# does not stay up long enough to tell a good key from a crash.
PROBE=${JJP_PROBE:-0}
if [ "$PROBE" = "1" ]; then
    export JJP_PROBE=1 PAD_HIDDEN=1 PAD_AUDIO=0 JJP_SELECT=0 JJP_NO_MATRIX=1
fi

# The rig's own tools, installed into this Linux when missing (PAD-1590): once
# the installer put the JJP packages into the app's own Linux, a new PC's
# default distro - where this rig runs - had none of them.  Not fatal here:
# each later step names what it still lacks, and mount.sh stops on its own.
step "tools"
bash "$HERE/rigtools.sh" || echo "watch.sh: some of the rig's tools are missing - later steps say which"

if [ -n "$ISO" ]; then
    step "mount image"
    bash "$HERE/mount.sh" "$ISO" || exit 3
else
    mountpoint -q "$JJP_ROOT" || {
        echo "watch.sh: no image mounted and no ISO given" >&2; exit 3; }
fi

# One Sentinel key opens one title (PAD-2071): two rig slots may run two
# different titles, never the same one.  Refused, naming who has it, when this
# title runs on another slot; otherwise recorded in this rig's lock.
bash "$HERE/jjplock.sh" title "$(jjp_own_label)" "$(jjp_title)" || exit 75

# The app's open project (PAD-2785): its changed files, kept as a layer over this rig's game.  Only what
# changed since the last start is put in it; nothing goes into the ISO or the kept game.
export JJP_LAYER=""
if [ -n "${PAD_PROJECT:-}" ]; then
    step "project"
    EDITS=$JJP_BASE/edits$JJP_SLOT
    python3 "$HERE/layer.py" check --layer "$EDITS" "$PAD_PROJECT"
    case $? in
        0) echo "project: the same edited files as last time" ;;
        10) echo "project: laying your changes over the game"
            if [ "$(jjp_game_count)" != 0 ]; then
                echo "watch.sh: a game is running on this rig; stop it first" >&2; exit 16
            fi
            # a folder below a mounted overlay must not change
            if findmnt -n -o OPTIONS "$JJP_JAIL" 2>/dev/null | grep -q "lowerdir=$EDITS/tree:"; then
                bash "$HERE/unjail.sh" --keep-upper >/dev/null 2>&1
            fi
            [ -d "$JJP_OVL/up" ] && python3 "$HERE/layer.py" clear --layer "$EDITS" --up "$JJP_OVL/up"
            python3 "$HERE/layer.py" apply --layer "$EDITS" --root "$JJP_ROOT" "$PAD_PROJECT" || exit 16 ;;
        *) exit 16 ;;
    esac
    export JJP_LAYER="$EDITS/tree"
    unset PAD_PROJECT
fi

step "jail"
# A probe gets a fresh jail: the licence daemon keeps its state inside the
# jail's overlay, and a reused one can refuse the right key (see the heal
# below), which here would name the wrong game.
[ "$PROBE" = "1" ] && bash "$HERE/unjail.sh" >/dev/null 2>&1
bash "$HERE/jail.sh" || exit 4

# Rebuild the shim + CUSE daemon when their sources changed (or are missing).
# The GUI only ever calls THIS script, so without this a C change would never
# reach a running rig.  It is safe here and nowhere else: the jail is mounted
# (build.sh links the shim against the image's libc) and the game is not up yet
# (build.sh refuses while a game is live, to avoid SIGBUS'ing a mapped .so).
CUSE_BIN=${JJP_CUSE_BIN:-/var/tmp/jjpcuse}
SHIM_SO=${JJP_SHIM_SO:-/var/tmp/jjphwshim.so}
if [ ! -x "$CUSE_BIN" ] || [ ! -f "$SHIM_SO" ] \
   || [ "$HERE/jjpcuse.c"   -nt "$CUSE_BIN" ] \
   || [ "$HERE/jjphwshim.c" -nt "$SHIM_SO" ] \
   || [ "$HERE/jjpshm.h"    -nt "$CUSE_BIN" ] \
   || [ "$HERE/jjpshm.h"    -nt "$SHIM_SO" ]; then
    step "build (sources changed)"
    bash "$HERE/build.sh" || echo "watch.sh: build failed - boards may be stale"
fi

step "dongle"
# A slot picks its key afresh each run: forget the keys the last run tried.
[ "$JJP_SLOT" != "0" ] && rm -f "$JJP_SLOT_DIR/lm.tried"
if ! bash "$HERE/dongle.sh"; then
    echo "watch.sh: FATAL - no Sentinel key." >&2
    echo "  The game binary is Sentinel LDK Envelope-protected: the purple USB" >&2
    echo "  key supplies the AES key that decrypts its code, so this is not a" >&2
    echo "  check that can be skipped.  Attach it from Windows with:" >&2
    echo "      usbipd attach --wsl --hardware-id $JJP_HASP_VIDPID" >&2
    exit 5
fi

if [ "$PROBE" != "1" ]; then
    step "audio"
    bash "$HERE/audio.sh" || echo "watch.sh: audio setup failed - the game will run silent"
fi

step "boards"
bash "$HERE/jjpcuse.sh" start || echo "watch.sh: CUSE boards unavailable - no switches or LEDs"

step "display"
if bash "$HERE/display.sh"; then
    RUN_DISPLAY=${JJP_NESTED:-:1}
else
    echo "watch.sh: no nested display - falling back to $JJP_DISPLAY (expect 4K software GL)"
    RUN_DISPLAY=$JJP_DISPLAY
fi

# Zero the frame counters so the panel shows THIS run's traffic.  They live in
# shared memory and outlive the game, so without this a stopped rig still reads
# "382,506 frames in" from the last run and looks alive.
JJPHERE="$HERE" SHMDEV="/dev/shm${JJP_SHM_NAME:-/jjp_switches}" python3 - <<'PYEOF' 2>/dev/null || true
import os, sys
# Offsets come from jjpblock.py, which derives them from jjpshm.h, so this can
# never drift from the struct - the rig's one-definition rule.  Two runs are
# zeroed: out_changes, the per-bit out_rise counters, read_count and
# write_count; and (JJP5) the per-page LED counters and page frames.
# in_frame is deliberately NOT touched - it is the machine's resting state and
# zeroing it jams every cabinet switch (see jjpshm.h).
sys.path.insert(0, os.environ["JJPHERE"])
import jjpblock as jb
runs = ((jb.OFF_OUT_CHANGES, jb.OFF_WRITE_COUNT + 4),
        (jb.OFF_LED_PAGE_COUNT, jb.SHM_SIZE))
try:
    f = open(os.environ["SHMDEV"], 'r+b')
    for a, b in runs:
        f.seek(a); f.write(bytes(b - a))
    f.close()
except OSError:
    pass
PYEOF

# Lay the machine down at rest BEFORE the game reads its first frame.  The game
# latches its ball count at power-up and the trough is inverted optos, so a bare
# idle frame reads as an empty/jammed trough and the game never starts.  Uses
# this title's cached device dump for the inverted set; the slot's own dump can
# be another title's (PAD-2518).  See seed_rest.py.
step "seed rest state"
python3 "$HERE/seed_rest.py" "${JJP_DEVICES_JSON:-/var/tmp/jjp_devices.json}" --title "$(jjp_title)" \
    || echo "watch.sh: rest seed skipped"

# A MULTI-BOOT image shows its boot menu before any game exists, and the menu is
# driven by the cabinet's flippers and Start - which, in this rig, are the
# switch matrix's keys.  The matrix used to open only once a game was running,
# so the menu came and went with nothing on the desktop to press (David,
# 2026-09-13: "the emulator did not hand over control of the flipper buttons
# during the boot menu").  So it opens HERE, before the game step:
# jjpsw_launch.sh --menu uses this title's cached device tables (both images of
# a multi-boot install run the same game binary - the builder refuses any other
# pair) or, on a first run with no tables yet, the three cabinet switches alone;
# the matrix step after the game reads the live tables.
if jjp_multiboot && [ "${JJP_NO_MATRIX:-0}" != "1" ] && [ "${JJP_SELECT:-}" != "0" ]; then
    step "switch matrix (for the boot menu)"
    bash "$HERE/jjpsw_launch.sh" --menu \
        || echo "watch.sh: the switch matrix did not open - the menu's countdown will boot its default"
fi

step "game ($(jjp_title))"
JJP_DISPLAY=$RUN_DISPLAY bash "$HERE/run_game.sh" --detach
rc=$?

if [ "$PROBE" = "1" ]; then
    step "stop (key check done)"
    bash "$HERE/stop.sh" >/dev/null 2>&1 || echo "watch.sh: the key check's game did not stop cleanly"
    exit "$rc"
fi

# A KEY FAILURE ON A REUSED JAIL HEALS ITSELF, ONCE.
#
# H0007 with the key sitting right there in WSL is usually not the key at all -
# it is the jail.  hasplmd keeps its state under /var/hasplm INSIDE the overlay,
# and the overlay outlives stop.sh, so a jail that has already hosted a run can
# come back up with a licence daemon that will not see the key however many
# times it is re-registered.  Measured 2026-08-20: three launches in a row
# H0007'd on a key whose USB descriptors read back perfectly (0529:0001
# "Sentinel HL"), and BOTH titles failed identically - then a single unjail and
# relaunch worked first time.
#
# So: tear the jail down and try once more, rather than telling the user to go
# and find a different dongle.  Bounded to one retry, and only when the key IS
# visible - if it is genuinely absent, retrying cannot help and the message
# run_game.sh already printed is the right one.
# A rig slot holds one key on its own licence daemons (dongle.sh).  When the
# game refuses it, that key is likely another title's: move on to the next
# free key, until one opens the title or none is left.
if [ "$JJP_SLOT" != "0" ] && [ "$rc" = "7" ] && [ "${JJP_JAIL_HEAL:-1}" = "1" ] && key_visible; then
    for _ in 1 2 3 4 5 6 7 8; do
        [ "$rc" = "7" ] || break
        k=$(cat "$JJP_SLOT_DIR/lm.key" 2>/dev/null)
        [ -n "$k" ] && echo "$k" >> "$JJP_SLOT_DIR/lm.tried"
        echo "watch.sh: the game refused key ${k:-?} - trying the next free key"
        bash "$HERE/unjail.sh" >/dev/null 2>&1
        bash "$HERE/jail.sh" >/dev/null 2>&1 || { echo "watch.sh: re-jail failed"; break; }
        # a new jail has no asound.conf, and a title that must open its sound (Godfather) stops with exit 255
        bash "$HERE/audio.sh" >/dev/null 2>&1
        bash "$HERE/dongle.sh" || break
        bash "$HERE/jjpcuse.sh" start >/dev/null 2>&1
        JJP_JAIL_HEAL=0 JJP_DISPLAY=$RUN_DISPLAY bash "$HERE/run_game.sh" --detach
        rc=$?
    done
elif [ "$rc" = "7" ] && [ "${JJP_JAIL_HEAL:-1}" = "1" ] && key_visible; then
    echo "watch.sh: the key is present but the game could not open it -"
    echo "  rebuilding the jail (stale licence-daemon state survives a stop)"
    bash "$HERE/unjail.sh" >/dev/null 2>&1
    bash "$HERE/jail.sh" >/dev/null 2>&1 || echo "watch.sh: re-jail failed"
    bash "$HERE/audio.sh" >/dev/null 2>&1    # the new jail has none
    bash "$HERE/dongle.sh" >/dev/null 2>&1 || echo "watch.sh: dongle re-register failed"
    bash "$HERE/jjpcuse.sh" start >/dev/null 2>&1
    JJP_JAIL_HEAL=0 JJP_DISPLAY=$RUN_DISPLAY bash "$HERE/run_game.sh" --detach
    rc=$?
fi

if [ "$rc" != "0" ]; then
    # Preserve run_game.sh's own exit code instead of flattening it to 6.  A key
    # failure exits 7 and the GUI keys its headline off that - flattening it
    # would make a key problem look like any other launch failure.  On 7 the
    # game never came up, so we also stop here rather than opening a switch
    # matrix onto nothing.
    exit "$rc"
fi

# The switch matrix comes up WITH the emulator rather than behind a button:
# it is the control surface for the machine, not an optional extra, and a
# button that silently did nothing is how this presented the first time.
# A hidden run (PAD_HIDDEN=1) opens no window at all: switches go through the
# shared memory instead (jjppoke.py), but the device dump is still refreshed -
# the next boot's rest seed and jjppoke.py both read it (PAD-1335).
if [ "${PAD_HIDDEN:-0}" = "1" ]; then
    step "device tables (hidden run)"
    if bash "$HERE/jjpsw_launch.sh" --dump-only; then
        # The boot's rest seed may have come from another title's map, which
        # leaves beams reading "ball there" (PAD-2518).  No ball is in play yet;
        # a visible run's page does this itself when it opens.
        python3 "$HERE/seed_rest.py" "${JJP_DEVICES_JSON:-/var/tmp/jjp_devices.json}" \
            --title "$(jjp_title)" --settle || echo "watch.sh: rest state not settled"
    else
        echo "watch.sh: device tables not refreshed"
    fi
elif [ "${JJP_NO_MATRIX:-0}" != "1" ]; then
    step "switch matrix"
    bash "$HERE/jjpsw_launch.sh" || echo "watch.sh: switch matrix did not open"
fi

echo
bash "$HERE/status.sh"
