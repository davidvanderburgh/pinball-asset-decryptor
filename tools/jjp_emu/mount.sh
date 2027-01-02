#!/bin/bash
# ISO -> a loop-mounted, READ-ONLY game filesystem.
#
# A JJP release ISO is a Clonezilla image: a GPT layout plus partclone images,
# one per partition, gzipped and split into 1 GB chunks.  sda3 is the whole
# Ubuntu root and carries /jjpe/gen1/<Game>.  That is the only one the emulator
# needs; sda2 (/boot) and sda4 (persistent) are restored too because they are
# small and make the tree honest.
#
# The restore is CACHED on the ISO's basename, because it is minutes of work
# and several GB.  Re-running this against the same ISO is a no-op that just
# re-mounts.
#
# Everything is mounted READ ONLY.  The game runs against an overlay built by
# jail.sh, so the restored image is never written to and a run always starts
# from a known state.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)

# --root-only: sda3 alone, restored into the cache, nothing mounted and no
# image switched (ensurejjpselect.sh; see where it is read below).
ROOT_ONLY=0
if [ "${1:-}" = "--root-only" ]; then ROOT_ONLY=1; shift; fi

# The ISO must be known BEFORE padpath.sh is sourced: padpath derives JJP_BASE
# from JJP_ISO, and without it falls back to the current-title pointer.  Source
# it too early and a Godfather ISO resolves to the last-mounted Wonka
# directory, reports "already mounted", and never restores the title asked for.
# So take the ISO from the argument, export it, THEN source padpath.
JJP_ISO=${JJP_ISO:-${1:-}}
export JJP_ISO
. "$HERE/padpath.sh"
# The rig lock (PAD-1814, jjplock.sh): refused while another ticket holds the rig.
jjp_rig_use "mount" || exit 75

[ "$(id -u)" = "0" ] || { echo "mount.sh: must run as root" >&2; exit 2; }

ISO=$JJP_ISO
if [ -z "$ISO" ]; then
    echo "usage: mount.sh <path-to-iso>   (or set JJP_ISO)" >&2
    exit 64
fi
# Accept a Windows path for convenience; the GUI hands us whatever the user
# picked in the file dialog.  jjp_norm_path lives in padpath.sh so that every
# script accepts either spelling and none has its own idea of the conversion.
ISO=$(jjp_norm_path "$ISO")
[ -f "$ISO" ] || { echo "mount.sh: no such ISO: $ISO" >&2; exit 3; }

for tool in partclone.restore gunzip; do
    command -v "$tool" >/dev/null || {
        echo "mount.sh: missing $tool.  apt-get install -y partclone" >&2; exit 4; }
done

BASE=$JJP_BASE
mkdir -p "$BASE"
# When this image was last asked for: the app's automatic clean-up
# (core/space_keeper.py, PAD-613) removes an image unused for 30 days.
touch "$BASE/.used"

# A cache is the restore of one ISO FILE.  An ISO written again under the same
# name - the Modes tab's Build writes <title>.modes.iso over the last one - is
# newer than its restore, and booting the old restore would run the old modes
# with no error (PAD-1350).  Such a cache is dropped and restored again; never
# while a game runs (it may be on it).
#
# PAD-2328: builds share this copy, so it also says which game it is
# (jjpstore.py).  Another ISO under the same name is told by that whatever its
# date, and a build that restored it again has left the mounted root standing
# on a deleted file: harmless while a game runs, dropped before the next one.
JJP_STALE=""
if [ -s "$BASE/sda3.raw" ]; then
    if [ "$ISO" -nt "$BASE/sda3.raw" ]; then
        JJP_STALE="the ISO is newer than its cached restore"
    elif [ "$(python3 "$HERE/jjpstore.py" state --iso "$ISO" --base "$BASE" 2>/dev/null)" = "other" ]; then
        JJP_STALE="the cached restore is not this ISO's game"
    fi
fi
if [ -z "$JJP_STALE" ] && mountpoint -q "$JJP_ROOT" && [ "$(jjp_game_count)" = 0 ] \
        && ! jjp_image_used_elsewhere "$BASE"; then
    JJP_LOOP=$(findmnt -no SOURCE "$JJP_ROOT" 2>/dev/null)
    case "$(cat "/sys/block/${JJP_LOOP##*/}/loop/backing_file" 2>/dev/null)" in
        *"(deleted)") JJP_STALE="a build has restored this game again" ;;
    esac
fi
if [ -n "$JJP_STALE" ]; then
    if [ "$(jjp_game_count)" != 0 ] || jjp_image_used_elsewhere "$BASE"; then
        echo "mount.sh: $JJP_STALE, and a game is running; stop it first" >&2
        exit 6
    fi
    echo "$JJP_STALE: restoring it again"
    if [ "$(cat "$JJP_CURRENT" 2>/dev/null)" = "$BASE" ]; then
        bash "$HERE/stop.sh" >/dev/null 2>&1
        bash "$HERE/unjail.sh" >/dev/null 2>&1
    fi
    for m in "$BASE/root" "$BASE/rootb" "$BASE/boot" "$BASE/perm" "$BASE/iso"; do
        mountpoint -q "$m" && umount -l "$m" 2>/dev/null
    done
    rm -f "$BASE"/sda*.raw "$BASE/sda3.id"
    rm -rf "$BASE"/edits[0-9]*      # a project's changes over it (PAD-2785)
fi

# ROOT ONLY (2026-09-15).  The JJP menu program links against a handful of the
# root's libraries and needs nothing else of the image, and it used to get them
# by calling this script whole: a loaded 13 GB multi-boot ISO restored sda3,
# sda5, sda2 and sda4 behind a Multi-boot tab that said nothing for ten
# minutes, and switched the emulator's current image on the way.  This mode
# restores sda3 and stops: no other partition, no mount, no switch.
if [ "$ROOT_ONLY" = "1" ] && [ -s "$BASE/sda3.raw" ]; then
    echo "root: $BASE/sda3.raw (already restored)"
    exit 0
fi

# Is the RIGHT image already mounted?
#
# This test used to be "is anything mounted at $JJP_ROOT", with $JJP_ROOT a
# FIXED path — so once one title was up, every other ISO reported "already
# mounted" and the GUI's picker appeared to do nothing at all.  $JJP_BASE is
# now derived from the ISO, so a different title is a different directory and
# this can only ever be true for the one actually asked for.
if [ "$ROOT_ONLY" = "0" ] && mountpoint -q "$JJP_ROOT"; then
    echo "already mounted: $JJP_ROOT"
    # root B of a multi-boot ISO (item 117) may have been unmounted on its own
    # (a lazy teardown, a WSL idle-out); put it back so jail.sh finds it
    if [ -s "$JJP_ROOTB_RAW" ] && ! mountpoint -q "$JJP_ROOTB" 2>/dev/null; then
        mkdir -p "$JJP_ROOTB"
        mount -o ro,loop "$JJP_ROOTB_RAW" "$JJP_ROOTB" 2>/dev/null && echo "re-mounted root B at $JJP_ROOTB"
    fi
    echo "$JJP_BASE" > "$JJP_CURRENT"
    echo "game=$(jjp_title)"
    echo "multiboot=$(jjp_multiboot && echo 1 || echo 0)"
    echo "rootb=$(mountpoint -q "$JJP_ROOTB" 2>/dev/null && echo "$JJP_ROOTB" || echo none)"
    exit 0
fi

# A DIFFERENT title may still be mounted from a previous run.  It has to come
# down first: the jail overlays whichever root was current when it was built,
# so leaving it up would run the OLD title while every label said the new one.
if [ "$ROOT_ONLY" = "0" ] && [ -r "$JJP_CURRENT" ]; then
    PREV=$(cat "$JJP_CURRENT" 2>/dev/null)
    if [ -n "$PREV" ] && [ "$PREV" != "$JJP_BASE" ]; then
        echo "switching image: $PREV -> $JJP_BASE"
        bash "$HERE/stop.sh" >/dev/null 2>&1
        JJP_BASE="$PREV" JJP_ROOT="$PREV/root" bash "$HERE/unjail.sh" >/dev/null 2>&1
        # Another rig slot may stand on the old image (PAD-2071): then it stays up.
        jjp_image_used_elsewhere "$PREV" ||
        for m in "$PREV/root" "$PREV/rootb" "$PREV/boot" "$PREV/perm" "$PREV/iso"; do
            mountpoint -q "$m" && umount -l "$m" 2>/dev/null
        done
    fi
fi

ISOMNT=$BASE/iso
mkdir -p "$ISOMNT"
mountpoint -q "$ISOMNT" || mount -o ro,loop "$ISO" "$ISOMNT" || {
    echo "mount.sh: could not loop-mount the ISO" >&2; exit 5; }

IMG=$(ls -d "$ISOMNT"/home/partimag/img 2>/dev/null | head -1)
[ -d "$IMG" ] || { echo "mount.sh: $ISO does not look like a JJP Clonezilla image" >&2; exit 6; }
# Clonezilla's own `parts` is the list the SOURCE machine had (sda1-4 on a
# stock image); a multi-boot ISO (item 116) carries an sda5 set as well, so
# the sets are read off the image directory - the same list the restore
# below walks.
echo "partitions in image: $(cat "$IMG/parts" 2>/dev/null)"
echo "piece sets in image: $(ls "$IMG" 2>/dev/null | grep -oE '^sda[0-9]+\.' | sort -u | tr -d '.' | tr '\n' ' ')"

restore_one() {
    part=$1; dest=$2
    if [ -s "$dest" ]; then
        echo "  $part: already restored ($(stat -c%s "$dest") bytes)"
        return 0
    fi
    set -- "$IMG/$part".*-ptcl-img.gz.*
    [ -e "$1" ] || { echo "  $part: not in this image, skipping"; return 1; }
    echo "  $part: restoring $# chunk(s) ($(du -shc "$@" | tail -1 | cut -f1) compressed) -> $dest"

    # -C disables partclone's "target is smaller than source" check.  Restoring
    # into a fresh regular file, partclone sees a 0-byte target and refuses
    # ("Target partition size(0 MB) is smaller than source"); the check is meant
    # for a real partition that might genuinely be too small.  Here the target
    # is a SPARSE FILE on a filesystem with plenty of room, so it just grows -
    # the check is not protecting anything.  (Wonka never hit this because its
    # image was already restored on disk from an earlier session, so mount.sh
    # skipped straight to "already restored"; Godfather is the first real
    # restore and the first to exercise this path.)
    #
    # PROGRESS, one line per ten percent.  This used to pass -N and throw
    # stderr away - and in partclone 0.3.x -N is "use the NCURSES interface",
    # not "no curses": the rig was asking for the full-screen UI and sending
    # it to /dev/null, so a restore off a USB disk was minutes of nothing.
    # The Emulate JJP tab streams this script's lines, and it sat on
    # "Starting..." with no movement for a whole restore (David, 2026-09-13:
    # "it looks stuck?").  TEXT mode (no -N) prints carriage-return updates
    # to stderr - "Elapsed: ..., Remaining: ..., Completed:   7.62%, ..." -
    # every -f seconds, -B without the block-count line under each; the
    # filter turns them into a line per ten percent, and the restore's own
    # exit status is read off the pipeline, not the filter's.  (Proven on a
    # 3.4 GB ISO in the app's distro, 2026-09-13.)
    #
    # INTO $dest.part, renamed only when whole.  "Already restored" above is
    # `-s $dest`, so a restore written straight to $dest and cut short (the app
    # closed, WSL idled out) left a torn image that every later run trusted.
    # And the name is THIS run's own ($$), PAD-218: a cancelled restore that
    # kept going beside a new one used to rename the new one's half-written
    # $dest.part into place when it finished first.
    local tmp="$dest.part.$$"
    rm -f "$dest.part" "$tmp"
    # A killed run's part is several GB nobody names again: gone with its run.
    local old
    for old in "$dest".part.*; do
        [ -e "$old" ] && ! kill -0 "${old##*.}" 2>/dev/null && rm -f "$old"
    done
    cat "$IMG/$part".*-ptcl-img.gz.* | gunzip -c \
        | partclone.restore -C -f 1 -B -s - -o "$tmp" 2>&1 >/dev/null \
        | tr '\r' '\n' \
        | awk -v part="$part" '
            /Completed:/ {
                sub(/.*Completed:[ ]*/, "")
                p = int(int($1) / 10) * 10
                if (p > last) { last = p; printf "  %s: %d%%\n", part, p; fflush() }
            }'
    if [ "${PIPESTATUS[2]}" != "0" ]; then
        echo "  $part: partclone failed" >&2; rm -f "$tmp"; return 1
    fi

    # partclone writes only the USED blocks, so the file ends at the last used
    # block, which may fall short of the filesystem's declared size - and then
    # the loop mount refuses it as "filesystem extends beyond the end of the
    # device".  Size the file up to the ext4 superblock's own block_count so
    # the mount always fits.  (ext4 superblock: s_blocks_count_lo @0x400+0x4,
    # s_log_block_size @0x400+0x18 giving block size = 1024<<n.)
    local fs_size
    fs_size=$(python3 - "$tmp" <<'PY'
import struct, sys
with open(sys.argv[1], 'rb') as f:
    f.seek(0x400)
    sb = f.read(0x100)
if sb[56:58] != b'\x53\xef':          # ext magic 0xEF53, little-endian
    print(0); sys.exit()
blocks = struct.unpack_from('<I', sb, 0x4)[0]
log_bs = struct.unpack_from('<I', sb, 0x18)[0]
print(blocks * (1024 << log_bs))
PY
)
    if [ -n "$fs_size" ] && [ "$fs_size" -gt 0 ]; then
        cur=$(stat -c%s "$tmp")
        [ "$cur" -lt "$fs_size" ] && truncate -s "$fs_size" "$tmp"
    fi
    mv -f "$tmp" "$dest"
}

JJP_FRESH=1; [ -s "$BASE/sda3.raw" ] && JJP_FRESH=0
restore_one sda3 "$BASE/sda3.raw" || { echo "mount.sh: sda3 is required" >&2; exit 7; }
# Say which game it is, so a build can start from it (PAD-2328).  Never for a
# copy that was already here: nothing says what that one is.
[ "$JJP_FRESH" = 1 ] && python3 "$HERE/jjpstore.py" stamp --iso "$ISO" --base "$BASE"
if [ "$ROOT_ONLY" = "1" ]; then
    umount "$ISOMNT" 2>/dev/null || umount -l "$ISOMNT" 2>/dev/null
    echo "root: $BASE/sda3.raw"
    exit 0
fi
# EVERY other ext4 set the ISO carries: sda2 (/boot) and sda4 (perm) on a stock
# ISO, and sda5 - root B, the second image - on a multi-boot install ISO
# (mkjjpmulti.py, item 116).  Read off the image directory, not from a list, so
# an ISO with a set this script has never seen still restores it.
for f in "$IMG"/sda*.ext4-ptcl-img.gz.aa; do
    [ -e "$f" ] || continue
    part=$(basename "$f"); part=${part%%.*}
    [ "$part" = "sda3" ] && continue
    restore_one "$part" "$BASE/$part.raw" || true
done

mkdir -p "$JJP_ROOT" "$JJP_BOOTP" "$JJP_PERM"
mountpoint -q "$JJP_ROOT"  || mount -o ro,loop "$BASE/sda3.raw" "$JJP_ROOT"
[ -s "$BASE/sda2.raw" ] && { mountpoint -q "$JJP_BOOTP" || mount -o ro,loop "$BASE/sda2.raw" "$JJP_BOOTP" 2>/dev/null; }
[ -s "$BASE/sda4.raw" ] && { mountpoint -q "$JJP_PERM"  || mount -o ro,loop "$BASE/sda4.raw" "$JJP_PERM" 2>/dev/null; }
# Root B, read-only here too; jail.sh lays a tmpfs over it inside the jail.
if [ -s "$JJP_ROOTB_RAW" ]; then
    mkdir -p "$JJP_ROOTB"
    mountpoint -q "$JJP_ROOTB" || mount -o ro,loop "$JJP_ROOTB_RAW" "$JJP_ROOTB" 2>/dev/null
fi

echo "$JJP_BASE" > "$JJP_CURRENT"
echo "mounted: $(mount | grep -c "$JJP_BASE") filesystem(s) under $JJP_BASE"
echo "game=$(jjp_title)"
echo "multiboot=$(jjp_multiboot && echo 1 || echo 0)"
echo "rootb=$(mountpoint -q "$JJP_ROOTB" 2>/dev/null && echo "$JJP_ROOTB" || echo none)"
