#!/bin/bash
# cardmount.sh <card.raw> [--part N] [--umount] - mount a Spike 2 card's games
# partition, READ ONLY, WITHOUT ROOT, so a title can be run without extracting
# 6 GB first.
#
#   cardmount.sh .../jaws_le-1_02_0.Release.16G.sdcard.raw
#   -> $HOME/card/jaws_le-1_02_0   (and prints the title directory)
#
#   cardmount.sh multi.raw --part 7
#   -> $HOME/card/multi.p7         (item 90: partition N of a multi-image card;
#                                   the default is the FIRST games partition, p3,
#                                   and --part N mounts any other one beside it,
#                                   sharing the same local cache copy)
#
# WHY THIS IS POSSIBLE AT ALL. The obvious `mount -o loop,offset=` needs real
# root, and this rig has no sudo. Two things make it work anyway:
#
#   * fuse2fs, e2fsprogs' own read-only-capable ext4 driver in USERSPACE. It is
#     not installed and does not need to be: `apt-get download` works as an
#     ordinary user, and `dpkg-deb -x` into a private prefix gives a working
#     binary with no package manager and no privilege. See ensure_fuse2fs().
#   * fusermount3 is setuid, so an unprivileged user may create a FUSE mount -
#     and FUSE is one of the few filesystem types the kernel permits inside a
#     user namespace, which is where run_game.sh does its work.
#   * where even setuid cannot mount (a container without SYS_ADMIN), the run
#     has already moved into a user namespace of its own and fuse2fs mounts
#     there directly - padpath.sh pad_card_ns (PAD-872).
#
# The partition is mounted `ro`. Nothing here can write to a card image, which
# is the right guarantee to have when the images are the only copies.
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
# $PAD_HOME, so THE PLACE A CARD IS MOUNTED AND THE PLACE IT IS UNMOUNTED FROM
# are the same string however the two scripts were invoked. killgame.sh unmounts
# what /proc/self/mounts lists under $PAD_CARDS; if this mounted under a different $HOME the
# unmount would silently match nothing, which is exactly the bug padpath.sh's
# header describes. Sourced from padpath.sh, which resolves it once.
. "$SELF/padpath.sh"
PREFIX=$PAD_HOME/local
CARDS=$PAD_CARDS          # per rig slot (padpath.sh): a slot unmounts only its own
# THE SHARED CARD STORE (PAD-651): when /mnt/wsl/cards is mounted (cardstore.ps1: one ext4 disk file on the NVMe,
# attached to the WSL VM by name, so EVERY distro sees it), the cache lives there - one cache for the sessions'
# Ubuntu, the app's runtime and the app's data disk, sized for the newest build of every title. Without it (a
# machine without the store, a reboot before the logon task ran) the cache is $PAD_HOME/cardcache as it always was.
# PAD_CARD_CACHE_DIR names another.
# THE USER'S CACHE DISK (PAD-1459). A user has no store, and their cache lived inside a Linux disk that only ever
# grows on C:. The app now gives it a disk of its own (rigdata.ensure_cache_disk: pad-cardcache.vhdx, XFS with
# reflink, attached by name at /mnt/wsl/padcache in every distro), moves the old cache into it once (cachedisk.sh
# move), and the copier below shares each new copy's identical blocks with what is there (storededupe.py): a custom
# build is the stock card with a few files changed, an LE card shares 73-80% with its Pro. cache_kind `disk`.
CACHE_DISK=${PAD_CACHE_DISK_MOUNT:-/mnt/wsl/padcache}
# PAD-1979: a store this machine has but that a WSL restart unmounted is mounted again here, or said loudly - booting
# every card off D: quietly made a four-rig sweep fail eight healthy builds (storemount.sh)
. "$SELF/storemount.sh"
# the machine's one copy lock (PAD-2207): a plain boot's copier takes turns with every other read off D:
. "$SELF/copylock.sh"
store_ensure
if [ -n "${PAD_CARD_CACHE_DIR:-}" ]; then
    CACHE=$PAD_CARD_CACHE_DIR
elif [ -d /mnt/wsl/cards/cardcache ] && mountpoint -q /mnt/wsl/cards 2>/dev/null; then
    CACHE=/mnt/wsl/cards/cardcache
elif [ -d "$CACHE_DISK/cardcache" ] && mountpoint -q "$CACHE_DISK" 2>/dev/null; then
    CACHE=$CACHE_DISK/cardcache
else
    CACHE=$PAD_HOME/cardcache
fi
# THE LIBRARY STAYS (PAD-727). The store was filled with the newest build of every title on 2026-10-20 and the
# eviction below was plain least-recently-booted, so four days of older versions and custom builds booted on purpose
# pushed 37 newest builds out of it - and the next 53-build sweep copied them off D: again (PAD-723). An entry whose
# image sits directly in the library folder and still has the stamp it was copied with is now never evicted, not by
# the copier making room and not by the app's 30-day clean-up (--cache-list says which). A newer build replacing
# it, or the image moving to `older versions`, makes it an ordinary entry again. PAD_CARD_LIBRARY names another
# folder; a machine without that folder pins nothing and the cache works as it always did.
#
# THE LIBRARY LIVES ON THE STORE, ONCE (PAD-966). David: "I want to be storing ONE copy of a disk image since they
# are so large". With the store mounted, the library is /mnt/wsl/cards/library: precache.sh takes every card from
# the INTAKE folder (D:\Pinball\images\Stern\spike2, where downloads land) into it once, compact (used blocks only,
# same name, same mtime), and a card there boots where it lies (on_cache_disk) - no cache entry, no copy. The raw in
# the intake folder is then redundant: a boot of it, by whatever path names it (the app's picker, an old sweep list,
# the Write tab), is served from the library file (library_copy), so nothing is copied twice. Not on the hard disk
# D: itself, measured: five rigs share its 95 random reads a second and a 330 GB sweep is 39+ minutes of its time,
# against nothing from the NVMe. Without the store, or before the first intake, the library is the intake folder as
# before and the cache does the work.
STORE_LIBRARY=/mnt/wsl/cards/library
INTAKE=${PAD_CARD_INTAKE:-/mnt/d/Pinball/images/Stern/spike2}
if [ -n "${PAD_CARD_LIBRARY:-}" ]; then
    LIBRARY=$PAD_CARD_LIBRARY
elif [ "$CACHE" = /mnt/wsl/cards/cardcache ] && [ -d "$STORE_LIBRARY" ]; then
    LIBRARY=$STORE_LIBRARY
else
    LIBRARY=$INTAKE
fi
# THE STORE IS CAPPED, LEAST RECENTLY BOOTED OUT FIRST (PAD-2082). David: the store's file had reached 269 GB on C:
# holding every intake card (69 Spike 2 cards, 27 Spike 3 trees) whether he played it or not. Now the library is no
# longer filled from the intake (precache.sh takes nothing new by default): a card not on the store boots from D: and
# is copied into the cache on its first boot, as on any machine. And ONE cap covers everything on the store - the
# library, the cache and the Spike 3 trees - measured as what the store's disk really uses (shared blocks once), so
# the cap bounds the vhdx file itself. cache_make_room and cache_prune take library cards and Spike 3 trees as they
# take cache entries, least recently booted first, but only one whose card image can make it again: a library card
# whose original is in the intake folder (or its `older versions`) with the same size and date, a tree whose image
# is there as it was built from. The last copy of anything is never taken. PAD_STORE_MAX_GB (40) or
# `cardmount.sh --cache-limit N` sets the cap.
STORE_ROOT=/mnt/wsl/cards
S3STORE=$(cd "$SELF/.." 2>/dev/null && pwd)/spike3_emu/s3store.py
store_capped() { [ "$CACHE" = "${STORE_ROOT:-/mnt/wsl/cards}/cardcache" ] && [ -z "${PAD_CARD_LIBRARY:-}" ]; }
# A library card's last boot: the stamp a boot leaves in .used/ (cache_pick), else the file's access time (relatime:
# a mount reads it, so it says roughly when it was last booted before the stamps existed).
lib_touch() {   # <library file>
    [ -n "${STORE_LIBRARY:-}" ] || return 0
    local d="$STORE_LIBRARY/.used"
    case $1 in "$STORE_LIBRARY"/*) ;; *) return 0 ;; esac
    mkdir -p "$d" 2>/dev/null && chmod 1777 "$d" 2>/dev/null
    touch "$d/$(basename "$1")" 2>/dev/null
    return 0
}
lib_last() {   # <library file>
    stat -c %Y "$STORE_LIBRARY/.used/$(basename "$1")" 2>/dev/null || stat -c %X "$1" 2>/dev/null || echo 0
}
# ok: the original is there, same size+mtime (in the intake or its `older versions`), so a boot can copy it again;
# unreachable: the intake's drive is not attached (kept until it is); lost: nowhere to copy it from - kept for good.
lib_source_state() {   # <library file>
    local n k o
    n=$(basename "$1"); k=$(stamp_key "$(cache_stamp "$1")")
    for o in "$INTAKE/$n" "$INTAKE/older versions/$n"; do
        [ -f "$o" ] && [ "$(stamp_key "$(cache_stamp "$o")")" = "$k" ] && { echo ok; return; }
    done
    if [ -d "$INTAKE" ]; then echo lost; else echo unreachable; fi
}
# Everything on the store beside the cache entries, one line each (tab-separated):
#   <kind> <id> <last_epoch> <kb> <state> <use>      kind lib (a library card: id its file name) | s3 (a Spike 3 tree)
# use: mounted | building | - . Nothing on a machine without the store.
store_items() {
    local f u r
    store_capped || return 0
    r=${CACHE_READERS-$(cache_readers)}
    for f in "$STORE_LIBRARY"/*.raw; do
        [ -f "$f" ] || continue
        u=-
        case $'\n'"$r"$'\n' in *$'\n'"$f"$'\n'*) u=mounted ;; esac
        printf 'lib\t%s\t%s\t%s\t%s\t%s\n' "$(basename "$f")" "$(lib_last "$f")" \
            "$(du -k "$f" 2>/dev/null | cut -f1)" "$(lib_source_state "$f")" "$u"
    done
    if [ -f "$S3STORE" ] && [ -d "$STORE_ROOT/spike3/cards" ] && command -v python3 > /dev/null 2>&1; then
        PAD_SPIKE3_STORE="$STORE_ROOT/spike3" python3 "$S3STORE" list 2>/dev/null \
            | awk -F'\t' '$1 == "tree" { printf "s3\t%s\t%s\t%s\t%s\t%s\n", $2, $3, $4, $5, $6 }'
    fi
}
# Takes one store item off the store (never one in use: checked again here, at the last moment). 0 when it is gone.
store_item_drop() {   # <kind> <id>
    case $2 in */*|.|..|'') return 1 ;; esac
    case $1 in
        lib)
            local f="$STORE_LIBRARY/$2"
            case $'\n'"$(cache_readers)"$'\n' in *$'\n'"$f"$'\n'*) return 1 ;; esac
            rm -f "$f" "$STORE_LIBRARY/.used/$2" 2>/dev/null
            [ ! -e "$f" ] ;;
        s3)
            PAD_SPIKE3_STORE="$STORE_ROOT/spike3" python3 "$S3STORE" remove "$2" > /dev/null 2>&1
            [ ! -e "$STORE_ROOT/spike3/cards/$2" ] ;;
        *) return 1 ;;
    esac
}
# The space the copier leaves free. On a distro's own disk that space is the distro's (cardstage.sh asks 30 GB);
# the store holds nothing but the cache, so it keeps only a margin - with the library pinned in it, that margin is
# the difference between an older version cached and one booted where it lies.
if [ "$CACHE" = /mnt/wsl/cards/cardcache ] || [ "$CACHE" = "$CACHE_DISK/cardcache" ]; then
    CACHE_KEEP_GB=${PAD_STORE_KEEP_FREE_GB:-2}
else
    CACHE_KEEP_GB=${PAD_CACHE_KEEP_FREE_GB:-8}
fi
FUSE2FS="$PREFIX/usr/bin/fuse2fs"
# Both library directories, because the packages unpacked into $PREFIX put
# their libraries in /lib up to 24.04 and in /usr/lib from 26.04 (PAD-437).
export LD_LIBRARY_PATH="$PREFIX/lib/x86_64-linux-gnu:$PREFIX/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"

die() { echo "[card] $*" >&2; exit 1; }

# HAND FILES BACK when this runs as root (a PAD_PIVOT session - item 13).
# Everything here lives under the DESKTOP USER's home, and a root-owned
# stamp/cache/mountpoint in their directory is the same trap watch.sh already
# fixes for its logs: the next ordinary run cannot overwrite it. No-op for a
# normal user run.
#
# THIS WAS A LOCAL COPY THAT ASKED `stat -c %U "$HOME"`, and under `sudo` $HOME
# is /root - which root owns, so the copy returned having chowned nothing on
# exactly the runs that needed it (PAD-182). padpath.sh's pad_give_back is the
# one definition and asks $PAD_HOME, which is the home this rig belongs to
# however the script was reached. Kept as a name because five call sites read
# better with the short one.
give_back() { pad_give_back "$@"; }

# LOCAL IMAGE CACHE - why card boots were slow, and why the SECOND one is not.
#
# The card images live on the Windows D: drive, so every cold read goes
# NTFS -> 9p -> fuse2fs: measured 139 MB/s for the raw image and roughly half
# that once fuse2fs is on top, against native ext4 for an extracted title. The
# page cache already makes REPEAT reads free while WSL stays up (measured
# 2.83 s -> 0.016 s on a 180 MB asset), so the cost that matters is the first
# boot of a title after a WSL start.
#
# The fix is a copy of the image on the WSL disk. It used to be made in the
# BACKGROUND while the game booted off the original - which meant the copy and
# the boot fought over the same 9p reads: 177 s to first picture with laggy
# input, against ~60-70 s for the copy alone plus ~9-15 s for a cached boot.
# So since item 74 the first mount WAITS for the copy (with progress lines) and
# then mounts the fresh cache - copy-then-boot, faster in total and never
# laggy. The detached copier is unchanged underneath; --precache starts it
# early (card pick time) and a stalled or failed copy falls back to booting
# the original exactly as before. dd conv=sparse punches holes for the zero
# blocks, so a 15 GB image lands as only its real data - and since PAD-484
# cardcopy.py reads only that data too (each ext partition's used blocks,
# by its own bitmaps): ~25 s an 8 GB card off D: instead of 1-2 minutes.
#
# PAD_CARD_CACHE=0 turns it off. The stamp file records path+size+mtime of the
# source, but only SIZE+MTIME are the identity (item 34): David keeps
# byte-identical cards at two and three paths, and while the path was part of
# the compare, every launch that alternated paths re-ran the full 7.3 GB copy
# - batman three times for bytes that never changed. A new dump of the same
# title still invalidates: a re-export gets a new size/mtime. The trade: two
# DIFFERENT cards sharing a label AND coincidentally identical size+mtime
# would wrongly share a cache. The path stays in the stamp for debugging, and
# staying with the full-stamp WRITE keeps every pre-fix stamp valid here.
# `rm -rf ~/cardcache` is the whole reclaim story.
cache_stamp() { stat -c "%n %s %Y" "$1" 2>/dev/null; }
# The identity: the stamp's last two fields, taken from the right so a path
# with spaces cannot shift them.
stamp_key() { local s="${1% *}"; echo "${s##* } ${1##* }"; }

# Is the cached copy present with the image's size+mtime? One definition,
# because cache_pick asks it on the way in and cache_wait on the way out.
cache_valid() {   # <img> <copy> <stamp>
    [ -f "$2" ] && [ -f "$3" ] \
        && [ "$(stamp_key "$(cat "$3")")" = "$(stamp_key "$(cache_stamp "$1")")" ]
}

# Is the pid in the pid file OUR copier, alive right now? Two review findings
# killed the old bare `kill -0` here. (1) The pid file survives a WSL restart
# on the ext4 disk, pids restart low, and a long-lived same-user daemon can
# REUSE the recorded pid - kill -0 then reads "running" forever, no copier is
# ever respawned, and every sync boot eats the full stall timeout. (2) The
# GUI's Start runs as ROOT (PAD_PIVOT) while --precache runs as the user;
# kill -0 across that boundary is EPERM, which read as "stale" and spawned a
# DUPLICATE dd over the live one. /proc answers both: the cmdline of any
# user's process is readable, and the copier's argv carries the cache path,
# so identity comes with liveness in one test - and matching THIS label's
# copy path (not just "cardcache") keeps a pid reused by another card's
# copier from reading as ours.
copier_alive() {   # <pidf> <copy>
    local pid
    pid=$(cat "$1" 2>/dev/null) && [ -n "$pid" ] \
        && grep -qsa -- "$2" "/proc/$pid/cmdline"
}

# Is this cache entry the library's? Its .src names the image it was copied from; the entry is pinned when that
# image is a file directly in $LIBRARY (by either spelling: the repo's images/ is a junction to the same folder) and
# still has the entry's stamp.
cache_pinned() {   # <label>
    local s img lib
    s=$(cat "$CACHE/$1.src" 2>/dev/null) || return 1
    img=${s% * *}
    lib=$(readlink -f "$LIBRARY" 2>/dev/null) && [ -n "$lib" ] && [ -d "$lib" ] || return 1
    [ "$(readlink -f "$(dirname "$img")" 2>/dev/null)" = "$lib" ] || return 1
    cache_valid "$img" "$CACHE/$1.raw" "$CACHE/$1.src"
}

# Any OTHER label's copier live right now? One copier at a time, MACHINE-WIDE:
# the card images live on one spinning disk (repo images/ is a JUNCTION to
# D:\Pinball\images - same files, two spellings), and two concurrent dd
# readers seek-thrash it to ~6 MB/s COMBINED for the pair - live-measured
# 2026-08-23, when a pick-time precache ran beside another copy and D: pegged
# at 100% for minutes with both copies crawling. Prints the other label.
other_copier() {   # <own-copy-path>
    local f c
    for f in "$CACHE"/*.pid; do
        [ -e "$f" ] || continue
        c="${f%.pid}.raw"
        [ "$c" = "$1" ] && continue
        if copier_alive "$f" "$c"; then basename "${f%.pid}"; return 0; fi
    done
    return 1
}

# Is any mount of this label live - the games mount at $CARDS/<label> OR one
# of the per-partition ones at $CARDS/<label>.pN (item 90: a PAD_SELECT run
# mounts every games partition of a multi-image card beside the first)? ONE
# test, because both the cache manager's eviction guard and --cache-drop ask
# it, and a check that saw only the plain directory would evict the cache
# copy out from under a live .p7 mount.
label_mounted() {   # <label>
    local m
    for m in "$CARDS/$1" "$CARDS/$1".p*; do
        mountpoint -q "$m" 2>/dev/null && return 0
    done
    return 1
}

# Is the cached copy in use ANYWHERE (PAD-739)? label_mounted sees only THIS rig slot's mounts ($CARDS is per slot),
# so a card booted in rig 2 read as free to a delete from the Emulate tab (slot 0). Every reader of a copy - the
# fuse2fs that mounts it, a live copier - has the copy's path as one whole argument, so /proc answers for every slot.
# Read in-shell (read -d ''), never by a grep whose own argv would carry the path and match itself. One pass lists
# every argument naming a file in the cache; --cache-list takes it once (CACHE_READERS) rather than once a card.
cache_readers() {
    local f a
    for f in /proc/[0-9]*/cmdline; do
        while IFS= read -r -d '' a; do
            case $a in "$CACHE"/*|"${STORE_LIBRARY:-$CACHE}"/*) printf '%s\n' "$a" ;; esac
        done < "$f" 2>/dev/null
    done
}
cache_in_use() {   # <label>
    local c="$CACHE/$1.raw" r
    label_mounted "$1" && return 0
    r=${CACHE_READERS-$(cache_readers)}
    case $'\n'"$r"$'\n' in *$'\n'"$c"$'\n'*|*$'\n'"$c.partial"$'\n'*) return 0 ;; esac
    return 1
}

# Where the entry's image stands (PAD-739), for the Cache window and the clean-ups:
#   ok           the image is there with the entry's stamp - the copy is what a boot of it uses
#   changed      the image is there but rebuilt or replaced since (or the entry has no stamp): never used again
#   gone         its folder is there but the file is not (deleted or renamed), and the folder was scratch (a ticket's
#                C:\tmp\PAD-n, /tmp, /var/tmp, %TEMP%, a staging folder): never used again unless it comes back
#   lost         the same, but the folder was somebody's own (a Desktop, Documents, OneDrive, a games drive): the
#                cached copy may be the LAST copy of a custom build (PAD-1453: "Godzilla ... daveyvandy modes v36",
#                whose OneDrive Desktop source was deleted, sat in the cache as the only copy left). Nothing
#                automatic takes it - not the copier making room, not --cache-prune, not the app's clean-up; only
#                a delete someone asks for (--cache-drop, the Cache window)
#   unreachable  its folder is not there either (a drive not attached, a share offline): may be used again
# A folder is scratch when its path says so; anything else counts as somebody's own.
src_is_scratch() {   # <image path>
    case $1 in
        /tmp/*|/var/tmp/*|*/tmp/*|*/Temp/*|*/temp/*|*/pytest-of-*|*/pad_cardstage*|*/PAD-[0-9]*/*|*/pad[0-9]*/*) return 0 ;;
    esac
    return 1
}
cache_source_state() {   # <label>
    local s img
    s=$(cat "$CACHE/$1.src" 2>/dev/null) || { echo changed; return; }
    img=${s% * *}
    # A stamp naming a file in the cache itself is the copy stamped against ITSELF (on_cache_disk below says how
    # that happened): no image anyone boots carries that identity, so the entry is dead however present the file is.
    case $(readlink -f "$img" 2>/dev/null) in "$(readlink -f "$CACHE" 2>/dev/null)"/*) echo changed; return ;; esac
    if [ -f "$img" ]; then
        cache_valid "$img" "$CACHE/$1.raw" "$CACHE/$1.src" && echo ok || echo changed
    elif [ -d "$(dirname "$img")" ] || src_drive_present "$img"; then
        # (a whole folder deleted from a drive that IS attached is as gone as a file deleted from it: PAD-1453 found
        # Heisei v36's build folder removed from the Desktop and its copy read as a drive merely offline)
        if src_is_scratch "$img"; then echo gone; else echo lost; fi
    else
        echo unreachable
    fi
}
# Is the drive (or share) the image was on attached right now? /mnt/<letter> with something in it; any other path
# is on a Linux disk that is always there.
src_drive_present() {   # <image path>
    local root
    case $1 in
        /mnt/wsl/*) return 1 ;;
        /mnt/?/*) root=${1:0:6} ;;
        /mnt/*) return 1 ;;
        *) return 0 ;;
    esac
    [ -d "$root" ] && [ -n "$(ls -A "$root" 2>/dev/null | head -1)" ]
}

# THE CACHE'S OWN SIZE LIMIT (PAD-739). cache_make_room evicted only when `df` said the disk was nearly full - and on
# a distro's own disk `df` reports the VIRTUAL size of its ext4.vhdx (1 TB by default), not the Windows drive behind
# it. So on a machine without the store nothing was ever evicted: a user's ~/cardcache reached 150 GB over a month of
# custom Godzilla builds, the distro disk 226 GB on C:. A limit on what the cache itself holds is the bound df cannot
# give. `cardmount.sh --cache-limit N` saves it beside the cache (.limit_gb, 0 = none); without one it is 64 GB on a
# distro disk (PAD_CACHE_MAX_GB).
# THE STORE HAS ONE TOO (PAD-1453). It had none ("its own sized disk holding nothing else"), so cardcache grew until
# the store's 600 GB maximum was in sight: 103 GB on 2026-11-19, nearly all of it ticket scratch (C:\tmp\PAD-n
# builds booted once) - and the store's file never shrinks, so C: paid for every byte. The library lives beside the
# cache now (PAD-966: /mnt/wsl/cards/library, outside this count), so the cache holds only what is NOT the library:
# 25 GB (PAD_STORE_CACHE_MAX_GB) is three or four custom builds in flight.
cache_limit_gb() {
    local v
    if store_capped; then
        # PAD-2082: the whole store's cap, saved at the store's top (a cache-only .limit_gb from before is not it)
        v=$(tr -dc 0-9 2>/dev/null < "$STORE_ROOT/.limit_gb")
        if [ -n "$v" ]; then echo $((10#$v)); else echo "${PAD_STORE_MAX_GB:-40}"; fi
        return
    fi
    v=$(tr -dc 0-9 2>/dev/null < "$CACHE/.limit_gb")
    if [ -n "$v" ]; then echo $((10#$v)); return; fi
    if [ "$CACHE" = /mnt/wsl/cards/cardcache ]; then echo "${PAD_STORE_CACHE_MAX_GB:-25}"; else echo "${PAD_CACHE_MAX_GB:-64}"; fi
}
cache_limit_file() { if store_capped; then echo "$STORE_ROOT/.limit_gb"; else echo "$CACHE/.limit_gb"; fi; }
# ON THE USER'S CACHE DISK (PAD-1459) the limit counts what the disk really holds: `du` counts every file's blocks
# in full, shared or not, so five custom builds of one title holding 1.3 builds' worth of unique data read as five -
# and the 64 GB would have held exactly as many builds as before. The disk holds nothing but the cache (and the
# dedupe's hash index, a few MB), so its own used blocks, less what the empty filesystem takes (.base_kb, written
# when it was made), are the cache's size. XFS finishes its pending frees before it answers statfs, so a measure
# right after an eviction already sees it gone.
# PAD-2326: the sounds the app keeps for faster extracts (core/sound_store.py: a folder of packs on Windows' own disk,
# or this one on Linux) count under the same limit. The app names the folder, PAD_KEPT_SOUNDS, and it is remembered
# beside the limit for what runs without the app (precache.sh, a sweep). Read live: 0 when it is gone. The app trims
# it to its share of the limit itself; nothing here deletes from it.
kept_sounds_kb() {
    local f d=${PAD_KEPT_SOUNDS:-} was k
    f=$(cache_limit_file); f=${f%/*}/.kept_sounds_dir
    was=$(cat "$f" 2>/dev/null)
    if [ -z "$d" ]; then d=$was
    elif [ "$d" != "$was" ] && [ -d "${f%/*}" ]; then { echo "$d" > "$f"; } 2>/dev/null; fi
    k=0
    if [ -n "$d" ] && [ -d "$d" ]; then k=$(du -sk "$d" 2>/dev/null | tail -1 | cut -f1); fi
    echo "${k:-0}"
}
cache_used_kb() {
    local u b s
    s=$(kept_sounds_kb 2>/dev/null); s=${s:-0}
    local d=${CACHE_DISK:-/mnt/wsl/padcache}
    # PAD-2082: on the store, everything the store's disk holds - library, cache, Spike 3 trees - against one cap
    store_capped && d=$STORE_ROOT
    if [ "$CACHE" = "$d/cardcache" ] && mountpoint -q "$d" 2>/dev/null; then
        u=$(df -k --output=used "$d" 2>/dev/null | tail -1 | tr -d " ")
        b=$(tr -dc 0-9 2>/dev/null < "$d/.base_kb")
        if [ -n "$u" ]; then
            u=$(( u - ${b:-0} )); [ "$u" -lt 0 ] && u=0
            echo $(( u + s )); return
        fi
    fi
    u=$(du -ck "$CACHE"/*.raw "$CACHE"/*.raw.partial 2>/dev/null | tail -1 | cut -f1)
    echo $(( ${u:-0} + s ))
}

# ITEM 77: never start a copy the disk cannot hold - the cache was measured
# at 125 GB real (half the WSL disk) with 29 GB free and NOTHING pruning it.
# Frees space by evicting the least-recently-BOOTED entries first (the .boot
# sidecar; a missing one falls back to the copy's own mtime, which makes
# never-booted strays and pre-item-77 entries the first to go). Never evicts
# the label being copied, a mounted label, one whose copier is live, or the
# library's (cache_pinned, PAD-727); an entry whose image is gone or changed
# can never be booted from again and goes before any other.
# `need` is what the copy can really take: the image's ALLOCATED bytes when
# its filesystem reports them (drvfs does, for NTFS), else its apparent size.
# The copy is sparse (cardcopy.py, or `dd conv=sparse`), so it never lands bigger than what the
# original allocates. Apparent size alone was wrong by 22 GB for a card built
# for a 32 GB SD card (card_size.py: 30.4 GB apparent, 8.5 GB allocated) -
# more than the whole work disk, so merely PICKING it evicted every other
# cached card and then ran off the original anyway. Returns 1 when even
# eviction cannot make room; the boot then runs off the original and nothing
# half-lands. CACHE_KEEP_GB is the floor the rest of the disk keeps
# (PAD_CACHE_KEEP_FREE_GB, default 8, on a distro's disk; 2 on the store).
# PAD-739: it also keeps the cache under its own size limit (cache_limit_gb), because on a distro's disk df is the
# virtual disk's and never ran short; and a copy that never finished goes first of all.
# PAD-816: AND THE WINDOWS DRIVE BEHIND IT. The same virtual-size df let a 14.7 GB copy start on a machine whose C:
# had a few GB left: the vhdx could not grow, ext4 hit a failed write at 3.6 GB and remounted the WHOLE distro
# read-only, and nothing in WSL worked again until a restart. The app names that drive (PAD_HOST_DRIVE, the drvfs
# mount of the drive ext4.vhdx is on); its free space, plus what this call has evicted (freed blocks inside the vhdx
# are reused before it grows - and if they were handed back to Windows instead, df of the drive shows them), is the
# room a copy really has. PAD_HOST_KEEP_FREE_GB (4) stays free for Windows. Not on the store, whose disk is its own.
host_free_kb() {
    [ -n "${PAD_HOST_DRIVE:-}" ] && [ "$CACHE" != /mnt/wsl/cards/cardcache ] || return 1
    df -k --output=avail "$PAD_HOST_DRIVE" 2>/dev/null | tail -1 | tr -d " " | grep -E '^[0-9]+$'
}
# What the copy can really take, in KB. THE COMPACT SIZE FIRST (PAD-964, David: "they are RAW SD card images with
# a lot of blank space that we don't need to copy to cache"): cardcopy.py reads only what the card's filesystems
# use (PAD-484) and the zeros inside that land as holes, so `cardcopy.py --size` - the bytes it will read, at most
# what it writes - is what the copy costs: 6.6 GB of Batman's 7.9 GB image, 9.7 of Bond's 14.4, 6.1 of Foo
# Fighters' 14.4. The room check used the image's whole size and refused Batman with "want 15 GB" on a disk that
# had the room. When cardcopy cannot plan the image (not a card, bitmaps that do not add up: then it copies whole
# partitions, or dd takes over) it is the image's ALLOCATED bytes when its filesystem reports them (drvfs does,
# for NTFS), else its apparent size. One definition, because --cache-check answers "how much does this card need"
# with the same number the copier's room check uses.
cache_need_kb() {   # <img>
    local size alloc used key memo
    if [ "${PAD_CARD_COPY_USED:-1}" != 0 ] && command -v python3 >/dev/null 2>&1; then
        # the plan reads the image's bitmaps through 9p, about a second a card: remembered beside the cache as
        # <label>.need under the image's own identity (size+mtime, as the copy's stamp), so the Visual Pinball
        # tab's check of a whole folder costs that once, not every opening
        key=$(stamp_key "$(cache_stamp "$1")")
        memo="$CACHE/$(card_label "$1").need"
        used=$(cat "$memo" 2>/dev/null)                 # "<need_kb> <size> <mtime>"
        if [ "${used#* }" = "$key" ] && used=${used%% *} && [ "$used" -gt 0 ] 2>/dev/null; then
            echo "$used"
            return
        fi
        if used=$(python3 "$SELF/cardcopy.py" --size "$1" 2>/dev/null) && [ "$used" -gt 0 ] 2>/dev/null; then
            used=$(( used / 1024 ))
            [ -d "$CACHE" ] && { echo "$used $key" > "$memo"; give_back "$memo"; } 2>/dev/null
            echo "$used"
            return
        fi
    fi
    size=$(stat -c %s "$1" 2>/dev/null || echo 0)
    alloc=$(( $(stat -c '%b * %B' "$1" 2>/dev/null || echo 0) ))
    if [ "$alloc" -gt 0 ] && [ "$alloc" -lt "$size" ]; then
        echo $(( alloc / 1024 ))
    else
        echo $(( size / 1024 ))
    fi
}

# A DRY RUN OF THE ROOM RULE (PAD-964). With DRY=1 cache_make_room decides exactly as it would - the same floors,
# the same victims in the same order - but deletes nothing and says nothing: the victims it would take are counted
# in ROOM_EVICT_N / ROOM_EVICT_KB, the room it saw first in ROOM_FREE_KB, and ROOM_WHY names what was short when it
# returns 1 (`disk`, or `host` for the Windows drive behind WSL). That is how a launch, and the Visual Pinball tab
# before it, can say what a card will cost the disk BEFORE the copy starts, from the one rule rather than a guess.
# (every read is ${DRY:-0}: the functions stand alone in the tests, with no top of file)
room_say() { [ "${DRY:-0}" = 1 ] || echo "$@" >&2; }
victim_say() {   # <victim>: a cache label, lib:<file> or s3:<card id>
    case $1 in
        lib:*) echo "library card ${1#lib:}" ;;
        s3:*) echo "Spike 3 card ${1#s3:}" ;;
        *) echo "cached $1" ;;
    esac
}
cache_make_room() {   # <img> <own-copy-path>
    local need keep free f vlabel vboot victim oldest pinned limit used over why
    local host0 hnow hroom hkeep evicted=0 hshort=0 items k id last kb st use
    need=$(cache_need_kb "$1")
    # PAD-2082: the library cards and Spike 3 trees on the store, read once a call (store_items)
    items=$(store_items)
    keep=$(( CACHE_KEEP_GB * 1048576 ))
    limit=$(( $(cache_limit_gb) * 1048576 ))
    host0=$(host_free_kb) || host0=""
    hkeep=$(( ${PAD_HOST_KEEP_FREE_GB:-4} * 1048576 ))
    DRY_GONE=""; ROOM_WHY=""; ROOM_EVICT_N=0; ROOM_EVICT_KB=0; ROOM_FREE_KB=""
    while :; do
        free=$(df -k --output=avail "$CACHE" 2>/dev/null | tail -1 | tr -d " ")
        [ -n "$free" ] || return 0             # df unreadable: do not guess
        # a dry run deletes nothing, so what it would have freed is counted in by hand
        [ "${DRY:-0}" = 1 ] && free=$(( free + evicted ))
        hshort=0
        if [ -n "$host0" ]; then
            hnow=$(host_free_kb) || hnow=$host0
            hroom=$(( host0 + evicted ))
            [ "$hnow" -gt "$hroom" ] && hroom=$hnow
            # The Windows drive's own floor, carried into the ext4 terms the checks below use.
            hroom=$(( hroom - hkeep + keep ))
            if [ "$hroom" -lt "$free" ]; then free=$hroom; hshort=1; fi
        fi
        [ -n "$ROOM_FREE_KB" ] || ROOM_FREE_KB=$free
        over=0
        if [ "$limit" -gt 0 ]; then
            used=$(cache_used_kb)
            [ "${DRY:-0}" = 1 ] && used=$(( used - evicted ))
            [ $(( used + need )) -gt "$limit" ] && over=1
        fi
        [ $(( free - need )) -ge "$keep" ] && [ "$over" = 0 ] && return 0
        victim=""; oldest=0; pinned=0
        # A copy that never finished (WSL shut down or the copier killed mid-copy) is a .partial with no .raw and no
        # live copier: --cache-list never showed it and nothing took it, up to 15 GB each (PAD-739). First out.
        for f in "$CACHE"/*.raw.partial; do
            [ -e "$f" ] || break
            vlabel=$(basename "$f" .raw.partial)
            case " ${DRY_GONE:-} " in *" $vlabel "*) continue ;; esac
            [ "$CACHE/$vlabel.raw" = "$2" ] && continue
            [ -e "$CACHE/$vlabel.raw" ] && continue
            cache_in_use "$vlabel" && continue
            copier_alive "$CACHE/$vlabel.pid" "$CACHE/$vlabel.raw" && continue
            victim="$vlabel"; oldest=0; why="a copy that never finished"
            break
        done
        [ -n "$victim" ] || for f in "$CACHE"/*.raw; do
            [ -e "$f" ] || break
            [ "$f" = "$2" ] && continue
            vlabel=$(basename "$f" .raw)
            case " ${DRY_GONE:-} " in *" $vlabel "*) continue ;; esac
            cache_in_use "$vlabel" && continue
            copier_alive "$CACHE/$vlabel.pid" "$f" && continue
            if cache_pinned "$vlabel"; then pinned=$((pinned + 1)); continue; fi
            case $(cache_source_state "$vlabel") in
                changed|gone) vboot=0 ;;       # its image is gone or changed: dead weight, first out
                lost) pinned=$((pinned + 1)); continue ;;   # maybe the last copy (PAD-1453): never taken to make room
                # ok, or unreachable (a drive not attached: it may boot again once it is) - by its last boot
                *) vboot=$(stat -c %Y "$CACHE/$vlabel.boot" 2>/dev/null \
                           || stat -c %Y "$f" 2>/dev/null) || continue ;;
            esac
            if [ -z "$victim" ] || [ "$vboot" -lt "$oldest" ]; then
                victim="$vlabel"; oldest="$vboot"
            fi
        done
        # PAD-2082: and a library card or Spike 3 tree, by the same rule - one whose image is gone or changed first,
        # never the last copy, never one in use or the one being booted ($PAD_STORE_KEEP: "<kind>:<id>" ...)
        [ -n "$items" ] && [ "${why:-}" != "a copy that never finished" ] && while IFS=$'\t' read -r k id last kb st use; do
            [ -n "$id" ] || continue
            case " ${DRY_GONE:-} " in *" $k:$id "*) continue ;; esac
            case " ${PAD_STORE_KEEP:-} " in *" $k:$id "*) continue ;; esac
            [ "$use" = - ] || continue
            case $st in
                changed|gone) last=0 ;;
                lost) pinned=$((pinned + 1)); continue ;;
            esac
            if [ -z "$victim" ] || [ "$last" -lt "$oldest" ]; then
                victim="$k:$id"; oldest="$last"
            fi
        done <<< "$items"
        if [ -z "$victim" ]; then
            if [ $(( free - need )) -ge "$keep" ]; then
                # only the limit is unmet, by cards in use or the library's: the disk has the room, so cache anyway
                if [ "$over" = 1 ]; then
                    room_say "[card] the $(store_capped && printf store || printf cache) is over its $(( limit / 1048576 )) GB limit and nothing else can go - in use, the library's, or the last copy of a deleted build ($pinned)${1:+ - caching anyway}"
                fi
                return 0
            fi
            if [ "$hshort" = 1 ]; then
                ROOM_WHY=host
                room_say "[card] the Windows drive behind WSL ($PAD_HOST_DRIVE) is too full to cache this card ($(awk "BEGIN { printf \"%.1f\", $hnow / 1048576 }") GB free, want $(( (need + hkeep) / 1048576 )) GB) - running off the original. Free space there and the next boot caches it."
                return 1
            fi
            ROOM_WHY=disk
            room_say "[card] disk too full to cache ($(( free / 1048576 )) GB free, want $(( (need + keep) / 1048576 )) GB) and nothing evictable ($pinned library cards or last copies kept) - running off the original"
            return 1
        fi
        if [ -n "${why:-}" ]; then
            :
        elif [ "$oldest" = 0 ]; then
            why="its image is gone or changed"
        else
            why="least recently booted"
        fi
        if [ "$over" = 1 ] && [ $(( free - need )) -ge "$keep" ]; then
            room_say "[card] evicting $(victim_say "$victim") ($why) to keep the $(store_capped && printf store || printf cache) under its $(( limit / 1048576 )) GB limit"
        else
            room_say "[card] evicting $(victim_say "$victim") ($why) to make room"
        fi
        why=""
        case $victim in
            lib:*|s3:*)
                kb=$(printf '%s\n' "$items" | awk -F'\t' -v k="${victim%%:*}" -v i="${victim#*:}" '$1 == k && $2 == i { print $4; exit }')
                evicted=$(( evicted + ${kb:-0} )) ;;
            *) evicted=$(( evicted + $(du -ck "$CACHE/$victim.raw" "$CACHE/$victim.raw.partial" 2>/dev/null | tail -1 | cut -f1) )) ;;
        esac
        ROOM_EVICT_N=$(( ROOM_EVICT_N + 1 )); ROOM_EVICT_KB=$evicted
        if [ "${DRY:-0}" = 1 ]; then
            DRY_GONE="$DRY_GONE $victim"
            continue
        fi
        case $victim in
            lib:*|s3:*)
                # taken off the list either way: one that would not go (in use since the list was read) is not tried again
                DRY_GONE="$DRY_GONE $victim"
                store_item_drop "${victim%%:*}" "${victim#*:}" || room_say "[card] could not take $victim off the store (in use?)" ;;
            *)
                rm -f "$CACHE/$victim.raw" "$CACHE/$victim.raw.partial" \
                      "$CACHE/$victim.src" "$CACHE/$victim.log" \
                      "$CACHE/$victim.boot" "$CACHE/$victim.pid" ;;
        esac
        cache_settle
    done
}

# XFS GIVES AN EVICTED CARD'S BLOCKS BACK IN THE BACKGROUND (PAD-1459). On the user's cache disk a card that shares
# blocks is thousands of extents, and XFS frees a deleted file's extents after the unlink returns: measured, six
# Godzilla builds deleted, the disk read 9.7 GB used for a minute before it read its empty 1.96. Measured straight
# after a delete, the limit (cache_used_kb, the disk's own use there) still saw the card and evicted the next - and
# the next, until the cache was empty. So after a delete on that disk, wait until its use stops falling: two
# readings 2 s apart with nothing more freed, at most PAD_CACHE_SETTLE_S (90). Nothing on the other kinds, whose
# du-based count sees a delete at once.
cache_settle() {
    case $(cache_kind) in disk|store) ;; *) return 0 ;; esac
    [ "${DRY:-0}" != 1 ] || return 0
    local a b same=0 t0
    t0=$(date +%s)
    sync -f "$CACHE" 2>/dev/null
    a=$(df -k --output=used "$CACHE" 2>/dev/null | tail -1 | tr -d " ")
    [ -n "$a" ] || return 0
    while [ $(( $(date +%s) - t0 )) -lt "${PAD_CACHE_SETTLE_S:-90}" ]; do
        sleep 2
        b=$(df -k --output=used "$CACHE" 2>/dev/null | tail -1 | tr -d " ")
        [ -n "$b" ] || return 0
        if [ "$b" -lt "$a" ]; then same=0; else same=$((same + 1)); fi
        [ "$same" -ge 2 ] && return 0
        a=$b
    done
}

# The cache label a card image gets: its file name up to `.Release` (or `.raw`), so one card at two paths and a
# card beside its own build log share one copy. One definition for the mount below and --cache-check.
card_label() {   # <img>
    local l
    l=$(basename "$1"); l=${l%%.Release*}; l=${l%%.raw}
    echo "$l"
}

# WHAT A CARD WILL COST THE DISK (PAD-964), without copying or evicting anything: one tab-separated line
#   check <TAB> state <TAB> need_kb <TAB> free_kb <TAB> keep_kb <TAB> evict_n <TAB> evict_kb <TAB> store|disk|distro
#         <TAB> host <TAB> label <TAB> image
# state: off (PAD_CARD_CACHE=0: the game reads the image where it lies), cached (a valid copy is there), copying
# (a copier is on it now), room (the copy fits as the cache stands), evict (it fits once evict_n older entries,
# evict_kb in all, are taken - the copier's own order), full (nothing can make room: the boot runs off the original,
# as cache_make_room's return 1 makes it). free_kb is the room the rule saw: the cache's disk, or the Windows drive
# behind it when that is the smaller (then `host` names the drive); keep_kb the floor the copier leaves. The
# `cache` line before them names the cache itself for the same reader.
cache_check() {   # <img>
    local img="$1" label copy stamp state host need=""
    label=$(card_label "$img")
    copy="$CACHE/$label.raw"; stamp="$CACHE/$label.src"
    DRY_GONE=""; ROOM_WHY=""; ROOM_EVICT_N=0; ROOM_EVICT_KB=0; ROOM_FREE_KB=""
    if [ "${PAD_CARD_CACHE:-1}" = 0 ]; then
        state=off
    elif on_cache_disk "$img" || library_copy "$img" >/dev/null; then
        state=cached; need=0           # PAD-966: booted where it lies, or from its library copy - nothing to copy
    elif cache_valid "$img" "$copy" "$stamp"; then
        state=cached
    elif copier_alive "$CACHE/$label.pid" "$copy"; then
        state=copying
    else
        DRY=1
        if cache_make_room "$img" "$copy"; then
            if [ "$ROOM_EVICT_N" -gt 0 ]; then state=evict; else state=room; fi
        else
            state=full
        fi
        DRY=0
    fi
    host=""
    [ "$ROOM_WHY" = host ] && host=${PAD_HOST_DRIVE:-}
    [ -n "$ROOM_FREE_KB" ] || ROOM_FREE_KB=$(cache_disk_avail_kb)
    printf 'check\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$state" "${need:-$(cache_need_kb "$img")}" "$ROOM_FREE_KB" \
        $(( CACHE_KEEP_GB * 1048576 )) "$ROOM_EVICT_N" "$ROOM_EVICT_KB" "$(cache_kind)" "$host" "$label" "$img"
}
cache_kind() {
    if [ "$CACHE" = /mnt/wsl/cards/cardcache ]; then echo store
    elif [ "$CACHE" = "${CACHE_DISK:-/mnt/wsl/padcache}/cardcache" ]; then echo disk
    else echo distro; fi
}

# AN IMAGE THAT ALREADY LIVES ON THE CACHE'S DISK IS BOOTED WHERE IT LIES (PAD-966): a copy of it would be the same
# bytes on the same disk at the same speed. Two cases. A file inside the cache itself: ~/cardcache has been a symlink
# to the store since 2026-10-20, and on 2026-10-29 thirty of the store's copies were booted AS cards by that path -
# each was copied onto itself and re-stamped with its own size+mtime, so no library boot matched it again and 29
# newest builds came off D: once more (cache_source_state reads such an entry as dead). And any file on the store's
# disk (cache_kind store: a disk that holds nothing but cards), which is what lets a library live there ONCE, with no
# copy: a card put under /mnt/wsl/cards/ boots from where it is. Not a distro's own disk: there the whole system
# shares the device, and a scratch image under /var/tmp is better copied compact than mounted where a build may
# still be rewriting it.
on_cache_disk() {   # <img>
    local r c
    r=$(readlink -f "$1" 2>/dev/null) && c=$(readlink -f "$CACHE" 2>/dev/null) && [ -n "$r" ] || return 1
    case $r in "$c"/*) return 0 ;; esac
    case $(cache_kind) in store|disk) ;; *) return 1 ;; esac
    [ -e "$r" ] && [ "$(stat -c %d "$r" 2>/dev/null)" = "$(stat -c %d "$c" 2>/dev/null)" ]
}

# THE INTAKE RAW BOOTS FROM ITS LIBRARY COPY (PAD-966): prints the library file that holds this card - same name,
# same size+mtime (precache.sh keeps the original's mtime) - when the library is the store's and the image is not
# that file itself. A raw rebuilt under the same name gets a new identity and is taken in again.
library_copy() {   # <img>
    local lib
    [ "$LIBRARY" = "$STORE_LIBRARY" ] || return 1
    lib="$LIBRARY/$(basename "$1")"
    [ -f "$lib" ] || return 1
    [ "$(readlink -f "$1" 2>/dev/null)" = "$(readlink -f "$lib" 2>/dev/null)" ] && return 1
    [ "$(stamp_key "$(cache_stamp "$1")")" = "$(stamp_key "$(cache_stamp "$lib")")" ] || return 1
    echo "$lib"
}

# PRUNE THE CACHE TO WHAT A BOOT CAN USE (PAD-966). cache_make_room takes entries one at a time and only when a copy
# needs the room, so a store nothing new is copied into keeps every dead copy for good: on 2026-11-03 David's 590 GB
# store held 548 GB, of which 173 GB were the library's newest builds and the rest the 30 self-stamped copies above,
# older versions, ticket scratch and superseded custom builds - while 29 newest builds had been pushed out and would
# come off D: again. This takes, in one pass: an unfinished copy with no copier on it; an entry whose image state is
# `changed` (a rebuilt image, or a stamp naming the copy itself); and every other entry that is not the library's and
# was last booted (never booted: copied) more than KEEP days ago - KEEP 0 leaves the library alone in the cache.
# Never one in use or being copied, and never the last copy of a deleted build (source state `lost`, PAD-1453).
# THEN THE LIMIT (PAD-1453): what is left, least recently booted first, until the cache is under cache_limit_gb -
# the copier enforced the limit only when a NEW copy came in, so a cache nothing new went into stayed over it.
# With DRY=1 it says what it would take and takes nothing. Tab-separated:
#   prune  <TAB> why <TAB> label <TAB> real_kb            taken (with DRY=1: would be)
#   kept   <TAB> why <TAB> label <TAB> real_kb            why: pinned | in use | copying | last copy ... | booted N days ago
#   pruned <TAB> taken_n <TAB> taken_kb <TAB> kept_n <TAB> kept_kb     the sum, last
cache_prune() {   # <keep-days>
    local keep=${1:-30} keep_s now f l why last kb st seen="" n=0 nkb=0 kn=0 kkb=0 k u
    local limit used=0 lru=""
    keep_s=$(( keep * 86400 )); now=$(date +%s)
    CACHE_READERS=$(cache_readers)
    take() {   # <why> <label> <kb>
        printf 'prune\t%s\t%s\t%s\n' "$1" "$2" "$3"
        n=$((n + 1)); nkb=$((nkb + $3))
        [ "${DRY:-0}" = 1 ] && return 0
        case $2 in
            lib:*|s3:*)
                if ! store_item_drop "${2%%:*}" "${2#*:}"; then
                    n=$((n - 1)); nkb=$((nkb - $3)); hold "could not be taken (in use?)" "$2" "$3"
                fi
                return 0 ;;
        esac
        rm -f "$CACHE/$2.raw" "$CACHE/$2.raw.partial" "$CACHE/$2.src" "$CACHE/$2.log" \
              "$CACHE/$2.boot" "$CACHE/$2.pid" "$CACHE/$2.need" 2>/dev/null
    }
    hold() {   # <why> <label> <kb>
        printf 'kept\t%s\t%s\t%s\n' "$1" "$2" "$3"
        kn=$((kn + 1)); kkb=$((kkb + $3))
    }
    # PAD-2082: the library cards and Spike 3 trees on the store - a dead one (its image gone from a scratch folder,
    # or rebuilt) goes now, the last copy of one stays, the rest wait for the limit pass with the cache's entries
    while IFS=$'\t' read -r k l last kb st u; do
        [ -n "$l" ] || continue
        case " ${PAD_STORE_KEEP:-} " in *" $k:$l "*) hold "kept by its caller" "$k:$l" "$kb"; continue ;; esac
        if [ "$u" != - ]; then hold "in use" "$k:$l" "$kb"; continue; fi
        case $st in
            changed|gone) take "dead: its image is gone or changed ($st)" "$k:$l" "$kb" ;;
            lost) hold "last copy: no image left to make it again - delete it by hand" "$k:$l" "$kb" ;;
            *) lru="$lru$last"$'\t'"$kb"$'\t'"$k:$l"$'\n' ;;
        esac
    done < <(store_items)
    for f in "$CACHE"/*.raw; do
        [ -e "$f" ] || break
        l=$(basename "$f" .raw)
        kb=$(du -k "$f" 2>/dev/null | cut -f1); kb=${kb:-0}
        if copier_alive "$CACHE/$l.pid" "$f"; then hold copying "$l" "$kb"; continue; fi
        if cache_in_use "$l"; then hold "in use" "$l" "$kb"; continue; fi
        if cache_pinned "$l"; then hold pinned "$l" "$kb"; continue; fi
        st=$(cache_source_state "$l")
        if [ "$st" = changed ]; then take "dead: its image changed, or the stamp names the copy itself" "$l" "$kb"; continue; fi
        if [ "$st" = lost ]; then hold "last copy: its image was deleted from a folder of your own - save it out, or delete it by hand" "$l" "$kb"; continue; fi
        last=$(stat -c %Y "$CACHE/$l.boot" 2>/dev/null || stat -c %Y "$f" 2>/dev/null || echo 0)
        if [ $(( now - last )) -ge "$keep_s" ]; then
            if [ "$keep" = 0 ]; then why="not the library's ($st)"; else why="not booted in $keep days ($st)"; fi
            take "$why" "$l" "$kb"
        else
            # a candidate for the limit pass below; held for now
            lru="$lru$last"$'\t'"$kb"$'\t'"$l"$'\n'
        fi
    done
    limit=$(( $(cache_limit_gb) * 1048576 ))
    if [ "$limit" -gt 0 ]; then
        used=$(cache_used_kb)
        [ "${DRY:-0}" = 1 ] && used=$(( used - nkb ))
    fi
    while IFS=$'\t' read -r last kb l; do
        [ -n "$l" ] || continue
        if [ "$limit" -gt 0 ] && [ "$used" -gt "$limit" ]; then
            take "over the $(store_capped && echo store || echo cache)'s $(( limit / 1048576 )) GB limit, least recently booted" "$l" "$kb"
            # measured again after a real delete: on the XFS store (PAD-1453) a file's du counts blocks it shares
            # with others, so what a delete frees can be less than its du
            if [ "${DRY:-0}" = 1 ]; then used=$(( used - kb )); else cache_settle; used=$(cache_used_kb); fi
        else
            hold "booted $(( (now - last) / 86400 )) days ago" "$l" "$kb"
        fi
    done < <(printf '%s' "$lru" | sort -n)
    # a copy that never finished with no copier on it, and sidecars whose card is gone (as --cache-list's leftovers)
    for f in "$CACHE"/*.raw.partial "$CACHE"/*.src "$CACHE"/*.log "$CACHE"/*.boot "$CACHE"/*.pid "$CACHE"/*.need; do
        [ -e "$f" ] || continue
        case $f in *.raw.partial) l=$(basename "$f" .raw.partial) ;; *) l=$(basename "${f%.*}") ;; esac
        [ -e "$CACHE/$l.raw" ] && continue
        case " $seen " in *" $l "*) continue ;; esac
        seen="$seen $l"
        if copier_alive "$CACHE/$l.pid" "$CACHE/$l.raw" || cache_in_use "$l"; then hold copying "$l" 0; continue; fi
        kb=$(du -ck "$CACHE/$l.raw.partial" 2>/dev/null | tail -1 | cut -f1)
        take "unfinished copy" "$l" "${kb:-0}"
    done
    printf 'pruned\t%s\t%s\t%s\t%s\n' "$n" "$nkb" "$kn" "$kkb"
}
# df of the cache folder, or of the nearest folder above it that exists (a cache never made yet).
cache_disk_df() {   # <df --output fields>
    local d=$CACHE
    while [ ! -d "$d" ] && [ "$d" != / ]; do d=$(dirname "$d"); done
    df -k --output="$1" "$d" 2>/dev/null | tail -1
}
cache_disk_avail_kb() { cache_disk_df avail | tr -d " "; }

# ITEM 74: wait for the detached copier, narrating progress so the minutes are
# visible - one newline-terminated line every 2 s, because the GUI's drain
# thread and the run log both read LINES (dd's own \r progress never surfaces
# through either). The copier is never killed here: on a stall or a failure
# the boot falls back to the 9p hybrid and the copy keeps going for next time.
# THE COPY IS ON THE BOARD (PAD-649). David: "indicate on rig pills when card copies are ongoing and the
# percentage of them". While a card is copied into the cache the board (pad_board_dir, beside the rigs' locks)
# carries copy-<label>.json - {"label","card","who","slot","distro","state","done_mb","total_mb","pct","updated"}
# - rewritten every 2 s by cache_wait below and removed at its end; cardstage.sh asks for a "queued" one
# (--board-copy queued) while it waits for the machine's one copy lock. The triage dashboard and the Emulate tab
# tie it to the rig whose lock says it waits for that card (rigbatch names the label there) and show "copying
# Dungeons And Dragons LE 1.10 19%" on the pill. A record nobody has touched for 90 s is stale and ignored.
copy_board_file() { echo "$(pad_board_dir)/copy-$1.json"; }
copy_board_write() {   # <label> <img> <state> <done-bytes> <total-bytes>
    local f d pct=0
    f=$(copy_board_file "$1"); d=$(dirname "$f")
    mkdir -p "$d" 2>/dev/null || return 0
    [ "$5" -gt 0 ] 2>/dev/null && pct=$(( $4 * 100 / $5 ))
    printf '{"label":"%s","card":"%s","who":"%s","slot":%s,"distro":"%s","state":"%s","done_mb":%s,"total_mb":%s,"pct":%s,"updated":%s}\n' \
        "$1" "$(basename "$2")" "$(pad_label 2>/dev/null | tr -d '"\\' | cut -c1-40)" "${PAD_SLOT:-0}" \
        "${WSL_DISTRO_NAME:-$(uname -n)}" "$3" $(( $4 / 1048576 )) $(( $5 / 1048576 )) "$pct" "$(date +%s)" \
        > "$f.tmp" 2>/dev/null && mv -f "$f.tmp" "$f" 2>/dev/null
    return 0
}
copy_board_clear() { rm -f "$(copy_board_file "$1")" "$(copy_board_file "$1").tmp" 2>/dev/null; return 0; }

# Returns 0 iff the cache is valid when the copier is done.
cache_wait() {   # <img> <copy> <stamp> <pidf>
    local img="$1" copy="$2" stamp="$3" pidf="$4"
    local total tmb done mb pct last=-1 still=0 label
    label=$(basename "$copy" .raw)
    total=$(stat -c %s "$img" 2>/dev/null) || return 1
    [ "$total" -gt 0 ] || return 1
    tmb=$(( total / 1048576 ))
    while copier_alive "$pidf" "$copy"; do
        # PAD-2207: the copier waits for the machine's copy lock (another card copy or a Spike 3 store build is
        # reading D:). Waiting is not a stall: nothing should move yet, and the copy alone beats both crawling.
        if [ -e "$copy.lockwait" ]; then
            echo "[card] waiting to copy $(basename "$img") - one copy off the drive at a time: $(pad_copy_lock_holder)" >&2
            copy_board_write "$label" "$img" queued 0 "$total"
            still=0; last=-1
            sleep 2; continue
        fi
        # .partial is written sequentially, so its apparent size tracks the
        # position - EXCEPT inside a run of zeros, where conv=sparse seeks
        # and st_size freezes until real data lands (desk-verified during
        # review). At the measured 139-180 MB/s a false stall needs >30 GB
        # of contiguous zeros, which no card here has; a REAL wedge (dead
        # NAS mid-copy) just waits the full 4 min before falling back.
        done=$(stat -c %s "$copy.partial" 2>/dev/null || echo 0)
        mb=$(( done / 1048576 )); pct=$(( done * 100 / total ))
        echo "[card] copying $(basename "$img"): $mb / $tmb MB ($pct%)" >&2
        copy_board_write "$label" "$img" copying "$done" "$total"
        if [ "$done" = "$last" ]; then
            still=$(( still + 1 ))
            if [ "$still" -ge 120 ]; then   # 240 s without a byte moving
                echo "[card] copy stalled - booting from the original instead (copy continues)" >&2
                copy_board_clear "$label"
                return 1
            fi
        else
            still=0
        fi
        last=$done
        sleep 2
    done
    copy_board_clear "$label"
    cache_valid "$img" "$copy" "$stamp"
}

# Prints the path to mount: the cached copy if it is valid, else the original -
# and in the latter case starts the background copy if one is wanted and not
# already running. Mode (arg 3): `sync` (the default) WAITS for that copy with
# progress and mounts the fresh cache when it lands - item 74's pre-copy, which
# replaced booting off 9p WHILE the copy competed for the same reads (177 s to
# first picture, laggy input; measured ~9 s cached and ~60-70 s for the copy
# alone, so copy-then-boot wins on both time and feel). `async` keeps the old
# start-and-return behaviour - used by the already-mounted rejoin (the copy
# only helps the NEXT mount, so blocking a rejoin on it would be pure delay)
# and by --precache. PAD_CARD_PRECOPY=0 forces async everywhere - the escape
# hatch back to the hybrid boot.
cache_pick() {
    local img="$1" label="$2" mode="${3:-sync}"
    local copy="$CACHE/$label.raw" stamp="$CACHE/$label.src"
    if [ "${PAD_CARD_CACHE:-1}" = 0 ]; then echo "$img"; return; fi
    if on_cache_disk "$img"; then
        echo "[card] $(basename "$img") lives on the card store already - booting it where it lies" >&2
        [ "$mode" = sync ] && lib_touch "$(readlink -f "$img")"     # PAD-2082: the store's LRU clock
        echo "$img"; return
    fi
    local lib
    if lib=$(library_copy "$img"); then
        echo "[card] $(basename "$img") is in the card library - booting it from there" >&2
        [ "$mode" = sync ] && lib_touch "$lib"
        echo "$lib"; return
    fi
    [ "${PAD_CARD_PRECOPY:-1}" = 0 ] && mode=async
    if cache_valid "$img" "$copy" "$stamp"; then
        echo "[card] using local cache $copy" >&2
        # Last-boot clock for the cache manager (item 77): atime is useless
        # here (relatime, plus whole-tree scans touch everything), so a BOOT
        # stamps a sidecar. Sync only - a --precache hit is not a boot and
        # must not freshen the entry against LRU eviction.
        [ "$mode" = sync ] && touch "$CACHE/$label.boot" 2>/dev/null
        echo "$copy"; return
    fi
    mkdir -p "$CACHE"
    give_back "$CACHE"
    # One copier at a time per label. The pid file is the lock; a stale one
    # (machine rebooted mid-copy) is detected by the pid being gone.
    local pidf="$CACHE/$label.pid"
    if copier_alive "$pidf" "$copy"; then
        echo "[card] local cache copy already in progress" >&2
    else
        local other
        if other=$(other_copier "$copy"); then
            if [ "$mode" = async ]; then
                # A warm-up must never join a seek storm - it can wait for
                # any next occasion. A BOOT (sync) is the user asking now,
                # so it proceeds under a warning instead.
                echo "[card] not pre-caching: $other is already copying (one copier at a time)" >&2
                echo "$img"; return
            fi
            echo "[card] $other is copying too - this copy waits its turn (one copy off the drive at a time)" >&2
        fi
        if ! cache_make_room "$img" "$copy"; then
            echo "$img"; return
        fi
        echo "[card] caching $(basename "$img") to the WSL disk in the background" >&2
        echo "[card]   (first run only; next boot of this card is native speed)" >&2
        # setsid, for the same reason fuse2fs gets it below: this shell is
        # frequently a `wsl -e bash -c` child, and when that session ends its
        # process group goes with it - the first copier died at 0 bytes this
        # exact way, silently, with its pid file still claiming progress.
        #
        # The copier's stdout/stderr MUST also be redirected away from the
        # caller's: run_game.sh and watch.sh read this script through $(...),
        # which waits for EOF on the pipe - a background child still holding
        # it open would stall the whole run until the copy finished, which is
        # the exact opposite of the point. Progress goes to a log beside the
        # cache.
        setsid bash -c '
            img="$1"; copy="$2"; stamp="$3"; pidf="$4"; self="$5"
            rm -f "$copy.partial"
            # ONE READ OFF THE DRIVE AT A TIME (PAD-2207): the machine copy lock of copylock.sh, as cardstage and
            # Spike 3 store builds take it. Under cardstage or precache this copier already holds it (fd 9,
            # inherited) and goes straight on; a plain boot takes it here. .lockwait tells cache_wait the copy is
            # queued, not stalled.
            if [ -f "$self/copylock.sh" ] && command -v flock >/dev/null 2>&1; then
                . "$self/copylock.sh"
                rm -f "$copy.lockwait"
                pad_copy_lock_needed "$img" && PAD_COPY_LOCK_WAITFILE="$copy.lockwait" pad_copy_lock "$img"
                rm -f "$copy.lockwait"
            fi
            # PAD-484: only what the card USES is read (cardcopy.py: the ext
            # partitions by their own bitmaps, the rest whole) - about half
            # of a Spike 2 image, and every byte of it comes off D: through
            # 9p. Anything it cannot do, it says so and the plain copy runs.
            if [ "${PAD_CARD_COPY_USED:-1}" != 0 ] && \
               python3 "$self/cardcopy.py" "$img" "$copy.partial"; then
                :
            else
                rm -f "$copy.partial"
                dd if="$img" of="$copy.partial" bs=4M conv=sparse status=none
            fi
            # The size gate on the way out is load-bearing: two copiers can
            # only exist through a broken lock, but if they ever do they
            # share the .partial NAME, and an mv would publish the OTHER
            # copier in-flight file under a stamp cache_valid accepts.
            # Never publish a file that is not the whole image.
            if [ -f "$copy.partial" ] \
               && [ "$(stat -c %s "$copy.partial" 2>/dev/null)" = \
                    "$(stat -c %s "$img" 2>/dev/null)" ]; then
                mv "$copy.partial" "$copy"
                stat -c "%n %s %Y" "$img" > "$stamp"
                # A root (PAD_PIVOT) run hands the finished copy back to the
                # desktop user, same as give_back() - inlined because this
                # runs detached, long after the parent script has exited.
                # $PAD_HOME and not $HOME, for the reason pad_give_back gives:
                # under sudo $HOME is /root and this chowned nothing (PAD-182).
                # padpath.sh exports PAD_HOME, so this inner sh inherits it.
                # (No apostrophes in here - this whole body is one
                # single-quoted string, and one would end it.)
                if [ "$(id -u)" = 0 ]; then
                    o=$(stat -c %U "$PAD_HOME" 2>/dev/null)
                    [ -n "$o" ] && [ "$o" != root ] && \
                        chown "$o" "$copy" "$stamp" 2>/dev/null
                fi
                echo "[card] local cache of $(basename "$img") complete"
            else
                rm -f "$copy.partial"
                echo "[card] local cache copy FAILED (disk full?); runs still work off D:"
            fi
            rm -f "$pidf"
            # the drive is read: the copy lock goes now, not after the dedupe pass below (PAD-2207)
            if type pad_copy_unlock >/dev/null 2>&1; then pad_copy_unlock; fi
            exec 9<&-
            # SHARE ITS BLOCKS (PAD-1459): on the cache disk, the finished copy shares every block it has in common
            # with what is cached already - the stock card a custom build was made from, the LE beside a Pro. Off
            # the boot path: the copy is published and its pid file gone before this starts, at the lowest CPU and
            # disk priority, one at a time (flock) - a card booting now reads the same bytes either way, and an
            # interrupted pass resumes at the next copy (the hashes it finished are kept).
            if [ -n "$6" ] && [ -f "$copy" ] && command -v flock >/dev/null 2>&1; then
                echo "[card] sharing identical blocks with the rest of the cache"
                nice -n 19 ionice -c3 flock -w 3600 "$6/.dedupe.lock" \
                    python3 "$self/storededupe.py" dedupe --quiet-s 0 "$6" 2>&1 | tail -3
            fi
        ' _ "$img" "$copy" "$stamp" "$pidf" "$SELF" "$( [ "$(cache_kind)" = disk ] && echo "$CACHE_DISK" )" \
            </dev/null >> "$CACHE/$label.log" 2>&1 &
        echo $! > "$pidf"
        give_back "$pidf" "$CACHE/$label.log"
    fi
    if [ "$mode" = sync ]; then
        if cache_wait "$img" "$copy" "$stamp" "$pidf"; then
            echo "[card] local cache ready - booting from it" >&2
            touch "$CACHE/$label.boot" 2>/dev/null
            echo "$copy"; return
        fi
        echo "[card] cache not usable - booting from the original" >&2
    fi
    echo "$img"
}

# fuse2fs and libfuse2, unpacked into a private prefix. Downloaded once; after
# that this is offline. Ubuntu splits them into two packages, and up to 24.04
# fuse2fs links libfuse.so.2 (not the libfuse3 the distro ships), hence both.
# 26.04's fuse2fs links libfuse3, so there the library download is skipped
# (PAD-437, ensure_fuse2fs).
#
# ONE OF THE TWO IS SPELLED DIFFERENTLY ON EVERY RELEASE BUT THIS ONE, and
# this used to name 24.04's spelling alone. The t64 transition renamed
# `libfuse2` to `libfuse2t64` in noble, so on 22.04 - a supported LTS, and the
# release a user is on until the day they upgrade - that name resolves to
# nothing. Both names went to apt in ONE `apt-get download`, which is
# all-or-nothing, so the name this release does not have downloaded NEITHER
# package; and apt's own "Unable to locate package" went to /dev/null, leaving
# the person with "no network?" about a machine whose network is fine.
#
# So: one package at a time, each spelling tried until one resolves, and
# whatever apt said is what is printed when none of them do. `fuse2fs` itself
# is spelled the same on both releases (checked against Ubuntu's own file
# index, not assumed), so it is a one-name list and stays a list anyway - the
# next rename is not going to announce itself either.
PAD_FUSE2FS_PKGS=${PAD_FUSE2FS_PKGS:-"fuse2fs"}
PAD_LIBFUSE2_PKGS=${PAD_LIBFUSE2_PKGS:-"libfuse2t64 libfuse2"}

#: Does <binary> still have the libraries it was linked against? The private
#: prefix below outlives a distro upgrade and the .so files it was filled from
#: may not, which is the same trap pad_criu_runs describes: an executable file
#: that cannot start. `ldd` honours the LD_LIBRARY_PATH exported above, so it
#: asks the question the way the run will ask it, and a machine with no `ldd`
#: at all answers "fine" rather than losing its card mount to a missing
#: diagnostic.
_resolves() {
    [ -x "$1" ] || return 1
    ! ldd "$1" 2>/dev/null | grep -q "not found"
}

#: Download the first of <names> this release publishes, into $PWD. Prints
#: what apt said about EVERY name when none of them resolve - which is the
#: sentence a person can act on, and the one this used to throw away.
_apt_download_first() {
    local name out all=
    for name in "$@"; do
        out=$(apt-get download "$name" 2>&1) && return 0
        all="$all$name: $out
"
    done
    printf '%s' "$all" | sed 's/^/[card]   /' >&2
    return 1
}

#: Unpack every .deb in <dir> into $PREFIX, deleting each once it is in, so
#: the next download into the same directory is all the next call unpacks.
_unpack_debs() {   # <dir>
    local d
    for d in "$1"/*.deb; do
        [ -e "$d" ] || continue
        dpkg-deb -x "$d" "$PREFIX" || return 1
        rm -f "$d"
    done
}

#: The download, into the empty directory <dir>: fuse2fs first, then the
#: library ONLY IF the binary it brought cannot find one. Up to 24.04 fuse2fs
#: links libfuse.so.2, which a stock install does not have. 26.04's links the
#: system's libfuse3, which the fuse3 prerequisite already installs, so
#: fetching libfuse2 there was a second slow download of a file nothing opens.
_fetch_fuse2fs() {   # <dir>
    ( cd "$1" && _apt_download_first $PAD_FUSE2FS_PKGS ) || {
        echo "[card] could not download fuse2fs (tried: $PAD_FUSE2FS_PKGS)" >&2
        return 1; }
    _unpack_debs "$1" || return 1
    [ -x "$FUSE2FS" ] || {
        echo "[card] that package unpacked, and it does not hold $FUSE2FS" >&2
        return 1; }
    _resolves "$FUSE2FS" && return 0
    ( cd "$1" && _apt_download_first $PAD_LIBFUSE2_PKGS ) || {
        echo "[card] could not download libfuse.so.2 (tried:" \
             "$PAD_LIBFUSE2_PKGS)" >&2
        return 1; }
    _unpack_debs "$1"
}

ensure_fuse2fs() {
    # A PROPERLY INSTALLED fuse2fs WINS, and asking first is the whole fix.
    # The private-prefix download below exists for one situation - a machine
    # where this rig has no root and fuse2fs is not installed - and it was
    # being taken unconditionally, so a machine that HAD fuse2fs still went to
    # the network for its own copy. In the container it then failed outright:
    # the image drops apt's package lists, so `apt-get download` had nothing to
    # resolve against and the run died at "could not get fuse2fs" on a box with
    # fuse2fs already in it.
    if command -v fuse2fs >/dev/null 2>&1; then
        FUSE2FS=$(command -v fuse2fs)
        return 0
    fi
    # ...and the private copy, IF IT STILL RUNS. `-x` alone kept a prefix
    # filled on the release this machine used to be on: the file is there, the
    # library it wants is not, and the mount died in the dynamic linker rather
    # than here where it can be re-fetched.
    #
    # AND ldd IS THE WHOLE TEST, because the "(once)" below was never true on
    # Ubuntu 26.04 (PAD-437). This also demanded
    # $PREFIX/lib/x86_64-linux-gnu/libfuse.so.2 by name, which is where 22.04's
    # and 24.04's packages put it. 26.04's packages put their libraries under
    # /usr/lib, and its fuse2fs does not link libfuse.so.2 at all, so that file
    # never existed: every Start went back to apt for both packages, and on a
    # slow mirror the run sat on the boot selector's line for 44 s, and past
    # 100 s once, before the card mounted. "Does the binary find every library
    # it links" is the question that path stood in for, and ldd answers it for
    # every layout.
    _resolves "$FUSE2FS" && return 0
    # On stderr, so the line is in the log WHILE the download runs: watch.sh
    # reads stdout through $(...) and republishes it only once the mount is
    # done, which put this line after the wait it explains. And it says how
    # long that wait can be: one package took 51 s from archive.ubuntu.com
    # on 2026-10-07, both together 135 s.
    echo "[card] fetching fuse2fs into $PREFIX (once; a download from Ubuntu, which can take a minute or two)" >&2
    # ...AND THIS ACCOUNT MAY WRITE THERE. Asked BEFORE the download, because
    # what a root-owned prefix produces otherwise is twenty lines of tar
    # ("Cannot open: File exists", "Cannot utime: Operation not permitted"),
    # then `dpkg-deb: error: tar subprocess failed`, then "could not get
    # fuse2fs" - and not one of them says the directory belongs to root
    # (PAD-182). An elevated run that made this prefix now hands it back
    # below, so this is only ever reached on a machine one already poisoned.
    pad_can_write "$PREFIX" card || return 1
    mkdir -p "$PREFIX" || return 1
    # A FRESH DIRECTORY FOR EVERY FETCH. This was one shared /tmp/cardpkg and
    # every .deb in it was unpacked: a root (PAD_PIVOT) fetch left it
    # root-owned for the next ordinary run's download to fail in, and a .deb an
    # earlier fetch left there (another version, another release) was unpacked
    # again, in name order, over the one just downloaded.
    local pkgs ok=0
    pkgs=$(mktemp -d "${TMPDIR:-/tmp}/cardpkg.XXXXXX") || return 1
    _fetch_fuse2fs "$pkgs" && ok=1
    rm -rf "$pkgs"
    # RECURSIVE, because this is a whole unpacked tree and not a stamp: a root
    # fetch used to leave every file in it owned by root, and the next ordinary
    # run could then neither re-fetch nor repair it (PAD-182). Handed back on a
    # failed fetch too, since a half-unpacked tree is the same trap.
    pad_give_back -R "$PREFIX"
    [ "$ok" = 1 ] || return 1
    # Still a library short? Then name it. Passing this on to the mount is how
    # it used to go: "fuse2fs refused <card>", and no word about what for.
    _resolves "$FUSE2FS" && return 0
    echo "[card] fuse2fs is here but cannot start; it needs:" >&2
    ldd "$FUSE2FS" 2>&1 | grep "not found" | sed 's/^[[:space:]]*/[card]   /' >&2
    return 1
}

# The games partition. It is p3 on every Spike 2 card seen - 8 GB and 16 GB,
# 2019 titles and 2024 ones - but the start sector is read rather than assumed,
# because a wrong offset does not fail, it mounts something else.
# WHERE THE GAMES PARTITION IS. Asked of parts.py, which every other script
# that reaches into a card already asks - rootfs.sh, getboot.sh, gethex.sh.
#
# THIS USED TO BE A SECOND IMPLEMENTATION, and it was the weaker one: it shelled
# out to `/sbin/fdisk -l` and matched the human-readable output with awk on
# three conditions at once - the device name ending in "3", the image path
# appearing on the line, and the last field being the word "Linux". It assumed
# the games partition is the THIRD, where parts.py identifies it by what is
# inside it. In the container it simply printed nothing, and the run died with
# "no third Linux partition" against a card whose partitions parts.py had
# listed correctly seconds earlier.
#
# Two scripts defining one fact is the thing this rig's own rules forbid.
games_offset() {
    python3 "$SELF/parts.py" --games "$1" 2>/dev/null
}

# The title directory inside the partition: the one holding a `game` ELF. The
# card also has spk/ and the three symlinks the machine itself uses.
#
# ITEM 90's MULTI LAYOUT (mkmulticard.py --layout multi): p7 is one ext4 whose
# root holds img1/, img2/ ... - each a COMPLETE games tree, so the title dir
# sits one level down. For such a partition this prints the FIRST imgN that
# holds a title (`img1`), never `img1/<title>`: the last line of this script
# is "$MNT/<that>", and watch.sh takes its dirname to find the mount to tear
# down - a two-component answer would leave the FUSE mount behind. run_game.sh
# resolves the subdirectory it actually wants from parts.py --list-games.
title_dir() {
    local m="$1" d s
    for d in "$m"/*; do
        # the title's own `game` is a FILE; a store card's img1/ (item 95)
        # sits beside the title with a `game` SYMLINK, and sorts before it
        [ -f "$d/game" ] && [ ! -L "$d/game" ] && [ ! -L "$d" ] && { basename "$d"; return 0; }
    done
    for d in "$m"/img[0-9]*; do
        [ -d "$d" ] && [ ! -L "$d" ] || continue
        for s in "$d"/*; do
            [ -f "$s/game" ] && [ ! -L "$s" ] && { basename "$d"; return 0; }
        done
    done
    # PAD-1279: a PAD TEST CARD's games partition holds no game, only its own
    # test files under testcard/ - which the card's selector reads as
    # /games/testcard, so that is the "title" a test card run binds.
    [ "${PAD_TESTCARD:-}" = 1 ] && [ -d "$m/testcard" ] && [ ! -L "$m/testcard" ]         && { echo testcard; return 0; }
    return 1
}

# PAD-1279: a test card built with no files of its own has an EMPTY games
# partition (only the DEFAULT PAD TEST CARD, which lives in the selector). Its
# run still needs a title directory to bind, so it gets an empty one of the
# rig's own, one component under its parent like every answer here.
testcard_none() {
    local d="$ROOT/dump/testcard_none/testcard"
    mkdir -p "$d" || return 1
    echo "[card] a PAD test card with no files of its own: an empty /games/testcard" >&2
    echo "$d"
}

# ITEM 77: cache-manager queries. No image argument and no mount - these are
# what the Emulate tab's Card cache dialog shells. Tab-separated so a label
# or source path may carry spaces (the source is LAST for the same reason).
if [ "${1:-}" = "--cache-dir" ]; then     # where the cache is (the shared store when mounted; PAD-651)
    echo "$CACHE"; exit 0
fi
if [ "${1:-}" = "--cache-list" ]; then
    # entry <TAB> label <TAB> real_kb <TAB> apparent_kb <TAB> boot_epoch <TAB> source
    # pinned <TAB> label   - after its entry when it is the library's (PAD-727): a line of its own, so a reader
    #                        that knows only `entry` lines reads the same rows
    # state <TAB> label <TAB> source-state <TAB> use <TAB> copied_epoch     (PAD-739, after its entry)
    #                        source-state: cache_source_state; use: mounted|copying|- ; copied_epoch: the copy's
    #                        own mtime, the last-used stand-in for a card never booted
    # leftover <TAB> label <TAB> real_kb <TAB> mtime <TAB> use   (PAD-739) a copy that never finished, or sidecars
    #                        whose card is gone: no .raw. use: copying|-
    # limit <TAB> limit_gb <TAB> used_kb <TAB> dir <TAB> store|disk|distro   (PAD-739; disk: PAD-1459)
    #                        on the store (PAD-2082) the limit is the whole store's and used_kb what all of it uses
    # stored <TAB> kind <TAB> id <TAB> real_kb <TAB> last_epoch <TAB> source-state <TAB> use   (PAD-2082) a library card
    #                        (kind lib, id its file name) or a Spike 3 tree (kind s3, id its card id) on the store;
    #                        --cache-drop takes it as <kind>:<id>
    CACHE_READERS=$(cache_readers)
    store_items | while IFS=$'\t' read -r k id last kb st u; do
        [ -n "$id" ] && printf 'stored\t%s\t%s\t%s\t%s\t%s\t%s\n' "$k" "$id" "${kb:-0}" "${last:-0}" "$st" "$u"
    done
    for f in "$CACHE"/*.raw; do
        [ -e "$f" ] || break
        l=$(basename "$f" .raw)
        rk=$(du -k "$f" 2>/dev/null | cut -f1)
        ak=$(( $(stat -c %s "$f" 2>/dev/null || echo 0) / 1024 ))
        b=$(stat -c %Y "$CACHE/$l.boot" 2>/dev/null || echo 0)
        s=$(cat "$CACHE/$l.src" 2>/dev/null); s=${s% * *}
        printf 'entry\t%s\t%s\t%s\t%s\t%s\n' "$l" "${rk:-0}" "$ak" "$b" "$s"
        cache_pinned "$l" && printf 'pinned\t%s\n' "$l"
        if copier_alive "$CACHE/$l.pid" "$f"; then u=copying
        elif cache_in_use "$l"; then u=mounted
        else u=-; fi
        printf 'state\t%s\t%s\t%s\t%s\n' "$l" "$(cache_source_state "$l")" "$u" "$(stat -c %Y "$f" 2>/dev/null || echo 0)"
    done
    for f in "$CACHE"/*.raw.partial "$CACHE"/*.src "$CACHE"/*.log "$CACHE"/*.boot "$CACHE"/*.pid; do
        [ -e "$f" ] || continue
        case $f in *.raw.partial) l=$(basename "$f" .raw.partial) ;; *) l=$(basename "${f%.*}") ;; esac
        [ -e "$CACHE/$l.raw" ] && continue
        case " ${seen:-} " in *" $l "*) continue ;; esac
        seen="${seen:-} $l"
        rk=$(du -ck "$CACHE/$l.raw.partial" "$CACHE/$l.src" "$CACHE/$l.log" "$CACHE/$l.boot" "$CACHE/$l.pid" \
             2>/dev/null | tail -1 | cut -f1)
        m=$(stat -c %Y "$CACHE/$l.raw.partial" "$CACHE/$l.log" "$CACHE/$l.src" "$CACHE/$l.boot" 2>/dev/null \
            | sort -rn | head -1)
        if copier_alive "$CACHE/$l.pid" "$CACHE/$l.raw" || cache_in_use "$l"; then u=copying; else u=-; fi
        printf 'leftover\t%s\t%s\t%s\t%s\n' "$l" "${rk:-0}" "${m:-0}" "$u"
    done
    k=$(cache_kind)
    printf 'limit\t%s\t%s\t%s\t%s\n' "$(cache_limit_gb)" "$(cache_used_kb)" "$CACHE" "$k"
    # PAD-2326: how much of that is sounds kept for faster extracts
    printf 'sounds\t%s\n' "$(kept_sounds_kb)"
    df -k --output=avail,size "$CACHE" 2>/dev/null | tail -1 \
        | awk '{printf "disk\t%s\t%s\n", $1, $2}'
    exit 0
fi
if [ "${1:-}" = "--cache-prune" ]; then
    # --cache-prune [--keep-days N] [--dry]   (PAD-966; cache_prune above): what cardstore.ps1 prune runs
    shift; keep=30
    while [ $# -gt 0 ]; do
        case $1 in
            --keep-days) keep=${2:-}; shift 2 ;;
            --dry) DRY=1; shift ;;
            *) die "usage: cardmount.sh --cache-prune [--keep-days N] [--dry]" ;;
        esac
    done
    case $keep in ''|*[!0-9]*) die "--keep-days is whole days (0 = the library only)" ;; esac
    cache_prune "$keep"
    exit 0
fi
if [ "${1:-}" = "--cache-drop" ]; then
    l="${2:-}"; [ -n "$l" ] || die "usage: cardmount.sh --cache-drop <label>"
    case $l in */*|.|..) die "not a cache label: $l" ;; esac
    # PAD-2082: a library card or Spike 3 tree on the store, as --cache-list's `stored` lines name it
    case $l in
        lib:*|s3:*)
            store_capped || die "no card store here: $l"
            store_item_drop "${l%%:*}" "${l#*:}" || die "$l is in use by a running emulator, or not on the store - not dropping"
            echo "[card] dropped $(victim_say "$l") from the store"
            exit 0 ;;
    esac
    c="$CACHE/$l.raw"
    # cache_in_use and not label_mounted alone: a card mounted by another rig slot is in use too (PAD-739)
    cache_in_use "$l" && die "$l is in use by a running emulator - not dropping"
    copier_alive "$CACHE/$l.pid" "$c" && die "$l is being copied - not dropping"
    rm -f "$c" "$c.partial" "$CACHE/$l.src" "$CACHE/$l.log" \
          "$CACHE/$l.boot" "$CACHE/$l.pid" 2>/dev/null
    # Say so when a file stayed (a root-owned one in a sticky folder, a read-only disk): the window reports it
    # rather than counting the space as freed (PAD-739).
    for f in "$c" "$c.partial" "$CACHE/$l.src" "$CACHE/$l.log" "$CACHE/$l.boot" "$CACHE/$l.pid"; do
        [ -e "$f" ] && die "could not delete $(basename "$f") (permission denied?)"
    done
    echo "[card] dropped cached $l"
    exit 0
fi
if [ "${1:-}" = "--cache-limit" ]; then
    # --cache-limit            prints the limit in GB (0 = none)
    # --cache-limit N|default  saves it (default: back to 64 GB on a distro disk, none on the store) and evicts
    #                          to it now, by the copier's own rule: never a card in use, being copied or the library's
    v="${2:-}"
    if [ -z "$v" ]; then cache_limit_gb; exit 0; fi
    mkdir -p "$CACHE" || die "no cache folder $CACHE"
    lf=$(cache_limit_file)
    case $v in
        default) rm -f "$lf" ;;
        *[!0-9]*) die "usage: cardmount.sh --cache-limit [GB|default]" ;;
        *) echo "$((10#$v))" > "$lf" || die "could not save the limit in $(dirname "$lf")" ;;
    esac
    give_back "$lf" 2>/dev/null
    echo "[card] $(store_capped && echo "card store cap" || echo "cache limit") $(cache_limit_gb) GB (0 = none)"
    cache_make_room "" "" || true
    exit 0
fi
if [ "${1:-}" = "--cache-fit" ]; then
    # --cache-fit [--keep <kind>:<id> ...]   (PAD-2082) evict to the limit now, by the copier's own rule, keeping
    # what is named (s3store.py build keeps the tree it just made). What precache.sh and a Spike 3 build run.
    shift
    while [ $# -gt 0 ]; do
        case $1 in
            --keep) PAD_STORE_KEEP="${PAD_STORE_KEEP:-} ${2:-}"; shift 2 ;;
            *) die "usage: cardmount.sh --cache-fit [--keep <kind>:<id> ...]" ;;
        esac
    done
    export PAD_STORE_KEEP
    cache_make_room "" "" || true
    echo "[card] $(store_capped && echo "card store" || echo cache): $(( $(cache_used_kb) / 1048576 )) GB used, limit $(cache_limit_gb) GB"
    exit 0
fi

IMG=${1:-}
[ -n "$IMG" ] || die "usage: cardmount.sh <card.raw> [--part N] [--umount|--precache|--cache-now|--cache-check [<card2.raw>...]] | --cache-list | --cache-drop <label> | --cache-limit [GB|default] | --cache-fit"
# PAD-2204: a replaced build lives in its folder's "older versions"
[ -e "$IMG" ] || [ ! -e "$(dirname "$IMG")/older versions/$(basename "$IMG")" ] || IMG="$(dirname "$IMG")/older versions/$(basename "$IMG")"
[ -f "$IMG" ] || die "no image at $IMG"

# ★ A STERN SPIKE 3 CARD CANNOT BE MOUNTED - REFUSE IT BEFORE THE COPY (PAD-367).
# Spike 3 (CM4 generation: Walking Dead Remastered, Star Wars 2025, Pokemon)
# encrypts every data partition as LUKS2/AES-XTS with a key fused into the
# machine's SoC, not written to the card - so fuse2fs refuses its "games"
# partition as not-ext4, and there is nothing on the card to decrypt it with.
# Checked here, before cache_pick, so a 60 GB copy is not made only to fail the
# mount: this one guard covers the pick-time --precache, the sweep's
# --cache-now and the Start-time mount alike. parts.py reads only the MBR and a
# few partition magics; if it or python3 is missing the check is skipped and
# the mount fails as before.
if command -v python3 >/dev/null 2>&1 \
   && S3=$(python3 "$SELF/parts.py" --spike3 "$IMG" 2>/dev/null) \
   && [ "${S3#spike3: yes}" != "$S3" ]; then
    die "$(basename "$IMG") is a Stern Spike 3 card (${S3#spike3: yes - }). Its partitions are encrypted (LUKS2) with a key kept in the machine, not on the card, so PAD cannot mount or emulate it."
fi

LABEL=$(card_label "$IMG")
MNT="$CARDS/$LABEL"
# ITEM 90: `--part N` mounts partition N (kernel numbering: p3 is the first
# games partition, p7 the first appended one on a multi-image card) at its
# OWN directory, $CARDS/<label>.pN, so the first games partition's mount at
# $CARDS/<label> - which every existing card run uses - is never disturbed
# and the two can be live side by side. The cache copy is shared: it is keyed
# by the label, so the second mount of one image finds the copy the first
# one waited for. Without --part nothing below changes.
PART=""
MODE=${2:-}
if [ "$MODE" = "--part" ]; then
    PART=${3:-}
    case "$PART" in
        ''|*[!0-9]*) die "usage: cardmount.sh <card.raw> --part N [--umount|--precache]" ;;
    esac
    MNT="$CARDS/$LABEL.p$PART"
    MODE=${4:-}
fi

if [ "$MODE" = "--umount" ]; then
    fusermount -u "$MNT" 2>/dev/null || fusermount3 -u "$MNT" 2>/dev/null
    rmdir "$MNT" 2>/dev/null
    echo "[card] unmounted $MNT"
    exit 0
fi

# ITEM 74: start (or join) the background copy and return - no mount, no wait.
# The Emulate tab fires this the moment a card is PICKED, so by the time Start
# is pressed the copy is done or well along, and the boot's sync wait in
# cache_pick collects whatever remains. Idempotent: a valid cache just prints
# "using local cache", a copy already running prints that it is.
# PAD-484: cache it NOW and wait - no mount. rigbatch's stager (cardstage.sh
# `cache`) runs this a few builds ahead of the rigs, so every job's own mount
# finds a valid copy on the WSL disk and boots at native speed: Godzilla Pro
# 1.16 reached attract in 23 s from the cache against 79-130 s from the same
# card on C: (9p under fuse2fs: the validator's and the scene loader's reads
# are latency-bound there). Unlike --precache it does not stand down beside a
# live run - the runs it stages for read their own copies, not 9p. Prints the
# path a boot would use: the copy, or the original when it could not be made.
if [ "$MODE" = "--cache-now" ]; then
    PAD_CARD_CACHE=1 cache_pick "$IMG" "$LABEL" sync
    exit 0
fi
# --board-copy queued|clear: the board's copy record for this card (PAD-649; the comment at copy_board_write).
# "queued" says a copy is wanted and waits its turn for the machine's one copy lock (cardstage.sh); "clear"
# removes the record. A card already in the cache gets no record either way.
if [ "$MODE" = "--board-copy" ]; then
    case "${3:-}" in
        queued)
            if ! cache_valid "$IMG" "$CACHE/$LABEL.raw" "$CACHE/$LABEL.src"; then
                copy_board_write "$LABEL" "$IMG" queued 0 "$(stat -c %s "$IMG" 2>/dev/null || echo 0)"
            fi ;;
        clear) copy_board_clear "$LABEL" ;;
        *) die "usage: cardmount.sh <card.raw> --board-copy queued|clear" ;;
    esac
    exit 0
fi
# --cache-check [<img2> ...]: what this card (and any more named after it) will cost the disk, one `check` line
# each after a `cache` line, nothing copied or evicted (PAD-964; cache_check above). The Visual Pinball launch asks
# it before watch.sh and the tab asks it for every card in the folder, in one call.
#   cache <TAB> dir <TAB> store|distro <TAB> avail_kb <TAB> size_kb <TAB> limit_gb <TAB> used_kb
if [ "$MODE" = "--cache-check" ]; then
    CACHE_READERS=$(cache_readers)      # one pass over /proc for every card asked (as --cache-list takes it)
    cache_disk_df avail,size | awk -v d="$CACHE" -v k="$(cache_kind)" -v l="$(cache_limit_gb)" -v u="$(cache_used_kb)" \
        '{printf "cache\t%s\t%s\t%s\t%s\t%s\t%s\n", d, k, $1, $2, l, u}'
    cache_check "$IMG"
    shift 2
    for img in "$@"; do
        [ -f "$img" ] || { echo "[card] no image at $img" >&2; continue; }
        cache_check "$img"
    done
    exit 0
fi
if [ "$MODE" = "--precache" ]; then
    # Never start a 7 GB dd beside a live run - the copy would fight the
    # run's 9p reads, which is the exact contention item 74 removed. Checked
    # HERE rather than only in the GUI, because the GUI's run-is-up flag is
    # blind at startup (the first status poll has not answered when a
    # restored card path fires this) and blind to terminal-started runs.
    if [ -n "$(pad_pids -x game)" ] || [ -n "$(pad_pids -x padglhost)" ]; then
        echo "[card] a run is up - not pre-caching" >&2
        exit 0
    fi
    cache_pick "$IMG" "$LABEL" async >/dev/null
    exit 0
fi

# A STALE MOUNT POINT IS NOT AN EMPTY ONE. If fuse2fs has died, the directory
# is still a mountpoint with nothing behind it and every read returns an error
# instead of a file - which is indistinguishable from a working mount until
# something tries to read. Clear it before deciding anything else.
# THE SAME TEST ALSO CATCHES A MOUNT THIS USER MAY NOT READ: FUSE denies every
# user but the mounter by default - root included - so a root (PAD_PIVOT) run
# finding the desktop user's old plain-`ro` mount reads it as "stale" and
# remounts it below, with allow_other this time, which is exactly the right
# outcome. The message covers both.
# The [ -d ] || grep pair covers two distinct corpses. A mount whose fuse2fs
# died politely still stats as a directory ([ -d ] true, contents unreadable).
# A mount whose fuse2fs was SIGKILLED (killgame at app quit) is a DEAD
# ENDPOINT: stat itself fails with ENOTCONN, so [ -d ] is FALSE and the first
# test can never fire - item 74's confirming run died on exactly that, with
# mkdir -p failing on the corpse. The kernel still lists the mount, so
# /proc/self/mounts is the detector that survives; spaces in the path appear
# there \040-escaped (the savestate rig learned this the hard way).
MNT_ESC=$(printf %s "$MNT" | sed 's/ /\\040/g')
if ! ls "$MNT" >/dev/null 2>&1 \
   && { { [ -d "$MNT" ] && mountpoint -q "$MNT" 2>/dev/null; } \
        || grep -qs " $MNT_ESC " /proc/self/mounts; }; then
    echo "[card] mount at $MNT is unreadable (fuse2fs gone, or another user's) - remounting"
    fusermount -u "$MNT" 2>/dev/null || fusermount3 -u "$MNT" 2>/dev/null
    umount -l "$MNT" 2>/dev/null
fi

# Already mounted and healthy? Then say so and stop - remounting a live card
# under a running game is not something to do by accident. The cache copy is
# still worth STARTING though: the mount in use stays on whatever it was
# mounted from, and the next mount picks the local copy up. Without this, a
# card mounted before the cache feature ever ran would stay slow forever.
if [ -d "$MNT" ] && mountpoint -q "$MNT" 2>/dev/null; then
    if ! T=$(title_dir "$MNT"); then
        [ "${PAD_TESTCARD:-}" = 1 ] && { testcard_none; exit $?; }
        die "$MNT is mounted but holds no game"
    fi
    # async: the mount in use stays on whatever it was mounted from, so the
    # copy only helps the NEXT mount - a rejoin must not block on it (item 74).
    cache_pick "$IMG" "$LABEL" async >/dev/null
    # The kernel too, item 62 - see the fresh-mount path below for the whole
    # story. getboot's stamp makes this free when it already matches, and a
    # rejoined mount is exactly the case where someone else likely staged it.
    bash "$RIG/getboot.sh" "$IMG" "$ROOT" 1>&2 || \
        echo "[card] getboot failed - the game will raise VALIDATION ERROR #3" >&2
    echo "[card] already mounted: $MNT"
    echo "$MNT/$T"
    exit 0
fi

ensure_fuse2fs || die "could not get fuse2fs"
# Mount the local cache when there is a valid one; start building it when not.
SRC=$(cache_pick "$IMG" "$LABEL")
if [ -n "$PART" ]; then
    # By NUMBER, not by contents (item 90): the caller has already asked
    # parts.py --list-games which partitions hold a game, and this is the one
    # it chose. parts.py walks the EBR chain, so p7 and up resolve too.
    OFF=$(python3 "$SELF/parts.py" --part "$PART" "$SRC" 2>/dev/null)
    [ -n "$OFF" ] || die "no partition $PART in $(basename "$SRC")"
else
    OFF=$(games_offset "$SRC")
    [ -n "$OFF" ] || die "no third Linux partition in $(basename "$SRC")"
fi
# AND SAY WHY IT CANNOT BE CREATED. `mkdir: Permission denied` followed by
# "[card] cannot create /home/ales/card/<title>" is where PAD-182's reporter's
# run ENDED, twice, on a machine whose only fault was a root-owned ~/card left
# by one elevated start - and between them those two lines name the path, the
# syscall and nothing that could be acted on. pad_can_write names the owner and
# the chown; the die below still ends the run, because an unmountable card is
# the end of it.
# A disk gone read-only under the cache copy (PAD-816) lands here first: name it, not the mount point.
if pad_disk_readonly; then pad_disk_readonly_say card; die "cannot create $MNT"; fi
pad_can_write "$MNT" card || die "cannot create $MNT"
mkdir -p "$MNT" || die "cannot create $MNT"

echo "[card] mounting $(basename "$SRC") p${PART:-3} at offset $OFF (read only)"
# A ROOT MOUNT MUST CARRY allow_other, and only root may add it freely: FUSE
# denies everyone but the mounting user by default, and a PAD_PIVOT session
# (item 13) is root mounting a card that DAVID's helpers then read - the
# video host opens clips straight off this mount, and without allow_other
# every one of those opens is EACCES and the screen is black with no error
# anywhere. An ordinary user run keeps the plain options: user_allow_other
# is not on in /etc/fuse.conf and does not need to be.
MOPTS="ro,offset=$OFF"
[ "$(id -u)" = 0 ] && MOPTS="$MOPTS,allow_other"
give_back "$CARDS" "$MNT"
# setsid, AND THAT IS THE WHOLE POINT OF IT. fuse2fs keeps running for as long
# as the mount exists, so it must NOT be in the caller's process group:
# watch.sh tears a run down by killing process groups, and that killed the
# mount out from under the game it had just started. The symptom is the worst
# kind - the game boots, loads a few assets, then sits at "Startup In
# Progress" forever, because its files stopped existing halfway through. There
# is no error anywhere; every read simply fails.
setsid "$FUSE2FS" -o "$MOPTS" "$SRC" "$MNT" >/dev/null 2>&1 \
    || die "fuse2fs refused $(basename "$SRC")"
# setsid returns as soon as the daemon has forked, so wait for the mount to
# actually appear rather than racing the first read of it.
for _ in $(seq 1 40); do mountpoint -q "$MNT" 2>/dev/null && break; sleep 0.05; done
mountpoint -q "$MNT" 2>/dev/null || die "fuse2fs did not mount $(basename "$SRC")"

T=$(title_dir "$MNT") || {
    fusermount -u "$MNT" 2>/dev/null
    [ "${PAD_TESTCARD:-}" = 1 ] && { testcard_none; exit $?; }
    die "mounted, but no directory in it holds a game ELF"
}

# THE KERNEL THE GAME VALIDATES COMES FROM THIS CARD TOO (item 62). getboot.sh
# used to run from exactly one place - rootfs.sh, at rootfs BUILD time - so
# /mnt/boot/zImage was the build card's (godzilla's) forever, and every other
# title raised GAME VALIDATION ERROR #3: the ZK track hashes the whole file
# and its provider treats a bad hash and a missing file as the same state, so
# a wrong kernel reads exactly like no kernel. Staging here, on the mount that
# every card run goes through (watch.sh and run_game.sh both), gives the game
# the bytes its own card ships - nothing is faked, it hashes them itself.
# From $IMG and not $SRC, although $SRC is the faster disk: the copier's dd
# does not preserve the original's mtime, so the cache copy's size+mtime is a
# DIFFERENT identity from the original's, and staging from one while the
# rejoin path checks the other would restage on every alternate mount. The
# original's size+mtime is the identity David's own copies share (item 34:
# the same card at three paths, same mtime), the read is a few MB once per
# card, and the stamp makes every later call free. Failure is a warning and
# not a die: a run with the wrong kernel banner is degraded, a run refused
# over it would be worse.
bash "$RIG/getboot.sh" "$IMG" "$ROOT" 1>&2 || \
    echo "[card] getboot failed - the game will raise VALIDATION ERROR #3" >&2

echo "[card] title: $T"
echo "$MNT/$T"
