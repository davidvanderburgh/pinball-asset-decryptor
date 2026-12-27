#!/bin/bash
# Freeze a running PAD_PIVOT guest to a checkpoint on disk. (item 13)
#
#   wsl -u root -e bash savestate.sh <dumpdir> [pid]
#
# Needs root (criu does). The guest MUST have been booted with PAD_PIVOT=1 -
# a chroot guest cannot be checkpointed at all (criuladder.sh proved it: "The
# root task has another root than mntns"). The guest keeps playing after the
# save, but it is FROZEN for the dump plus the ring stash plus the GL journal
# (a few seconds, --leave-stopped then SIGCONT) - the stashes must describe
# exactly the checkpointed instant, and the price is a visible hitch and an
# audio underrun during the save. Pass PAD_SAVE_STOP=1 to end the guest
# instead of thawing it.
#
# It reads the guest's ACTUAL /proc/PID/mountinfo and generates one --external
# per mount criu cannot resolve alone - every /dev bind and any fuse (card)
# mount - so nothing is assumed about the device list or whether a card was
# used. It also finds the tty fd the guest holds (the node bus). Both, plus the
# per-mount restore SOURCE, go to DDIR/restore.env, which restorestate.sh
# replays verbatim: this script is the one place that knows the mapping.
#
# The recipe (compat engine, --root, nsclean, mnt/tty externals) is the one
# criuladder.sh rungs D-G proved; see there for the failure behind each flag.

set -u
DDIR=${1:?usage: savestate.sh <dumpdir> [pid]}
ARGPID=${2:-}
. "$(dirname "$0")/padpath.sh"
# WHERE criu IS, asked rather than written down. The literal that stood here
# named one developer's hand-built binary under /var/tmp, in eight scripts at
# once - see pad_criu, and getcriu.sh for how a machine gets one at all.
CRIU=${CRIU:-$(pad_criu)}

[ "$(id -u)" = 0 ] || { echo "savestate: needs root. Use: wsl -u root -e bash $0 ..."; exit 2; }
# NO PATH IN THE MESSAGE WHEN THERE IS NO PATH. This used to print "no criu
# at $CRIU" against a hard-coded /var/tmp/criubuild/... that only one machine
# has ever had, so a user's failed save named a directory he had never heard
# of and could not create. What he needs is the one command that gets him one.
[ -x "$CRIU" ] || {
    echo "savestate: this machine has no criu, and Ubuntu does not package one."
    echo "savestate:   wsl -u root -e bash $RIG/getcriu.sh    (builds it, once)"
    echo "[savestate] no criu here - save states need it; getcriu.sh builds one"
    exit 2
}

# comm=game is the rig's definition of the guest (alive.sh uses it). The
# pivoted guest is qemu running the game in-process, comm set to "game" by the
# game via prctl, so this is the pid-namespace init's HOST pid.
PID=$ARGPID
[ -z "$PID" ] && PID=$(pad_pids -x game | head -1)
[ -n "$PID" ] || { echo "savestate: no guest (comm=game) - booted with PAD_PIVOT=1?"; exit 1; }
[ -d "/proc/$PID" ] || { echo "savestate: pid $PID is gone"; exit 1; }
trap pad_rewind_again EXIT      # PAD-2547: criu needs the game to itself
pad_rewind_stop
echo "[save] guest pid $PID, root $(readlink /proc/$PID/root 2>/dev/null)"

mkdir -p "$DDIR"
: > "$DDIR/restore.env"
# The session identity, for restorestate's same-vs-cross-session warning.
# Through the guest's own root, like the ring stash below - $ROOT here is
# padpath's guess from $HOME, and this script runs as root ($HOME=/root).
cp -f "/proc/$PID/root/dump/boot.id" "$DDIR/boot.id" 2>/dev/null || true

# --- externals from the guest's real mounts ------------------------------
# A mount needs --external when its backing is OUTSIDE the checkpoint. The
# honest test is the FSTYPE, not the path: run_game.sh's /dev holds both host
# binds AND a fresh tmpfs (/dev/shm), and only the binds are external. tmpfs,
# proc, sysfs and the rootfs self-binds are criu's to recreate.
#   devtmpfs -> a host /dev node bound in (null/zero/urandom/random, or a fake
#               bound from /dev/null: spidev, i2c, rtc, console...)
#   devpts   -> the node-bus pty; source is a fresh slave, filled in at restore
#   fuse     -> the card; re-mounted at restore
# The restore SOURCE is decided here (the one place that knows the mapping):
#   @PTY@ / @CARD@ placeholders, else a real host path.
DUMP_EXT=()
# host_path <major:minor> <root field>: where a guest mount's fs, at that
# subpath, sits HERE - the host mount of that fs whose own root holds the
# path (the LONGEST such root, so a subdir bind on the host resolves
# exactly). Empty when this side has no mount of that fs.
host_path() {
    awk -v mm="$1" -v fr="$2" '
        $3 == mm {
            r = $4; if (r == "/") r = ""
            if (fr == r || index(fr, r "/") == 1) {
                if (!found || length(r) > best) {
                    best = length(r); found = 1
                    rest = substr(fr, length(r) + 1)
                    if (rest == "/") rest = ""
                    p = ($5 == "/" ? "" : $5) rest
                    if (p == "") p = "/"
                }
            }
        }
        END { if (found) print p }' /proc/self/mountinfo
}
# The guest's root mount, for telling its own binds from the host's (below).
GUEST_ROOT_MM=$(awk '$5 == "/" {print $3; exit}' "/proc/$PID/mountinfo")
GUEST_ROOT_FR=$(awk '$5 == "/" {print $4; exit}' "/proc/$PID/mountinfo")
# ...and where that root is on this side: the path run_game.sh mounted
# everything under before the pivot (an overlay's lowerdir names it).
GUEST_ROOT_HOST=$(host_path "$GUEST_ROOT_MM" "$GUEST_ROOT_FR")
[ "$GUEST_ROOT_FR" = / ] && GUEST_ROOT_FR=
# lower_host <path> <overlay mount id>: one overlay lowerdir as a HOST path.
# run_game.sh mounted the overlay before the pivot, so a layer under the
# guest's root was named by its pre-pivot path ($R/games/...) - which, on a
# card, is the card's bind inside the guest's namespace, a path nothing
# outside it can open. Such a layer is resolved through the guest mount
# that held it then (the deepest one mounted before the overlay) to where
# that mount's fs sits here. Any other layer (the staged override set) is
# already a host path.
lower_host() {
    local L=$1 id=$2 gp hit mm fr gmp hp
    case "$L" in
    "$GUEST_ROOT_HOST"|"$GUEST_ROOT_HOST"/*) ;;
    *) printf '%s\n' "$L"; return 0 ;;
    esac
    gp=${L#"$GUEST_ROOT_HOST"}; [ -n "$gp" ] || gp=/
    hit=$(awk -v gp="$gp" -v id="$id" '
        $1 + 0 < id + 0 {
            m = ($5 == "/" ? "" : $5)
            if (gp == $5 || index(gp, m "/") == 1)
                if (!found || length(m) > best) {
                    best = length(m); found = 1; out = $3 " " $4 " " $5
                }
        }
        END { if (found) print out }' "/proc/$PID/mountinfo")
    [ -n "$hit" ] || return 1
    read -r mm fr gmp <<<"$hit"
    hp=$(host_path "$mm" "$fr")
    [ -n "$hp" ] || return 1
    [ "$gmp" = / ] && gmp=
    printf '%s\n' "${hp%/}${gp#"$gmp"}"
}
while IFS= read -r line; do
    mp=$(awk '{print $5}' <<<"$line")
    fstype=$(awk '{for(i=7;i<=NF;i++) if($i=="-"){print $(i+1); exit}}' <<<"$line")
    base=${mp##*/}
    key="ext_$(echo "${mp#/}" | tr '/.' '__')"
    # ★ PAD-835: A CONTAINER'S /dev IS A tmpfs. run_game.sh binds the host's
    # /dev/null, /dev/tty... over the guest's device files, and on WSL those
    # come from devtmpfs - the case below. In the Mac's emulator box (Docker,
    # colima) /dev is a tmpfs the engine filled with nodes, so the same binds
    # read "tmpfs" here and were skipped as a fresh tmpfs, and criu died at
    # "./dev/tty doesn't have a proper root mount". A bind of ONE device
    # (a root field that is not "/", a guest path under /dev) is the
    # devtmpfs case whatever the host's /dev is; /dev/shm, a fresh tmpfs of
    # the guest's own, has root "/" and stays internal.
    if [ "$fstype" = tmpfs ] && [ "$(awk '{print $4}' <<<"$line")" != / ]; then
        case "$mp" in /dev/*) fstype=devtmpfs ;; esac
    fi
    case "$fstype" in
    devtmpfs)
        if [ "$base" = null ] || [ "$base" = zero ] || \
           [ "$base" = urandom ] || [ "$base" = random ]; then
            src="/dev/$base"          # the host has these, bind the same node
        else
            src='/dev/null'           # fakes: open ok, ioctls fail
        fi
        DUMP_EXT+=(--external "mnt[$mp]:$key")
        echo "mnt $key $mp $src" >> "$DDIR/restore.env"
        ;;
    devpts)
        DUMP_EXT+=(--external "mnt[$mp]:$key")
        echo "mnt $key $mp @PTY@" >> "$DDIR/restore.env"
        ;;
    fuse*)
        # THE CARD - record WHERE IT LIVES ON THE HOST, not a placeholder.
        # `fuse*`, NOT `fuse|fuseblk`: fuse2fs registers as `fuse.ext4`, which
        # the exact match missed - found on the FIRST real card save ever run
        # (2026-08-09, David's button): no external was recorded and criu died
        # "607:./games/godzilla_pro doesn't have a proper root mount". Every
        # earlier save was an extracted-tree run with no fuse mount to see.
        # The guest line's major:minor names the fuse fs; the same fs appears
        # in OUR mountinfo at its host mountpoint, and the guest line's root
        # field (the bind's subdir, e.g. /godzilla_pro) completes the path.
        # restorestate can then reattach to the LIVE mount - in a windowed
        # session the card mount SURVIVES the guest swap (cardmount setsids
        # fuse2fs so no teardown reaches it), so a load needs no re-mount
        # machinery at all. @CARD@ only when the host lookup fails, and the
        # old restorestate error for it still stands.
        majmin=$(awk '{print $3}' <<<"$line")
        fsroot=$(awk '{print $4}' <<<"$line")
        hostmnt=$(awk -v mm="$majmin" '$3==mm {print $5; exit}' /proc/self/mountinfo)
        if [ -n "$hostmnt" ]; then
            src=$hostmnt
            [ "$fsroot" != "/" ] && src="$hostmnt$fsroot"
            echo "card $key $mp $src" >> "$DDIR/restore.env"
        else
            echo "card $key $mp @CARD@" >> "$DDIR/restore.env"
        fi
        DUMP_EXT+=(--external "mnt[$mp]:$key")
        ;;
    overlay)
        # PAD-559, the other half of your edits: a NEW file (a mode's own
        # clip, PAD-444) has no card file to bind over, so run_game.sh lays
        # the set's directory over the card's as a read-only overlay. criu
        # dumps that happily and then cannot mount it back ("Unable to mount
        # overlay ... No such file or directory"): it replays the lowerdir
        # paths, and one of them only ever meant something inside the dead
        # guest's namespace. Record the layers as host paths instead;
        # restorestate builds the same overlay here and binds it in. The
        # slot root itself (the rootfs overlay) stays criu's own business.
        majmin=$(awk '{print $3}' <<<"$line")
        [ "$majmin" = "$GUEST_ROOT_MM" ] && continue
        mid=$(awk '{print $1}' <<<"$line")
        lowers=$(awk '{for(i=7;i<=NF;i++) if($i=="-"){print $(i+3); exit}}' <<<"$line" \
                 | tr ',' '\n' | sed -n 's/^lowerdir=//p' | head -1)
        hl=""
        IFS=: read -ra parts <<<"$lowers"
        for l in "${parts[@]}"; do
            h=$(lower_host "$l" "$mid") || h=""
            if [ -z "$h" ]; then
                echo "[save] REFUSED: the overlay on $mp has a layer this side"
                echo "[save] cannot find ($l), so a save of it could never be loaded."
                exit 1
            fi
            hl="${hl:+$hl:}$h"
        done
        echo "ovl $key $mp $hl" >> "$DDIR/restore.env"
        DUMP_EXT+=(--external "mnt[$mp]:$key")
        ;;
    proc|sysfs|tmpfs|mqueue|cgroup*|binfmt_misc|\
    debugfs|tracefs|securityfs|configfs|pstore|bpf|nsfs|autofs|hugetlbfs)
        ;;
    *)
        # ★ PAD-559: A FILE OF THE HOST'S OWN DISK BOUND INTO THE GUEST - the
        # app's "your edits" set (PAD-103). run_game.sh binds every edited
        # card file from the staged set ($PAD_SLOTDIR/override, ext4) over
        # the card's copy, and criu cannot place a mount whose root lies
        # outside the checkpoint: "112:./games/james_bond_le/<file> doesn't
        # have a proper root mount". So EVERY save of a run with edits
        # failed - a Bond LE owner testing his own modes, 2026-10-13. Same
        # recipe as the card: the guest line's major:minor names the fs, our
        # own mountinfo says where that fs sits here, and its root field
        # (the file's path inside that fs) completes the host path. The
        # rootfs and its self-binds never get here: they are the overlay.
        majmin=$(awk '{print $3}' <<<"$line")
        fsroot=$(awk '{print $4}' <<<"$line")
        # A rootfs that is a plain directory (no slot overlay) is ext4 too:
        # it and its self-binds (/games, /data, /dump) are inside the
        # checkpoint's root, and criu's to recreate.
        case "$majmin" in "$GUEST_ROOT_MM")
            case "$fsroot/" in "$GUEST_ROOT_FR"/*|"$GUEST_ROOT_FR") continue ;; esac ;;
        esac
        src=$(host_path "$majmin" "$fsroot")
        if [ -z "$src" ]; then
            echo "[save] REFUSED: $mp is mounted into the game from a"
            echo "[save] filesystem this side cannot see ($fstype $majmin $fsroot),"
            echo "[save] so a save of it could never be loaded."
            exit 1
        fi
        echo "bind $key $mp $src" >> "$DDIR/restore.env"
        # PAD-2281: one the game holds open or mapped comes back only at the
        # size it has now (criu checks); restorestate.sh reads this first.
        if [ -f "$src" ] && { awk -v p="$mp" '$6 == p { f = 1 } END { exit !f }' "/proc/$PID/maps" \
                || find "/proc/$PID/fd" -lname "$mp" 2>/dev/null | grep -q .; }; then
            echo "held $(stat -c %s "$src") $src" >> "$DDIR/restore.env"
        fi
        DUMP_EXT+=(--external "mnt[$mp]:$key")
        ;;
    esac
done < "/proc/$PID/mountinfo"

# --- WHICH BUILD OF OUR OWN LIBRARIES THIS SAVE IS TIED TO ---------------
# criu maps every file-backed page back FROM THE FILE and validates it by
# size and build-ID, so a slot is loadable only while the libraries the
# guest had mapped are byte-for-byte the ones it had. Rebuild the shim or
# the GL bridge - which ensurebuild.sh does on its own, on any source
# change - and every existing slot is dead. Recording the hashes here is
# what lets restorestate refuse such a slot in its PRE-FLIGHT, with a
# sentence, instead of criu discovering it after the live guest has already
# been killed for the restore.
# 2026-08-10 is why this exists: three slots (07:52, 08:14, 13:00) all died
# to a 14:31 bridge rebuild, the first sign was `File usr/lib/libEGL.so.1
# has bad build-ID`, and the failed restore then TRUNCATED that library in
# the rootfs trying to satisfy the size criu wanted.
#
# ONLY THE LIBRARY TREE WE BUILD INTO, and through the guest's own root the
# way the ring stash below does - $ROOT is padpath's guess from $HOME and
# this script runs as root. The game binary and the title's assets come off
# the card, are far larger, and cannot change without the card image
# changing; hashing them would read tens of MB through fuse on every save
# to answer a question nobody is asking.
# ...AND THE FILES THEMSELVES RIDE IN THE SLOT. Hashes alone let the
# pre-flight refuse a slot after a rebuild - which turned every shim change
# into "all your slots are dead" (three or four times in one working day,
# 2026-08-22, while the node-board work rebuilt the shim under David). With
# the mapped libraries stashed here, restorestate INSTALLS the slot's own
# build back into the rootfs when the current one differs, and the slot
# outlives any rebuild. ~15-25 MB raw, but it rides inside slot.tar.zst
# with everything else and binaries crush well.
mkdir -p "$DDIR/libs"
awk '$6 ~ /^\/(usr\/)?(local\/)?lib/ {print $6}' "/proc/$PID/maps" 2>/dev/null \
  | sort -u | while read -r gp; do
    [ -f "/proc/$PID/root$gp" ] || continue
    sum=$(sha1sum "/proc/$PID/root$gp" 2>/dev/null | cut -d' ' -f1)
    [ -n "$sum" ] || continue
    echo "lib $sum $gp" >> "$DDIR/restore.env"
    d="$DDIR/libs$gp"
    mkdir -p "${d%/*}"
    cp -f "/proc/$PID/root$gp" "$d" 2>/dev/null
done
echo "[save] guest libraries in the slot: $(find "$DDIR/libs" -type f | wc -l) (slot survives rebuilds)"

# --- the tty fd the guest holds (the node bus) ---------------------------
# criu's tty[] key is hex st_rdev:st_dev of the tty file; take the RAW numbers
# from stat via python (stat(1)'s %t:%T is major:minor, not the raw rdev criu
# prints). One holder = one tty; if the game ever holds more this loops them.
TTY_EXT=()
for fd in /proc/$PID/fd/*; do
    tgt=$(readlink "$fd" 2>/dev/null) || continue
    case "$tgt" in
    *'(deleted)'*)
        # A DEAD PTY MAKES AN UNLOADABLE SAVE - refuse now, loudly, rather
        # than hand back a slot that fails at restore ("tty: Corrupted
        # master peer", David's second load 2026-08-09). The pty dies when
        # its nodebus exits; nodebus.py holds the pty for the session's
        # life now, so this only fires on a session from before that fix.
        case "$tgt" in
        /dev/pts/*)
            echo "[save] REFUSED: the game's node-bus tty is dead ($tgt) -"
            echo "[save] a save of it could never be loaded. This session"
            echo "[save] predates the nodebus hold fix; restart it and save"
            echo "[save] again."
            exit 1
            ;;
        esac
        ;;
    /dev/pts/*|*ttymxc1*)
        key=$(python3 -c 'import os,sys;s=os.stat(sys.argv[1]);print("%x:%x"%(s.st_rdev,s.st_dev))' "$fd" 2>/dev/null) || continue
        n=${fd##*/}
        TTY_EXT+=(--external "tty[$key]")
        echo "tty $n $key $tgt" >> "$DDIR/restore.env"
        ;;
    esac
done

# --- the guest's supplementary groups ------------------------------------
# ★ THIS IS WHAT LETS A GUEST IN AN UNPRIVILEGED USER NAMESPACE BE RESTORED.
# In such a namespace the kernel disables setgroups, so criu cannot restore a
# process's groups - and a david guest under `unshare -r` died exactly there:
#   "Can't setgroups([7 gids]): -22" then "BUG at restorer.c:819".
# But criu's restorer SKIPS the setgroups call entirely when the RESTORING
# process's own group list already equals the dumped one (pie/restorer.c:215,
# "If the current list of groups is already what we want"). criu runs as root,
# whose groups are not david's, which is why it never skipped. So record the
# guest's groups here and let restorestate.sh adopt them before restoring.
GRP=$(awk '/^Groups:/{ $1=""; print }' "/proc/$PID/status" 2>/dev/null \
      | tr -s ' ' | sed 's/^ *//; s/ *$//' | tr ' ' ',')
echo "groups ${GRP:-none}" >> "$DDIR/restore.env"

# --- FIFOs the guest holds (the audio pipe) ------------------------------
# The guest writes PCM into dump/audio.fifo, made by playaudio.sh. criu restores
# a named fifo by re-opening its PATH (a "fake fifo"), so it must exist at
# restore - and playaudio.sh removes it when its reader ends, which is exactly
# what killing the guest for a load causes:
#   "Can't open fake fifo 0x74 [dump/audio.fifo]: No such file or directory"
# Record each so restorestate can mkfifo what is missing. NOTE this makes the
# RESTORE work; the audio HELPER still has to be restarted to hear anything,
# which is the outstanding reattach work.
while read -r p; do
    echo "fifo $p" >> "$DDIR/restore.env"
done < <(for fd in /proc/$PID/fd/*; do
             [ -p "$fd" ] || continue
             t=$(readlink "$fd" 2>/dev/null)
             case "$t" in /*) printf '%s\n' "$t" ;; esac
         done | sort -u)

# --- dump, with the tree LEFT FROZEN -------------------------------------
# --leave-stopped, not --leave-running, and everything that follows runs
# INSIDE the freeze - that ordering is the mid-clip video fix. The ring
# stash used to be taken BEFORE the dump, so its counters trailed the
# freeze by criu's startup (~3-15 video frames at 30 fps): the restored
# guest's stream thread - its `consumed` count restored on its own stack
# (gstvid.c) - waited for frames PAST the stashed write_idx, while the
# resumed host (padvidhost resume_serve, which starts at the STASHED
# write_idx) waited for the guest to drain frames it had already consumed.
# Deadlock; after 3 s the host stood the channel down and video only came
# back at the next clip request. Stashing while frozen makes every counter
# and every slot byte describe exactly the checkpointed instant, so the
# resumed serve begins at precisely the frame the guest wants next. The GL
# journal gains the same exactness (no superset drift), and so does the
# switch ring. The honest cost: the game is visibly frozen and the audio
# underruns for the stash + journal beat on top of the dump's own freeze.
echo "[save] externals:${DUMP_EXT[*]+ ${DUMP_EXT[*]}}${TTY_EXT[*]+ ${TTY_EXT[*]}}"
# ★ PAD-559, round 2: THE FREEZE IS TIME THE GAME MUST NOT SEE. A stopped
# process's clocks run on, and the game's dispatch loop waits on an absolute
# 10 s deadline (exit 5, "GAME EXIT DISPATCH TIMEOUT", PAD-200). A save that
# held the game longer than that - the same Bond LE owner's SECOND save, 13 s
# deep into a game with the GL journal to write - woke it past the deadline
# and it ended itself seconds later. Pause solved this long ago (PAD-204):
# the frozen time goes into the switch block's paused_ms BEFORE the SIGCONT,
# and hwshim takes it off every clock the game reads and adds it to every
# deadline it waits on. So the save credits its freeze the same way.
#
# The freeze starts when criu SEIZES the task, not when criu starts, and
# credit_freeze takes that moment from criu's own log (its timestamps count
# from its start). Like padglhost's it errs SHORT - whole ms, less one - so
# the game's clock can step forward a hair at the thaw but never backwards.
T_CRIU0=$(date +%s%3N)
# ...and the same moment on the MONOTONIC clock, read AFTER the wall one so
# the seize it dates comes out a hair late - the load's credit below then
# errs short too. Monotonic, because a load can come hours later and the
# wall clock may have been stepped since.
MONO0=$(python3 -c 'import time; print(int(time.monotonic() * 1000))' 2>/dev/null)
GSW="/proc/$PID/root/dump/padsw"
SWPY=$(dirname "$0")
credit_freeze() {
    local off now ms
    off=$(awk 'match($0, /^\( *[0-9]+\.[0-9]+\)/) && /[Ss]eiz/ {
                   s = substr($0, 2, RLENGTH - 2); gsub(/ /, "", s)
                   printf "%d\n", s * 1000; exit }' "$DDIR/dump.log" 2>/dev/null)
    [ -n "$off" ] || { echo "[save] NOTE: criu's log does not say when it froze the game; no clock credit"; return 0; }
    now=$(date +%s%3N)
    ms=$(( now - T_CRIU0 - off - 1 ))
    [ "$ms" -gt 0 ] || return 0
    python3 - "$GSW" "$ms" "$SWPY" <<'PYEOF'
import struct, sys
path, ms = sys.argv[1], int(sys.argv[2])
sys.path.insert(0, sys.argv[3])
import padsw
with open(path, "r+b") as f:
    head = f.read(padsw.SIZE)
    if len(head) < padsw.SIZE or struct.unpack_from("<I", head, padsw.OFF_MAGIC)[0] != padsw.MAGIC:
        print("[save] NOTE: no switch block to credit the freeze to (%d ms)" % ms)
        sys.exit(0)
    total = struct.unpack_from("<I", head, padsw.OFF_PAUSED_MS)[0] + ms
    f.seek(padsw.OFF_PAUSED_MS)
    f.write(struct.pack("<I", total & 0xffffffff))
print("[save] the game was frozen %.1f s; its clock skips that, as for Pause" % (ms / 1000.0))
PYEOF
}
"$CRIU" dump -t "$PID" -D "$DDIR" -v4 -o dump.log --leave-stopped \
    ${DUMP_EXT[@]+"${DUMP_EXT[@]}"} ${TTY_EXT[@]+"${TTY_EXT[@]}"}
RC=$?
if [ "$RC" != 0 ] || grep -aq 'Dumping FAILED' "$DDIR/dump.log"; then
    echo "[save] FAILED (exit $RC):"
    grep -aE 'Error' "$DDIR/dump.log" | tail -12 | sed 's/^/    /'
    # AND THE REASON AGAIN AS THE LAST TAGGED LINE (PAD-559). The window's
    # status bar shows the last tagged line that says something, and the
    # indented criu lines above are not tagged - so a failed save showed
    # "[save] FAILED (exit 1):" and nothing after the colon. criu's first
    # Error is the cause; "Dumping FAILED" is only its echo.
    why=$(grep -a 'Error' "$DDIR/dump.log" | grep -av 'Dumping FAILED' | head -1 \
          | sed 's/^([^)]*) *//; s/^Error ([^)]*): *//')
    echo "[save] could not save: ${why:-criu stopped without saying why (exit $RC) - see $DDIR/dump.log}"
    # A failed dump must not leave the game frozen on screen - nor wake it
    # past its watchdog, if criu had already seized it.
    credit_freeze
    kill -CONT "$PID" 2>/dev/null
    exit 1
fi

# --- WHEN THE GAME'S CLOCK STOPPED, for the load (PAD-559 round 3) --------
# A restored game wakes in a time namespace criu sets to the moment it read
# the clock during this dump - AFTER the seize, by however long the dump
# took - and a dump over 10 s made a slot whose every load tripped the game's
# dispatch watchdog (the Bond LE owner's "loaded the state, started the
# emulator and crashed", twice). restorestate.sh credits the time the
# restored game perceives since the seize to paused_ms, and this is the
# moment it counts from: the seize, on the monotonic clock, with the boot it
# belongs to (for a criu that restores without a time namespace).
SEIZE_OFF=$(awk 'match($0, /^\( *[0-9]+\.[0-9]+\)/) && /[Ss]eiz/ {
                     s = substr($0, 2, RLENGTH - 2); gsub(/ /, "", s)
                     printf "%d\n", s * 1000; exit }' "$DDIR/dump.log" 2>/dev/null)
if [ -n "$MONO0" ] && [ -n "$SEIZE_OFF" ]; then
    echo "frozen_at $(( MONO0 + SEIZE_OFF )) $(cat /proc/sys/kernel/random/boot_id)" >> "$DDIR/restore.env"
fi

# --- the rig's shared rings (guest frozen: freeze-exact) ------------------
# The guest maps dump/padled, dump/padgl, dump/padsw (and padvid) MAP_SHARED.
# criu re-opens such a mapping FROM THE FILE at restore, so the file must
# exist then - and its CONTENT is the ring state, which is NOT in the
# checkpoint. watch.sh's teardown DELETES dump/padled on purpose (it is the
# playfield's liveness signal), so a load after any teardown found it gone:
#   "Can't open file dump/padled on restore: No such file or directory"
# Stash every mapped ring in the slot; restorestate puts back what is
# missing and rewinds padvid + padsw from these.
# PAD-2281: the saved boot keeps the game's log as it is now, so a start from
# it reads as the attract screen it is, not as a boot with no lines.
[ -n "${PAD_SAVE_LOG:-}" ] && cp -f "/proc/$PID/root/dump/game.out" "$DDIR/game.out"

mkdir -p "$DDIR/rings"
while read -r p; do
    case "$p" in /dump/*) ;; *) continue ;; esac
    src=/proc/$PID/root$p
    [ -f "$src" ] || continue
    stash=$(echo "${p#/}" | tr '/' '_')
    cp -f "$src" "$DDIR/rings/$stash" 2>/dev/null \
        && echo "ring $p $stash" >> "$DDIR/restore.env"
done < <(awk '$2 ~ /s/ && $4 !~ /^00:00/ {print $6}' "/proc/$PID/maps" 2>/dev/null | sort -u)

# --- the render size this checkpoint was taken at ------------------------
# PAD_GL_W/H sizes the guest's whole pipeline before it starts - its EGL
# surface, the GL ring's own header, every texture the scene is composed into
# - and all of that is IN the checkpoint. Restoring one into a session running
# a different render size is therefore not a resize, it is a mismatch, and
# criu finds out about it after the live guest has already been killed.
#
# Nothing could change that size per title until 2026-09-08, when the
# one-screen cabinets (james_bond_60th_le, star_wars_elg,
# jurassic_park_the_pin) started rendering at their own 800x480 panel instead
# of the backbox's 1360x768 - so every slot those three have from before that
# is a 1360x768 checkpoint. Record it, and let restorestate.sh refuse such a
# slot in its pre-flight, where a refusal still costs nothing.
#
# Read from the GL ring's header rather than the environment: this script runs
# as root through `wsl -u root`, which does not carry the session's exports,
# and the header is padglhost's own answer. fb_w/fb_h are the fifth and sixth
# 32-bit words of padgl_hdr (padgl.h) - 4 unsigned ints then 4 unsigned long
# longs, so byte 48.
RENDER=$(od -An -tu4 -j48 -N8 "/proc/$PID/root/dump/padgl" 2>/dev/null \
         | tr -s ' \n' ' ' | sed 's/^ *//; s/ *$//')
case "$RENDER" in
    [1-9][0-9]*" "[1-9][0-9]*)
        echo "render $RENDER" >> "$DDIR/restore.env"
        echo "[save] render size in the slot: ${RENDER% *}x${RENDER#* }" ;;
    *)  echo "[save] no render size in the slot (no GL ring to read it from)" ;;
esac

# --- the GL world journal (guest frozen: freeze-exact) --------------------
# The checkpoint restores the GUEST; the renderer's GL world - every texture,
# buffer, shader and VAO the guest has uploaded - lives in padglhost and dies
# with the session. Ask the renderer to serialise that world into the slot so
# a cross-session load can rebuild it, instead of the draw guard skipping
# ~2100 draws/s until the game rebuilds each scene by itself. Paths go
# through the guest's own root, like boot.id above. With the guest frozen
# the renderer has long drained the ring, so the request is answered from
# its idle poll and the journal matches the checkpoint exactly.
GD="/proc/$PID/root/dump"
if [ -n "$(pad_pids -x padglhost)" ]; then
    rm -f "$GD/glstate.bin"
    : > "$GD/glstate.req"
    for _ in $(seq 1 100); do [ -e "$GD/glstate.req" ] || break; sleep 0.1; done
    if [ -s "$GD/glstate.bin" ]; then
        cp -f "$GD/glstate.bin" "$DDIR/glstate.bin"
        echo "[save] GL world journal: $(du -h "$DDIR/glstate.bin" | cut -f1) in the slot"
    else
        rm -f "$GD/glstate.req"
        echo "[save] NOTE: the renderer produced no GL journal within 10 s; a"
        echo "[save] cross-session load of this slot will rebuild artwork only"
        echo "[save] as the game rebuilds scenes (an older padglhost build?)"
    fi
else
    echo "[save] no renderer running - no GL journal in this slot"
fi

# --- thaw (or stop) -------------------------------------------------------
if [ "${PAD_SAVE_STOP:-0}" = 1 ]; then
    kill -9 "$PID" 2>/dev/null
    echo "[save] guest ended (PAD_SAVE_STOP=1)"
elif [ "$(od -An -tu4 -j1084 -N4 "$GSW" 2>/dev/null | tr -d ' ')" = 1 ]; then
    # Pause was pressed during the save: the game is the user's to resume,
    # and padglhost credits the frozen time from its own press. No credit
    # here - the two would overlap and step the game's clock backwards.
    echo "[save] the game was paused during the save; it stays paused"
else
    credit_freeze
    kill -CONT "$PID" 2>/dev/null
    for _ in 1 2 3 4 5; do
        st=$(awk '{print $3}' "/proc/$PID/stat" 2>/dev/null)
        [ "$st" != T ] && break
        kill -CONT "$PID" 2>/dev/null
        sleep 0.2
    done
    st=$(awk '{print $3}' "/proc/$PID/stat" 2>/dev/null)
    if [ "$st" = T ]; then
        echo "[save] WARNING: the guest is still stopped after SIGCONT - the"
        echo "[save] game will look frozen; kill -CONT $PID by hand"
    fi
fi

echo "[save] ok - $(ls "$DDIR"/*.img 2>/dev/null | wc -l) images, $(du -sh "$DDIR" | cut -f1)"
echo "[save] restore.env:"; sed 's/^/    /' "$DDIR/restore.env"
