#!/bin/bash
# Start the Spike 1 emulator and open its DMD + switch/LED windows.  Run as
# root (wsl -u root): the device model needs a privileged host setup, then the
# viewer windows drop to the desktop user for their WSLg session.
#
# Streams a plain progress line per step to stdout — the GUI panel logs each as
# it prints (pinball_decryptor/gui/spike1_emulate_tab).  The last line is READY.
#
# Optional arg: a Spike 1 card image (Windows or WSL path) to extract the game
# from.  Omit it once a game has been extracted — the work dir keeps it.
#
# The rig's python scripts are run FROM HERE (the repo tree), never copied into
# the work dir: build_rootfs.py / s1view.py import the ``pinball_decryptor``
# package by resolving the repo root from their own location, so a copy sitting
# somewhere else cannot find it.  Only runtime DATA (rootfs, game, captures,
# EEPROM) lives in the work dir.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
# The rig's paths and the "what still has to be built" rule both live in
# prereqs.sh, so this script and the Fix-setup button's read-only half
# (prereqcheck.sh) cannot come to different answers about the same machine.
. "$HERE/prereqs.sh"
s1_paths
UHOME="$S1_HOME"
CARD="${1:-}"

log(){ echo "$*"; }
# The message is $1 ALONE.  `log "$*"` printed the exit code too, so every one
# of these read "…failed 5" and the qemu one ended in a stray "2" that a user
# reasonably took for part of the package list (2026-09-08).
fail(){ log "ERROR: $1"; exit "${2:-1}"; }

# Installed shims still need the host's CUSE device after a WSL restart.
# Check before building, extracting a card or publishing a run on the board.
s1_ensure_cuse(){
    [ -c /dev/cuse ] && return 0
    modprobe cuse 2>/dev/null || fail "CUSE is unavailable; Spike 1 requires the Linux cuse module."
    [ -c /dev/cuse ] || fail "The cuse module did not create /dev/cuse."
}
s1_ensure_cuse

mkdir -p "$S1_WORK"
# The app writes every key and button into this folder as the desktop user, and
# this script is root: a folder made by the line above took no press (PAD-2642).
s1_give_user(){
    [ "$(id -u)" = 0 ] && [ -n "$S1_DESKTOP_USER" ] || return 0
    chown "$S1_DESKTOP_USER": "$@" 2>/dev/null || true
}
s1_give_user "$S1_WORK"

# 0. CAN THIS MACHINE BUILD WHAT IS ABOUT TO BE BUILT?  Asked before either
#    build starts and only about the steps that will actually run, so a user
#    missing three packages meets all three now rather than one per Start,
#    minutes apart, each named by whichever tool happened to die first.
#    Nothing is asked of a machine whose emulator the app already installed:
#    the binaries we build and pin in CI (core/payloads.py) land exactly where
#    a from-source build would have put them, so on those machines this is
#    empty and no compiler is ever wanted.
NEED=$(s1_build_groups "$HERE")
case " $NEED " in *" qemu "*) BUILD_QEMU=1 ;; *) BUILD_QEMU=0 ;; esac
case " $NEED " in *" shim "*) BUILD_SHIM=1 ;; *) BUILD_SHIM=0 ;; esac
if [ -n "$NEED" ]; then
    s1_prereq_report $NEED || exit 2
fi

# 1. patched qemu-user (one-time build, a few minutes on first run)
if [ "$BUILD_QEMU" = 1 ]; then
    log "Setup: building the patched ARM emulator (one time, a few minutes)…"
    QEMU_WORK="$QEMU_WORK" QEMU_OUT="$QEMU_WORK" bash "$HERE/build_qemu.sh" 2>&1 \
        || fail "could not build the ARM emulator — the build's own last lines above say why" 2
fi

# 2. CUSE device model (quick compile; rebuild when the source changed)
if [ "$BUILD_SHIM" = 1 ]; then
    log "Setup: compiling the device model…"
    # -std=gnu17: pinned rather than inherited, so the next distro's gcc (15
    # defaults to gnu23) compiles this the way today's does.
    mkdir -p "$S1_SHIM_DIR"
    gcc -std=gnu17 -O2 -o "$S1_SHIM_DIR/s1hwshim" "$HERE/s1hwshim.c" \
        $(pkg-config --cflags --libs fuse3) 2>&1 \
        || fail "could not compile the device model (need libfuse3-dev)" 3
fi

# 3. extract the game (cache-aware).  Each card's extraction is kept under
#    $S1_WORK/cache/<label>/{rootfs,game}; the ACTIVE one is exposed as the
#    symlinks $S1_WORK/rootfs and $S1_WORK/game, so steps 4-6 (and nodebus) are
#    unchanged.  Switching titles reuses a past extraction instead of the ~1 min
#    re-extract.  Run from $HERE with the repo on PYTHONPATH so the reader imports.
if [ -n "$CARD" ]; then
    case "$CARD" in [A-Za-z]:*)
        CARD="/mnt/$(printf '%s' "${CARD:0:1}" | tr 'A-Z' 'a-z')${CARD:2}";; esac
    CARD="${CARD//\\//}"
    [ -e "$CARD" ] || fail "card not found: $CARD" 4
    LABEL=$(bash "$HERE/cache.sh" label "$CARD")
    ENTRY="$S1_WORK/cache/$LABEL"
    if bash "$HERE/cache.sh" valid "$CARD" "$S1_WORK"; then
        log "Using the cached extraction for $LABEL."
    else
        log "Extracting the game from the card (first time for this card)…"
        bash "$HERE/cache.sh" evict "$S1_WORK" 5 2>/dev/null || true
        rm -rf "$ENTRY"; mkdir -p "$ENTRY"
        # -u: unbuffered, so build_rootfs.py's progress lines stream to the GUI.
        PYTHONPATH="$REPO" python3 -u "$HERE/build_rootfs.py" \
            "$CARD" "$ENTRY/rootfs" "$ENTRY/game" 2>&1 \
            || { rm -rf "$ENTRY"; fail "extraction failed" 5; }
        bash "$HERE/cache.sh" stamp "$CARD" > "$ENTRY/.src"
    fi
    bash "$HERE/cache.sh" activate "$LABEL" "$S1_WORK" \
        || fail "could not activate the extracted game" 5
elif [ ! -e "$S1_WORK/game/game" ]; then
    fail "no game extracted yet — pick a Spike 1 card image" 4
fi

# 3a. which firmware ERA this card is.  build_rootfs.py leaves .game_exe (and
#     .game_path, .display) beside the game only for an EARLY card — the 2012
#     home models such as Transformers The Pin (PAD-101) — whose firmware
#     predates the node-bus framework the rest of this script assumes: the
#     responder speaks that era's wire format (s1early.py via nodebus.py),
#     none of the s1patch.py boot patches exist to apply, and the switch map
#     cannot be walked with the DMD-generation anchor (yet).  Absent = the
#     2015-2016 titles, and nothing below changes for them.
S1_ERA=dmd
if [ -e "$S1_WORK/game/.game_exe" ]; then
    S1_ERA=early
    # the DAC rate this era runs at (its WAVs are 24000/12000 Hz mono s16 and
    # the mixer writes 128-frame stereo blocks) — the i2s pacing in emu_root
    # reads it from the environment; the DMD generation stays at 44100.
    export S1_PCM_RATE="${S1_PCM_RATE:-24000}" S1_PCM_CH="${S1_PCM_CH:-2}"
    # cabinet switches live on CPU-board GPIO pins in this era; this file is
    # how the switch window and the keeper press them (byte per pin, 0=held)
    export S1_GPIO_FILE="$S1_WORK/s1gpio.input"
    rm -f "$S1_GPIO_FILE"
    log "Early Spike 1 card: $(cat "$S1_WORK/game/.game_name" 2>/dev/null) launches $(cat "$S1_WORK/game/.game_exe"), $(cat "$S1_WORK/game/.display" 2>/dev/null) display."
    # What the app's display window needs to draw this machine instead of a
    # DMD: WHICH display it is, and the game's own font so the window can
    # decode segments to characters.  Without the first the window falls back
    # to the 128x32 DMD and reads EIGHT of this era's 256-byte frames as one
    # 2048-byte frame - solid stripes (PAD-101).
    cat "$S1_WORK/game/.display" > "$S1_WORK/s1display" 2>/dev/null
    python3 "$HERE/s1alpha.py" --font \
        "$S1_WORK/game/$(cat "$S1_WORK/game/.game_exe")" \
        "$S1_WORK/s1font.json" >/dev/null 2>&1 \
        || log "  (no font table: the display shows segments without text)"
else
    rm -f "$S1_WORK/s1display" "$S1_WORK/s1font.json"
fi
export S1_ERA

# 3a2. Try it from the Modes tab (PAD-2162): S1_PAD_OVERLAY is a folder with the card's game program grown with the
#     person's modes (game + padvm/).  It is played for this start only: the extraction keeps its stock program as
#     <program>.stock, and any start without the overlay puts it back.
S1_EXE="$S1_WORK/game/$(cat "$S1_WORK/game/.game_exe" 2>/dev/null || echo game)"    # an early card's is gamer
# the last start's sound listener goes first (3b2 puts it in again when this start asks for it)
find "$(readlink -f "$S1_WORK/game")/.." -maxdepth 4 -name '*.unheard' 2>/dev/null | while read -r _u; do
    mv -f "$_u" "${_u%.unheard}"
done
if [ -e "$S1_EXE" ]; then
    if [ -n "${S1_PAD_OVERLAY:-}" ] && [ -f "$S1_PAD_OVERLAY/game" ]; then
        [ -f "$S1_EXE.stock" ] || cp "$S1_EXE" "$S1_EXE.stock"
        cp "$S1_PAD_OVERLAY/game" "$S1_EXE"; chmod 755 "$S1_EXE"
        rm -rf "$S1_WORK/game/padvm"
        [ -d "$S1_PAD_OVERLAY/padvm" ] && cp -r "$S1_PAD_OVERLAY/padvm" "$S1_WORK/game/padvm" \
            && chmod -R a+rwX "$S1_WORK/game/padvm"
        export S1_NO_MENU=1         # a multi-boot card: these modes are the first version's, played straight away
        log "Playing the game program with your custom modes."
    elif [ -f "$S1_EXE.stock" ]; then
        cp "$S1_EXE.stock" "$S1_EXE"; chmod 755 "$S1_EXE"
        rm -rf "$S1_WORK/game/padvm" "$S1_EXE.stock"
    fi
fi

# 3b. mains line-frequency self-test: the emulator has no real AC line, so the
#     game's factory check sits on "CHECK POWER DISTRIBUTION BOARD" forever.
#     Patch the extracted game to report a valid 60 Hz (idempotent; see s1patch.py).
if [ -e "$S1_WORK/game/game" ]; then
    log "Game patches: $(python3 "$HERE/s1patch.py" "$S1_WORK/game/$(cat "$S1_WORK/game/.game_exe" 2>/dev/null || echo game)" 2>&1)"
    # a multi-boot card's menu program and other versions are programs too (PAD-2514)
    _boot="$(dirname "$(readlink -f "$S1_WORK/game")")/pad_boot"
    for _g in "$_boot/game" "$_boot"/files/*/game; do
        [ -f "$_g" ] && log "Game patches (${_g#"$_boot/"}): $(python3 "$HERE/s1patch.py" "$_g" 2>&1 | tr '\n' ' ')"
    done
    # 3b2. PAD_PLAYLOG=1: the Sound and video log (PAD-2754). The listener is put into this copy of the program, and
    #      the program without it is kept as <program>.unheard for the next start.
    . "$HERE/../ap_emu/playlog.sh"
    playlog_begin "$S1_WORK"
    _heard="$S1_WORK/rootfs/dump/played.jsonl"
    rm -f "$_heard" "$S1_WORK/played.map.json"
    if [ -n "$PLAYLOG_ENV" ]; then
        # the game sees no folder of the rig but its own root: the file is in there
        mkdir -p "$S1_WORK/rootfs/dump"
        : > "$_heard"; chmod 666 "$_heard"; ln -sfn "$_heard" "$S1_WORK/played.jsonl"
        s1_listen() {   # <program> <image.bin or ""> [what its rows say]
            cp -p "$1" "$1.unheard" || return 1
            python3 "$HERE/s1heard.py" put "$@" && return 0
            mv -f "$1.unheard" "$1"; return 1
        }
        if _said=$(s1_listen "$S1_EXE" "$S1_WORK/game/image.bin"); then
            [ -n "$_said" ] && printf '%s' "$_said" > "$S1_WORK/played.map.json"
        else
            playlog_off "$S1_WORK" "This game's sounds cannot be listed: $_said."
        fi
        for _g in "$_boot"/files/*/game; do
            [ -f "$_g" ] && s1_listen "$_g" "" "$(basename "$(dirname "$_g")")/image.bin" >/dev/null
        done
    fi
    # switch names for the viewer's matrix window: the title's own (node,index)
    # -> name map.  The switch window reads this over the UNC path, labels and
    # lays out its rows from it, binds the play keys through it, and the ball
    # keeper resolves its trough/shooter/start slots from it — so a map with
    # the wrong POSITIONS is not a cosmetic problem, it is "the switches do
    # nothing".
    #
    # Two sources, in this order:
    #   1. a sweep-verified curated map for this card (switchmaps/<TITLE>.json),
    #      which also carries the "_trough_coils" the keeper serves on;
    #   2. otherwise the LIVE registry walk (s1swmap.py), started with the game
    #      below and written as soon as the game has registered its switches.
    #
    # What is NOT a source any more: the static ELF decode (s1elf --switches).
    # Its names are right and its (node,index) attribution is wrong — GOT LE's
    # START is really (1,11), not the (9,5) it emits — because the tables it
    # reads are populated at RUNTIME and the file's copies are stale.  It used
    # to be the default, with the 7 curated files as the only correction, so
    # every other card (including the Pro build of a title whose LE is curated)
    # played with every click, key and trough slot pointed somewhere else.
    # That was PAD-101: "switches not working on any spike 1 game".
    # The title is the game's own folder on the card, which build_rootfs.py
    # keeps beside every extraction, and only without it the card's FILE NAME:
    # a card built with PAD is GOT_LE-1_37-modified.iso and people rename their
    # images, and by name neither found its map (PAD-2684).
    _title=$(cat "$S1_WORK/game/.game_name" 2>/dev/null)
    if [ -z "$_title" ]; then
        _title=$(basename "$(dirname "$(readlink -f "$S1_WORK/game")")")
        _title=${_title%-*}
    fi
    S1_SWMAP_LIVE=0
    if [ -e "$HERE/switchmaps/$_title.json" ]; then
        cp "$HERE/switchmaps/$_title.json" "$S1_WORK/s1switches.json"
        log "Switch names: curated map for $_title."
    elif [ "$S1_ERA" = "early" ]; then
        rm -f "$S1_WORK/s1switches.json"
        log "Switch names: none yet for an early card (the switch window shows the raw matrix)."
    else
        # a map from a PREVIOUS card would name this title's switches wrongly
        rm -f "$S1_WORK/s1switches.json"
        S1_SWMAP_LIVE=1
        log "Switch names: no curated map for $_title — reading them from the"
        log "  game itself once it boots (they appear in the switch window)."
    fi
fi

# 3c. hide the DMD panel firmware from the boot updater.  With the node
#     boards reporting matching firmware (nodebus.py cmd-0xFE fw), the update
#     manager's NEXT item is the display panel itself: it reads the panel's
#     version over i2c 0x51 (the qemu stub answers 0xff), mismatches
#     display.hex, "flashes" the whole 19 MB image into the void (the stub
#     accepts writes), fails verify — and retries with the DMD dark.  An
#     image that cannot be OPENED means "no update available": the item is
#     skipped and the panel keeps running as-is, which under emulation it
#     always does.  Idempotent, and start.sh re-applies it after any fresh
#     extraction.
_dhex="$S1_WORK/rootfs/usr/local/spike/display.hex"
if [ -L "$_dhex" ] || [ -e "$_dhex" ]; then
    ln -sfn display-hex-hidden-under-emulation "$_dhex" 2>/dev/null \
        && log "Display firmware image hidden from the boot updater."
fi

# 3d. the PCM format this title's DAC actually runs at, for the app's speaker.
#     sys_dac_init calls amp_init(3, 70) on the 2012 home models: 3 is the index
#     into the DAC rate table {1:11025, 2:22050, 3:24000, 4:32000, 5:44100,
#     6:48000}, so they are 24000 Hz stereo, not the 44100 the chain assumed.
#     Both ends have to agree or the player starves and you hear nothing.
printf '%s %s\n' "${S1_PCM_RATE:-44100}" "${S1_PCM_CH:-2}" > "$S1_WORK/s1audio"
# ...and which firmware era, so the switch window only offers controls this
# machine actually has.  The 2012 home models carry NO coin-door or service
# switches (their 46 node-8 switches are all playfield/cabinet), and no
# operator menu: TestMode() is entered by holding BOTH FLIPPERS for 3 s.
printf '%s\n' "$S1_ERA" > "$S1_WORK/s1era"

# 4. valid board EEPROM (unlocks the boot; see docs/architecture/spike1_emulation.md)
mkdir -p "$S1_WORK/rootfs/data"
python3 "$HERE/make_seed.py" "$S1_WORK/rootfs/data/board_eeprom.bin" >/dev/null 2>&1

# 5. node-bus responder (a pty bound at /dev/ttyS4) + fresh captures
# The responder is killed BY PID, OURS only — `pkill -f nodebus.py` matches the
# SPIKE 2 rig's responder too (it has a nodebus.py of its own), so starting
# Spike 1 killed a running Spike 2 game's node bus.  s1own.sh owns that
# distinction (PAD-98); status.sh and stop.sh already asked it and this one did
# not.  (The keeper's name is unique to this rig, so it stays a plain pkill —
# the same pair stop.sh does.)
_nb=$(S1_WORK="$S1_WORK" bash "$HERE/s1own.sh" nodebus 2>/dev/null)
[ -n "$_nb" ] && kill -KILL $_nb 2>/dev/null
pkill -KILL -f s1ball.py 2>/dev/null
rm -f "$S1_WORK/spi0.cap" "$S1_WORK/ttyS4.cap" "$S1_WORK/ttyS4.slave" \
      "$S1_WORK/s1sw.input" "$S1_WORK/s1auto.input" "$S1_WORK/s1ball.cmd" "$S1_WORK/s1pad.json"
# Made here for the app's user: loading a save state appends to it as root, and
# a file root made first would take no key after that.
: > "$S1_WORK/s1ball.cmd"
s1_give_user "$S1_WORK/s1ball.cmd"
# S1_NB_LOG: optional path for a per-request/response node-bus log (nodebus.py
# argv[3]) — every REQ + the exact reply bytes, for debugging node registration.
# S1_SW_AUTO: second SwitchInput bitmap (the s1ball.py ball-keeper daemon);
# merged with the viewer's s1sw.input by the responder.
# S1_ERA / S1_EEP_FILE: the early era's responder (s1early.py) and where it
# keeps that machine's 64-byte settings EEPROM, which lives on the net bridge
# and is read over this same serial port.
setsid env S1_SW_INPUT="$S1_WORK/s1sw.input" \
    S1_SW_AUTO="$S1_WORK/s1auto.input" \
    S1_GAME_ELF="$S1_WORK/game/$(cat "$S1_WORK/game/.game_exe" 2>/dev/null || echo game)" \
    S1_ERA="$S1_ERA" S1_EEP_FILE="$S1_WORK/s1eep.bin" S1_WORK="$S1_WORK" \
    python3 "$HERE/nodebus.py" "$S1_WORK/ttyS4.slave" "$S1_WORK/ttyS4.cap" \
    ${S1_NB_LOG:+"$S1_NB_LOG"} \
    >/dev/null 2>&1 &
for i in $(seq 1 25); do [ -s "$S1_WORK/ttyS4.slave" ] && break; sleep 0.2; done
SLAVE=$(cat "$S1_WORK/ttyS4.slave" 2>/dev/null)
[ -n "$SLAVE" ] || fail "node-bus responder did not come up" 6
log "Node-bus responder up."

# NO SECOND CLOCK-SETTER IN THIS DISTRO (PAD-1307, PAD-2123). WSL keeps the
# guest clock on Windows time; systemd-timesyncd setting it from NTP as well
# fights that, and the clock has been seen running up to 2.5% fast. The game
# and its sound (S1_PCM_PACE) run on that clock while the Windows speaker plays
# at real speed, so the sound drifts and breaks up. WSL only, only where systemd
# runs it; PAD_KEEP_TIMESYNC=1 keeps it. The app's Spike 1 tab does the same for
# every running distro (core/timesync.py); this covers a run from a shell.
if grep -qi microsoft /proc/version 2>/dev/null && [ "${PAD_KEEP_TIMESYNC:-}" != 1 ] \
        && [ -d /run/systemd/system ] && command -v systemctl >/dev/null 2>&1 \
        && { systemctl is-active --quiet systemd-timesyncd \
             || systemctl is-enabled --quiet systemd-timesyncd 2>/dev/null; }; then
    if systemctl disable --now systemd-timesyncd >/dev/null 2>&1; then
        log "Turned off systemd-timesyncd: it fights WSL's own clock and the sound drifts (PAD_KEEP_TIMESYNC=1 keeps it)."
    else
        log "systemd-timesyncd is running and fights WSL's clock (sound can drift); could not turn it off."
    fi
fi

# 6. run the game (MUTED; drops the fatal SIGFPE; binds the responder pty; captures
#    the DMD).  emu_root.sh owns the namespace/chroot/CUSE/binfmt loop.
export S1_ROOT="$S1_WORK/rootfs" S1_GAME="$S1_WORK/game" S1_QEMU="$S1_QEMU" \
       S1_HWSHIM="$S1_SHIM_DIR/s1hwshim" S1_CPUINFO="$HERE/cpuinfo" \
       S1_STRACE="${S1_STRACE:-0}" S1_I2C_LOG=0 S1_RUNS=1000 S1_DROP_SIGFPE=1 \
       S1_EE_FILE=/data/board_eeprom.bin S1_TTYS4_CAP="$SLAVE" \
       S1_SPI0_CAP="$S1_WORK/spi0.cap" S1_DMD_FPS="${S1_DMD_FPS:-60}" \
       PAD_AUDIO="${PAD_AUDIO:-0}" S1_AUDIO_FIFO="$S1_WORK/audio.fifo" \
       S1_PCM_PACE="${S1_PCM_PACE-1}" \
       S1_CPUSW_FILE=/data/s1cpusw.input \
       S1_PIVOT="${S1_PIVOT:-0}" S1_HOLDOFF="$S1_WORK/holdoff"
rm -f "$S1_WORK"/holdoff{,.parked,.pid}    # a stale holdoff would park the loop before run 1
# PAD_WARM=1 (the app's Start): begin from the state saved after the last boot
# when nothing that boot read has changed (s1warm.py, PAD-2502). The loop then
# starts parked and the saved boot goes in below, once the devices are up.
S1_WARM=0
if [ "${PAD_WARM:-0}" = 1 ] && python3 "$HERE/s1warm.py" can; then
    S1_WARM=1
    python3 "$HERE/s1warm.py" open && { S1_WARM=2; touch "$S1_WORK/holdoff"; }
fi
# S1_PIVOT=1: checkpointable boot (pivot_root instead of chroot), the save-
# state prerequisite (item 87).  Same game, same devices; that run's game
# stdout moves to <rootfs>/dump/game.out.  See emu_root.sh.
# S1_CPUSW_FILE: the CPU I/O-expander injection file (qemu patch 4) that
# carries the DEDICATED switches — coin-door interlock + the service cluster
# (BACK/−/+/SELECT).  The path is CHROOT-relative (qemu runs chrooted); the
# ball keeper writes the same file from outside via /proc/<pid>/root/data/….
# Without this export qemu's getenv finds nothing and every door/service
# press is silently dropped — exactly the "these controls aren't doing
# anything" failure.
: > "$S1_WORK/emu.log"
setsid bash "$HERE/emu_root.sh" >"$S1_WORK/emu.log" 2>&1 < /dev/null &
S1_EMU_PID=$!
[ "$S1_WARM" = 2 ] || log "Game starting under the emulator…"

# 6c. the live switch-map walk, for a title with no curated map.  It waits for
#     the game to register its switches (a couple of minutes on a cold boot),
#     then writes s1switches.json; the switch window and the ball keeper both
#     pick the file up while they run, so the names, the play keys and the
#     trough all start working without a restart.  Best-effort and quiet: a
#     title it cannot read simply leaves the window on its raw matrix grid.
if [ "${S1_SWMAP_LIVE:-0}" = "1" ]; then
    setsid python3 "$HERE/s1swmap.py" --work "$S1_WORK" \
        --out "$S1_WORK/s1switches.json" --wait "${S1_SWMAP_WAIT:-600}" \
        >"$S1_WORK/s1swmap.log" 2>&1 &
    log "Reading this title's switch names from the running game…"
fi

# 6a. sound: the i2s shim tees the game's paced 44.1 kHz s16 stereo PCM into
#     $S1_AUDIO_FIFO; the Spike 2 rig's speaker chain (playaudio.sh ->
#     padrelay.py -> Windows padplay.py over TCP, bypassing the damaged WSLg
#     audio hop) plays it.  ONE speaker implementation for both rigs — the
#     "which sink / which python / how to tear down a Windows child" lessons
#     all live in playaudio.sh.  PAD_AUDIO=1 opts in (the GUI's Emulate tab
#     sets it; scripted runs stay muted by default).  The volume/mute knob
#     reaches padplay.py through PAD_AUDIO_CTL, forwarded by playaudio.sh.
if [ "${PAD_AUDIO:-0}" = "1" ] && [ "${S1_BOX:-0}" = 1 ]; then
    # a Mac's container: into its sound server, as the other rigs there do
    mkdir -p "$S1_WORK/spk"; echo "$S1_EMU_PID" > "$S1_WORK/spk/game.pid"
    CGC_RATE="${S1_PCM_RATE:-44100}" setsid bash "$REPO/tools/cgc_emu/sound.sh" \
        "$S1_AUDIO_FIFO" "$S1_WORK/spk" "Spike 1" "${PAD_AUDIO_CTL:-}" \
        >"$S1_WORK/audio.log" 2>&1 < /dev/null &
    log "Audio up."
elif [ "${PAD_AUDIO:-0}" = "1" ]; then
    pkill -f "playaudio.sh $S1_AUDIO_FIFO" 2>/dev/null
    pkill -f "padrelay.py $S1_AUDIO_FIFO" 2>/dev/null
    # PAD_AUDIO_FMT_FIXED: this rig KNOWS its PCM format (s16, from the game
    # ELF - 44100x2 on the DMD generation, 24000x2 on the 2012 home models,
    # whose sys_dac_init asks for rate index 3), so playaudio.sh takes it from
    # the args instead of
    # polling its fmt file — pre-writing that file RACED playaudio's own
    # rm -f (up to 10 s in, behind its WSLg-socket wait) and cost a boot a
    # 60 s silent stall.
    # Spike 1 speaks on ITS OWN TCP port: sharing Spike 2's 45997 meant the
    # two rigs' port-matched player cleanups could reap each other's LIVE
    # player, and one wedged WSL localhost-proxy binding silenced both.
    # S1_AUDIO_PORT is s1_paths' (prereqs.sh), clear of every Spike 2 slot.
    setsid env PAD_GAME="Spike 1" PAD_AUDIO_FMT_FIXED=1 \
        PAD_AUDIO_PORT="$S1_AUDIO_PORT" \
        bash "$REPO/tools/spike2_emu/playaudio.sh" \
        "$S1_AUDIO_FIFO" "${S1_PCM_RATE:-44100}" "${S1_PCM_CH:-2}" \
        "$S1_WORK/audio.fmt" \
        >"$S1_WORK/audio.log" 2>&1 &
    log "Audio up (PAD_AUDIO=0 to mute)."
fi

# 6b. the invisible-ball keeper: holds a full trough + closed interlock and
#     answers trough-eject/auto-plunger coil fires with the switch changes a
#     real ball would make, so START actually serves a playable ball.  It also
#     runs one-shot commands ("s1ball.py coin/start/press/drain").  S1_BALL=0
#     opts out (bare-wire behaviour: nothing held, nothing automated).
if [ "${S1_BALL:-1}" != "0" ]; then
    # VERIFIED launch, with one retry.  Seen live (2026-08-31, David's first
    # app-started pivot run): the keeper died between fork and its first
    # print — zero log output, no dmesg record — while nodebus, launched the
    # same setsid way 25 s earlier, survived.  Unreproduced since; the
    # watchdog turns a silent death into either a healthy retry or a spoken
    # line, and the game without a keeper is exactly the "stuck on LOCATING
    # PINBALLS" report.  The proof of life is the keeper's own first act:
    # writing s1auto.input (its held-trough bitmap).
    _keeper_up() {
        setsid python3 "$HERE/s1ball.py" daemon --work "$S1_WORK" \
            >"$S1_WORK/s1ball.log" 2>&1 < /dev/null &
        for _i in $(seq 1 25); do
            [ -s "$S1_WORK/s1auto.input" ] && return 0
            sleep 0.2
        done
        return 1
    }
    if _keeper_up; then
        log "Ball keeper up (S1_BALL=0 to disable)."
    elif _keeper_up; then
        log "Ball keeper up (second try — first launch died silently)."
    else
        log "WARNING: the ball keeper did not come up — the game will sit on"
        log "LOCATING PINBALLS. See s1ball.log; relaunch by hand:"
        log "  wsl -u root python3 $HERE/s1ball.py daemon --work $S1_WORK"
    fi
fi

# 6d. the saved boot, or once this boot is over, a new one (s1warm.py)
pkill -KILL -f s1rewind.sh 2>/dev/null
rm -f "$S1_WORK/s1rewind.hold"
if [ "${PAD_REWIND:-1}" != 0 ]; then
    setsid bash "$HERE/s1rewind.sh" > /dev/null 2>&1 < /dev/null &
fi

if [ "$S1_WARM" = 2 ]; then
    if python3 "$HERE/s1warm.py" load; then
        setsid python3 "$HERE/s1warm.py" loaded >"$S1_WORK/s1warm.log" 2>&1 < /dev/null &
    else
        S1_WARM=1
    fi
fi
if [ "$S1_WARM" = 1 ]; then
    setsid python3 "$HERE/s1warm.py" keep >"$S1_WORK/s1warm.log" 2>&1 < /dev/null &
fi

# 7. the DMD and switch/LED viewers are NATIVE windows the Windows app opens
#    (pinball_decryptor/gui/spike1_windows.py), reading this run dir over the
#    \\wsl.localhost UNC path — reliable and on-screen, unlike a WSLg window.
#    The old WSLg s1view viewer is kept only as an opt-in fallback (a Linux
#    desktop with no Windows app), behind S1_WSLG_VIEWER=1.
if [ -n "${S1_WSLG_VIEWER:-}" ]; then
    setsid sudo -u "$S1_DESKTOP_USER" env \
        DISPLAY="${S1_UI_DISPLAY:-:0}" \
        WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}" \
        XDG_RUNTIME_DIR="/run/user/$(id -u "$S1_DESKTOP_USER" 2>/dev/null)" \
        PYTHONPATH="$REPO" \
        python3 "$HERE/s1view.py" --run-dir "$S1_WORK" >/dev/null 2>&1 &
    sleep 1
    log "Opened the WSLg switch/LED window (fallback)."
fi
log "The DMD and switch windows open in the app."
# The rig board (PAD-296): one Spike 1 rig; its windows are the app's, so a
# run started without the app (PAD_HIDDEN=1) is a hidden one.
if [ -f "$HERE/../rigboard.sh" ]; then
    . "$HERE/../rigboard.sh"
    # the work dir goes on the record (PAD-943): the Visual Pinball controller
    # reads this run's s1hw.state / s1sw.input there, over \\wsl.localhost
    RIGBOARD_ROOT="$S1_WORK" \
    rigboard_post spike1 0 "$S1_EMU_PID" "${_title:-$(basename "$(dirname "$(readlink -f "$S1_WORK/game")")")}" \
        "${PAD_TITLE:-}" "$([ "${PAD_HIDDEN:-0}" = 1 ] && echo 0 || echo 1)" "${PAD_AUDIO:-0}"
fi
log "READY"
