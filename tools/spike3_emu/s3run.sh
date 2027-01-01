#!/bin/bash
# s3run.sh - boot a Stern Spike 3 card's own game program under qemu-aarch64,
# chroot'd into the card's own rootfs, straight out of the Spike 3 card store
# (s3store.py). PAD-1090, stage 1: the bring-up harness.
#
#   wsl -u root -e bash s3run.sh CARD.raw [--slot N] [--secs S] [--strace]
#
# THE STORE IS NEVER WRITTEN. The card's tree is the overlay's LOWER layer and
# each rig slot has its own upper layer (/var/tmp/pad-s3/slot<N>), so the game's
# settings, NVRAM and logs land in the slot. --fresh empties the slot first: the
# next boot is then the card's own first boot again.
#
#   /                overlay  lower = <tree>/rootfs        (Buildroot, aarch64)
#   /games           overlay  lower = <tree>/games         (the title; ro on a
#                                                           machine, the game
#                                                           writes nothing here)
#   /data            overlay  lower = <tree>/data          (settings: writable)
#   /connectivity    overlay  lower = <tree>/connectivity  (cache, dump, update)
#   /proc /dev/pts   real, in a private mount + pid namespace
#   /tmp /run /dev/shm /sys   tmpfs
#
# On the machine an initramfs unlocks the LUKS volumes and mounts them there;
# /etc/init.d/S95game then runs /games/game in game_monitor's restart loop. Here
# the game is exec'd directly (binfmt's qemu-aarch64 with the F flag, so nothing
# from the host is copied into the chroot), its exit code reported the way
# game_monitor reads it.
set -u
S=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
ORIGARGS=("$@")
CARD=""; RESTORE=""; SLOT=1; SECS=60; STRACE=0; FRESH=0; BRIDGE=0; BUS=0; WINDOW=0; PROG=/games/game; ARGS=()
H=${PAD_S3_HOME:-/var/lib/pad-s3}       # the rig's own files (it runs as root)
B=${PAD_S3_BUILD:-$H/build}
while [ $# -gt 0 ]; do
    case "$1" in
        --slot) SLOT=$2; shift ;;
        --secs) SECS=$2; shift ;;
        --strace) STRACE=1 ;;
        --fresh) FRESH=1 ;;
        --bridge) BRIDGE=1 ;;
        --bus) BUS=1 ;;
        --window) WINDOW=1; BRIDGE=1; BUS=1 ;;
        --prog) PROG=$2; shift ;;
        --restore) RESTORE=$2; shift ;;   # a save state (s3save.sh) instead of a boot
        --) shift; ARGS=("$@"); break ;;
        *) CARD=$1 ;;
    esac
    shift
done
[ -n "$CARD" ] || { echo "usage: s3run.sh CARD.raw [--slot N|auto] [--secs S] [--strace] [--fresh] [--bridge] [--bus] [--window]" >&2; exit 2; }
# PAD-2204: a replaced build lives in its folder's "older versions" (scripts/stern_library.py archive)
[ -e "$CARD" ] || [ ! -e "$(dirname "$CARD")/older versions/$(basename "$CARD")" ] || CARD="$(dirname "$CARD")/older versions/$(basename "$CARD")"
[ "$(id -u)" = 0 ] || { echo "[s3run] needs root (overlay mounts): wsl -u root -e bash s3run.sh ..." >&2; exit 2; }

# A BUILD FROM THESE SOURCES (PAD-1380). s3launch.sh (the app) rebuilds when the build's .srcsum no longer matches;
# rig and proof runs come here directly and ran a build from before PAD-1340 for days: no pad_nosync.so, so every
# game's first settings save called the real sync(), sat in D state for good, and wedged each later run until
# `wsl --shutdown`. Rebuild here the same way, one at a time machine-wide. BEFORE DEVMODE below: that looks for
# s3dev.so in $B, and a first run's empty $B sent the game to the old kernel path, where it aborts (PAD-2706).
if [ "$(cat "$B/.srcsum" 2>/dev/null)" != "$(bash "$S/s3build.sh" --sum)" ] || [ ! -e "$B/pad_nosync.so" ]; then
    mkdir -p "$B"
    echo "[s3run] the rig build in $B is not from these sources: putting the right one there"
    ( flock 9
      [ "$(cat "$B/.srcsum" 2>/dev/null)" = "$(bash "$S/s3build.sh" --sum)" ] && [ -e "$B/pad_nosync.so" ] \
          || bash "$S/s3build.sh" "$B" 2>&1 | sed -u 's/^/[s3build] /'
    ) 9>"$B.lock"
fi
[ -e "$B/pad_nosync.so" ] || { echo "[s3run] no $B/pad_nosync.so: the game's sync() would wedge WSL (bash s3build.sh)" >&2; exit 1; }

# THE HOST MODULES, LOADED HERE. Both are built from the same 6.6.87.2 tree as
# the self-built WSL kernel (docs/plans/spike3_emulation.md stages 3-4) and
# neither survives a WSL restart - which another rig's restart does at any
# time. So a run loads what it needs instead of failing on its absence.
#   cuse.ko      --bus: the CPU board's SPI chain is a CUSE device
#   i2c-stub.ko  PAD_S3_I2C: the amp/EEPROM bus. Chips: the TAS57xx amps and
#                EEPROMs (0x48 0x4c-0x4e 0x50-0x53) and the MAX9850 headphone
#                amp (0x10), whose register writes must read back.
KMOD=${PAD_S3_KMOD:-$H}
KTREE=$KMOD/kernel/WSL2-Linux-Kernel-linux-msft-wsl-6.6.87.2
# THE DEFAULT NEEDS NONE OF THIS (DEVMODE=preload): s3dev.so answers the SPI
# chain and the amp bus inside the game, so a stock WSL kernel and stock
# qemu-user run it. PAD_S3_DEV=0 (or no s3dev.so built) is the old path:
# s3spid over CUSE, i2c-stub, and the ioctl-patched qemu.
DEVMODE=preload
{ [ "${PAD_S3_DEV:-1}" = 0 ] || [ ! -e "$B/s3dev.so" ]; } && DEVMODE=kernel
export DEVMODE
if [ "$DEVMODE" = kernel ]; then
if [ "$BUS" = 1 ] && [ ! -e /dev/cuse ]; then
    insmod "$KTREE/fs/fuse/cuse.ko" 2>/dev/null && echo "[s3run] loaded cuse.ko"
    for i in $(seq 1 20); do [ -e /dev/cuse ] && break; sleep 0.1; done
fi
stub_bus() {          # the i2c-stub adapter's bus number, by NAME, not "0"
    local a
    for a in /sys/bus/i2c/devices/i2c-* /sys/class/i2c-adapter/i2c-*; do
        grep -q "SMBus stub driver" "$a/name" 2>/dev/null && { echo "${a##*-}"; return 0; }
    done
    return 1
}
if [ -n "${PAD_S3_I2C:-}" ] && [ ! -e "/dev/i2c-${PAD_S3_I2C}" ] || \
   { [ -z "${PAD_S3_I2C:-}" ] && ! stub_bus >/dev/null; }; then
    insmod "$KMOD/i2cstub/i2c-stub.ko" chip_addr=0x10,0x48,0x4c,0x4d,0x4e,0x50,0x51,0x52,0x53 2>/dev/null \
        && echo "[s3run] loaded i2c-stub.ko"
    [ -e /dev/i2c-0 ] || modprobe i2c-dev 2>/dev/null
    for i in $(seq 1 20); do stub_bus >/dev/null && break; sleep 0.1; done
fi
# UNSET = the stub bus, found by name: without an amp bus the TAS57xx init
# fails and the game aborts at xifo.cpp:72 a minute in (every proof run set
# PAD_S3_I2C=0 by hand; the Emulate tab's launcher sets nothing)
[ -n "${PAD_S3_I2C:-}" ] || PAD_S3_I2C=$(stub_bus) || PAD_S3_I2C=""
else
    PAD_S3_I2C=""                      # the amp bus is s3dev.so's
fi
export PAD_S3_I2C

TREE=$(python3 "$S/s3store.py" path "$CARD") || {
    echo "[s3run] the card is not in the Spike 3 store yet: s3store.py build $CARD" >&2; exit 1; }
# A MULTI-BOOT CARD (PAD-1263, MULTIBOOT.md): /games/game is the boot menu's
# hook and every image's games tree is whole under games/pad/imgN. The game
# itself still starts from /games/game (the hook runs the menu and becomes the
# chosen image's game); the readers on this side (switch list, bridge,
# playfield) read the tree of PAD_S3_IMAGE, else the menu's default= image.
GT=$TREE/games
if [ -f "$TREE/games/pad/images.conf" ]; then
    MB_IMG=${PAD_S3_IMAGE:-$(awk -F= '/^[ 	]*default[ 	]*=/ { gsub(/[^0-9]/, "", $2); print $2; exit }' "$TREE/games/pad/images.conf")}
    MB_DIR=$(awk -F'|' -v want="${MB_IMG:-0}" '/^[ 	]*image[ 	]*=/ { if (i == want) { sub(/^[ 	]*image[ 	]*=[ 	]*/, "", $1); gsub(/[ 	]+$/, "", $1); print $1; exit } i++ }' "$TREE/games/pad/images.conf")
    case "$MB_DIR" in ""|*/*|.*) MB_DIR=img0 ;; esac
    [ -e "$TREE/games/pad/$MB_DIR/game" ] || MB_DIR=img0
    GT=$TREE/games/pad/$MB_DIR
    echo "[s3run] multi-boot card: the menu runs first; the host side reads image ${MB_IMG:-0} ($MB_DIR)"
    # the hook's and the menu's log where this side can read it: the slot's
    # /data overlay, the place a machine keeps it too
    export PADSELECT_LOG=/data/padselect.log
fi
# PAD-1272: the game PROGRAM, what the readers on this side (switch list, bridge, playfield) read: the file
# /games/game names. On a card with modes /games/game is the hook (pad/padmode/padmode.sh) and the stock
# link is kept in pad/padmode/game.target.
GL=$(readlink "$GT/game")
[ "$GL" = pad/padmode/padmode.sh ] && GL=$(cat "$GT/pad/padmode/game.target" 2>/dev/null)
case "$GL" in
    /games/*) GPROG=$GT/${GL#/games/} ;;
    /*|"")    GPROG=$GT/game ;;
    *)        GPROG=$GT/$GL ;;
esac
# PAD-1705: --slot auto = the lowest free ad-hoc slot (s3slot.sh free), so proof runs reuse
# slot numbers instead of climbing to 251
# (and re-run with the number, so the run's command line names its slot like any other's:
# s3launch.sh --stop N and the reaper find it by that)
if [ "$SLOT" = auto ]; then
    SLOT=$(bash "$S/s3slot.sh" free)
    ARGV=(); prev=""
    for a in "${ORIGARGS[@]}"; do
        [ "$prev" = --slot ] && [ "$a" = auto ] && a=$SLOT
        ARGV+=("$a"); prev=$a
    done
    exec bash "$0" "${ARGV[@]}"
fi
case "$SLOT" in ""|*[!0-9]*) echo "[s3run] --slot wants a number or auto, not '$SLOT'" >&2; exit 2 ;; esac
SD=/var/tmp/pad-s3/slot$SLOT
LOG=$SD/run.log
# PAD-1705: THE SLOT'S LOCK, held for this script's life. The reaper (s3slot.sh) clears only a
# slot whose lock is free; it holds the lock while it clears one, so wait it out. The lock is
# handed to a keeper that lives exactly as long as this script (killed outright too) and
# dropped here, so no helper inherits it: a python helper that outlived a kill -9 by minutes
# kept a dead slot "live" while it held an inherited copy. (Helpers that name the slot still
# count as live: s3slot.sh looks for them by name.)
mkdir -p /var/tmp/pad-s3/.lock
exec 8>"/var/tmp/pad-s3/.lock/slot$SLOT"
flock -w 20 -x 8 || echo "[s3run] slot $SLOT: its lock is held by another run; going on" >&2
( while [ -d "/proc/$$" ]; do sleep 2; done ) < /dev/null > /dev/null 2>&1 &
exec 8>&-
[ "$FRESH" = 1 ] && rm -rf --one-file-system "$SD" "$SD.load"
mkdir -p "$SD" && touch "$SD"
# PAD-2616: the app's drawn room follows a run that has PAD's code; nothing is known of this one yet
export ROOM_SRC="$S/../spike2_emu/rig_room.sh"           # read in the namespace below too
. "$ROOM_SRC"
room_clear "$SD"
room_back() {   # a saved game is back: followed when it has PAD's code in it
    if grep -q padmode.so "/proc/$GPID/maps" 2>/dev/null; then room_again "$SD" "$SD/connectivity.up/dump/mode.log"
    else room_clear "$SD"; fi
}
# ...and clear what earlier runs left (a run killed outright, or one that crashed), in the
# background: nice, without this run's lock, its log in /var/tmp/pad-s3/reap.log
( nice -n 10 bash "$S/s3slot.sh" reap --except "$SLOT" >> /var/tmp/pad-s3/reap.log 2>&1 & )
echo "[s3run] card tree $TREE, slot $SLOT ($SD)"
# PAD-1296: TRY IT'S OWN SOUNDS. A mode's own sounds are records appended to the card's image.bin
# (plugins/stern/spike3_modes.py); Try it hands them over as a patch in its mode files,
# $PAD_S3_MODE_FILES/games.patch/patches: one "<path in /games>|<cut>|<head>|<tail>" line per file -
# the card's file cut at <cut>, then <tail>, its first 0x80 bytes <head>. It is built here in the
# slot's /games overlay from the store's copy (a local copy, not 1 GB over 9p), and taken away
# again at the next run's start (games.patched), so a later run sees the card's own file.
if [ -f "$SD/games.patched" ]; then
    while IFS= read -r f; do [ -n "$f" ] && rm -f "$SD/games.up/$f"; done < "$SD/games.patched"
    rm -f "$SD/games.patched"
fi
# PAD-2115: THE EMULATE TAB'S OVERRIDE SET (plugins/stern/spike3_write.py write_overrides) comes the same
# way, with or without a mode runtime: a project's edits run without a card being built. Its in-place edits
# are "<path>|ranges|<file>|" lines - the card's file with <file>'s "<offset u64><length u32><bytes>"
# records written over it.
GPATCH=${PAD_S3_MODE_FILES:+$PAD_S3_MODE_FILES/games.patch}
if [ -n "$GPATCH" ] && [ -f "$GPATCH/patches" ]; then
    while IFS='|' read -r rel cut head tail; do
        case "$rel" in ""|/*|*..*) continue ;; esac
        if [ "$cut" = ranges ]; then
            case "$head" in ""|/*|*..*) continue ;; esac
            dst=$SD/games.up/$rel
            mkdir -p "$(dirname "$dst")"
            if cp "$TREE/games/$rel" "$dst" && python3 - "$GPATCH/$head" "$dst" <<'PYEOF'
import struct, sys
src = open(sys.argv[1], "rb").read()
with open(sys.argv[2], "r+b") as f:
    i = 0
    while i < len(src):
        off, n = struct.unpack_from("<QI", src, i)
        i += 12
        f.seek(off)
        f.write(src[i:i + n])
        i += n
PYEOF
            then
                echo "$rel" >> "$SD/games.patched"
                echo "[s3run] /games/$rel: your edits put in ($(stat -c %s "$GPATCH/$head") bytes of changes)"
            else
                rm -f "$dst"
                echo "[s3run] /games/$rel: your edits could NOT be put in; the card's own file runs" >&2
            fi
            continue
        fi
        # PAD-1284: "<path>|whole|<file>|": a scene the modes' screens and clips rewrote, or a new file
        # (a mode's clip), put in whole - and taken away at the next run's start like a patch
        if [ "$cut" = whole ]; then
            case "$head" in ""|/*|*..*) continue ;; esac
            dst=$SD/games.up/$rel
            mkdir -p "$(dirname "$dst")"
            if cp "$GPATCH/$head" "$dst"; then
                echo "$rel" >> "$SD/games.patched"
                echo "[s3run] /games/$rel: put in whole ($(stat -c %s "$dst") bytes)"
            else
                rm -f "$dst"
                echo "[s3run] /games/$rel: could NOT be put in whole; the card's own file runs" >&2
            fi
            continue
        fi
        case "$cut" in ""|*[!0-9]*) continue ;; esac
        dst=$SD/games.up/$rel
        mkdir -p "$(dirname "$dst")"
        if cp "$TREE/games/$rel" "$dst" && truncate -s "$cut" "$dst" && cat "$GPATCH/$tail" >> "$dst" \
                && dd if="$GPATCH/$head" of="$dst" conv=notrunc status=none; then
            echo "$rel" >> "$SD/games.patched"
            echo "[s3run] /games/$rel: the modes' own sounds added ($(stat -c %s "$dst") bytes)"
        else
            rm -f "$dst"
            echo "[s3run] /games/$rel: the modes' own sounds could NOT be added; the card's own file runs" >&2
        fi
    done < "$GPATCH/patches"
fi

# PAD_S3_PIVOT=1: a CHECKPOINTABLE run (PAD-1147, save states). criu cannot
# dump a chroot'd task ("The root task has another root than mntns"), nor one
# that is not its pid namespace's init or whose session leader is outside it,
# so the game becomes pid 1 of the namespace, its own session (setsid), its
# root pivoted (Spike 2's PAD_PIVOT recipe, run_game.sh). Decided here, where
# the static busybox (to drop the host tree after the pivot) and the static
# qemu-aarch64 (exec'd explicitly: binfmt's interpreter lives on the host
# tree the pivot drops) are checked.
PIVOT=0
# NATIVE (PAD-2186): an aarch64 host - an Apple silicon Mac's container - runs the
# card's aarch64 game as it is, with no qemu-user in between (and no binfmt entry,
# which that host has none of for its own architecture).
NATIVE=0
[ "$(uname -m)" = aarch64 ] && NATIVE=1
# static_elf FILE: an ELF with no program interpreter (static or static-pie:
# Ubuntu's qemu-aarch64-static is the latter, which `file` words differently)
static_elf() {
    python3 - "$1" <<'PYEOF' 2>/dev/null
import struct, sys
b = open(sys.argv[1], "rb").read(1 << 16)
if b[1:4] != b"ELF" or b[0] != 0x7f or b[4] != 2: sys.exit(1)
phoff, = struct.unpack_from("<Q", b, 32); phes, phn = struct.unpack_from("<HH", b, 54)
sys.exit(1 if any(struct.unpack_from("<I", b, phoff + i * phes)[0] == 3 for i in range(phn)) else 0)
PYEOF
}
# On by default for a window run (the Emulate tab's), off for a headless one
# unless asked; PAD_S3_PIVOT=0 turns it off.
. "$S/../spike2_emu/padpath.sh" 2>/dev/null
# The sound player and the playfield window are Windows programs: put WSL's
# handler for those back when another distro's boot dropped it (PAD-2636).
if pad_is_wsl && [ -f "${PAD_RUNTIME_MANIFEST:-/etc/pad-runtime.json}" ] && ! pad_interop_on; then
    bash "$S/../spike2_emu/runtimearm.sh" --interop 2>&1 | sed 's/^/[s3run] /'
fi
CRIU=${CRIU:-$(pad_criu 2>/dev/null)}
SAVES=0
if [ -n "$RESTORE" ]; then
    SAVES=1                            # a restored game is a pivoted one
elif [ "${PAD_S3_PIVOT:-$WINDOW}" = 1 ]; then
    QSTATIC=$(command -v qemu-aarch64-static 2>/dev/null)
    BBX=/bin/busybox
    if [ "$DEVMODE" = kernel ]; then
        echo "[s3run] save states are off: the kernel device path (CUSE, i2c-stub) cannot be checkpointed"
    elif [ "$NATIVE" = 1 ]; then
        # an aarch64 host runs the game itself: no qemu to carry across the pivot
        QSTATIC=""
        if ! static_elf "$(readlink -f "$BBX")"; then
            echo "[s3run] save states are off: no static busybox at /bin/busybox (apt install busybox-static)"
        else
            PIVOT=1; SAVES=1
            echo "[s3run] checkpointable run (pivot_root, the game run natively): save states on"
        fi
    elif [ -z "$QSTATIC" ] || ! static_elf "$(readlink -f "$QSTATIC")"; then
        echo "[s3run] save states are off: no static qemu-aarch64 (apt install qemu-user-static)"
    elif ! static_elf "$(readlink -f "$BBX")"; then
        echo "[s3run] save states are off: no static busybox at /bin/busybox (apt install busybox-static)"
    else
        PIVOT=1; SAVES=1
        echo "[s3run] checkpointable run (pivot_root, explicit qemu): save states on"
    fi
fi
if [ "$SAVES" = 1 ] && [ ! -x "${CRIU:-}" ]; then
    SAVES=0
    echo "[s3run] save states are off: no criu on this PC (s3launch.sh --setup builds it)"
fi
export PIVOT QSTATIC BBX NATIVE

# --bridge: the display (stage 2). s3build.sh's three guest libraries go into
# this slot's overlay - libGLESv2/libEGL over the card's Mesa ones, s3kms.so
# preloaded - and its own padglhost renders the ring headless (surfaceless EGL
# on the GPU) and dumps every 30th frame to $SD/frames as PNG.
HOSTPID=""; AS_USER=(); HDENV=()
HD_SHM=/dev/shm/padvidhd-s3-$SLOT          # the bigger frames (PAD-2532): in memory, gone when the run ends
# a run killed from outside (its session ended) leaves its setsid helpers
# behind; an old padglhost kept dumping its own frames into this slot's
# fresh frames dir for hours, and the "newest" frame was then a stale one
for p in "padglhost $SD/padgl.ring" "s3bridge.py $SD( |\$)" "s3vidhost.py $SD( |\$)" "s3press.py (auto|watch)guide $SLOT( |$)" "s3keys.py $SLOT( |\$)"; do
    pkill -f "$p" 2>/dev/null && echo "[s3run] stopped a leftover: $p"
done
rm -f "$HD_SHM"
# A START WITHOUT THE BOOT (PAD-2381, s3warm.py). An app start (PAD_WARM=1, s3launch.sh) keeps the state of the game as
# its boot reaches attract, once per title. The next start loads it when every edit since is one the game takes from the
# file later, or one that can be put into the state (sound, video, picture); anything else boots, and says what it was.
# Not for a run that picks a save, a card with more than one game, or a debugging run.
WARMABLE=0; WARMLOAD=0
if [ "${PAD_WARM:-0}" = 1 ] && [ "$SAVES" = 1 ] && [ "$WINDOW" = 1 ] && [ "$BRIDGE" = 1 ] && [ -z "$RESTORE" ] \
        && [ "$STRACE" = 0 ] && [ "${#ARGS[@]}" = 0 ] && [ ! -f "$TREE/games/pad/images.conf" ]; then
    WARMABLE=1
    if [ "$FRESH" != 1 ] && python3 "$S/s3warm.py" open "$SLOT" "$TREE" "$GPROG" "$B"; then
        RESTORE=$SD.load; WARMLOAD=1
        echo "[s3run] progress boot 50 Loading the saved boot"
    fi
fi
if [ "$BRIDGE" = 1 ]; then
    for f in libGLESv2.so.2 libEGL.so.1 s3kms.so padglhost; do
        [ -e "$B/$f" ] || { echo "[s3run] --bridge needs $B/$f: bash s3build.sh" >&2; exit 1; }
    done
    rm -rf "$SD/frames" "$SD/padgl.ring"; mkdir -p "$SD/frames"
    # THIS TITLE'S SWITCH LIST BEFORE THE WINDOW OPENS (PAD-1213). The window
    # binds its keys by it and latches the coin door and the trough as it
    # opens; the bridge only writes it a second or so later, so the window
    # used to open on the slot's list from the LAST run - another title's -
    # and hold those ids closed while this game booted: on Transformers its
    # JUMPER LVDS RESOLUTION 1 (Guided Setup came up at the other resolution),
    # two slingshots, a flipper EOS. The stale list goes; the new one is the
    # bridge's own derivation, written again (the same) when the bridge starts.
    rm -rf "$SD/tables" "$SD/switches.json"; mkdir -p "$SD/tables"
    python3 "$S/s3bridge.py" --switches "$SD" "$GPROG" 2>&1 | tail -1
    # 40 frames, or unbounded with --bus: s3press.py autoguide prunes them
    MAXFR=40; [ "$BUS" = 1 ] && MAXFR=1000000
    # --window: the game on screen, in Spike 2's renderer window, whose
    # keyboard (padsw.h) s3keys.py carries onto this rig's switches; the
    # window binds its keys by the title's own names from the
    # switch_list.txt s3bridge writes (PAD_TABLES/PAD_GAME). Without it the
    # renderer is headless (surfaceless EGL) and only dumps frames.
    if [ "$WINDOW" = 1 ]; then
        # A HIDDEN RUN (PAD_HIDDEN=1) IS THE SAME MACHINE ON A PRIVATE DISPLAY
        # (PAD-2254, watch.sh's PAD-230): its game window goes on this rig's
        # own Xvfb and no playfield window is asked for, so a session's Try it
        # puts nothing on David's desktop. glshot.sh and the picture checks
        # read the guest's frames either way.
        if [ "${PAD_HIDDEN:-0}" = 1 ]; then
            if ! HID_N=$(pad_hidden_display "$SLOT"); then
                echo "[s3run] PAD_HIDDEN=1: no private X display for rig $SLOT" >&2
                exit 1
            fi
            if ! grep -qa "@/tmp/.X11-unix/X$HID_N\$" /proc/net/unix 2>/dev/null; then
                if ! command -v Xvfb >/dev/null 2>&1; then
                    echo "[s3run] PAD_HIDDEN=1 needs Xvfb, which is not installed:" \
                         "apt-get install -y xvfb" >&2
                    exit 1
                fi
                rm -f "/tmp/.X$HID_N-lock" 2>/dev/null
                HID_READY=$(mktemp)
                setsid Xvfb -nolisten tcp ":$HID_N" -screen 0 1920x1080x24 -ac \
                    -displayfd 3 3>"$HID_READY" </dev/null >/dev/null 2>&1 &
                for i in $(seq 1 50); do [ -s "$HID_READY" ] && break; sleep 0.1; done
                if [ ! -s "$HID_READY" ]; then
                    rm -f "$HID_READY"
                    echo "[s3run] PAD_HIDDEN=1: the private X display :$HID_N" \
                         "did not come up in 5 s" >&2
                    exit 1
                fi
                rm -f "$HID_READY"
            fi
            export DISPLAY=":$HID_N"
            unset WAYLAND_DISPLAY
            echo "[s3run] hidden: the game window is on private display :$HID_N"
        fi
        # dump/ is what the virtual playfield window reads and writes (padsw,
        # padled - Spike 2's padpath.dump()); its switch helper runs as the
        # WSL user, not root, so the block is everyone's to write
        rm -rf "$SD/dump" "$SD/guided.state"; mkdir -p "$SD/dump" "$SD/tables"; chmod 777 "$SD/dump"
        # the playfield window's helpers (plunge.py, swhold.py...) run in WSL
        # and look for the title's tables under dump/tables (padpath.tables());
        # without this they fell back to godzilla_pro's switch ids
        ln -sfn "$SD/tables" "$SD/dump/tables"
        # PAD_PAUSE_KEEPER=1 (PAD-1183): Pause / F9 - in this window or the
        # playfield's - is asked of s3keys.py, which runs as root beside the
        # game and stops it; the renderer is the desktop user and may not.
        #
        # A second screen (PAD-1199: Fallout's Pip-Boy, on the other HDMI
        # output) gets the renderer's display-2 window, opened at half the
        # render size beside the game window - it renders 1920x1080 like the
        # backbox, and a second full-size window would cover the desktop.
        W2=${PAD_GL2_WIN_W:-$(( ${PAD_S3_W:-1920} / 2 ))}
        H2=${PAD_GL2_WIN_H:-$(( ${PAD_S3_H:-1080} / 2 ))}
        # WHERE THE GAME WINDOW GOES (PAD-1201; Spike 2's PAD-811, watch.sh):
        # the Emulate tab's display setting - full screen on a monitor, a
        # rectangle, borderless - is display.conf on the rig board, read live
        # by padglhost. Spike 3 never passed it, so its backbox always opened
        # as a framed 1920x1080 window wherever the desktop put it, whatever
        # the user had chosen. A hidden run (PAD_HIDDEN=1, a private display)
        # leaves it alone, as watch.sh does.
        # PAD_SLOT: the renderer remembers where its window was left in
        # ~/.pad_windows.rig<N> by its slot, and without it every Spike 3
        # run - a hidden one on a private display too - wrote the base rig's
        # ~/.pad_windows, the spot David's own game window comes back to.
        if [ "${PAD_HIDDEN:-0}" != 1 ] && [ -z "${PAD_DISPLAY_CONF:-}" ] && type pad_board_dir >/dev/null 2>&1; then
            PAD_DISPLAY_CONF="$(pad_board_dir)/display.conf"
        fi
        # PAD-2186: the windows say "fallout_le - Stern Spike 3 emulator", not "game - Stern Spike 2 emulator"
        TGAME=$(basename "$CARD"); TGAME=${TGAME%%.*}; TGAME=${TGAME%%-*}
        RENV=(PAD_GL_WINDOW=1 PAD_SW_SHM="$SD/dump/padsw" PAD_TABLES="$SD/tables" PAD_GAME=game
              PAD_GAME_TITLE="$TGAME" PAD_EMU_LABEL="Spike 3"
              PAD_GL2_WIN_W=$W2 PAD_GL2_WIN_H=$H2 PAD_DISPLAY_CONF="${PAD_DISPLAY_CONF:-}"
              PAD_SLOT="$SLOT" PAD_PAUSE_KEEPER=1)
        # AS THE DESKTOP'S USER, NOT ROOT (watch.sh learned it first): as
        # root, padglhost cannot attach to the WSLg X server's shared memory -
        # "MESA: error: Failed to attach to x11 shm" on repeat, 0.5 fps, a
        # black window. The X socket's owner is that user; the slot directory
        # becomes theirs so the renderer can make its ring (root still writes
        # anything in it).
        XU=$(stat -c %U "/tmp/.X11-unix/X${DISPLAY#*:}" 2>/dev/null | head -1)
        XU=${XU%%.*}
        if [ "$(id -u)" = 0 ] && [ -n "$XU" ] && [ "$XU" != root ] && id -u "$XU" >/dev/null 2>&1; then
            chown "$XU" "$SD" "$SD/frames"
            AS_USER=(runuser -u "$XU" --)
            echo "[s3run] the window, as $XU (the X display's owner)"
        fi
    else
        RENV=(-u DISPLAY -u WAYLAND_DISPLAY EGL_PLATFORM=surfaceless)
    fi
    # WHICH GPU (PAD-1881). Mesa's d3d12 renders on DXCore's adapter 0, and on a
    # machine with an integrated GPU as well as a discrete one that is often the
    # integrated one: on David's 9800X3D + RTX 5090 every Spike 3 run rendered on
    # the Radeon iGPU, which draws on system RAM - the same RAM qemu runs the game
    # out of - and the game stalled and fell behind. Spike 2's watch.sh has picked
    # the fast GPU since PAD-258; this is the same gpupick.py (it prints nothing
    # with one adapter or no DXCore, leaving Mesa's choice). A caller's
    # PAD_GL_ADAPTER wins; PAD_GL_ADAPTER=default keeps Mesa's own pick.
    if [ -z "${PAD_GL_ADAPTER:-}" ] && [ "${GALLIUM_DRIVER:-d3d12}" = d3d12 ]; then
        PAD_GL_ADAPTER=$(python3 "$S/../spike2_emu/gpupick.py" 2>/dev/null)
    fi
    [ "${PAD_GL_ADAPTER:-}" = default ] && PAD_GL_ADAPTER=
    if [ -n "${PAD_GL_ADAPTER:-}" ]; then
        RENV+=(MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER")
        echo "[s3run] rendering on the $PAD_GL_ADAPTER"
    fi
    # PAD-2532 "Sharper picture": "0", or "<size> <scale> <store>" from the app's setting. The game's own screens are
    # drawn that much bigger (PAD_GL_SCALE_TARGETS), and s3vidhost.py decodes each clip's bigger copy into PAD_VID_HD_SHM.
    # These screens are 1920x1080, so 1080p is a scale of 1: nothing to do.
    HDENV=()
    read -r HD_SIZE HD_BY HD_STORE < <(python3 "$S/../spike2_emu/hdvideo.py" --fb "${PAD_S3_W:-1920}x${PAD_S3_H:-1080}" \
        --conf "${PAD_HDVIDEO_CONF:-$(pad_board_dir)/hdvideo.conf}" 2>/dev/null)
    case "${HD_SIZE:-0}:${HD_BY:-1}" in
        0:*|*:1|*:1.000000) ;;
        *)  HDENV=(PAD_VID_HD_SHM="$HD_SHM" PAD_VID_HD_SIZE="$HD_SIZE" PAD_VID_HD_STORE="$HD_STORE")
            RENV+=(PAD_GL_SCALE="$HD_BY" PAD_GL_SCALE_TARGETS=1 PAD_VID_HD_SHM="$HD_SHM")
            echo "[s3run] sharper picture: ${HD_SIZE}p, the screen is drawn $HD_BY times the game's size" ;;
    esac
    # PAD-2149: the Machine screen the window is drawn through (Emulate's tick, PAD-408)
    [ -n "${PAD_SCREEN_GLSL:-}" ] && RENV+=(PAD_SCREEN_GLSL="$PAD_SCREEN_GLSL")
    "${AS_USER[@]}" env "${RENV[@]}" GALLIUM_DRIVER=${GALLIUM_DRIVER:-d3d12} \
        PAD_GL_W=${PAD_S3_W:-1920} PAD_GL_H=${PAD_S3_H:-1080} PAD_GL_DUMP="$SD/frames" \
        PAD_GL_FRAME_EVERY=${PAD_GL_FRAME_EVERY:-30} PAD_GL_MAX_FRAMES=${PAD_GL_MAX_FRAMES:-$MAXFR} \
        PAD_VID_SHM="$SD/padvid.shm" \
        setsid "$B/padglhost" "$SD/padgl.ring" > "$SD/padglhost.log" 2>&1 &
    HOSTPID=$!
    for i in $(seq 1 100); do [ -s "$SD/padgl.ring" ] && break; sleep 0.1; done
    [ -s "$SD/padgl.ring" ] || { echo "[s3run] padglhost made no ring:"; tail -5 "$SD/padglhost.log"; kill -9 $HOSTPID; exit 1; }
    # the GPU it really got: padglhost prints "[padglhost] <renderer> | <GL version>"
    # once its context is up, which can be a moment after the ring appears
    for i in $(seq 1 30); do grep -aq ' | OpenGL' "$SD/padglhost.log" && break; sleep 0.1; done
    echo "[s3run] renderer up: $(grep -a -m1 ' | OpenGL' "$SD/padglhost.log" | sed 's/^\[padglhost\] //')"
fi

# --bus: the node bus side of the CPU board (stage 4). Two host stand-ins, one
# per slot, bound over the chroot's device nodes:
#   /dev/spidev4.0  s3spid (CUSE char device; the game's spidev ioctls reach it
#                   through the qemu-spi-ioctls.patch translation) -> $SD/spi.log
#                   Its inputs (the cabinet switches) read 0xff at rest,
#                   PAD_S3_SPI_IDLE to change: at 0x00 every button reads HELD and
#                   the game boots straight into its service path (Tech Alerts).
#   /dev/ttyAMA5    s3bridge.py (a pty: the RP2040 netbridge board, answering
#                   its host UART as its own firmware does) -> $SD/bridge.log
# Needs cuse.ko loaded on the host (built from the same kernel tree as
# i2c-stub; see docs/plans/spike3_emulation.md stage 4).
BUSPIDS=""
DEVBINDS=""
RUNBINDS=""
if [ "$BUS" = 1 ]; then
    rm -f "$SD/spi.log" "$SD/bridge.log" "$SD/bridge.path" "$SD/nodesw"
    # the cabinet inputs, live: 8 bytes, every one at rest; s3press.py
    # presses a button by clearing its bit (active low) while the game runs
    python3 -c "import sys; open(sys.argv[1],'wb').write(bytes([int(sys.argv[2],0)])*8)" \
        "$SD/spi.in" "${PAD_S3_SPI_IDLE:-0xff}"
    # ...and what was last sent down that chain: its last byte switches the node boards' power (PAD-2793)
    rm -f "$SD/spi.out"
    if [ "$DEVMODE" != kernel ]; then printf '\0\0' > "$SD/spi.out"; chmod 666 "$SD/spi.out"; fi
    if [ "$DEVMODE" = kernel ]; then
        [ -e /dev/cuse ] || { echo "[s3run] --bus needs /dev/cuse (insmod cuse.ko)" >&2; exit 1; }
        [ -x "$B/s3spid" ] || { echo "[s3run] --bus needs $B/s3spid: bash s3build.sh" >&2; exit 1; }
        SPIDEV=pad-s3spi-slot$SLOT
        "$B/s3spid" -f --name=$SPIDEV --log="$SD/spi.log" --idle=${PAD_S3_SPI_IDLE:-0xff} --input="$SD/spi.in" > "$SD/s3spid.out" 2>&1 &
        BUSPIDS="$!"
    fi
    [ "$WINDOW" = 1 ] && export PAD_S3_PADLED="$SD/dump/padled" PAD_S3_SWTRACE=${PAD_S3_SWTRACE:-1}
    # PAD-2469: PAD_S3_LAMPS=1 keeps the lamps (and builds the playfield's tables, below) in a run with no window
    [ "${PAD_S3_LAMPS:-0}" = 1 ] && mkdir -p "$SD/dump" && export PAD_S3_PADLED="$SD/dump/padled"
    python3 "$S/s3bridge.py" "$SD" "$GT/spike3/netbridge/netbridge.elf" "$GPROG" > "$SD/s3bridge.out" 2>&1 &
    BUSPIDS="$BUSPIDS $!"
    # the video decoder (stage 5): s3vid.so hands the game's HEVC/H.264
    # packets to it and its I420 frames go to padglhost through padvid.shm
    rm -f "$SD/s3vid.feed" "$SD/padvid.shm" "$SD/s3vidhost.log"
    env "${HDENV[@]}" python3 "$S/s3vidhost.py" "$SD/s3vid.feed" "$SD/padvid.shm" "$SD/s3vidhost.log" "$TREE" > "$SD/s3vidhost.out" 2>&1 &
    BUSPIDS="$BUSPIDS $!"
    # up to 30 s (PAD_S3_BRIDGE_WAIT): the bridge reads the netbridge image
    # first, which a busy or slow host (a Mac's container, PAD-2186) can take
    # more than 5 s over
    for i in $(seq 1 $(( ${PAD_S3_BRIDGE_WAIT:-30} * 10 ))); do
        { [ "$DEVMODE" != kernel ] || [ -e /dev/$SPIDEV ]; } && [ -s "$SD/bridge.path" ] && break; sleep 0.1
    done
    if [ "$DEVMODE" = kernel ]; then
        [ -e /dev/$SPIDEV ] || { echo "[s3run] s3spid made no /dev/$SPIDEV:"; tail -3 "$SD/s3spid.out"; kill $BUSPIDS; exit 1; }
    fi
    [ -s "$SD/bridge.path" ] || { echo "[s3run] s3bridge made no pty:"; tail -3 "$SD/s3bridge.out"; kill $BUSPIDS; exit 1; }
    if [ "$DEVMODE" = kernel ]; then
        DEVBINDS="spidev4.0=/dev/$SPIDEV ttyAMA5=$(cat "$SD/bridge.path")"
    else
        DEVBINDS="ttyAMA5=$(cat "$SD/bridge.path")"    # spidev4.0: s3dev.so
    fi
    for i in $(seq 1 50); do [ -s "$SD/padvid.shm" ] && [ -s "$SD/s3vid.feed" ] && break; sleep 0.1; done
    chmod 666 "$SD/padvid.shm" 2>/dev/null     # the renderer may be the desktop user
    if [ -s "$SD/padvid.shm" ] && [ -s "$SD/s3vid.feed" ]; then
        RUNBINDS="s3vid=$SD/s3vid.feed padvid=$SD/padvid.shm"
    else
        echo "[s3run] no video decoder: $(tail -2 "$SD/s3vidhost.out")"
    fi
    if [ "$DEVMODE" != kernel ]; then                  # s3dev.so reads it live
        RUNBINDS="${RUNBINDS:+$RUNBINDS }padspi=$SD/spi.in padspiout=$SD/spi.out"
    fi
    echo "[s3run] node bus up: $DEVBINDS"
    # GUIDED SETUP, walked by the harness: the game holds a fresh machine (and
    # this one on every boot) on its operator screen until Save & Exit is
    # pressed. s3press.py watches the frame dumps and presses BACK + SELECT
    # (the coin-door buttons on the SPI chain) whenever it comes up, pruning
    # old dumps as it goes. PAD_S3_AUTOGUIDE=0 leaves the screen alone.
    if [ "${PAD_S3_LAMPS:-0}" = 1 ] && [ "$WINDOW" != 1 ]; then
        TITLE=$(basename "$(dirname "$GPROG")")
        for i in $(seq 1 50); do [ -s "$SD/tables/game/switch_list.txt" ] && break; sleep 0.1; done
        python3 "$S/s3pf.py" "$GPROG" "$TREE" "$TITLE" "$SD/tables/$TITLE" \
            "$SD/tables/game/switch_list.txt" 2>&1 | sed 's/^/[s3run] /'
    fi
    if [ "$WINDOW" = 1 ]; then
        for i in $(seq 1 50); do [ -s "$SD/dump/padsw" ] && break; sleep 0.1; done
        chmod 666 "$SD/dump/padsw" 2>/dev/null
        python3 "$S/s3keys.py" "$SLOT" "$SD/dump/padsw" "$SD/tables/game/switch_list.txt" \
            > "$SD/s3keys.log" 2>&1 &
        BUSPIDS="$BUSPIDS $!"
        # the boot's progress for the Emulate tab's footer ([s3run] progress);
        # a run that loads a state has no boot to follow (PAD-2381)
        if [ -z "$RESTORE" ]; then
            python3 "$S/s3prog.py" "$SD" &
            BUSPIDS="$BUSPIDS $!"
        elif [ "$WARMLOAD" = 0 ]; then
            echo "[s3run] progress boot 50 Loading the save state"
        fi
        # THE VIRTUAL PLAYFIELD: Spike 2's window (playfield.py) on this run,
        # its layout and pictures from the card's own device records
        # (s3pf.py), its lamps from the node bus (s3leds.py via s3bridge). The
        # window is a Windows program the app opens on this line, as for a
        # Spike 2 run whose WSL cannot start one itself.
        if [ "${PAD_S3_PLAYFIELD:-1}" = 1 ]; then
            TITLE=$(basename "$(dirname "$GPROG")")
            for i in $(seq 1 50); do [ -s "$SD/tables/game/switch_list.txt" ] && break; sleep 0.1; done
            python3 "$S/s3pf.py" "$GPROG" "$TREE" "$TITLE" "$SD/tables/$TITLE" \
                "$SD/tables/game/switch_list.txt" 2>&1 | sed 's/^/[s3run] /'
            chmod -R a+rX "$SD/tables" 2>/dev/null
            if [ -s "$SD/tables/$TITLE/device_xy.txt" ] && [ "${PAD_S3_BOX:-0}" = 1 ] && [ "${PAD_HIDDEN:-0}" != 1 ]; then
                # THE MAC'S CONTAINER (PAD-2186): no Windows app to open the
                # window, so it opens here, on the box's own display beside
                # the game's, as watch.sh opens a Spike 2 run's in there
                PAD_ROOT="$SD" PAD_TABLES="$SD/tables" PAD_LOGDIR="$SD" PAD_SLOT="$SLOT" \
                    setsid "${AS_USER[@]}" python3 "$S/../spike2_emu/playfield.py" "$TITLE" \
                    $( [ "$SAVES" = 1 ] && echo --savestates ) --pad-slot="$SLOT" \
                    </dev/null > "$SD/playfield.log" 2>&1 &
                BUSPIDS="$BUSPIDS $!"
                echo "[s3run] virtual playfield window opening (log $SD/playfield.log)"
            elif [ -s "$SD/tables/$TITLE/device_xy.txt" ] && [ "${PAD_HIDDEN:-0}" != 1 ]; then
                # (a hidden run builds the tables its helpers use, but asks
                # the app for no window - PAD-2254)
                echo "PAD_PLAYFIELD_WINDOWS_LAUNCH game=$TITLE savestates=$SAVES" \
                     "root=$(wslpath -w "$SD" 2>/dev/null)" \
                     "tables=$(wslpath -w "$SD/tables" 2>/dev/null)" \
                     "slot=$SLOT root_wsl=$SD" \
                     "logdir=$(wslpath -w "$SD" 2>/dev/null)"
            fi
        fi
    fi
    if [ "$BRIDGE" = 1 ] && [ "${PAD_S3_AUTOGUIDE:-1}" != 0 ]; then
        # a window run is the user's (David, PAD-1090: no automatic Guided
        # Setup): watchguide never presses a button - it only says when
        # Guided Setup is on the screen, for the footer and the playfield
        # window. A headless run (tests, nobody to press) walks it, and so
        # does a run a Visual Pinball table started (PAD-1560:
        # PAD_S3_AUTOGUIDE=walk) - its player is at the table, which has no
        # way to reach the game's service buttons for Save & Exit.
        if [ "$WINDOW" = 1 ] && [ "${PAD_S3_AUTOGUIDE:-1}" != walk ]; then
            python3 "$S/s3press.py" watchguide "$SLOT" > "$SD/autoguide.log" 2>&1 &
        else
            python3 "$S/s3press.py" autoguide "$SLOT" > "$SD/autoguide.log" 2>&1 &
        fi
        BUSPIDS="$BUSPIDS $!"
    fi
fi
# PAD-2151: GAME SPEED and a true pause (s3speed.so). The control block - the speed asked for, the speed in
# effect, the ms the game has been held frozen - is a 16-byte file per run, bound at /run/padspeed; s3speed.py
# asks for a speed through it, s3replay.py's pause adds to the frozen ms. A fresh one every run: 1x, never frozen.
if [ -e "$B/s3speed.so" ] && [ "$DEVMODE" != kernel ]; then
    rm -f "$SD/speed"
    python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<4I",0x50533353,0,1000,0))' "$SD/speed" \
        && chmod 666 "$SD/speed" && RUNBINDS="${RUNBINDS:+$RUNBINDS }padspeed=$SD/speed"
fi
export DEVBINDS RUNBINDS
# SOUND, only when asked (PAD_S3_AUDIO=1): rig runs are muted. s3alsa.so
# writes the game's PCM, non-blocking, into $SD/audio/audio.fifo (bound at
# /run/padaudio inside) and its format into audio.fmt; Spike 2's
# playaudio.sh plays it - a Windows speaker on WSL, pulse/alsa elsewhere.
# Started HERE, outside the game's namespaces: inside them there is no
# network, and the WSL player reaches the Windows speaker over localhost.
# PAD_S3_AUDIO_PLAYER=0 makes only the fifo, for a caller that reads it.
AUDPID=""
pkill -f "$SD/audio/" 2>/dev/null && echo "[s3run] stopped a leftover player"
if [ "${PAD_S3_AUDIO:-0}" = 1 ]; then
    rm -rf "$SD/audio"; mkdir -p "$SD/audio"
    # the player is the desktop's user too (its sound server's), as the window
    [ ${#AS_USER[@]} -gt 0 ] && chown "${AS_USER[2]}" "$SD/audio"
    if [ "${PAD_S3_AUDIO_PLAYER:-1}" = 1 ]; then
        # LOW LATENCY, so the sound tracks the picture (David: ~0.5 s behind).
        # Spike 2's player pre-rolls 350 ms (padplay.py); Spike 3's source is
        # s3alsa writing straight to the FIFO at 1x, so a smaller cushion
        # holds. PAD_S3_AUDIO_LAG_MS (default 90) is the player pre-roll;
        # raise it if a run crackles (an underrun), lower it for less lag.
        LAG=${PAD_S3_AUDIO_LAG_MS:-90}
        # AND THE LAG MUST NOT STAY (PAD-1213, David: "audio lag from
        # input"). The player drops a backlog only once its queue has sat above
        # PAD_AUDIO_MAX_LATE_MS for 2 s - 750 ms by default, set for Spike 2's
        # bursty guest. Spike 3's sound comes out at exactly 1.000x (measured
        # over a whole Transformers game), so any backlog is the PC's: a
        # player held up by a busy desktop, a slow start. Under the 750 ms
        # rule David's run sat 0.2-0.85 s late, saw-toothing for minutes, and a
        # single 600 ms hiccup stayed as 660-690 ms of lag for good. At 200 ms
        # the queue goes back to the 90 ms cushion within about 2 s.
        # the player's TCP hop (WSL -> the Windows speaker, or a relay) gets
        # a port of this slot's own: Spike 2 rigs hold 45997+slot, so a
        # Spike 3 slot of the same number would take theirs
        PAD_AUDIO_PORT=${PAD_AUDIO_PORT:-$((46100 + SLOT))} \
        PAD_AUDIO_PREBUFFER_MS=${PAD_AUDIO_PREBUFFER_MS:-$LAG} \
        PAD_AUDIO_LATENCY_MS=${PAD_AUDIO_LATENCY_MS:-40}         PAD_AUDIO_MAX_LATE_MS=${PAD_AUDIO_MAX_LATE_MS:-200} \
        "${AS_USER[@]}" setsid bash "$S/../spike2_emu/playaudio.sh" "$SD/audio/audio.fifo" 44100 2 \
            "$SD/audio/audio.fmt" > "$SD/playaudio.log" 2>&1 &
        AUDPID=$!
        echo "[s3run] sound: playaudio.sh (log $SD/playaudio.log)"
    else
        mkfifo "$SD/audio/audio.fifo"
        echo "[s3run] sound: $SD/audio/audio.fifo, no player (PAD_S3_AUDIO_PLAYER=0)"
    fi
    export PAD_S3_AUDIO
fi

# NO NETWORK. The game runs in its own network namespace (-n) holding only a
# loopback interface: a Spike 3 title carries Stern's connectivity code
# (Insider Connected, conagent), and nothing it tries may leave this PC -
# without -n it shared WSL's own network and could have reached the internet
# (David, PAD-1090). Every attempt fails here with no route, and the --strace
# log shows what was attempted.
# --kill-child and a background wait: a TERM to this script (a caller's
# `kill`) now ends the game AND reaches the cleanup below. Run in the
# foreground, bash held the trap until the game itself ended, the caller
# gave up, and the setsid renderer lived on - three orphaned padglhosts
# slowed every later boot to a crawl (node bus at 169 s instead of 62).
# --restore DIR (PAD-1147): the helpers above are this run's, exactly as for a
# boot; the game is the save state's, brought back by s3restore.sh instead of
# booted. A restored game is a checkpointable one, so it can be saved again.
if [ -n "$RESTORE" ]; then
    rm -f "$SD/game.out" "$SD/game.err"
    ln -sfn "$SD/connectivity.up/dump/pad_game.out" "$SD/game.out"
    ln -sfn "$SD/connectivity.up/dump/pad_game.err" "$SD/game.err"
    # its lines through a file, not `tee /dev/stderr`: that REOPENS this
    # run's log when it is a file, truncating everything written before it
    PAD_S3_WARM=$WARMLOAD bash "$S/s3restore.sh" "$SLOT" "$RESTORE" > "$SD/restore.out" 2>&1
    cat "$SD/restore.out"
    GPID=$(sed -n 's/^\[s3restore\] pid //p' "$SD/restore.out")
    if [ -n "$GPID" ]; then
        echo "[s3run] the game is back from the save state (pid $GPID)"
        room_back
        # criu is done with the images once the game runs: an unpacked copy
        # (s3launch.sh --restore's, ~1.2 GB) goes
        [ "$RESTORE" = "$SD.load" ] && rm -rf "$SD.load"
        rm -rf "$SD/aside"
        if [ "$WINDOW" = 1 ]; then
            T=Running; [ "$WARMLOAD" = 1 ] && T="Running - the game is in attract"
            echo "[s3run] progress run 100 $T"
            echo "run 100 $T" > "$SD/dump/s3boot"
        fi
        # still up in a few seconds: the saved boot is good for the next start too
        if [ "$WARMLOAD" = 1 ]; then python3 "$S/s3warm.py" loaded "$SLOT" "$TREE" "$GPROG" "$B" "$GPID" < /dev/null & fi
    elif [ "$WARMLOAD" = 1 ]; then
        # the slot as it was, and the boot this start would have been
        for l in root data connectivity; do
            [ -d "$SD/aside/$l.up" ] && { rm -rf "${SD:?}/$l.up"; mv "$SD/aside/$l.up" "$SD/$l.up"; }
            rm -rf "${SD:?}/$l.wk"; mkdir -p "$SD/$l.up" "$SD/$l.wk"
        done
        rm -rf "$SD/aside" "$SD.load"; rm -f "$SD/game.out" "$SD/game.err"
        RESTORE=""
        echo "[s3run] Booting: the saved boot would not load."
        python3 "$S/s3prog.py" "$SD" &
        BUSPIDS="$BUSPIDS $!"
    fi
    INNERPID=""
fi
# REWIND (PAD-2735): the daemon beside the game, as soon as there is one - a boot's or a load's (s3rewind.sh)
rm -f "$SD/rewind" "$SD/rewind.log"
# parity: the daemon copies an x86 program's registers; a Mac runs the game on an arm64 Linux
if [ "$WINDOW" = 1 ] && [ "${PAD_REWIND:-1}" != 0 ] && [ "$(uname -m)" = x86_64 ]; then
    bash "$S/s3rewind.sh" on "$SLOT" &
    BUSPIDS="$BUSPIDS $!"
fi
if [ -z "$RESTORE" ]; then
export REC_SRC="$S/../../pinball_decryptor/resources/remote/pad-rec64.so"   # PAD-2353: read in the namespace below
GPID=""
SETSID=""; [ "$PIVOT" = 1 ] && SETSID=setsid
unshare -m -p -n -f --kill-child --mount-proc=/proc $SETSID bash -s "$TREE" "$SD" "$SECS" "$STRACE" "$BRIDGE" "$B" "$PROG" "${ARGS[@]}" <<'INNER' &
set -u
TREE=$1; SD=$2; SECS=$3; STRACE=$4; BRIDGE=$5; B=$6; PROG=$7; shift 7
R=$SD/root
mount --make-rprivate /
# loopback only: no route off the PC. PAD-1884: PAD-Runtime has no iproute2,
# so busybox raises it there - a namespace with lo down is one criu cannot
# save ("Unable to connect a socket: Network is unreachable")
ip link set lo up 2>/dev/null || /bin/busybox ip link set lo up 2>/dev/null
ov() {  # lower mountpoint name
    mkdir -p "$SD/$3.up" "$SD/$3.wk" "$2"
    mount -t overlay overlay -o "lowerdir=$1,upperdir=$SD/$3.up,workdir=$SD/$3.wk" "$2"
}
mkdir -p "$R"
ov "$TREE/rootfs" "$R" root || { echo "[s3run] overlay on the rootfs failed" >&2; exit 1; }
for d in games data connectivity; do
    [ -d "$TREE/$d" ] || continue
    mkdir -p "$R/$d" 2>/dev/null
    ov "$TREE/$d" "$R/$d" "$d" || { echo "[s3run] overlay on /$d failed" >&2; exit 1; }
done
mount -t proc proc "$R/proc"
mount -t tmpfs tmpfs "$R/sys"
for d in tmp run dev/shm; do mkdir -p "$R/$d"; mount -t tmpfs tmpfs "$R/$d"; done
mkdir -p "$R/dev/pts"
mount -t devpts devpts "$R/dev/pts" -o newinstance,ptmxmode=0666
# null/zero/random/urandom are real char nodes in the root itself (PAD-1840), so
# anything entering it outside this namespace reads real bytes, not an empty file
for d in null:1:3 zero:1:5 random:1:8 urandom:1:9; do
    n=${d%%:*}; mm=${d#*:}
    [ -c "$R/dev/$n" ] || { rm -f "$R/dev/$n"; mknod -m 666 "$R/dev/$n" c "${mm%:*}" "${mm#*:}" 2>/dev/null; }
done
for f in null zero urandom random tty; do
    [ -e "$R/dev/$f" ] || touch "$R/dev/$f"
    mount --bind /dev/$f "$R/dev/$f"
done
ln -sf /proc/self/fd "$R/dev/fd" 2>/dev/null
# /dev/i2c-10: the TAS57XX audio amp + cabinet EEPROM bus. On the machine it is a
# real I2C controller; here the game only needs the bus to open and ACK, or its
# amp thread exits and the game aborts at xifo.cpp:72 (PAD-1090). PAD_S3_I2C=<n>
# names a host i2c-dev adapter (Linux's own i2c-stub, loaded on the host) to
# surface inside the chroot as /dev/i2c-10 - major 89, minor = the host number.
if [ -n "${PAD_S3_I2C:-}" ] && [ -e "/dev/i2c-${PAD_S3_I2C}" ]; then
    rm -f "$R/dev/i2c-10"
    mknod "$R/dev/i2c-10" c 89 "${PAD_S3_I2C}" 2>/dev/null \
        && echo "[s3run] /dev/i2c-10 -> host i2c-${PAD_S3_I2C} (stub bus)"
fi
# --bus: each NAME=HOSTDEV in DEVBINDS bound over the chroot's /dev/NAME
for kv in ${DEVBINDS:-}; do
    n=${kv%%=*}; h=${kv#*=}
    rm -f "$R/dev/$n"; touch "$R/dev/$n"
    mount --bind "$h" "$R/dev/$n" && echo "[s3run] /dev/$n -> $h"
done
# ...and each NAME=FILE in RUNBINDS over /run/NAME (the video feed and ring)
for kv in ${RUNBINDS:-}; do
    n=${kv%%=*}; h=${kv#*=}
    touch "$R/run/$n" && mount --bind "$h" "$R/run/$n" && echo "[s3run] /run/$n -> $h"
done
# /dump -> /connectivity/dump on the machine (S95game makes it)
mkdir -p "$R/connectivity/dump/log"
rm -f "$R"/connectivity/dump/blk_* "$R"/connectivity/dump/live_* "$R"/usr/lib/pad/pad_live_*.so     # PAD-2392, PAD-2746: the last run's watched and changed modes
# NO GLOBAL sync() (PAD-1340): the game's nvram and PreLoadScene threads call
# sync() after they write, qemu passes it to the host, and under WSL2 sync(2)
# waits on the Windows drives' virtiofs (fuse_sync_fs) for ever: the slot's game
# sat in D state, unkillable, until `wsl --shutdown`. The no-op (s3build.sh,
# from ../spike2_emu/pad_nosync.c) goes in /etc/ld.so.preload of the slot's
# overlay root - every guest process, the card's scripts included; the store
# is never written. syncfs()/fsync() are untouched.
if [ -e "$B/pad_nosync.so" ]; then
    mkdir -p "$R/usr/lib/pad"; cp -f "$B/pad_nosync.so" "$R/usr/lib/pad/"
    touch "$R/etc/ld.so.preload"
    grep -qx /usr/lib/pad/pad_nosync.so "$R/etc/ld.so.preload" \
        || echo /usr/lib/pad/pad_nosync.so >> "$R/etc/ld.so.preload"
else
    echo "[s3run] WARNING: no $B/pad_nosync.so (s3build.sh): the game's sync() can wedge this slot" >&2
fi
PRELOAD=""
if [ "$BRIDGE" = 1 ]; then
    rm -f "$R/usr/lib/libEGL.so.1" "$R/usr/lib/libGLESv2.so.2"
    cp "$B/libEGL.so.1" "$B/libGLESv2.so.2" "$R/usr/lib/"
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3kms.so" "$R/usr/lib/pad/"
    touch "$R/run/padgl"; mount --bind "$SD/padgl.ring" "$R/run/padgl"
    # LD_PRELOAD only INSIDE the chroot (the card's own env sets it): exported
    # here, script/timeout/chroot - host binaries - each said it could not open
    # the aarch64 .so at a host path
    export PAD_GL_BRIDGE=/run/padgl
    PRELOAD="/usr/lib/pad/s3kms.so"
fi
# the sound cards (s3alsa.so): without them the game asserts in
# snd_pcm_prepare a few seconds in, once the node bus lets it get that far
if [ -e "$B/s3alsa.so" ]; then
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3alsa.so" "$R/usr/lib/pad/"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/s3alsa.so"
fi
# the SPI chain and the amp bus, inside the game (s3dev.so, DEVMODE=preload)
if [ "$DEVMODE" != kernel ]; then
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3dev.so" "$R/usr/lib/pad/"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/s3dev.so"
fi
# PAD-2151: the game's clock (s3speed.so): 1x and untouched until a speed or a pause is asked for
if [ -e "$SD/speed" ] && [ -e "$B/s3speed.so" ] && [ "$DEVMODE" != kernel ]; then
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3speed.so" "$R/usr/lib/pad/"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/s3speed.so"
fi
# PAD-2735: a game starts a new thread for every tick of its 60 Hz timer, and on some screens for every picture, and
# qemu loses 39 KB with each one that ends: 2.3 MB a second. Under qemu finished threads are used again (s3thr.so).
# PAD_S3_THREADS=0 leaves them alone.
if [ -e "$B/s3thr.so" ] && [ "$NATIVE" != 1 ] && [ "${PAD_S3_THREADS:-1}" != 0 ]; then
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3thr.so" "$R/usr/lib/pad/"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/s3thr.so"
fi
# the video decoder (s3vid.so): takes the game's HEVC/H.264 decoding to the
# host when /run/s3vid is there (--bus), and leaves it alone when it is not
if [ -e "$B/s3vid.so" ]; then
    mkdir -p "$R/usr/lib/pad"; cp "$B/s3vid.so" "$R/usr/lib/pad/"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/s3vid.so"
fi
# PAD-1269: a mode.so, or a porting probe (s3probe.so), in the game - what Spike 2's modes/cardmodes.sh does for a
# rig. PAD_S3_MODE_SO=<host .so> is preloaded LAST (after the emulator's own shims); every file in the directory
# PAD_S3_MODE_FILES (game.port, probe.sites, the mode files) is copied to /dump, where the runtime and the probe
# look on a rig. Their logs (mode.log, probe.log) land in <slot>/connectivity.up/dump/.
# PAD-2177 (PokeyCat): /connectivity/dump is kept from run to run (the player's progress), so a mode file an earlier
# run staged and this set no longer has (a clips.cfg once the clip it timed fits the screen) stayed and was read
# again. Every run first takes away the files the last one staged (.pad_staged lists them) and, from a slot older
# than that list, any top-level .cfg: none of the game's own files there is one. The progress itself is untouched.
MF=$R/connectivity/dump/.pad_staged
{ [ -f "$MF" ] && cat "$MF"; (cd "$R/connectivity/dump" && ls -1 -- *.cfg 2>/dev/null); } | sort -u | while read -r f; do
    case "$f" in ''|*/*) continue ;; esac
    rm -f -- "$R/connectivity/dump/$f" && echo "[s3run] mode: retired /dump/$f from an earlier run"
done
rm -f "$MF"
. "$ROOM_SRC"                                            # PAD-2616
if [ -n "${PAD_S3_MODE_SO:-}" ]; then
    [ -f "$PAD_S3_MODE_SO" ] || { echo "[s3run] PAD_S3_MODE_SO $PAD_S3_MODE_SO: no such file" >&2; exit 1; }
    mkdir -p "$R/usr/lib/pad"; cp "$PAD_S3_MODE_SO" "$R/usr/lib/pad/padmode.so"
    PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/padmode.so"
    if [ -n "${PAD_S3_MODE_FILES:-}" ] && [ -d "$PAD_S3_MODE_FILES" ]; then
        find "$PAD_S3_MODE_FILES" -maxdepth 1 -type f -exec cp {} "$R/connectivity/dump/" \;
        find "$PAD_S3_MODE_FILES" -maxdepth 1 -type f -printf '%f\n' > "$MF"
        chmod 666 "$R/connectivity/dump"/* 2>/dev/null
    fi
    room_stage "$SD" "$R/connectivity/dump" "$SD/connectivity.up/dump/mode.log"
    grep -qx scorefeed.cfg "$MF" 2>/dev/null || echo scorefeed.cfg >> "$MF"
    echo "[s3run] mode: $PAD_S3_MODE_SO preloaded, files from ${PAD_S3_MODE_FILES:-(none)} in /dump"
fi
# PAD-1272: A CARD WITH MODES (plugins/stern/spike3_modes.py): /games/game -> pad/padmode/padmode.sh, the hook
# that preloads the card's /games/pad/padmode/mode.so into the game and execs it. A plain run (binfmt) runs the
# card's own hook, as game_monitor does on the machine. A checkpointable run or the explicit qemu executes
# programs only, so the hook's two steps are done here: the game program it names (game.target), the card's
# mode.so preloaded last. With PAD_S3_MODE_SO (Try it) that object is the mode: the card's is not loaded too.
if [ "$PROG" = /games/game ] && [ "$(readlink "$R/games/game")" = pad/padmode/padmode.sh ]; then
    if [ "$PIVOT" = 1 ] || [ "$DEVMODE" = kernel ] || [ -n "${PAD_S3_QEMU:-}" ] || [ -n "${PAD_S3_MODE_SO:-}" ]; then
        MT=$(cat "$R/games/pad/padmode/game.target" 2>/dev/null)
        case "$MT" in /*) PROG=$MT ;; ?*) PROG=/games/$MT ;; esac
        # PAD-1324: the hook runs the program with the modes' menu rows (MUSIC MODE) when the card has one
        [ -x "$R/games/pad/padmode/game.pad" ] && PROG=/games/pad/padmode/game.pad
        if [ -z "${PAD_S3_MODE_SO:-}" ] && [ -f "$R/games/pad/padmode/mode.so" ]; then
            PRELOAD="${PRELOAD:+$PRELOAD:}/games/pad/padmode/mode.so"
        fi
        # PAD-1796: and the card's flight recorder FIRST, as the hook puts it
        if [ -z "${PAD_S3_REC:-}" ] && [ -f "$R/games/pad/padmode/pad-rec.so" ]; then
            PRELOAD="/games/pad/padmode/pad-rec.so${PRELOAD:+:$PRELOAD}"
        fi
        echo "[s3run] card with modes: $PROG, the card's mode.so ${PAD_S3_MODE_SO:+not }preloaded (the hook's steps)"
    else
        echo "[s3run] card with modes: its hook (/games/$(readlink "$R/games/game")) starts the game"
    fi
fi
# PAD-2754: the Emulate tab's Sound and video log, Spike 2's modes/soundlog.sh for this rig. PAD_S3_SOUNDLOG=<dir> puts
# /dump/soundlog.on there, and the runtime the game already has (the card's own modes, Try it) then logs every request
# its sound worker takes. A game with no runtime gets the one in that folder with the build's game.port and soundlog.only:
# it hooks the sound worker and nothing else, the game runs stock. Both are taken away again by the next run (.pad_staged).
if [ -n "${PAD_S3_SOUNDLOG:-}" ] && [ -d "$PAD_S3_SOUNDLOG" ]; then
    _dump="$R/connectivity/dump"; _has=""
    [ -n "${PAD_S3_MODE_SO:-}" ] && _has=1
    [ -e "$R/games/pad/padmode/mode.so" ] && [ "$(readlink "$R/games/game")" = pad/padmode/padmode.sh ] && _has=1
    if [ -z "$_has" ] && [ -f "$PAD_S3_SOUNDLOG/pad_mode.so" ] && [ -f "$PAD_S3_SOUNDLOG/game.port" ]; then
        mkdir -p "$R/usr/lib/pad"; cp "$PAD_S3_SOUNDLOG/pad_mode.so" "$R/usr/lib/pad/padmode.so"
        PRELOAD="${PRELOAD:+$PRELOAD:}/usr/lib/pad/padmode.so"
        cp "$PAD_S3_SOUNDLOG/game.port" "$_dump/game.port"; : > "$_dump/soundlog.only"
        printf '%s\n' game.port soundlog.only >> "$MF"
        chmod 666 "$_dump/game.port" "$_dump/soundlog.only"; _has=1
        echo "[s3run] sound log: the game's sound requests, nothing else is hooked"
    elif [ -n "$_has" ]; then
        echo "[s3run] sound log: the modes' runtime logs the game's sound requests"
    fi
    if [ -n "$_has" ]; then
        : > "$_dump/soundlog.on"; chmod 666 "$_dump/soundlog.on"; echo soundlog.on >> "$MF"
    fi
    unset _dump _has
fi
# PAD-1796: PAD_S3_REC=<host .so> (resources/remote/pad-rec64.so) - the machine's flight recorder, preloaded FIRST,
# ahead of s3dev.so, so it sees the bridge and the SPI reads as the game makes them. It writes /dump/pad_flight and
# /dump/pad_crashes (<slot>/connectivity.up/dump/) and /run/pad-rec.now, as on a machine.
# PAD-2353: on by itself when the run has PAD's mode library (Try it) and no recorder of the card's own, as
# run_game.sh does on Spike 2, so a game played here can be opened on its timeline; PAD_S3_REC=0 leaves it out.
if [ -z "${PAD_S3_REC:-}" ] && [ -n "${PAD_S3_MODE_SO:-}" ] && [ -f "$REC_SRC" ]; then
    case ":$PRELOAD:" in *pad-rec*) ;; *) PAD_S3_REC=$REC_SRC ;; esac
fi
[ "${PAD_S3_REC:-}" = 0 ] && PAD_S3_REC=
if [ -n "${PAD_S3_REC:-}" ]; then
    [ -f "$PAD_S3_REC" ] || { echo "[s3run] PAD_S3_REC $PAD_S3_REC: no such file" >&2; exit 1; }
    mkdir -p "$R/usr/lib/pad"; cp "$PAD_S3_REC" "$R/usr/lib/pad/pad-rec.so"
    PRELOAD="/usr/lib/pad/pad-rec.so${PRELOAD:+:$PRELOAD}"
    echo "[s3run] flight recorder: $PAD_S3_REC preloaded first"
fi
# PAD-2141: PAD_S3_PRELOAD_FRONT (a file on this host) goes in front of the game's LD_PRELOAD, the way a multi-boot
# card's padselect puts padmenu.so there; PAD_S3_GAME_ENV ("NAME=value ...") is added to the game's environment
if [ -n "${PAD_S3_PRELOAD_FRONT:-}" ]; then
    [ -f "$PAD_S3_PRELOAD_FRONT" ] || { echo "[s3run] PAD_S3_PRELOAD_FRONT $PAD_S3_PRELOAD_FRONT: no such file" >&2; exit 1; }
    mkdir -p "$R/usr/lib/pad"; cp "$PAD_S3_PRELOAD_FRONT" "$R/usr/lib/pad/front.so"
    PRELOAD="/usr/lib/pad/front.so${PRELOAD:+:$PRELOAD}"
    echo "[s3run] $PAD_S3_PRELOAD_FRONT preloaded first"
fi
# PAD-2147: PAD_S3_BUTTONS=<host dir> - a built card's remote buttons (its usr/local/bin/pad-buttons.so and
# pad-buttons-game, core/remote_buttons.py) put in the slot's root, and the shim preloaded first, the one step the
# card's wrapper takes (on a machine game_monitor starts the game through it; s3run execs the program itself).
# A press is a line in the game's /run/pad-buttons (/proc/<game pid>/root/run/pad-buttons from here).
if [ -n "${PAD_S3_BUTTONS:-}" ]; then
    for f in pad-buttons.so pad-buttons-game; do
        [ -f "$PAD_S3_BUTTONS/usr/local/bin/$f" ] || { echo "[s3run] PAD_S3_BUTTONS: no usr/local/bin/$f" >&2; exit 1; }
        mkdir -p "$R/usr/local/bin"; cp "$PAD_S3_BUTTONS/usr/local/bin/$f" "$R/usr/local/bin/$f"; chmod 755 "$R/usr/local/bin/$f"
    done
    PRELOAD="/usr/local/bin/pad-buttons.so${PRELOAD:+:$PRELOAD}"
    echo "[s3run] remote buttons: the card's pad-buttons.so preloaded first"
fi
[ -n "$PRELOAD" ] && PRELOAD="env LD_PRELOAD=$PRELOAD"
[ -n "$PRELOAD" ] && [ -n "${PAD_S3_GAME_ENV:-}" ] && PRELOAD="$PRELOAD $PAD_S3_GAME_ENV"
[ -n "$PRELOAD" ] && [ "$DEVMODE" != kernel ] && PRELOAD="$PRELOAD PAD_S3_SPI_IN=/run/padspi PAD_S3_SPI_OUT=/run/padspiout"
[ -n "$PRELOAD" ] && [ -e "$R/run/padspeed" ] && PRELOAD="$PRELOAD PAD_S3_SPEED=/run/padspeed"
# PAD-2151: PAD_S3_SPEED_LOG=1 - what the game times with (its clocks, timers, long waits), to game.err
[ -n "$PRELOAD" ] && [ "${PAD_S3_SPEED_LOG:-0}" = 1 ] && PRELOAD="$PRELOAD PAD_S3_SPEED_LOG=1"
# PAD-1560: PAD_S3_I2C_TRACE=1 logs every amp-bus write to game.err ([s3dev] i2c)
[ -n "$PRELOAD" ] && [ "${PAD_S3_I2C_TRACE:-0}" = 1 ] && PRELOAD="$PRELOAD PAD_S3_I2C_TRACE=1"
# PAD-2793: PAD_S3_AMP_STRICT=1: the speaker amp answers nobody while the cabinet chain holds it in reset
[ -n "$PRELOAD" ] && [ "${PAD_S3_AMP_STRICT:-0}" = 1 ] && PRELOAD="$PRELOAD PAD_S3_AMP_STRICT=1"
# PAD-1560: the speakers follow the game's volume (s3dev.so reads the amp);
# PAD_GAME_VOLUME=0 plays full level, as on Spike 2
[ -n "$PRELOAD" ] && [ "${PAD_GAME_VOLUME:-1}" = 0 ] && PRELOAD="$PRELOAD PAD_GAME_VOLUME=0"
# SOUND, only when asked (PAD_S3_AUDIO=1): rig runs are muted. s3alsa.so
# writes the game's PCM, non-blocking, into $SD/audio/audio.fifo (bound at
# /run/padaudio) and the format into audio.fmt; Spike 2's playaudio.sh plays
# it (a Windows speaker on WSL, pulse/alsa/CoreAudio elsewhere).
# PAD_S3_AUDIO_PLAYER=0 makes only the fifo, for a caller that reads it.
if [ "${PAD_S3_AUDIO:-0}" = 1 ] && [ -n "$PRELOAD" ] && [ -d "$SD/audio" ]; then
    mkdir -p "$R/run/padaudio"
    mount --bind "$SD/audio" "$R/run/padaudio" && echo "[s3run] /run/padaudio -> $SD/audio"
    PRELOAD="$PRELOAD PAD_S3_AUDIO_PLAY=/run/padaudio/audio.fifo PAD_S3_AUDIO_FMT=/run/padaudio/audio.fmt"
fi
# PAD-1845: a replay's random seed it never got to hand over (cut short before its game started). The next game
# to start takes the file, so left here it would give an ordinary run a replay's draws (it did: a recording run took
# one). s3replay.sh writes its own after this boot, once the game is in attract.
rm -f "$SD/connectivity.up/dump/pad_replay_seed"
# PAD-1282: PAD_S3_AUDIO_OUT=1 keeps the game's sound, still MUTED: s3alsa.so writes each sound card's raw PCM
# to the slot's connectivity.up/dump/pcm.<card> (no player), for a proof that a sound played - its level is
# read from the file, nobody hears it.
if [ "${PAD_S3_AUDIO_OUT:-0}" = 1 ] && [ -n "$PRELOAD" ]; then
    rm -f "$SD"/connectivity.up/dump/pcm.*
    PRELOAD="$PRELOAD PAD_S3_AUDIO_OUT=/connectivity/dump/pcm PAD_S3_AUDIO_FMT=/connectivity/dump/pcm.fmt"
    echo "[s3run] sound: muted, the PCM kept in $SD/connectivity.up/dump/pcm.<card>"
fi
# The audio amp talks over /dev/i2c-10 with the Linux i2c-dev ioctls, which
# stock qemu-user does not translate (it answers ENOTTY and the amp thread dies
# -> xifo.cpp:72). A patched qemu-aarch64 that understands those ioctls lives at
# PAD_S3_QEMU (default ~/.pad-s3/qemu-aarch64); run the game through it
# explicitly, so the shared binfmt interpreter (Spike 2's qemu) stays stock.
# Absent -> fall back to binfmt. See docs/plans/spike3_emulation.md stage 3.
# PAD-1309: HOLD BACK TO COME BACK TO THE MENU. A multi-boot card's padselect.sh puts
# padmenu.so in front of the game's preloads; held (back_hold=, else 3 s), BACK asks for `sync; reboot`.
# This rig runs the guest as root on the PC's own Linux, where a reboot is never
# right, so the restart is a stand-in that leaves connectivity/dump/padmenu.restart
# (padmenu.so does nothing at all in an emulator that gives it no stand-in). The
# checkpointable run starts the game itself, so there the object goes in front here.
# PAD_S3_MENU_SO=<host .so> puts a padmenu.so in front on any card (a test of the
# object on a single-image card: the rig then starts the game with it itself).
MENU_SO=""
menu_first() {
    case "$PRELOAD" in
        *LD_PRELOAD=*) PRELOAD=${PRELOAD/LD_PRELOAD=/LD_PRELOAD=$MENU_SO:} ;;
        *) PRELOAD="${PRELOAD:-env} LD_PRELOAD=$MENU_SO" ;;
    esac
}
MENU_SRC=${PAD_S3_MENU_SO:-}
[ -z "$MENU_SRC" ] && [ -f "$R/games/pad/images.conf" ] && [ -f "$R/games/pad/padmenu.so" ] \
    && MENU_SRC=$R/games/pad/padmenu.so
if [ -n "$MENU_SRC" ]; then
    mkdir -p "$R/usr/lib/pad" && cp -f "$MENU_SRC" "$R/usr/lib/pad/padmenu.so"
    printf '#!/bin/sh\n: > /connectivity/dump/padmenu.restart\n' > "$R/usr/lib/pad/padmenu_reboot"
    chmod 755 "$R/usr/lib/pad/padmenu_reboot"
    rm -f "$SD/connectivity.up/dump/padmenu.restart"
    PRELOAD="${PRELOAD:-env} CODESELECT_REBOOT=/usr/lib/pad/padmenu_reboot"
    MENU_SO=/usr/lib/pad/padmenu.so
    [ -f "$R/games/pad/images.conf" ] || menu_first     # no menu run to wait for
    echo "[s3run] holding BACK 5 s in the game asks for a restart (connectivity/dump/padmenu.restart)"
fi
# PAD-1360: PAD_S3_GDB=<guest path> starts the GAME (not the env in front of it) under
# qemu's gdb stub on a unix socket there; it waits for a debugger before its first
# instruction. Attach from the host through the game's own root:
#   gdb-multiarch -ex "target remote /proc/<qemu pid>/root<guest path>"
# (the overlay's upper dir holds a different inode: connecting there is refused).
[ -n "${PAD_S3_GDB:-}" ] && PRELOAD="${PRELOAD:-env} QEMU_GDB=$PAD_S3_GDB" \
    && echo "[s3run] the game waits for gdb on $PAD_S3_GDB (in its root)"
QEMU_INTERP=""
PQ="${PAD_S3_QEMU:-$(dirname "$B")/qemu-aarch64}"
if [ "$NATIVE" = 1 ] && [ -z "${PAD_S3_QEMU:-}" ]; then
    echo "[s3run] game runs natively (an aarch64 host); buses in s3dev.so"
elif [ "$DEVMODE" != kernel ] && [ -z "${PAD_S3_QEMU:-}" ]; then
    echo "[s3run] game runs under the system's qemu-aarch64 (binfmt); buses in s3dev.so"
elif [ -x "$PQ" ]; then
    cp "$PQ" "$R/.pad-qemu" && chmod +x "$R/.pad-qemu" && QEMU_INTERP="/.pad-qemu"
    echo "[s3run] game runs under the I2C-patched qemu ($PQ)"
fi
# PAD-1371: PAD_S3_GDB=PORT - the game's own qemu (only it: never the system qemu its children run under) waits
# for gdb on PORT inside the run's private network: `nsenter -t <qemu pid> -n gdb-multiarch -ex 'target remote
# 127.0.0.1:PORT'`. Needs the patched qemu: set PAD_S3_QEMU (~/.pad-s3/qemu-aarch64) as well.
if [ -n "${PAD_S3_GDB:-}" ]; then
    if [ -n "$QEMU_INTERP" ]; then
        QEMU_INTERP="$QEMU_INTERP -g $PAD_S3_GDB"
        echo "[s3run] the game waits for gdb on port $PAD_S3_GDB (in the run's network)"
    else
        echo "[s3run] PAD_S3_GDB is ignored: the game runs under binfmt's qemu, not the patched one"
    fi
fi
echo "[s3run] exec $PROG $* (${SECS}s cap)"
[ "$STRACE" = 1 ] && export QEMU_STRACE=1
export HOME=/root PATH=/usr/sbin:/usr/bin:/sbin:/bin
# PAD-2091 OFFLINE INSIDER: a card written with it carries padagent and a hooked conagent_monitor, which on the
# machine starts padagent in place of Stern's conagent. This run starts the game itself and never runs the card's
# init scripts, so without this step the game finds no agent: no Insider, no Home Team at Start (PokeyCat,
# 2026-12-16). It runs here, in the run's own namespace and network (the game reaches it on its loopback), with
# its store in the card's /dump/pad_insider (the slot's connectivity.up), so progress is kept from run to run.
# Its stdio is the root's own /dev/null and the inherited fds are closed, so a checkpoint takes it as it is.
OI=/usr/local/padinsider
if [ -x "$R$OI/padagent" ] && grep -qF "# PAD-2091 Offline Insider" "$R/etc/init.d/conagent_monitor" 2>/dev/null; then
    (
        for fd in $(seq 3 63); do eval "exec $fd>&-" 2>/dev/null; done
        exec chroot "$R" ${QEMU_INTERP%% *} $OI/padagent -c $OI </dev/null >/dev/null 2>&1
    ) &
    echo "[s3run] Offline Insider: the card's padagent started in place of conagent (log /dump/log/connectivity/padagent.log)"
fi
T0=$(date +%s.%N)
# STDOUT ON A PTY. To a plain file the game's stdout is block-buffered, and
# neither a SIGKILL at the cap nor its own TERM handler (which exits without a
# flush) ever wrote it: a 30 s boot left game.out EMPTY (PAD-1090, second
# sweep). `script` gives it a terminal, so it is line-buffered as on the
# machine's console. stderr stays its own file. TERM at the cap, KILL 5 s on.
# A MULTI-BOOT CARD IN A CHECKPOINTABLE RUN (PAD-1263): /games/game is the
# boot menu's hook, a shell script, and the explicit qemu below runs programs
# only. So the hook runs FIRST, here, under binfmt with the same shims, in its
# menu-only mode (PADSELECT_NOEXEC: the menu, the choice, the chosen tree bound
# over /games in this namespace), and the game is then started as any card's:
# /games/game is by then the chosen image's own program. No bind at all (the
# hook's exit 3): image 0's game, straight from its directory.
if [ "$PIVOT" = 1 ] && [ "$PROG" = /games/game ] && [ -f "$R/games/pad/images.conf" ]; then
    echo "[s3run] multi-boot card: the boot menu first (the game starts once it has chosen)"
    chroot "$R" ${PRELOAD:-env} PADSELECT_NOEXEC=1 /bin/sh /games/pad/padselect.sh < /dev/null
    MB_RC=$?
    if [ "$MB_RC" != 0 ] || [ "$(readlink "$R/games/game")" = pad/padselect.sh ]; then
        PROG=/games/pad/img0/game
    fi
    echo "[s3run] boot menu done (exit $MB_RC): starting $PROG"
    # the game, not the menu, gets padmenu.so (the menu reads the same SPI word)
    [ -n "$MENU_SO" ] && menu_first
fi
printf '%q ' "$PROG" "$@" > "$SD/.argv"
if [ "$PIVOT" = 1 ]; then
    # THE CHECKPOINTABLE EXEC: everything the game holds must be inside its
    # own namespace. qemu copied in under the name "game" (comm stays the
    # game's, as under binfmt), busybox to drop the host tree; stdio on the
    # game's own /connectivity (the slot's connectivity.up on the host, linked
    # from game.out/game.err); the stray fds every wsl.exe child inherits
    # closed (criu refuses /dev/ptmx fds). No `script`, no `timeout`: their
    # processes would sit between the namespace's init and the game, and the
    # cap is the caller's (s3run kills the namespace at --secs).
    mkdir -p "$R/.padqemu" "$R/oldroot"
    cp -f "$BBX" "$R/.padqemu/busybox" || exit 1
    # the game's own program on an aarch64 host; qemu (as "game") elsewhere
    GEXEC=("$PROG")
    if [ "$NATIVE" != 1 ]; then
        cp -f "$QSTATIC" "$R/.padqemu/game" || exit 1
        GEXEC=(/.padqemu/game "$PROG")
    fi
    G=/connectivity/dump/pad_game
    ln -sfn "$SD/connectivity.up/dump/pad_game.out" "$SD/game.out"
    ln -sfn "$SD/connectivity.up/dump/pad_game.err" "$SD/game.err"
    ENVV=(); [ -n "$PRELOAD" ] && read -ra ENVV <<<"${PRELOAD#env }"
    for fd in $(seq 3 63); do eval "exec $fd>&-" 2>/dev/null; done
    cd "$R" || exit 1
    pivot_root . oldroot || { echo "[s3run] pivot_root failed" >&2; exit 1; }
    cd /
    /.padqemu/busybox umount -l /oldroot
    /.padqemu/busybox rmdir /oldroot 2>/dev/null
    exec /.padqemu/busybox env ${ENVV[@]+"${ENVV[@]}"} "${GEXEC[@]}" "$@" </dev/null >"$G.out" 2>"$G.err"
fi
script -q -f -e -c "timeout -s TERM -k 5 $SECS chroot $R $PRELOAD $QEMU_INTERP $(cat "$SD/.argv") 2> $SD/game.err < /dev/null" "$SD/game.out" > /dev/null < /dev/null   # script reads stdin - which is THIS script (bash -s)
RC=$?
# script's own exit is the child's (-e); a dumped core reads 128+signal
grep -q 'COMMAND_EXIT_CODE="134"' "$SD/game.out" && RC=134
echo "[s3run] exit $RC after $(python3 -c "import sys,time; print('%.1f' % (time.time() - float(sys.argv[1])))" "$T0") s"
case $RC in
    0) echo "[s3run]   0 = RESTART REQUESTED" ;; 1) echo "[s3run]   1 = REBOOT REQUESTED" ;;
    2) echo "[s3run]   2 = EXIT REQUESTED" ;; 3) echo "[s3run]   3 = POWER LOSS" ;;
    4) echo "[s3run]   4 = FATAL ERROR" ;; 5) echo "[s3run]   5 = DISPATCH TIMEOUT" ;;
    124|143) echo "[s3run]   $RC = still running at the ${SECS}s cap (stopped with TERM)" ;;
    137) echo "[s3run]   137 = still running at the cap and ignored TERM (killed)" ;;
    *) [ "$RC" -ge 128 ] && echo "[s3run]   uncaught signal $((RC-128))"
       grep -h -m3 -E "Assertion|uncaught target signal" "$SD/game.err" | sed 's/^/[s3run]   /' ;;
esac
INNER
INNERPID=$!
if [ "$WARMABLE" = 1 ]; then python3 "$S/s3warm.py" keep "$SLOT" "$TREE" "$GPROG" "$B" "$$" < /dev/null & fi
fi
# THE RUN'S GAME, until it ends: the booted one (INNERPID, unshare, whose
# --kill-child ends the namespace) or a restored one (GPID, pid 1 of its own
# namespace, criu its parent). A LOAD (PAD-1147: the playfield's Load state,
# s3state.sh load) asks through $SD/load.req: the game is ended, the save
# brought back into this run's renderer, boards and video, and the answer
# left in $SD/load.result. The --secs cap counts the whole run.
game_alive() {
    if [ -n "$INNERPID" ]; then kill -0 "$INNERPID" 2>/dev/null
    else [ -n "$GPID" ] && kill -0 "$GPID" 2>/dev/null; fi
}
# NOT A JOB WHEN IT IS KILLED (PAD-1881): bash reports a job that dies of a signal
# as "line N: PID Killed <the job's whole command>", and the game's command is
# unshare with the ~300-line INNER here-document above - all of it landed in the
# Emulate tab's log at every Stop. disown first: bash still reaps it, says nothing.
quiet_kill() {  # quiet_kill SIGNAL PID... (a negative PID is that process group)
    local sig=$1 p; shift
    for p in "$@"; do disown "${p#-}" 2>/dev/null; kill "$sig" -- "$p" 2>/dev/null; done
}
end_game() {
    [ -n "$INNERPID" ] && { GAME_KILLED=1; quiet_kill -KILL "$INNERPID"; }
    [ -n "$GPID" ] && kill -KILL "$GPID" 2>/dev/null
}
serve_load() {
    local dir why
    dir=$(head -1 "$SD/load.req" 2>/dev/null); rm -f "$SD/load.req" "$SD/load.result"
    if ! why=$(bash "$S/s3restore.sh" --check "$SLOT" "$dir" "$TREE" 2>&1); then
        echo "fail ${why#\[s3restore\] }" > "$SD/load.result"; return 0
    fi
    echo "[s3run] loading the save state $dir"
    end_game
    for _ in $(seq 1 50); do game_alive || break; sleep 0.1; done
    [ -n "$INNERPID" ] && wait "$INNERPID" 2>/dev/null
    INNERPID=""
    GPID=$(bash "$S/s3restore.sh" "$SLOT" "$dir" 2>&1 | tee "$SD/load.log" | sed -n 's/^\[s3restore\] pid //p')
    if [ -n "$GPID" ]; then
        echo "[s3run] the game is back from the save state (pid $GPID)"
        room_back
        echo ok > "$SD/load.result"
        s3_board                  # the board follows the restored game's pid
        # criu is done with the images once the game runs: the unpacked copy
        # (s3state.sh's, ~1.2 GB) goes
        [ "$dir" = "$SD.load" ] && rm -rf "$SD.load"
    else
        why=$(grep -a "could not load\|not" "$SD/load.log" | tail -1)
        echo "[s3run] the load failed, so this run is over: ${why#\[s3restore\] }"
        echo "fail ${why#\[s3restore\] }" > "$SD/load.result"
    fi
}
rm -f "$SD/load.req" "$SD/load.result"
T0=$(date +%s)
# THE RIG BOARD (PAD-1341): the run is on %USERPROFILE%\.pad-rig as
# spike3-<slot>.run (tools/rigboard.sh), so the triage dashboard's rig pill
# counts and names it - a hidden Spike 3 run used to play with no pill
# anywhere. Its beater flags a game stuck in D state or a zombie. A load
# re-posts it (the game's pid changes); the end of the run clears it.
s3_board() {
    [ -n "${INNERPID:-$GPID}" ] && type rigboard_post >/dev/null 2>&1 || return 0
    local game vis=0
    game=$(basename "$CARD"); game=${game%%.*}; game=${game%%-*}
    [ "$WINDOW" = 1 ] && [ "${PAD_HIDDEN:-0}" != 1 ] && vis=1
    RIGBOARD_ROOT=$SD rigboard_post spike3 "$SLOT" "${INNERPID:-$GPID}" "$game" "${PAD_TITLE:-}" "$vis" "${PAD_S3_AUDIO:-0}"
}
[ -f "$S/../rigboard.sh" ] && . "$S/../rigboard.sh"
s3_board
trap 'end_game' TERM INT HUP
while game_alive; do
    [ -s "$SD/load.req" ] && [ "$SAVES" = 1 ] && serve_load
    if [ $(( $(date +%s) - T0 )) -ge "$SECS" ]; then
        echo "[s3run] still running at the ${SECS}s cap: stopped"; end_game
    fi
    sleep 0.3
done
trap - TERM INT HUP
type rigboard_clear >/dev/null 2>&1 && rigboard_clear spike3 "$SLOT"
if [ -n "$INNERPID" ]; then
    # ended by the cap or a Stop: killed (end_game), no longer this shell's to wait for
    if [ "${GAME_KILLED:-0}" = 1 ]; then RC=137; else wait "$INNERPID" 2>/dev/null; RC=$?; fi
else
    RC=0
fi
if [ "$PIVOT" = 1 ] || [ -n "$GPID" ]; then
    echo "[s3run] exit $RC after $(( $(date +%s) - T0 )) s"
    [ "$RC" -ge 128 ] && grep -h -m3 -E "Assertion|uncaught target signal" "$SD/game.err" 2>/dev/null | sed 's/^/[s3run]   /'
fi
bash "$S/s3rewind.sh" off "$SLOT"
if [ -n "$BUSPIDS" ]; then
    quiet_kill -TERM $BUSPIDS; sleep 0.5; quiet_kill -9 $BUSPIDS
    rm -f "$SD/dump/padled"      # gone = the run ended: the playfield window closes
    echo "[s3run] node bus: spi $(grep -c xfer "$SD/spi.log" 2>/dev/null) transfers; bridge: $(grep -c "^# \[node\].*claims" "$SD/bridge.log" 2>/dev/null) node boards identified ($SD/bridge.log)"
fi
rm -f "$HD_SHM"
if [ -n "$AUDPID" ]; then
    # by name too: run as the desktop user (runuser ... setsid) the player is
    # in a session of its own, which $AUDPID's group is not - it outlived the
    # run and the Emulate tab took it for one still up (PAD-1090)
    quiet_kill -TERM -"$AUDPID"; pkill -TERM -f "$SD/audio/" 2>/dev/null     # the player and its padrelay.py
    sleep 0.5; quiet_kill -9 -"$AUDPID"; pkill -9 -f "$SD/audio/" 2>/dev/null
    grep -a "\[s3alsa\] playing\|closed:" "$SD/game.err" | tail -2 | sed 's/^/[s3run]   sound: /'
fi
if [ -n "$HOSTPID" ]; then
    quiet_kill -INT -"$HOSTPID"; pkill -INT -f "padglhost $SD/padgl.ring" 2>/dev/null
    sleep 1; quiet_kill -9 -"$HOSTPID"; pkill -9 -f "padglhost $SD/padgl.ring" 2>/dev/null
    echo "[s3run] frames dumped: $(ls "$SD/frames" | wc -l) ($SD/frames)"
    grep -a -E "ops:|UNKNOWN|FAILED|PRESENTTEX|error" "$SD/padglhost.log" | tail -6 | sed 's/^/[s3run]   host: /'
fi
echo "[s3run] stdout: $(wc -l < "$SD/game.out") lines, stderr: $(wc -l < "$SD/game.err") lines ($SD)"
# PAD-1705: the run is over - its scratch goes (the /games patch, frames, GL ring, video
# feed: GBs); the game's state and the logs stay. PAD_S3_KEEP_SLOT=1 keeps it all.
if [ "${PAD_S3_KEEP_SLOT:-0}" != 1 ]; then
    before=$(du -sm "$SD" "$SD.load" 2>/dev/null | awk '{ s += $1 } END { print s + 0 }')
    bash "$S/s3slot.sh" trim "$SLOT"
    echo "[s3run] slot $SLOT cleared: $before MB -> $(du -sm "$SD" 2>/dev/null | cut -f1) MB (game state and logs kept)"
fi
exit $RC
