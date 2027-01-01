# padpath.sh - SOURCED, never run. The shell twin of padpath.py.
#
#   . "$(dirname "$0")/padpath.sh"
#
# Sets the four things every script in this rig used to carry as a literal:
#
#   RIG     this directory, from the path this file was sourced by
#   ROOT    the guest rootfs      ($PAD_ROOT, else ~/spike2root)
#   TABLES  derived per-title data ($PAD_TABLES, else $ROOT/dump/tables)
#   WINENV  the WSLENV additions a Windows child needs to find all of the above
#
# WHY $0 IS NOT GOOD ENOUGH ON ITS OWN. Several scripts here are sourced by
# others and several are run through `bash <path>`, so BASH_SOURCE is the only
# thing that names THIS file in both cases. It is a bashism and that is fine:
# every script in the rig is `#!/bin/bash` and is invoked as bash.
#
# PATHS ARE EXPORTED, not just set, because run_game.sh, playaudio.sh and the
# rest are separate processes and inherit rather than re-derive. The `:=` form
# means an caller who has already chosen a rootfs keeps it.
RIG=$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)
export RIG

# WHOSE rig is this? $HOME IS NOT THE ANSWER WHEN RUNNING AS ROOT, and that is
# not an edge case - it is how the app starts and stops every run
# (`wsl.exe -u root ...`). As root $HOME is /root, where this rig has never
# lived, so every path and every pkill pattern built from $HOME silently points
# at a directory that does not exist. Nothing errors; the globs just match
# nothing and the patterns just match nothing.
#
# THAT COST AN HOUR ON 2026-08-11. killgame.sh globs "$HOME/card/"*/ to unmount
# the card and matches "^tail ... $HOME/padvid\.log" to kill the event feed.
# Run as root both became /root/..., so the card was never unmounted and the
# tail never killed - while alive.sh, counting the same things by other
# patterns, correctly reported them still up. The teardown then printed
# PAD_STOP_NEEDS_WSL_RESTART, which reads as "this needs a VM restart" and
# invites someone to kill fuse2fs by hand - and killing the fuse daemon instead
# of unmounting leaves the kernel holding a mount with no userspace behind it,
# so the NEXT run dies at "Transport endpoint is not connected" before it can
# even create its mountpoint. One wrong $HOME, three failures deep.
#
# So: resolve the rig's home ONCE, here, and let every script use it. An
# explicit PAD_HOME always wins; after that the order below applies.
#
# ROOT IS ELEVATION, NOT OWNERSHIP, and that is the rule that makes this work.
# The rig belongs to a human's home; root is only how the scripts get the caps
# to mount and chroot. So when $HOME is /root we do NOT trust it - not even if
# /root/spike2root exists, because it usually does: any earlier root-without-
# HOME run leaves a half-built one there, and this machine has exactly that
# from 2026-08-08. Picking it would be the same silent-wrong-path bug in a new
# costume, and worse, because it would look like a real rig.
_pad_hasrig() { [ -d "$1/spike2root" ] || [ -d "$1/card" ]; }
if [ -z "${PAD_HOME:-}" ]; then
    if [ "$(id -u)" != 0 ] && _pad_hasrig "$HOME"; then
        PAD_HOME=$HOME                       # ordinary user: their own rig
    elif [ -n "${SUDO_USER:-}" ] && _pad_hasrig "/home/$SUDO_USER"; then
        PAD_HOME=/home/$SUDO_USER            # sudo names the human; believe it
    else
        for _h in /home/*/; do               # the one /home/* that has a rig
            if _pad_hasrig "${_h%/}"; then PAD_HOME=${_h%/}; break; fi
        done
        unset _h
    fi
    # Nothing found: fall back to $HOME. On a fresh machine that is where a rig
    # should be built; as root with no user rig it is at least honest about
    # where it looked.
    : "${PAD_HOME:=$HOME}"
fi
export PAD_HOME

# ★ RIG SLOTS - SEVERAL RIGS ON ONE MACHINE, EACH A COMPLETE ONE.
#
# Worktrees isolate the code; until slots, nothing isolated the RIG. One
# rootfs, one set of rings under its dump/, one renderer build, one set of run
# logs, and killgame.sh / alive.sh that saw every rig process on the machine.
# Two sessions sharing that could only take turns (the one rig lock), and when
# they did not, two guests and two renderers shared one 96 MB ring.
#
# PAD_SLOT=N (N >= 1) gives a run its own rig without copying one:
#
#   $PAD_HOME/padslots/N/root     the guest rootfs: an OVERLAY whose lower
#                                 layer is the ordinary ~/spike2root and whose
#                                 upper layer ($SLOTDIR/upper) takes every
#                                 write - builds, NVRAM, tables, save states,
#                                 the rings and every other file in dump/
#   $PAD_HOME/padslots/N/...      the renderer build, the build stage, the run
#                                 logs and the card mountpoints
#   audio relay port              45997 + N
#
# and marks every process the slot starts: PAD_SLOT is EXPORTED, so it rides
# every child's environment down to the guest itself (run_game.sh never clears
# it), and pad_pids() below reads it back out of /proc/<pid>/environ. That is
# what lets killgame.sh and alive.sh see ONE slot instead of the whole machine.
#
# SLOT 0 IS THE RIG AS IT HAS ALWAYS BEEN. Unset or 0 changes nothing: same
# paths, same port, and every process with no PAD_SLOT in its environment
# belongs to it - so a machine that never uses slots never sees a difference.
#
# An overlay is the only form a slot can take on the machine this was written
# for: the rootfs is tens of GB on a disk with 8 GB free, so a copy per slot is
# not an option, and a hard-linked copy is worse than none (a build that
# rewrites hwshim.so in place would rewrite every slot's).
: "${PAD_SLOT:=0}"
case "$PAD_SLOT" in
    ''|*[!0-9]*)
        echo "[slot] PAD_SLOT must be a number, not '$PAD_SLOT' - using slot 0" >&2
        PAD_SLOT=0 ;;
esac
PAD_SLOT=$((10#$PAD_SLOT))
export PAD_SLOT
# Everything below is DERIVED from the slot and exported, so a child inherits
# it - right for a run's own children, wrong the moment one slot's script asks
# about another (riglock.sh, sourcing this as slot 0, runs
# `PAD_SLOT=2 alive.sh`: that alive.sh would inherit slot 0's log and card
# directories). PAD_PATHS_SLOT records which slot the inherited values belong
# to; when it is not this one, they are dropped and derived again here.
if [ -n "${PAD_PATHS_SLOT:-}" ] && [ "$PAD_PATHS_SLOT" != "$PAD_SLOT" ]; then
    unset PAD_ROOT PAD_TABLES PAD_STAGE PAD_LOGDIR PAD_CARDS PAD_AUDIO_PORT PAD_LABEL
fi
PAD_PATHS_SLOT=$PAD_SLOT
export PAD_PATHS_SLOT
#: The slot count a machine offers. Each running guest is ~1.5 cores.
# 5 since PAD-649: rigbatch fits nproc*10/20 rigs at its 15 pictures a second - five on this VM's 10 cores -
# and the sixth colour is on every rig surface (pfpage/pf.css, core/rigslot.py, pad-triage rigboard.py).
: "${PAD_SLOTS_MAX:=5}"
export PAD_SLOTS_MAX
#: The one rootfs every slot is layered over - slot 0's own.
PAD_BASE_ROOT=$PAD_HOME/spike2root
export PAD_BASE_ROOT
if [ "$PAD_SLOT" != 0 ]; then
    PAD_SLOTDIR=$PAD_HOME/padslots/$PAD_SLOT
    # UNCONDITIONAL, not `:=`. A slot run that inherited slot 0's PAD_ROOT (a
    # shell that sourced this file once, a caller that exported it) would
    # otherwise build into and boot from the SHARED rootfs while calling itself
    # slot N - exactly the collision slots exist to prevent, and silent.
    case "${PAD_ROOT:-}" in
        "$PAD_SLOTDIR"/*) ;;
        *) PAD_ROOT=$PAD_SLOTDIR/root
           case "${PAD_TABLES:-}" in "$PAD_SLOTDIR"/*) ;; *) unset PAD_TABLES ;; esac ;;
    esac
    : "${PAD_AUDIO_PORT:=$((45997 + PAD_SLOT))}"
    export PAD_AUDIO_PORT
else
    PAD_SLOTDIR=
fi
export PAD_SLOTDIR
#: Where the run logs (gzwatch.log, padglhost.log, ...) live: the slot's own
#: directory, or $PAD_HOME exactly as before on slot 0.
: "${PAD_LOGDIR:=${PAD_SLOTDIR:-$PAD_HOME}}"
export PAD_LOGDIR
#: Where cardmount.sh mounts cards (card/<label>): per slot, because a slot's
#: teardown unmounts what it mounted and must never take another slot's card.
: "${PAD_CARDS:=${PAD_SLOTDIR:-$PAD_HOME}/card}"
export PAD_CARDS

: "${PAD_ROOT:=$PAD_HOME/spike2root}"
export PAD_ROOT
ROOT=$PAD_ROOT

: "${PAD_TABLES:=$ROOT/dump/tables}"
export PAD_TABLES
TABLES=$PAD_TABLES

# WHERE A BUILD STAGES, AND WHO IS LEFT OWNING IT.
#
# Every build script here copies its sources somewhere on the WSL ext4 disk
# before compiling them (/mnt is drvfs and drops the symlinks and the modes),
# and all six picked the same directory by writing "$HOME/emusrc" out
# separately. That is one fact defined in six places, and the fact is wrong
# in the one case this rig hits constantly:
#
# THE APP RUNS SOME STEPS AS ROOT CARRYING THE DESKTOP USER'S HOME
# (multiboot_tab.wsl_shell_root does it on purpose, so root and the user
# agree about where ~/spike2root is). A root step that stages through this
# directory therefore CREATES IT OWNED BY ROOT inside a human's home, and
# every later unprivileged build dies on
#
#   mkdir: cannot create directory '/home/pad/emusrc/codeselect-preview': Permission denied
#
# with nothing in it about elevation, which is where it came from. Measured
# on 2026-09-09: one elevated emulator run left ~/emusrc, ~/.cache and
# ~/padglhost owned by root, and from that moment the Multi-boot tab could
# never build its menu program again on that machine - the preview failed at
# its first step, every time, and the sentence it showed named a rootfs path
# that had nothing to do with it.
#
# ROOT IS ELEVATION, NOT OWNERSHIP - the rule at the top of this file, applied
# to writes instead of to reads. A root step hands the directory back to the
# human whose home it is, and a root step is also the only thing that CAN
# repair one that an earlier root step left behind, so it repairs it.
: "${PAD_STAGE:=${PAD_SLOTDIR:-$PAD_HOME}/emusrc}"
export PAD_STAGE

# ★ WHO OWNS A PATH, ON EITHER stat. ONE DEFINITION, BECAUSE `-c` IS GNU-ONLY.
#
# `stat -c %U` is GNU coreutils. BSD stat - which is what macOS ships - rejects
# `-c` outright and spells the same question `stat -f %Su`. Every ownership
# question in this file asked the GNU form directly, with `2>/dev/null` over the
# usage message and a `|| o=""` fallback underneath.
#
# THAT COST A RELEASE (v0.222.1, yanked 2026-09-19, ~6 minutes live). The
# fallback is what made it dangerous rather than merely broken: an EMPTY owner
# is not "no answer", it is a DIFFERENT ANSWER. pad_can_write compares the owner
# with this account, so on macOS every path came back unowned, took the "belongs
# to another account" branch, and blamed a file the user owns on an elevated run
# with a `sudo chown` cure - the exact wrong message this ticket had already
# removed once. Linux and Windows CI were green; the macOS runner was the only
# thing that ran these functions on a BSD host.
#
# IN PRODUCTION macOS ONLY EVER RUNS THE RIG INSIDE A LINUX CONTAINER
# (docker/padbox.sh - qemu-user translates Linux syscalls, so there is no native
# port to have), and that is exactly why this went unnoticed: the shell
# functions are reachable on the host even though the emulator is not. A silent
# wrong owner is a bug on any host that can reach them.
#
# PRINTS NOTHING AND RETURNS NON-ZERO when neither stat can answer, so a caller
# can tell "no such file" from a name - which is the distinction the empty
# string destroyed.
pad_owner() {                     # <path>  -> the owning account's NAME
    stat -c %U "$1" 2>/dev/null || stat -f %Su "$1" 2>/dev/null
}

#: The same question as numbers, for `chown -R owner:group`. Kept beside its
#: twin so a future edit cannot convert one spelling and miss the other.
pad_owner_ids() {                 # <path>  -> uid:gid
    stat -c '%u:%g' "$1" 2>/dev/null || stat -f '%u:%g' "$1" 2>/dev/null
}

#: Make the staging directory usable BY THE CALLER, and say so plainly when it
#: cannot be. Returns 1 rather than exiting: a caller decides whether staging
#: is fatal for it (buildselect.sh cannot compile without it; the app's
#: preview would rather fall back to an installed selector than stop).
pad_stage() {
    local owner=
    mkdir -p "$PAD_STAGE" 2>/dev/null
    if [ "$(id -u)" = 0 ]; then
        owner=$(pad_owner_ids "$PAD_HOME")
        # Only when the home belongs to a human: chowning /root to 0:0 is a
        # no-op with a confusing recursive walk attached.
        case "$owner" in
            ""|0:0) ;;
            *) chown -R "$owner" "$PAD_STAGE" 2>/dev/null ;;
        esac
    fi
    [ -w "$PAD_STAGE" ] && return 0
    echo "[stage] $PAD_STAGE is not writable by $(id -un 2>/dev/null || id -u) - an elevated run made it." >&2
    echo "[stage] Hand it back with:  sudo chown -R $(id -un 2>/dev/null || id -u) $PAD_STAGE" >&2
    return 1
}

# ★ HAND BACK WHAT A ROOT STEP WROTE IN A HUMAN'S HOME. ONE DEFINITION, HERE.
#
# pad_stage() above is this rule applied to one directory; everything else a
# root step writes under $PAD_HOME needs it too - the private fuse2fs prefix,
# the card mountpoints, the image cache, the build stamps. A root-owned file in
# a human's directory is a trap the NEXT ORDINARY RUN CANNOT GET OUT OF, and
# none of the three refusals says a word about elevation:
#
#   `>` needs write permission on the FILE       -> build.sh's stamp
#   `mkdir` needs it on the PARENT               -> the card mountpoint
#   dpkg-deb -x over an existing tree needs both -> the fuse2fs prefix
#
# $PAD_HOME AND NOT $HOME, AND THAT IS THE FIX RATHER THAN THE TIDY-UP.
# There were three copies of this function (cardmount.sh, buildselect.sh, and
# an inlined one in cardmount's detached copier) and two of them asked
# `stat -c %U "$HOME"`. Under `sudo` $HOME is /root, which ROOT OWNS - so those
# copies returned without chowning anything on exactly the runs that needed
# them, while $PAD_HOME resolved to the human's home correctly a few lines
# above and root then wrote there anyway. The rule at the top of this file
# ("ROOT IS ELEVATION, NOT OWNERSHIP") was already the answer; only the reads
# had been converted to it.
#
# MEASURED FROM A USER'S UBUNTU 26.04 LOG (PAD-182). One elevated start left
# ~/local, ~/card and ~/spike2root/lib/hwshim.srcs owned by root, and after it
# every ordinary start died - first at "could not get fuse2fs", then, once he
# had installed fuse2fs himself, at "mkdir: Permission denied" / "[card] cannot
# create /home/ales/card/...", which is the end of the run. Nothing in any of
# it named elevation, so nothing in it could be acted on.
#
# NEVER FATAL. Callers run under `set -e` and a file that could not be handed
# back is still a file; the ordinary-run diagnostics (pad_can_write) are what
# make the leftover recoverable when this could not prevent it.
pad_give_back() {                 # [-R] <path>...
    local r="" o
    [ "${1:-}" = -R ] && { r=-R; shift; }
    [ "$#" -gt 0 ] || return 0
    [ "$(id -u)" = 0 ] || return 0
    # `|| o=""` IS LOAD-BEARING, not defensive noise. A bare assignment from a
    # command substitution carries that command's exit status, and every caller
    # of this is `set -e` - so a $PAD_HOME this shell cannot stat would abort
    # build.sh AFTER a successful compile, and _pad_build would report the build
    # as FAILED. The hand-back is the last line of three build scripts; it must
    # not be able to fail one.
    o=$(pad_owner "$PAD_HOME") || o=""
    # Only when the home belongs to a human, for pad_stage's reason: chowning
    # root's own files to root is a no-op with a recursive walk attached.
    if [ -n "$o" ] && [ "$o" != root ]; then
        chown $r "$o" "$@" 2>/dev/null || true
    fi
    return 0
}

# The slot process helpers (pad_slot_of, pad_pids, pad_count, pad_pkill) live
# in padslot.sh, which a script that must not source this file can source
# alone. See that file for why an unreadable environment counts as slot 0.
. "$RIG/padslot.sh"

# ---- RIG SLOTS: THE SLOT'S ROOTFS ---------------------------------------
#
# A slot's rootfs is an overlay mounted at $PAD_ROOT. Mounting one takes root,
# so it happens where root already is: the app's runs are root, and so is
# `slot.sh up N` (and `riglock.sh take` run through `wsl -u root`). The mount
# lives until the WSL VM restarts; after that the first root step remounts it,
# and the upper layer - everything the slot has written - is still on disk.
#
# THE LOWER LAYER IS LIVE. A build or mktables in slot 0 writes ~/spike2root,
# and every slot that has not written that file itself sees the change. That is
# the point (a slot starts from the current rig, not a snapshot), and it is why
# ensurebuild.sh refuses a SLOT 0 rebuild while any slot's guest is running: a
# linker truncating the base hwshim.so under a slot's mapped copy is a SIGBUS
# in someone else's run.
pad_slot_ready() {
    [ "${PAD_SLOT:-0}" = 0 ] && return 0
    mountpoint -q "$PAD_ROOT" 2>/dev/null && return 0
    if [ ! -d "$PAD_BASE_ROOT" ]; then
        echo "[slot] no rig to layer slot $PAD_SLOT over: $PAD_BASE_ROOT does not exist." >&2
        echo "[slot] Set up the ordinary rig (slot 0) first." >&2
        return 1
    fi
    if [ "$(id -u)" != 0 ]; then
        echo "[slot] slot $PAD_SLOT is not mounted, and mounting it takes root. Once per WSL boot:" >&2
        echo "[slot]   wsl -u root -e bash $RIG/slot.sh up $PAD_SLOT" >&2
        return 1
    fi
    mkdir -p "$PAD_SLOTDIR/upper" "$PAD_SLOTDIR/work" "$PAD_ROOT" || return 1
    pad_give_back "$PAD_HOME/padslots" "$PAD_SLOTDIR" "$PAD_SLOTDIR/upper" "$PAD_ROOT"
    if ! mount -t overlay "padslot$PAD_SLOT" \
            -o "lowerdir=$PAD_BASE_ROOT,upperdir=$PAD_SLOTDIR/upper,workdir=$PAD_SLOTDIR/work" \
            "$PAD_ROOT"; then
        echo "[slot] could not mount slot $PAD_SLOT's overlay at $PAD_ROOT" >&2
        return 1
    fi
    echo "[slot] slot $PAD_SLOT mounted: $PAD_ROOT (writes go to $PAD_SLOTDIR/upper)" >&2
}

# ---- RIG SLOTS: THE BOARD - WHO HOLDS WHICH SLOT, SEEN FROM EVERYWHERE ----
#
# The lock and run records live on the WINDOWS side (%USERPROFILE%\.pad-rig),
# because every reader is somewhere else: the sessions' rig in Ubuntu, the
# app's rig in PAD-Runtime (a different distro, which cannot see Ubuntu's
# files or processes), the app's window and the triage dashboard on Windows.
# /mnt/c is the one place all of them can read without starting anything.
#
#   slot-N.lock   who holds slot N and what they are doing; mtime = last word
#   slot-N.run    a run is up in slot N (game, label, distro); watch.sh touches
#                 it while the run lives, so a stale mtime means it died hard
#
# Both are one line of JSON. riglock.sh writes the locks; watch.sh the runs.
pad_board_dir() {
    if [ -n "${PAD_BOARD:-}" ]; then echo "$PAD_BOARD"; return 0; fi
    # A rig under /mnt/<d>/Users/<name>/ is a Windows checkout or install:
    # that profile is the Windows side's %USERPROFILE%.
    case "$RIG" in
        /mnt/[a-z]/Users/*/*)
            local u=${RIG#/mnt/?/Users/}
            echo "${RIG%%/Users/*}/Users/${u%%/*}/.pad-rig"
            return 0 ;;
    esac
    echo "$PAD_HOME/.pad-rig"
}

#: One field of a board record (flat one-line JSON with string/number values).
pad_board_field() {               # <file> <key>
    [ -f "$1" ] || return 0
    sed -n -e "s/.*\"$2\": *\"\\([^\"]*\\)\".*/\\1/p" \
           -e "t" -e "s/.*\"$2\": *\\([0-9-][0-9]*\\).*/\\1/p" "$1" 2>/dev/null | head -1
}

#: The git branch of the checkout this rig runs from, or nothing. Read off the
#: files, not `git`: git in WSL cannot follow a Windows worktree's .git pointer
#: (an absolute C:/ path), and this is asked on every run start.
pad_branch() {
    local top g head
    top=$(cd "$RIG/../.." 2>/dev/null && pwd) || return 0
    g=$top/.git
    if [ -f "$g" ]; then
        g=$(sed -n 's/^gitdir: //p' "$g" | tr -d '\r')
        case "$g" in
            [A-Za-z]:/*) g="/mnt/$(printf %s "${g%%:*}" | tr 'A-Z' 'a-z')${g#?:}" ;;
            /*) ;;
            *) g=$top/$g ;;
        esac
    fi
    [ -f "$g/HEAD" ] || return 0
    head=$(tr -d '\r' < "$g/HEAD")
    case "$head" in "ref: refs/heads/"*) echo "${head#ref: refs/heads/}" ;; esac
}

#: WHO this run is for, in a few characters: the ticket or item that started it.
#: PAD_LABEL wins; then whoever holds this slot's lock; then PAD_TICKET (the
#: triage app sets it on every session and app it launches); then the branch
#: of the checkout the rig runs from. main has no label - that is David's rig.
pad_label() {
    local l=${PAD_LABEL:-}
    [ -n "$l" ] || l=$(pad_board_field "$(pad_board_dir)/slot-${PAD_SLOT:-0}.lock" who)
    [ -n "$l" ] || l=${PAD_TICKET:-}
    if [ -z "$l" ]; then
        l=$(pad_branch)
        case "$l" in main|master) l= ;; ticket/*) l=${l#ticket/} ;; esac
    fi
    printf '%s' "$l" | tr -cd 'A-Za-z0-9 ._/:#+-' | cut -c1-40
}

#: WHO IS ASKING, never who holds the slot: PAD_LABEL, PAD_TICKET, or the
#: checkout's branch. pad_label() falls back to the holder, which is right for
#: a window title and exactly wrong for "is this slot mine?".
pad_own_label() {
    local l=${PAD_LABEL:-${PAD_TICKET:-}}
    if [ -z "$l" ]; then
        l=$(pad_branch)
        case "$l" in main|master) l= ;; ticket/*) l=${l#ticket/} ;; esac
    fi
    printf '%s' "$l" | tr -cd 'A-Za-z0-9 ._/:#+-' | cut -c1-40
}

# ★ "I AM USING THIS SLOT NOW" - the lease (riglock.sh, "A LOCK IS A LEASE").
# watch.sh, killgame.sh and restorestate.sh call this before they act: it
# renews the lease if the slot is ours, takes it if it is free or lapsed, and
# REFUSES if it is someone else's and in use - a session whose lease lapsed
# while it was reading logs, and whose slot another session took meanwhile,
# must not Stop or restore into that session's run.
#
# Skipped with nobody to name (David's own runs from main, an installed app on
# rig 0: exactly as before leases), with PAD_NO_CLAIM=1, under pytest unless the
# test gave it a board of its own (a test must never write the real board), and
# in a child of a process that already said it - a run's own helpers.
pad_slot_use() {                  # [what...]
    local me
    [ -n "${PAD_NO_CLAIM:-}" ] && return 0
    [ "${PAD_SLOT_USED:-}" = "$PAD_SLOT" ] && return 0
    [ -n "${PYTEST_CURRENT_TEST:-}" ] && [ -z "${PAD_BOARD:-}" ] && return 0
    me=$(pad_own_label)
    [ -n "$me" ] || return 0
    PAD_NO_CLAIM=1 bash "$RIG/riglock.sh" use "$PAD_SLOT" "$me" "$@" < /dev/null || return 1
    PAD_SLOT_USED=$PAD_SLOT
    export PAD_SLOT_USED
}

#: What every window a run opens puts at the FRONT of its title (the end is
#: what a taskbar button cuts off), so a window says whose it is:
#: "[rig 2: item/48]", "[PAD-231]" for a labelled slot-0 run, or
#: nothing at all for David's own runs from main. "rig", not "slot", in
#: anything a human reads: the app already calls save states "slots". Plain
#: ASCII: X11's WM_NAME is Latin-1, and a middle dot arrives as mojibake.
pad_title_tag() {
    local l
    l=$(pad_label)
    if [ "${PAD_SLOT:-0}" != 0 ]; then
        echo "[rig $PAD_SLOT${l:+: $l}]"
    elif [ -n "$l" ]; then
        echo "[$l]"
    fi
}

# ★ CAN THIS ACCOUNT WRITE THAT FILE, AND IF NOT, WHY - IN WORDS.
#
# The other half of pad_give_back: it stops the trap being set, and this one
# gets a machine out of a trap that is already set. Every leftover from an
# elevated run surfaces as a bare "Permission denied" from the shell, gcc or
# mkdir, naming a path in the user's OWN HOME - which reads as a broken install
# and is nothing of the kind. PAD-182's reporter had three of them and tried
# the one thing that makes it worse: running the whole app under `sudo`.
#
# ROOT ALWAYS PASSES, and that is not a special case - root's `-w` is true on
# any file, so an elevated run falls straight through to its own write.
#
# The path may not exist yet, in which case the question is about its PARENT:
# `> newfile` and `mkdir newdir` both need the directory, not the file. AND
# `mkdir -p` MAKES A CHAIN OF THEM, so the walk goes up to the first ancestor
# that is actually there - ~/card/<title> under a ~/card that does not exist
# either is a perfectly good `mkdir -p`, and reporting the missing parent as
# unwritable would refuse the first run on every clean machine.
pad_can_write() {                 # <path> [<log-tag>]
    local p=$1 tag=${2:-rig} t o me
    t=$p
    while [ ! -e "$t" ] && [ "$t" != / ] && [ "$t" != . ]; do
        t=$(dirname "$t")
    done
    [ -w "$t" ] && return 0
    # pad_owner, NOT `stat -c` - BSD stat rejects `-c`, and the empty string the
    # old fallback left behind is not "no answer", it is the WRONG answer: it
    # falls to the elevation branch below and blames a file this account owns.
    # That is what burned v0.222.1 on the macOS runner (see pad_owner).
    o=$(pad_owner "$t") || o=""
    me=$(id -un 2>/dev/null || id -u)
    # OURS AND STILL REFUSED IS A MODE, NOT AN OWNER, and the two need
    # different cures. Measured while writing this: the elevation paragraph
    # fired on a directory the running account owned, and "belongs to david and
    # this run is david" followed by "an elevated run made it" is a sentence
    # that sends the reader looking for a sudo they never typed.
    #
    # AND AN OWNER THIS SHELL COULD NOT READ IS NOT SOMEBODY ELSE. When neither
    # stat answers, say so and give BOTH cures rather than picking the wrong
    # one - the whole fault above was a confident sentence built on no data.
    if [ -z "$o" ]; then
        echo "[$tag] cannot write $p: $t refuses this account ($me), and this" >&2
        echo "[$tag] shell cannot read who owns it." >&2
        echo "[$tag] If it is yours:      chmod u+w $t" >&2
        echo "[$tag] If root made it:     sudo chown -R $me $t" >&2
        return 1
    fi
    if [ "$o" = "$me" ]; then
        echo "[$tag] cannot write $p: $t is yours, but its mode forbids it." >&2
        echo "[$tag] Allow it with:  chmod u+w $t" >&2
        return 1
    fi
    # `$o` plainly, not `${o:-another account}`: the empty case has its own
    # branch above now, and a default here would hide the next one that appears.
    echo "[$tag] cannot write $p: $t belongs to $o and this run is $me." >&2
    echo "[$tag] AN ELEVATED RUN MADE IT - either 'sudo' or one of the app's own" >&2
    echo "[$tag] root steps - and an ordinary run cannot replace what root left." >&2
    echo "[$tag] Hand it back, once:  sudo chown -R $me $t" >&2
    echo "[$tag] Do NOT run the app itself with sudo; that is what put it here." >&2
    return 1
}

# HAS THE LINUX DISK GONE READ-ONLY? (PAD-816) ext4 remounts itself read-only
# the moment a write to its disk fails, and in WSL that disk is ext4.vhdx on a
# Windows drive: when that drive fills, the vhdx cannot grow, and the whole
# distro turns read-only mid-run - every write after it is "Read-only file
# system" or "Input/output error" until WSL restarts. A reporter's card cache
# copy did exactly that at 3.6 of 14.7 GB, and what he was told next was
# "LOG=... is not writable here - fix or unset LOG" and, from the setup
# button, "this PC can run the emulator now". Not an owner or a mode, so
# pad_can_write's cures are the wrong ones too; this asks the filesystem by
# writing to it, which is the only question it answers truthfully (root's
# `-w` says yes on a read-only mount on some kernels).
pad_disk_readonly() {             # [<dir>]  -> 0 when nothing can be written there
    local d=${1:-$PAD_HOME} f err
    [ -d "$d" ] || d=/
    f="$d/.pad_rw_probe.$$"
    if err=$( { : > "$f"; } 2>&1 ); then
        rm -f "$f"
        return 1
    fi
    case $err in
        *"Read-only file system"*|*"Input/output error"*) return 0 ;;
    esac
    return 1
}
pad_disk_readonly_say() {         # [<log-tag>]
    local tag=${1:-rig} free
    echo "[$tag] THE LINUX DISK HAS GONE READ-ONLY: nothing can be written inside WSL." >&2
    echo "[$tag] Linux does that to protect its files when a write to its disk fails, most" >&2
    echo "[$tag] often because the Windows drive that holds WSL's disk (ext4.vhdx) is full." >&2
    if [ -n "${PAD_HOST_DRIVE:-}" ] && \
       free=$(df -k --output=avail "$PAD_HOST_DRIVE" 2>/dev/null | tail -1 | tr -d " ") && \
       [ -n "$free" ]; then
        echo "[$tag] That drive ($PAD_HOST_DRIVE) has $(awk "BEGIN { printf \"%.1f\", $free / 1048576 }") GB free now." >&2
    fi
    echo "[$tag] Free some space on it, then restart WSL: close the app, run 'wsl --shutdown'" >&2
    echo "[$tag] in PowerShell, and open the app again. Card images on Windows are not touched." >&2
}

# Which distro this is, so a Windows child can ask questions of the RIGHT one.
# WSL sets WSL_DISTRO_NAME; if it is somehow unset the Windows side falls back
# to the default distro, which is right far more often than it is wrong.
: "${PAD_WSL_DISTRO:=${WSL_DISTRO_NAME:-}}"
export PAD_WSL_DISTRO

# ARE WE ON WSL, OR ON A LINUX MACHINE? ONE DEFINITION, HERE.
#
# It decides real behaviour in several places and it must not be answered twice:
# playaudio.sh carried its own copy, and this rig's own rules say never to let
# two scripts define one fact - alive.sh and killgame.sh disagreeing about what
# a running rig is has already cost a session.
#
# WHAT IT CHANGES. Almost everything the rig does is plain Linux - the chroot,
# qemu-user, the node bus, the GL host, the card mount. What WSL needs on top is
# a set of WORKAROUNDS, not features: the playfield window runs as a WINDOWS
# process because this distro has no Tk at all, and audio bridges to a Windows
# player because the WSLg audio hop degrades music. On a Linux desktop both of
# those simply go away and the simpler native path is the correct one.
#
# PAD_FORCE_NATIVE=1 makes a WSL session take the Linux branches, which is how
# the native path can be exercised at all from a Windows development machine.
pad_is_wsl() {
    [ "${PAD_FORCE_NATIVE:-0}" = 1 ] && return 1
    [ -n "${WSL_DISTRO_NAME:-}" ] && return 0
    grep -qi microsoft /proc/version 2>/dev/null
}

# CAN THIS WSL START A WINDOWS PROGRAM (PAD-2636). The kernel's WSLInterop entry
# is the mechanism itself, so it is read rather than tried. The table is the
# WSL VM's, shared by every distro, and another distro's boot can drop it. Off
# WSL there is no boundary to cross, which counts as yes.
pad_interop_on() {
    local d=${PAD_BINFMT_DIR:-/proc/sys/fs/binfmt_misc} f
    pad_is_wsl || return 0
    for f in "$d/WSLInterop-late" "$d/WSLInterop"; do
        [ -e "$f" ] && [ "$(head -1 "$f" 2>/dev/null)" = enabled ] && return 0
    done
    return 1
}

# ---- A CARD WITHOUT SYS_ADMIN (PAD-872) ------------------------------------
#
# cardmount.sh mounts the card with fuse2fs through the setuid fusermount3,
# and that mount(2) needs CAP_SYS_ADMIN in the namespace the mount lands in.
# Every desktop has it to give; a Docker container has it only when started
# with --cap-add SYS_ADMIN (the bounding set caps even setuid root), so the
# image's run line used to ask for it - and Docker's seccomp profile opens
# unshare/mount to a container only with that same capability, which is why
# run_game.sh's own namespace failed beside the mount, not after it.
#
# A user namespace is the other way to own a mount. A process in one it made
# holds every capability THERE, may mount FUSE in a mount namespace it owns,
# and that is all it may do: nothing outside it changes. So a card run in a
# container without SYS_ADMIN re-executes itself as
#
#   unshare --user --map-current-user --keep-caps --mount --propagation slave
#
# and everything under it - cardmount.sh's fuse2fs (which mounts directly,
# with no fusermount, when it has the capability), the video host reading
# clips off the mount, run_game.sh's inner `unshare -r -m -p -f` binding it
# into the chroot, teardown's fusermount -u - shares the one mount namespace
# the card is in, exactly as they share the host's on a desktop. The uid
# stays the user's own (--map-current-user), so no `id -u = 0` branch in the
# rig flips; --keep-caps carries the namespace's capabilities across the exec
# as ambient ones; slave propagation lets mounts made on the host later (a
# /data share) still reach the run. Measured in the image with only
# --device /dev/fuse and the image's seccomp profile: Venom Pro boots.
#
# Asked only of a CARD run (a folder needs no mount), not as root (root is
# what a privileged container or WSL's -u root gives, and it mounts as
# always), and once (PAD_CARD_NS marks the re-executed copy). A container
# where the namespace is refused too - Docker's default seccomp profile, or a
# host that restricts user namespaces - is told what to add instead of
# failing later at "fuse2fs did not mount". 0 = carry on here, 1 = refuse.
#
# ROOT WITHOUT SYS_ADMIN (PAD-871's save states, in that same container): a
# Start with Save states ticked is this script as root through sudo, and
# root without the capability cannot mount the card either - the whole Start
# failed, not just its save states, which need SYS_ADMIN anyway (criu). Such
# a run goes back to the user sudo came from, without PAD_PIVOT, and as that
# user takes the namespace above: the game runs, with no Save or Load
# buttons, exactly as when the save-state check withdraws them.
pad_no_sys_admin() {
    local bnd
    bnd=$(awk '/^CapBnd:/ {print $2}' /proc/self/status 2>/dev/null)
    [ -n "$bnd" ] || return 1
    # CAP_SYS_ADMIN is bit 21: with it the setuid fusermount3 mounts as always.
    (( (16#$bnd >> 21) & 1 )) && return 1
    return 0
}
pad_card_ns_needed() {
    [ -n "${PAD_CARD:-}" ] || return 1
    [ "${PAD_CARD_NS:-}" = 1 ] && return 1
    [ "$(id -u)" = 0 ] && return 1
    pad_no_sys_admin
}
pad_card_root_handback() {         # -> the user a root card run goes back to
    [ -n "${PAD_CARD:-}" ] || return 1
    [ "${PAD_CARD_NS:-}" = 1 ] && return 1
    [ "$(id -u)" = 0 ] || return 1
    pad_no_sys_admin || return 1
    local u=${PAD_USER:-${SUDO_USER:-}}
    [ -n "$u" ] && [ "$u" != root ] || return 1
    [ "$(id -u "$u" 2>/dev/null)" ] && [ "$(id -u "$u")" != 0 ] || return 1
    echo "$u"
}
pad_card_ns() {                    # <script> [args...]  -> execs, or returns 0/1
    local u
    if u=$(pad_card_root_handback); then
        echo "[card] no SYS_ADMIN here: root cannot mount the card, so this run goes on"
        echo "[card]   as $u, without save states (they need --cap-add SYS_ADMIN)"
        exec setpriv --reuid="$u" --regid="$(id -g "$u")" --init-groups \
            env -u PAD_PIVOT HOME="$(getent passwd "$u" | cut -d: -f6)" \
            USER="$u" LOGNAME="$u" bash "$@"
    fi
    pad_card_ns_needed || return 0
    local ns=(unshare --user --map-current-user --keep-caps --mount --propagation slave)
    if "${ns[@]}" true 2>/dev/null; then
        echo "[card] no SYS_ADMIN here: this run mounts the card in its own user namespace"
        export PAD_CARD_NS=1
        exec "${ns[@]}" bash "$@"
    fi
    echo "[card] This container cannot mount a card: it has no SYS_ADMIN, and it may" >&2
    echo "[card]   not make a user namespace either. Start it with the image's seccomp" >&2
    echo "[card]   profile (--security-opt seccomp=pad-seccomp.json, see docs/guide/docker.md)," >&2
    echo "[card]   or with --cap-add SYS_ADMIN. A host with AppArmor also needs" >&2
    echo "[card]   --security-opt apparmor=unconfined." >&2
    return 1
}

# Is the emulated GUEST running? Ask about BOTH process shapes, because the
# qemu interpreter's name is a PLATFORM detail, not a fact about the guest:
# WSL registers qemu under binfmt as `arm-binfmt-P` and that path appears on
# the guest's command line, so `pgrep -f arm-binfmt` works there - and ONLY
# there. In the macOS container no such string exists anywhere, and a wait
# loop grepping for it declared a run whose own log showed 55 fps "never
# started" at the 60 s mark and tore it down. comm is the basename of the
# original ELF (`game`) on every platform measured, so it leads; the
# interpreter names stay because arm-binfmt also matches the chroot's busybox
# sh in the second or two before ./game execs, and qemu-arm covers a container
# whose binfmt rewrites argv with its own interpreter path.
#
# THE INTERPRETER HAS TO BE THE PROGRAM, NOT A WORD ON THE LINE (PAD-1223).
# The bare `-f 'arm-binfmt|qemu-arm'` matched ANY command line naming qemu -
# and a PAD_PIVOT boot runs `cp -f /usr/bin/qemu-arm-static $R/.padqemu/game`
# a moment before the guest exists. On the first start after WSL comes up the
# page cache is cold, that copy outlives a 0.25 s poll, watch.sh's start wait
# took it for the game, and its poll loop then found nothing in the gap before
# /.padqemu/game exec'd: "the game exited", run stopped, the game coming up a
# second later with nobody left to show it (Batman 66 in VPX, first launch
# only). So the name must be argv0 - the interpreter's own path, which is how
# both binfmt (`/usr/libexec/qemu-binfmt/arm-binfmt-P ./game ...`, measured)
# and an explicit qemu put it; a cp, ldd or file ON qemu has its own argv0.
PAD_GUEST_INTERP_RE='^[^ ]*(arm-binfmt|qemu-arm)[^ /]*( |$)'
pad_guest_up() {
    [ -n "$(pad_pids -x game)" ] && return 0
    [ -n "$(pad_pids -f "$PAD_GUEST_INTERP_RE")" ]
}

# ---- THE GAME'S SPEED (PAD-484), FOR THE SHELL HALF OF THE HARNESS --------
#
# PAD_SPEED=k (padspeed.py) runs the game's clock k times the wall's, and the
# shim says so in dump/padspeed ("x4.000 game_ms=..."); watch.sh removes the
# file at every start, so a run nobody sped up reads 1. A script's wait that
# models the game's time - a hand between two presses, a ball in play - sleeps
# pad_gsleep, k times shorter; a wait FOR something (a state, a log line) stays
# a plain sleep in a loop, because how long that takes is the CPU's business.
pad_speed() {
    local v
    v=$(sed -n 's/^x\([0-9.]*\).*/\1/p' "$ROOT/dump/padspeed" 2>/dev/null | head -1)
    echo "${v:-1}"
}
pad_gsleep() {                    # <game seconds>
    sleep "$(awk -v s="$1" -v k="$(pad_speed)" 'BEGIN { if (k + 0 <= 0) k = 1; printf "%.3f", s / k }')"
}

# ---- WHAT A CHECKPOINTABLE BOOT NEEDS AND AN ORDINARY ONE DOES NOT --------
#
# PAD_PIVOT=1 (item 13, save states) gives the guest its own root with
# pivot_root instead of chroot, because criu cannot dump a chroot'd task. The
# host tree is then dropped with one lazy umount - and the program that does
# that umount runs AFTER the pivot, with the host tree already gone, so it has
# to be a NATIVE STATIC binary sitting inside the rootfs. The rootfs's own
# busybox is ARM and would need the qemu we are about to exec into, so it
# cannot do it. `busybox-static` puts a native one at /bin/busybox; noble's
# busybox-initramfs is DYNAMIC and is not a substitute.
#
# ONE DEFINITION, because three places ask the same question: run_game.sh does
# the pivot, watch.sh decides whether to ask for one, and setupcheck.sh
# predicts the answer for the Emulate tab before Start is pressed. Two copies
# of this is exactly how the tab clears a machine that the run then refuses -
# the rule this rig keeps writing down (alive.sh and killgame.sh disagreeing
# about what a running rig is has already cost a session).
pad_static_busybox() {
    head -c4 /bin/busybox 2>/dev/null | grep -q ELF || return 1
    ! ldd /bin/busybox 2>&1 | grep -q '=>'
}

# ---- ...AND THE ARM INTERPRETER THE GUEST RUNS UNDER ------------------------
#
# PAD-139. Every script here spelled it `qemu-arm-static`, and that is a FILE
# NAME Debian's qemu stopped shipping: 9.1 merged the static build into
# qemu-user (its /usr/bin/qemu-arm IS the static-pie interpreter now), 9.2
# dropped the `-static` compatibility links, and 10.0.3 deleted the
# qemu-user-static package. Ubuntu 25.10 and 26.04 LTS carry that qemu, so a
# 26.04 machine can have the interpreter and a registered handler and still be
# told qemu-user-static is missing - by a check that looked for a name.
#
# STATIC IS THE FACT, NOT THE NAME. run_game.sh copies this binary INTO the
# guest root for the checkpointable boot, where a dynamic interpreter's
# libraries do not exist - and 24.04's qemu-user ships a DYNAMIC qemu-arm, so
# taking the plain name on its own would clear a machine the run then refuses.
# So: the -static name first, because wherever it exists it is the static one;
# then qemu-arm, only when ldd finds no shared library behind it (the same test
# pad_static_busybox uses).
#
# ONE DEFINITION, asked by setupcheck.sh before Start and by run_game.sh during
# it, for the reason pad_static_busybox gives above.
pad_qemu_arm() {
    local q
    q=$(command -v qemu-arm-static 2>/dev/null)
    [ -n "$q" ] && [ -x "$q" ] && { printf '%s\n' "$q"; return 0; }
    q=$(command -v qemu-arm 2>/dev/null)
    [ -n "$q" ] && [ -x "$q" ] || return 1
    head -c4 "$q" 2>/dev/null | grep -q ELF || return 1
    ldd "$q" 2>&1 | grep -q '=>' && return 1
    printf '%s\n' "$q"
}

#: ...AND WHAT apt CALLS THE PACKAGE THAT CARRIES IT, on this release. The same
#: change seen from apt: on 26.04 `qemu-user-static` is a VIRTUAL name that
#: qemu-user-binfmt and qemu-user-binfmt-hwe both Provide, so
#: `apt-get install qemu-user-static` answers "has no installation candidate"
#: with the interpreter one package name away. qemu-user-binfmt is the one to
#: ask for: it Depends on qemu-user (the static interpreter) and ships the
#: /usr/lib/binfmt.d/qemu-arm.conf that the handler registration reads.
#:
#: ASKED OF apt, NEVER OF A RELEASE NUMBER. A qemu-user-static that apt has a
#: VERSION of wins wherever one exists (22.04, 24.04, Debian before 10.0.3).
#: The other spelling is taken only where apt says qemu-user-binfmt PROVIDES the
#: old name - 24.04's qemu-user-binfmt instead CONFLICTS with it and registers
#: 24.04's dynamic interpreter, so a looser test would install the wrong thing.
#: With no index to ask, every name comes back as it went in (setupfix.sh asks
#: again after its `apt-get update`). Any other name is returned unchanged.
pad_apt_name() {
    if [ "$1" = qemu-user-static ] &&
       ! _pad_apt_candidate qemu-user-static &&
       _pad_apt_candidate qemu-user-binfmt &&
       apt-cache show qemu-user-binfmt 2>/dev/null |
           grep -Eq '^Provides:(.*[ ,])?qemu-user-static( |,|$)'; then
        echo qemu-user-binfmt
        return 0
    fi
    echo "$1"
}

#: Does apt have a version of this package to install? Out of apt's downloaded
#: index, so an empty index answers no - which pad_apt_name turns into "leave
#: the name alone" rather than into a claim about the archive.
_pad_apt_candidate() {
    command -v apt-cache >/dev/null 2>&1 || return 1
    apt-cache policy -- "$1" 2>/dev/null |
        sed -n 's/^[[:space:]]*Candidate:[[:space:]]*//p' |
        grep -v '^(none)$' | grep -q .
}

# ---- ...AND THE PROGRAM THAT ACTUALLY DOES THE FREEZING --------------------
#
# criu dumps the guest and restores it (savestate.sh / restorestate.sh). A
# pivot boot with no criu behind it is a boot shape nobody can use.
#
# IT IS NOT AN APT INSTALL, and that is the whole reason this function exists.
# Ubuntu 24.04 publishes NO criu at all - `apt-cache policy criu` prints an
# empty version table, not a package with no candidate - so every script here
# defaulted to /var/tmp/criubuild/criu/criu/criu, which is one developer's
# hand-built v4.1 on one machine. Eight scripts carried that literal, so save
# states could not work for any other user even with busybox-static: the boot
# was checkpointable, the playfield offered Save and Load, and the press
# answered "no criu at /var/tmp/criubuild/..." - a path that user had never
# heard of. getcriu.sh is how a machine gets one; this is how every script
# finds whichever one is there.
#
# ORDER, AND EACH ENTRY IS A DIFFERENT MACHINE: /usr/local/bin is where
# getcriu.sh installs the build, PATH is a distro that packages criu (Debian
# does), and the /var/tmp path is the developer build that predates all of
# this and must keep working. $CRIU still wins everywhere - callers ask for
# ${CRIU:-$(pad_criu)}, so an explicit one is never second-guessed.
pad_criu() {
    local c
    for c in /usr/local/bin/criu "$(command -v criu 2>/dev/null)" \
             /var/tmp/criubuild/criu/criu/criu; do
        [ -n "$c" ] && [ -x "$c" ] && { printf '%s\n' "$c"; return 0; }
    done
    return 1
}

#: ...AND ONE THAT RUNS, which is a different question and the one every
#: caller above was really asking. `-x` is a FILE test: criu here is built from
#: source (no Ubuntu publishes it) against libprotobuf-c, libnl and libcap, and
#: a distro upgraded in place to the next LTS keeps the file while the SONAMEs
#: it was linked against go. The file test says yes, setupcheck says criu=1,
#: the tab offers save states, and the first press gets the dynamic linker's
#: complaint about a shared object instead - a fault reported nowhere near the
#: upgrade that caused it. `--version` is the cheapest command that makes the
#: linker do its work.
#:
#: pad_criu STAYS a path resolver: a caller that is about to run criu needs the
#: path whatever it then does, and getcriu.sh needs to name the broken one.
pad_criu_runs() {
    local c
    c=$(pad_criu) || return 1
    "$c" --version >/dev/null 2>&1
}

#: ...AND ONE THAT IS ALLOWED TO FREEZE AND THAW HERE, which is the question
#: under that one (PAD-871). `criu check` is not it: in a Docker container on
#: a plain Linux host, with every right but CAP_SYS_TIME, it said "Looks
#: good." and the thaw then died at "Unable to set a monotonic clock offset".
#: So a throwaway sleep is frozen and thawed for real; it costs well under a
#: second. ROOT ONLY (criu is). Prints criu's last words when it fails.
pad_criu_roundtrip() {
    local c d p rc=1
    c=$(pad_criu) || return 1
    d=$(mktemp -d) || return 1
    # its own session and no terminal: the shape criu dumps without options.
    # EVERY inherited descriptor closed, not only 0-2: under `wsl -e` the
    # shell holds a terminal on fd 7, and criu refuses to dump a program
    # with a terminal it did not start ("Found dangling tty").
    (
        for _fd in /proc/$BASHPID/fd/*; do
            _fd=${_fd##*/}
            [ "$_fd" -gt 2 ] 2>/dev/null && eval "exec $_fd>&-"
        done
        exec setsid sleep 60
    ) </dev/null >/dev/null 2>&1 &
    p=$!
    if "$c" dump -t "$p" -D "$d" >"$d/dump.log" 2>&1; then
        wait "$p" 2>/dev/null           # the dump killed it; free its pid
        if "$c" restore -D "$d" -d --pidfile "$d/pid" >"$d/restore.log" 2>&1
        then
            rc=0
            kill "$(cat "$d/pid" 2>/dev/null)" 2>/dev/null
        else
            grep -h 'Error' "$d/restore.log" | tail -n 2
        fi
    else
        grep -h 'Error' "$d/dump.log" | tail -n 2
        kill "$p" 2>/dev/null; wait "$p" 2>/dev/null
    fi
    rm -rf "$d"
    return $rc
}

# THE OTHER HALF OF A PIVOT, AND THE HALF NOBODY CHECKED: the program that
# performs it. Reported 2026-08-11 by the same user as the busybox fault above,
# one release later and on the very next run - he installed the package the tab
# had just asked him for, the run got PAST pad_static_busybox, and died two
# lines further on:
#
#     [run] PAD_PIVOT: checkpointable boot (pivot_root, explicit qemu)
#     bash: line 98: pivot_root: command not found
#     [run] pivot_root failed
#     [watch] the game never started.
#
# So the repair the app offered is what took his emulator away: without
# busybox-static the request was withdrawn and the game ran, and WITH it the
# run reached a pivot this machine cannot spell. That is the PAD-53 fault a
# second time in a different program, and the lesson is the one that file
# already wrote down - what a pivot needs is a LIST, and a gate that tests one
# item of it clears machines the run then refuses.
#
# WHERE IT CAN COME FROM, cheapest first, because two different faults produce
# that one message and this answers both:
#
#   * `pivot_root` on PATH - util-linux, essential, /usr/sbin. What every
#     healthy machine answers with.
#   * its absolute paths. A root shell launched by `wsl.exe -u root -e` carries
#     whatever PATH WSL built for it rather than a login shell's, and /usr/sbin
#     is the only directory outside /usr/bin this rig needs from it - so a PATH
#     without it fails HERE and nowhere earlier, which is exactly the shape of
#     the report.
#   * busybox's own applet. Free to rely on: a pivot already requires the
#     static busybox above, and Debian and Ubuntu both build it with pivot_root
#     in. Measured on 2026-08-11 against a real namespace - it pivots and the
#     lazy umount of the old root works the same as util-linux's.
#
# `command -v` IS NOT AN EXECUTABLE TEST WHEN THIS RUNS AS ROOT, and a pivot
# ALWAYS runs as root (watch.sh launches PAD_PIVOT sessions with `wsl.exe -u
# root`). Measured here on 2026-08-11 with a non-executable file in
# /usr/sbin/pivot_root's place: `command -v pivot_root` printed the path and
# returned 0, while `type` said not found and running it said Permission
# denied. So every candidate is confirmed with -f -x, which for root means "a
# regular file with an execute bit", and the busybox applet is confirmed by
# RUNNING busybox. A resolver that hands back something unrunnable is the
# `command not found` fault again, one directory deeper.
#
# Prints the ABSOLUTE path it resolved to, so no caller has to know which of
# the three it got and the pivot itself does not depend on a PATH - the inner
# namespace in run_game.sh has fewer reasons to trust one than anywhere else in
# this rig. The busybox form is two words on purpose: callers run it unquoted
# ($PIVOTROOT . oldroot), which splits it correctly.
pad_pivot_root_cmd() {
    local c p
    for c in pivot_root /usr/sbin/pivot_root /sbin/pivot_root; do
        p=$(command -v "$c" 2>/dev/null) || continue
        [ -n "$p" ] && [ -f "$p" ] && [ -x "$p" ] || continue
        printf '%s\n' "$p"
        return 0
    done
    for c in /bin/busybox "$(command -v busybox 2>/dev/null)"; do
        [ -n "$c" ] && [ -f "$c" ] && [ -x "$c" ] || continue
        "$c" --list 2>/dev/null | grep -qx pivot_root || continue
        printf '%s pivot_root\n' "$c"
        return 0
    done
    return 1
}

#: CAN THIS MACHINE BOOT A CHECKPOINTABLE GUEST AT ALL - the whole question in
#: one call, and the thing watch.sh and setupcheck.sh must ask. Both used to
#: ask pad_static_busybox, which was half of it; asking half a question is how
#: the tab cleared a machine and the run then refused it.
#:
#: THREE PROGRAMS, NOT TWO, and the third arrived from the other side of the
#: same week: busybox-static and pivot_root are what the BOOT SHAPE needs
#: (PAD-53, PAD-54), and criu is what the boot shape is FOR. A pivot with no
#: criu behind it is a boot nobody can use - the Save and Load buttons appear
#: and every press answers "no criu" - so asking two thirds of the question
#: leaves exactly the hole the first two fixes were written to close.
#:
#: WITHDRAWING IS THE SAFE DIRECTION and that is why all three belong in one
#: gate. A machine that fails this does not lose its emulator: watch.sh drops
#: PAD_PIVOT, the guest boots the ordinary chroot way, the game plays, and only
#: save states are absent. The fault both PAD-53 and PAD-54 record is the
#: opposite one - a gate that CLEARS a machine the run then refuses - so a gate
#: that asks for more can only ever fail safe.
#:
#: criu is deliberately NOT a required setup tool (setupcheck.sh keeps it at
#: `:0`): no Ubuntu publishes it, so making it required would tell a machine
#: that could not build it that it cannot emulate at all, which is false and is
#: PAD-53's fault a third time. Required for the PIVOT, optional for the RIG.
#: TWO PREDICATES, because the SETUP TAB and the RUN ask different questions.
#: pad_pivot_programs is the apt-fixable part - the two programs the boot shape
#: needs - and it is what the tab's busybox row tests, because that row's
#: repair is `apt install busybox-static` and offering it to a machine whose
#: only gap is criu would be advice that cannot help. criu has its own row with
#: its own repair (getcriu.sh). pad_can_pivot is the whole question and is what
#: the RUN asks, because a run does not care which third is missing.
pad_pivot_programs() {
    pad_static_busybox && pad_pivot_root_cmd >/dev/null 2>&1
}

pad_can_pivot() {
    pad_pivot_programs && pad_criu_runs
}

# ---- WHAT THE HARDWARE SHIM IS BUILT FROM, IN ONE PLACE ------------------
#
# build.sh compiles this list and stamps its digest beside the .so; watch.sh
# compares the same digest and rebuilds when it differs. ONE LIST, for the
# reason build.sh already records in its own comment: alsastub.c was on the
# compile line and missing from the copy list, an edit was silently never
# built, and the build still said "built ok".
# padgst.c: the video bridge alone, for the boot menu (padgst.so - see build.sh)
# padtimer.c: the game's 60 Hz timer without a new thread a tick (padtimer.so)
PAD_SHIM_SRCS="hwshim.c alsastub.c gststub.c gstvid.c padvid.h padsw.h padgst.c padtimer.c"
export PAD_SHIM_SRCS

#: Where build.sh records what it compiled.
PAD_SHIM_STAMP=$ROOT/lib/hwshim.srcs
export PAD_SHIM_STAMP

# CONTENT, NOT TIMESTAMPS, and the difference is the whole point.
#
# The obvious test is "is hwshim.c newer than hwshim.so", and it is wrong in
# both directions the moment the rig exists in more than one copy - which it
# now does, because the emulator SHIPS WITH THE APP and a developer has the
# repo as well:
#
#   * installing an OLDER release over a locally built shim leaves every
#     source older than the .so, so nothing rebuilds and the release appears
#     to be under test while the local shim is what runs. That is precisely
#     "test what we are about to release" failing silently.
#   * switching between the two copies flips the answer back and forth on
#     file times that say nothing about what the bytes are.
#
# A digest is the same answer in every direction: different bytes, rebuild.
# eol=lf is pinned for this directory (see .gitattributes), so the repo copy
# and the installed copy hash identically. Nothing there hashes the build
# environment line alone, which is a value like any other - "no sources" and
# "these sources" still differ, they are simply both digests.
#
# THE DIGEST ITSELF TAKES A LIST, because there are now three of them - the
# shim and the bridge's two halves - and the reasoning above is the same for
# every one. Three copies of these six lines is how the rule this rig keeps
# writing down ("never let two scripts define the same fact") gets broken
# inside a single file.
#
# ...AND THE RELEASE IS PART OF THE INPUT, because "different bytes, rebuild"
# was only half of when a rebuild is due. These binaries are linked against
# THIS distro's libraries, and a WSL distro upgraded in place to the next LTS
# is a different set of them under the same sources: every digest still
# matches, nothing rebuilds, and what runs is a binary built for a release
# that is gone. Folding /etc/os-release in costs one rebuild of some very
# small C programs on the first run after an upgrade, and that is the whole
# repair.
#
# ID and VERSION_ID only, deliberately NOT the compiler's patch level: what
# moves the shared libraries out from under a binary is the release, and
# hashing `gcc --version` would rebuild everything on an ordinary apt upgrade
# for no fault at all. Unknown when /etc/os-release cannot be read, which is
# one stable value rather than a digest that changes every call.
pad_build_env() {
    local id ver
    id=$(sed -n 's/^ID=//p'         /etc/os-release 2>/dev/null | tr -d '"' | head -1)
    ver=$(sed -n 's/^VERSION_ID=//p' /etc/os-release 2>/dev/null | tr -d '"' | head -1)
    printf 'pad-build-env %s %s\n' "${id:-unknown}" "${ver:-unknown}"
}

pad_src_hash() {
    local d=$1 f
    shift
    {
        pad_build_env
        for f in "$@"; do
            [ -f "$d/$f" ] && cat "$d/$f"
        done
    } | sha256sum | cut -d' ' -f1
}
pad_shim_hash() { pad_src_hash "${1:-$RIG}" $PAD_SHIM_SRCS; }

# ---- WHAT THE GUEST NEEDS BEFORE IT CAN RUN ANYTHING AT ALL ---------------
#
# Two files, and the rig checked for neither. run_game.sh ends in
#
#     chroot "$R" /bin/sh -c "... exec ./game"
#
# and if the chroot cannot start that shell the whole run is over before the
# game is reached, with one line that names the shell and nothing else:
#
#     chroot: failed to run command '/bin/sh': No such file or directory
#
# That message is the kernel's ENOENT and it does NOT mean what it says. It is
# what you get from a rootfs whose /bin/sh is a dangling symlink (this one is
# `/bin/sh -> /bin/bash`, so bash is the file that must exist), and from one
# where the extraction stopped part way. Reported by a user on 2026-08-07 whose
# rootfs had been extracted on an older WSL; every directory the rig checked
# for was there, so nothing before this said a word.
#
# THE HOST'S OWN readlink -f IS THE WRONG TOOL and quietly gives the wrong
# answer: /bin/sh points at the ABSOLUTE path /bin/bash, which on the host is
# the host's own bash - present on every machine, and not the file the chroot
# will open. So links are followed with $ROOT as /, the way the chroot follows
# them. Defined HERE because rootfs.sh (which builds the tree) and
# ensurebuild.sh (which refuses to run against a broken one) must agree about
# what "built" means; two copies of that is the split this rig keeps paying for.

#: Resolve a guest-absolute path as the chroot resolves it. Prints the host
#: path it lands on; non-zero when nothing is there.
pad_guest_path() {              # <guest-absolute-path>
    local p=$1 n=0 link
    while [ -L "$ROOT$p" ] && [ "$n" -lt 20 ]; do
        link=$(readlink "$ROOT$p")
        case "$link" in
            /*) p=$link ;;
            *)  p=${p%/*}/$link ;;
        esac
        n=$((n + 1))
    done
    printf '%s\n' "$ROOT$p"
    [ -e "$ROOT$p" ]
}

#: The first thing the guest cannot start without, or nothing at all. The
#: shell is what run_game.sh execs; the ELF loader is what the kernel opens on
#: its behalf; /usr/lib is where the guest half of the GL bridge is installed.
pad_guest_missing() {
    pad_guest_path /bin/sh >/dev/null 2>&1 || { echo /bin/sh; return 0; }
    if ! pad_guest_path /lib/ld-linux-armhf.so.3 >/dev/null 2>&1 &&
       ! pad_guest_path /lib/ld-linux.so.3       >/dev/null 2>&1; then
        echo /lib/ld-linux-armhf.so.3
        return 0
    fi
    [ -d "$ROOT/usr/lib" ] || echo /usr/lib
}

# ---- WHAT THE GL BRIDGE IS BUILT FROM, THE SAME WAY -----------------------
#
# The bridge is TWO binaries either side of one shared-memory protocol
# (padgl.h): `padglhost`, a NATIVE renderer that owns the window, and
# libGLESv2.so.2 / libEGL.so.1, which are ARM and live inside the guest.
# buildbridge.sh builds them.
#
# WHY THIS EXISTS AT ALL. On 2026-08-07 a user's run died with
#
#     env: './padglhost': No such file or directory
#
# because `buildbridge.sh` had never been run on that machine - it is step
# three of a three-step setup that rootfs.sh only PRINTS - and nothing checked.
# That is the same fault the hardware shim had one release earlier, in a worse
# form: the shim at least ran something old, and this ran nothing at all while
# the tab said "Starting...".
#
# TWO LISTS AND TWO STAMPS, not one. The halves are built by different
# compilers, and a machine can have the native one and not the cross one - so
# a missing arm-linux-gnueabihf-gcc must not be able to withhold the renderer.
# padgl.h is on BOTH lists, so a change to the protocol makes both stale
# together, which is the only way the two are ever allowed to move.
PAD_GLHOST_SRCS="padglhost.c padgl.h padvid.h padvidhd.h padsw.h padhist.h i420.h padicon.h"
PAD_GLGUEST_SRCS="glbridge.c eglshim.c padgl.h"
export PAD_GLHOST_SRCS PAD_GLGUEST_SRCS

#: The native renderer, and what it was built from - both in $PAD_HOME, which
#: is where buildbridge.sh has always put the binary on every run that worked.
#:
#: $HOME WAS WRONG IN THE ONE CASE THAT COSTS THE PICTURE (PAD-182), and it is
#: the same trap as the hand-back above in the other direction. Under `sudo` on
#: a Linux desktop $HOME is /root, so the renderer was BUILT into
#: /root/padglhost - and then the helper drop below (watch.sh) correctly ran it
#: as the DESKTOP USER, who cannot traverse a 0700 /root. The reporter's log:
#:
#:      [watch] the renderer died on startup:
#:      env: '/root/padglhost': Permission denied
#:      [watch] TRYING THE RENDERER AGAIN IN SOFTWARE...
#:      [watch] the software renderer died too, so this is not the GPU
#:
#: - which is true, and still sends the reader to the wrong half of the machine.
#: On every ordinary run, and on the app's own WSL launches (which carry the
#: desktop user's HOME on purpose), $PAD_HOME and $HOME are the same directory,
#: so this changes nothing anywhere else.
#: A slot builds its own: two sessions' worktrees are two different renderers.
PAD_GLHOST_BIN=${PAD_SLOTDIR:-$PAD_HOME}/padglhost
PAD_GLHOST_STAMP=${PAD_SLOTDIR:-$PAD_HOME}/padglhost.srcs
#: The guest half, stamped beside the libraries it produces.
PAD_GLGUEST_STAMP=$ROOT/usr/lib/glbridge.srcs
export PAD_GLHOST_BIN PAD_GLHOST_STAMP PAD_GLGUEST_STAMP

pad_glhost_hash()  { pad_src_hash "${1:-$RIG}" $PAD_GLHOST_SRCS; }
pad_glguest_hash() { pad_src_hash "${1:-$RIG}" $PAD_GLGUEST_SRCS; }

# ---- REWIND (PAD-2547) ----------------------------------------------------
#
# padrewind keeps the last minute of the game and takes it back ten seconds
# when asked. Its own stamp and its own build: a machine that cannot build it
# still plays, without Rewind. It works on the registers of an x86-64 qemu.
PAD_REWIND_SRCS="padrewind.c padgl.h padvid.h padsw.h"
PAD_REWIND_BIN=${PAD_SLOTDIR:-$PAD_HOME}/padrewind
PAD_REWIND_STAMP=${PAD_SLOTDIR:-$PAD_HOME}/padrewind.srcs
export PAD_REWIND_SRCS PAD_REWIND_BIN PAD_REWIND_STAMP
pad_rewind_hash() { pad_src_hash "${1:-$RIG}" $PAD_REWIND_SRCS; }
# parity: the register code is x86-64 (an arm64 Mac's box has none)
pad_rewind_can() { [ "${PAD_REWIND:-1}" != 0 ] && [ "$(uname -m)" = x86_64 ]; }

# <dump dir> <log>. -f: it must belong to nobody whose end could hang it up.
pad_rewind_start() {
    pad_rewind_can && [ -x "$PAD_REWIND_BIN" ] && [ -d "$1" ] || return 0
    setsid -f "$PAD_REWIND_BIN" "$1" >> "$2" 2>&1 < /dev/null
}
# A save state and a load need the game with nothing attached to it and no
# copies under it, so Rewind stands aside for them. TERM: it lets go cleanly.
PAD_RW_DUMP=""; PAD_RW_LOG=""
pad_rewind_stop() {
    local p i
    p=$(pad_pids -x padrewind | head -1)
    [ -n "$p" ] || return 0
    PAD_RW_DUMP=$(tr '\0' '\n' < "/proc/$p/cmdline" 2>/dev/null | sed -n 2p)
    PAD_RW_LOG=$(readlink "/proc/$p/fd/1" 2>/dev/null)
    pad_pkill -TERM -x padrewind
    for i in $(seq 40); do
        [ -n "$(pad_pids -x padrewind)" ] || return 0
        sleep 0.1
    done
    pad_pkill -9 -x padrewind
}
pad_rewind_again() {
    [ -n "$PAD_RW_DUMP" ] || return 0
    pad_rewind_start "$PAD_RW_DUMP" "${PAD_RW_LOG:-/dev/null}"
    PAD_RW_DUMP=""
}

# ---- WHAT THE BOOT SELECTOR IS BUILT FROM, THE SAME WAY (item 90) ---------
#
# codeselect is the ARM menu a multi-image card boots into before the game:
# on the machine it is installed in the rootfs by mkmulticard.py, in the
# emulator buildselect.sh cross-compiles it into $ROOT and run_game.sh runs
# it (chroot, no shim) before the game on a PAD_SELECT run. Its sources live
# in codeselect/ with their own Makefile - the build is `make install`, not a
# gcc line here - so the list is RIG-relative paths and carries the Makefile
# and select.sh too: a change to how it is built or hooked is a change to
# what runs, and the digest has to see it. Same rule as the three lists
# above: one list, the copy and the staleness check both read it - and
# buildselect.sh copies ONLY this list into the staging directory, so a
# source the Makefile needs and this list lacks is a build that fails on a
# missing file (tests/test_spike2_codeselect_rig.py checks the two agree).
# images.conf.example is on it because `make install` installs it. art.c
# (PNG/GIF decode + blit) and audio.c / audio_fifo.c / audio_alsa.c (the WAV
# mixer and its two sinks) are item 90's media pass; theme.c/.h, themes.json
# and gen_themes.py are its colour themes (the Makefile generates
# theme_table.h from the JSON at build time - the LIST left them out for a
# day and the staged build died on `No such file` after the digest had
# said the selector was current). input_fast.c is on it because every
# platform's SRCS reads the FAST Neuron now (PAD-342), and the BOF hooks
# and the DP / Spooky launchers (padselect_spk.sh, padselect_proc.sh: PAD-980)
# because the Makefile installs them by name; pbiosw.c (PAD-2374) because it has a rule there.
PAD_SELECT_SRCS="codeselect/codeselect.c codeselect/conf.c codeselect/conf.h codeselect/colour.c codeselect/colour.h codeselect/settings.c codeselect/settings.h codeselect/testpics.c codeselect/testpics.h codeselect/video.c codeselect/video.h codeselect/gstclip.c codeselect/gstclip.h codeselect/overlay.c codeselect/overlay.h codeselect/theme.c codeselect/theme.h codeselect/themes.json codeselect/gen_themes.py codeselect/gfx.c codeselect/gfx.h codeselect/motion.c codeselect/motion.h codeselect/sprite.h codeselect/sprites_gl.h codeselect/egl_stern.c codeselect/egl_stern.h codeselect/input.c codeselect/input.h codeselect/input_hw.c codeselect/input_padsw.c codeselect/input_jjpio.c codeselect/input_fast.c codeselect/input_pipe.c codeselect/egl_x11.c codeselect/stubs_jjp.c codeselect/audio_pulse.c codeselect/jjp_glibc.h codeselect/padselect.sh codeselect/padselect_bof.sh codeselect/padselect_dp.sh codeselect/padselect_spk.sh codeselect/padselect_s3.sh codeselect/padselect_proc.sh codeselect/pad_install_bof.sh codeselect/log.c codeselect/log.h codeselect/art.c codeselect/art.h codeselect/audio.c codeselect/audio.h codeselect/audio_fifo.c codeselect/audio_alsa.c codeselect/codec.c codeselect/codec.h codeselect/nvm.c codeselect/nvm.h codeselect/scores.c codeselect/scores.h codeselect/padmenu.c codeselect/padmenu_proc.py codeselect/pbiosw.c codeselect/Makefile codeselect/select.sh codeselect/materialize.py codeselect/images.conf.example codeselect/third_party/stb_truetype.h codeselect/third_party/stb_image.h"
export PAD_SELECT_SRCS

#: The installed selector, and what it was built from - stamped beside it,
#: in the directory the Makefile's `install` creates.
PAD_SELECT_BIN=$ROOT/usr/local/codeselect/codeselect
PAD_SELECT_STAMP=$ROOT/usr/local/codeselect/codeselect.srcs
export PAD_SELECT_BIN PAD_SELECT_STAMP
pad_select_hash() { pad_src_hash "${1:-$RIG}" $PAD_SELECT_SRCS; }

#: WHAT STOPS THIS ACCOUNT INSTALLING THE MENU PROGRAM, if anything (PAD-140):
#: the directory the install would have to create or write into, printed, and
#: 0 - or nothing, and 1, when the way is clear. The nearest part of the
#: install directory that EXISTS is the one asked, because that is the one
#: `install -d` has to write into.
#:
#: coreutils cannot say this itself. When the mkdir fails for want of
#: permission it stats the directory it did not make and reports the stat:
#:
#:   install: cannot change permissions of '/home/home/spike2root/usr/local/codeselect': No such file or directory
#:
#: which is all a user got from his first multi-boot build (2026-09-12), on a
#: guest filesystem the app's own emulator Start had unpacked as root.
pad_select_blocker() {
    local d=${PAD_SELECT_BIN%/*}
    while [ ! -e "$d" ] && [ ! -L "$d" ]; do
        case "$d" in */*) d=${d%/*} ;; *) return 1 ;; esac
        [ -n "$d" ] || return 1
    done
    [ -d "$d" ] && [ -w "$d" ] && [ -x "$d" ] && return 1
    printf '%s\n' "$d"
}

#: WHERE THE CHOICE LANDS, as the GUEST spells it: /dump is $ROOT/dump
#: self-bound, so the host reads the same file at "$ROOT$PAD_SELECT_CHOICE".
#: One line, '<index>\n', written by codeselect on a confirmed choice and
#: read by run_game.sh to pick the partition to bind. Defined ONCE, here,
#: because the selector is told it on its command line and run_game.sh reads
#: it back - two spellings of that path is how a choice goes unread.
PAD_SELECT_CHOICE=/dump/select.choice
export PAD_SELECT_CHOICE

# ---- IS THE MENU WANTED ON THIS RUN? (item 90, 2026-09-02) ----------------
#
# PAD_SELECT IS A THREE-WAY SWITCH, AND THIS IS THE ONLY PLACE THAT READS IT:
#
#   unset  ->  ASK THE CARD. parts.py --multiboot is the one definition of
#              "this card boots into a menu" (the rootfs holds the selector
#              and its images.conf names two or more images).
#   1      ->  show the menu, whatever the card looks like.
#   0      ->  do not, whatever the card looks like.
#
# WHY THE DEFAULT MOVED. David, 2026-09-02: "i shouldn't have to check off
# 'boot selector' in the emulate tab. if it has multi-boot, i expect to see
# the multi-boot screen." A tickbox that has to be found and ticked is a
# second place where the answer lives, and it was wrong by default on every
# multi-boot card.
#
# THE ANSWER IS A VERDICT IN THE EXIT STATUS (0 = show the menu, 1 = do not)
# AND TWO VARIABLES BESIDE IT:
#
#   PAD_SELECT_WHY   the sentence to print - written HERE, beside the branch
#                    that chose it, because "this card carries a menu" and
#                    "the menu was asked for" are different facts and a caller
#                    that re-worded them from the exit status alone would
#                    eventually claim the first while doing the second.
#   PAD_SELECT_AUTO  1 when THE CARD decided, 0 when a human did.
#
# WHY THE PROVENANCE TRAVELS, AND WHY IT IS NOT A SENTENCE ON STDOUT
# (2026-09-02, the review of the tri-state). Every gate downstream - the
# selector build, the extra mounts, the menu preparation - was written when
# PAD_SELECT meant "somebody asked for a menu", and refusing the run when one
# could not be given was the right answer to that. Now the CARD asks, and the
# SAME refusals would let a card make the emulator refuse to start: a rig with
# no cross compiler, a partition that will not mount, and a card that booted
# yesterday is dead today over a menu nobody wanted. So each gate needs to
# know WHO asked, and it cannot work that out from a resolved 1 - hence
# PAD_SELECT_AUTO, set only in the branches below where the card answered, and
# exported by watch.sh so run_game.sh inherits it.
#
# These are plain variables and not stdout because `SEL=$(pad_select_wanted)`
# runs the function in a SUBSHELL, where anything it learns about provenance
# dies with the subshell. This function is sourced; it can simply say so.
#
# NEVER AUTO-ON WITHOUT A CARD. An extracted title under games/ has nothing
# to choose between, and probing an empty path would be a python3 start for
# nothing; an explicit PAD_SELECT=1 is still honoured there, exactly as it
# was. A card that cannot be read (no debugfs, not a card, exit 2) is a "no"
# with its reason said out loud - the safe direction, since the alternative
# is a menu with nothing on it in front of a game that was asked for.
pad_select_wanted() {
    local card line rc
    card=${1:-}
    PAD_SELECT_AUTO=0
    case "${PAD_SELECT:-}" in
        0|no|off|false|NO|OFF|FALSE)
            PAD_SELECT_WHY="PAD_SELECT=$PAD_SELECT - the menu is switched off for this run"
            return 1 ;;
        "") ;;
        *)
            PAD_SELECT_WHY="PAD_SELECT=$PAD_SELECT - the menu was asked for"
            return 0 ;;
    esac
    if [ -z "$card" ]; then
        PAD_SELECT_WHY="no card image on this run - nothing to choose between"
        return 1
    fi
    line=$(python3 "$RIG/parts.py" --multiboot "$card" 2>/dev/null)
    rc=$?
    case "$line" in
        "multiboot: "*) line=${line#multiboot: } ;;
        *) line="parts.py could not be asked about $card" ;;
    esac
    line=${line#yes - }; line=${line#no - }; line=${line#unknown - }
    # From here on the CARD is the one answering, whichever way it answers.
    PAD_SELECT_AUTO=1
    if [ "$rc" = 0 ]; then
        PAD_SELECT_WHY="this card carries a menu ($line) - showing it; PAD_SELECT=0 skips it"
        return 0
    fi
    PAD_SELECT_WHY="no menu on this card ($line); PAD_SELECT=1 forces one"
    return 1
}

# ---- A US MACHINE ON EUROPEAN POWER (PAD-173) ----------------------------
#
# Is this run a US CPU board on 50 Hz mains - the combination the game answers
# with "THIS MACHINE WILL NOT OPERATE IN THIS COUNTRY"? run_game.sh's
# PAD_MAINS_HZ is the mains, hwshim's PAD_FACTORY_HZ the board; the Emulate
# tab's "50 Hz mains, US machine" sends 50 and 60.
#
# autoattract.sh asks, and the answer is why this exists: the helper presses
# Service Back as soon as the node bus goes quiet, and the game only decides
# the mains question once its frequency sampler is full, ~16 s in. MEASURED
# with PAD_MAINS_HZ=50 PAD_FACTORY_HZ=60 (Sam, PAD-173: "doesn't block code
# execution or prevent the game from starting"):
#
#   godzilla_pro 1.15.0  the press landed at t=12 s, BEFORE the check, and
#                        the game went to attract with credits; the refusal
#                        never reached the glass. Without the press: locked.
#   stranger_things_le   the sampler held 24 samples of 50 Hz at t=16 s
#   1.12.0               (0x7bff8c), the cached identity record said 0 Hz
#                        (= a US board) and the refusal was on the glass.
#
# A LOCKED GAME IGNORES ITS SERVICE BUTTONS (ST, 50 Hz: ten PLUS presses and a
# SELECT did nothing for 90 s; the same presses at 60 Hz walked the menu). On
# this rig the game also opens Guided Setup ~30 s in on every boot, at 60 Hz
# too, and that screen covers the refusal text - but frozen, so the machine
# still does not run. That is the saved machine's own state, not this lock.
#
# An UNSET PAD_FACTORY_HZ counts as US: the board is then whatever the saved
# EEPROM holds, and that is a US board unless an earlier run made it European
# (the rig's seeded identity record carries 0). Guessing wrong there costs a
# run that waits at Tech Alerts for a human, which is the safe way round.
pad_mains_lock() {
    [ "${PAD_MAINS_HZ:-}" = 50 ] && [ "${PAD_FACTORY_HZ:-}" != 50 ]
}

if pad_is_wsl; then IS_WSL=1; else IS_WSL=0; fi

# ---- IS THERE A DISPLAY TO PUT THE GAME WINDOW ON? -----------------------
#
# `[ -n "$DISPLAY" ]` WAS THE WHOLE TEST, AND IT IS NOT THE QUESTION. WSLg sets
# DISPLAY when the distro starts and never takes it back, so the variable says
# only that this WSL was BUILT with a GUI - not that a client can reach the
# server today. A machine where it cannot gets the one failure this rig is
# worst at: the renderer stays headless, and everything else works. The guest
# boots, the LEDs decode, the sound plays and the virtual playfield says
# "emulator up" - with NO PICTURE ANYWHERE and no line anyone would read,
# because padglhost's own explanation goes to ~/padglhost.log and stops there.
# That is a user's report on 2026-08-11, and it is the ffmpeg fault (PAD-49)
# wearing different clothes: a run that succeeds all the way to nothing.
#
# WHERE A LOCAL DISPLAY ACTUALLY IS. `:N` and `unix:N` mean the UNIX socket
# /tmp/.X11-unix/XN, which is what libX11 opens - so its absence is not a hint,
# it is the answer. A DISPLAY with a HOSTNAME in it is TCP to somewhere this
# rig knows nothing about (VcXsrv, X410, a Linux box across the room), and the
# only honest verdict there is silence.
#
# AND THE ONE WAY IT GOES MISSING ON WSL, which is why `masked` is a state of
# its own rather than a kind of "no". WSLg's socket lives in its own tmpfs and
# WSL bind-mounts it into the distro; measured here 2026-08-11:
#
#     $ findmnt /tmp/.X11-unix
#     none[/.X11-unix]  /tmp/.X11-unix  tmpfs  ro,relatime
#     $ stat -c%n /mnt/wslg/.X11-unix/X0 /tmp/.X11-unix/X0
#     /mnt/wslg/.X11-unix/X0
#     /tmp/.X11-unix/X0            <- the SAME socket, in two places
#
# Anything that mounts a fresh /tmp over that bind hides it - systemd's
# tmp.mount is the common one, and this rig already knows systemd-in-WSL is
# ordinary (setupcheck.sh reports it as `wslconf`). Reproduced exactly, with
# the real renderer, in a private mount namespace:
#
#     # unshare -m bash -c 'mount -t tmpfs tmpfs /tmp; padglhost /tmp/ring'
#     [padglhost] PAD_GL_WINDOW=1 but XOpenDisplay failed (DISPLAY=:0);
#                 staying headless
#     # ...and after `mount --bind /mnt/wslg/.X11-unix /tmp/.X11-unix`
#     [padglhost] window opened 1445x827 on DISPLAY=:0
#
# So the socket is still THERE, one directory away, and putting it back is a
# bind mount - which the app's own launch can do, because it runs as root.
#: Overridable so the states above can be tested without a WSL, an X server or
#: a mount: the tests point both at directories under tmp_path.
PAD_X11_DIR=${PAD_X11_DIR:-/tmp/.X11-unix}
PAD_WSLG_X11_DIR=${PAD_WSLG_X11_DIR:-/mnt/wslg/.X11-unix}
export PAD_X11_DIR PAD_WSLG_X11_DIR

# The socket file $DISPLAY names, for a LOCAL display only. Non-zero for a
# hostname (TCP) or an unparseable value, so every caller's "I have nothing to
# say about this machine" branch is the same one.
pad_x_socket() {
    local d=${DISPLAY:-} host num
    [ -n "$d" ] || return 1
    host=${d%%:*}
    num=${d#*:}; num=${num%%.*}
    case $host in ""|unix) ;; *) return 1 ;; esac
    case $num in ''|*[!0-9]*) return 1 ;; esac
    printf '%s/X%s\n' "$PAD_X11_DIR" "$num"
}

# What this machine's display IS, in one word:
#
#   none      DISPLAY is unset. No GUI at all.
#   remote    DISPLAY names a host. Not ours to judge - say nothing.
#   ok        the local socket is there.
#   masked    it is not there, and WSLg's copy of it IS - repairable.
#   nosocket  it is not there and there is nothing to put back.
#   hidden    a PAD_HIDDEN=1 run (watch.sh, PAD-230): DISPLAY is the rig's own
#             Xvfb, which listens on the ABSTRACT socket only (WSLg mounts the
#             socket directory read-only), so there is no file to look for and
#             watch.sh has already seen it come up.
#
# `-e` rather than `-S` deliberately: what matters is whether libX11 finds
# something at that path, a non-socket sitting there is a broken machine by any
# reading, and a test can create a file where it cannot create a socket.
pad_display_state() {
    local sock
    [ "${PAD_HIDDEN:-0}" = 1 ] && { echo hidden; return 0; }
    [ -n "${DISPLAY:-}" ] || { echo none; return 0; }
    sock=$(pad_x_socket) || { echo remote; return 0; }
    [ -e "$sock" ] && { echo ok; return 0; }
    [ -e "$PAD_WSLG_X11_DIR/${sock##*/}" ] && { echo masked; return 0; }
    echo nosocket
}

# ★ A HIDDEN RUN'S DISPLAY NUMBER: rig N's own Xvfb, from THIS distro (PAD-488).
# Prints the number (no colon) and returns 0; the X server is up there already
# when /proc/net/unix lists its abstract socket, and watch.sh starts one when
# not. Returns 1 when every candidate is another distro's.
#
# The WSL distros share ONE network namespace, so another distro's Xvfb on
# :70+N is in /proc/net/unix here too - and a renderer here can connect to it
# and open its window. But each distro has its own SysV IPC namespace, and
# Mesa's software renderer gives the X server every frame as a shared-memory
# segment to attach: from another distro the attach fails ("MESA: error:
# Failed to attach to x11 shm", once a frame) and the frame is dropped. So a
# display whose Xvfb is not a process HERE (pgrep sees this distro's only) is
# passed over for :1070+N, then :2070+N and :3070+N. The first distro to start
# a rig's display keeps :70+N; the other gets its own, and each reuses its own.
# PAD_NET_UNIX points the socket table elsewhere, for the tests.
#
# ★ AND NEVER ONE A STALE JJP SCRIPT CAN KILL (PAD-1826). JJP scripts from before
# PAD-1803, still in other sessions' worktrees, run `pkill -f "Xvfb :1"`, which
# matches "Xvfb :1071 ..." anywhere in a command line. watch.sh now starts the
# screen as "Xvfb -nolisten tcp :N", out of that pattern's reach, but the rig
# reuses its screen run after run, so a :1070+N screen an older run started
# ("Xvfb :1071 ...") is still exposed: it is stopped here so watch.sh starts it
# afresh, or, when it is not ours to stop (root's, and this run is not root),
# passed over for :2070+N. :70+N and :2070+N never matched, so they stay.
pad_any_alive() { local p; for p; do [ -d "/proc/$p" ] && return 0; done; return 1; }
pad_hidden_display() {   # <slot>
    local k n old i
    for k in 0 1 2 3; do
        n=$((70 + $1 + 1000 * k))
        grep -qa "@/tmp/.X11-unix/X$n\$" "${PAD_NET_UNIX:-/proc/net/unix}" 2>/dev/null \
            || { echo "$n"; return 0; }                    # free: start one
        if [ "$k" = 1 ] && old=$(pgrep -xf "Xvfb :$n( .*)?" 2>/dev/null); then
            kill $old 2>/dev/null                 # (/proc, not kill -0: root's says EPERM)
            for i in $(seq 1 50); do pad_any_alive $old || break; sleep 0.1; done
            if ! pad_any_alive $old; then
                rm -f "/tmp/.X$n-lock" 2>/dev/null
                echo "[watch] display :$n was an older run's screen, in reach of" \
                     "old JJP scripts; starting it afresh" >&2
                echo "$n"; return 0
            fi
            echo "[watch] display :$n is an older run's screen, in reach of old" \
                 "JJP scripts, and not ours to restart; trying the next" >&2
            continue
        fi
        pgrep -f "(^|/)Xvfb (-nolisten tcp )?:$n( |\$)" >/dev/null 2>&1 \
            && { echo "$n"; return 0; }                    # this distro's
        echo "[watch] display :$n is another WSL distro's Xvfb (no shared" \
             "memory from here); trying the next" >&2
    done
    return 1
}

# The command that puts a masked socket back, printed for a user who is not
# root and run by us when we are. ONE STRING, so what is advised and what is
# done cannot drift.
pad_display_fix_cmd() {
    printf 'mount --bind %s %s\n' "$PAD_WSLG_X11_DIR" "$PAD_X11_DIR"
}

# WHAT THE RENDERER DID WITH ITS WINDOW, out of the renderer's own log - the
# only place that knows, and a place nothing showed the user until this ticket.
# padglhost prints exactly one of:
#
#     [padglhost] window opened 1445x827 on DISPLAY=:0
#     [padglhost] PAD_GL_WINDOW=1 but XOpenDisplay failed (...); staying headless
#     [padglhost] eglCreateWindowSurface failed 0x...; falling back to headless
#
# A HEADLESS LINE WINS OVER AN "OPENED" ONE, and that ordering is the whole
# reason this is a function rather than a grep. The window is created and
# mapped BEFORE the EGL surface is asked for, so the third case above prints
# BOTH lines, "opened" first - and that run has a window sitting on the desktop
# that can never show a picture. Reading the first match would call it a
# healthy run.
pad_window_line() {
    local log=${1:-} head
    [ -n "$log" ] && [ -r "$log" ] || return 1
    head=$(grep -a -m1 headless "$log" 2>/dev/null)
    if [ -n "$head" ]; then printf '%s\n' "$head"; return 0; fi
    head=$(grep -a -m1 'window opened' "$log" 2>/dev/null)
    [ -n "$head" ] || return 1
    printf '%s\n' "$head"
}

# ★ WAIT FOR THE RENDERER TO GET PAST ITS GRAPHICS DRIVER (PAD-854).
#
#     pad_gl_wait_started HOSTLOG TENTHS ALIVE-CMD [ARGS...]
#
# padglhost creates its ring FIRST, then opens and maps its window, and only
# THEN asks Mesa for an EGL display - so the ring appearing says nothing about
# whether the driver will come up. watch.sh used to wait for the ring and
# 0.3 s more, and called a renderer still alive then "started". On a WSL VM
# whose GPU the host refused (the PAD-497 shape: "Dropped Escape call",
# "failed to create dri2 screen", "eglInitialize failed") d3d12 took a second
# or two to give up, so the renderer died AFTER that check: the software
# retry never ran, the guest was launched beside a dead renderer, and the run
# ended a second later as "THE RENDERER STOPPED ON ITS OWN". A user's Star
# Wars Pro start, twice in a row, 2026-10-29.
#
# "[padglhost] ready" is printed after eglInitialize, the config, the context
# and the screen framebuffer, so it is the line that means the driver is up.
# Returns 0 on that line, 1 the moment ALIVE-CMD says the renderer is gone,
# and 0 after TENTHS tenths of a second with neither - a slow renderer that is
# still alive is the caller's own liveness check to judge, as it always was.
pad_gl_wait_started() {
    local log=${1:-} n=${2:-0} i
    shift 2 || return 0
    for ((i = 0; i < n; i++)); do
        grep -aq '^\[padglhost\] ready' "$log" 2>/dev/null && return 0
        "$@" || return 1
        sleep 0.1
    done
    return 0
}

# ★ WHY THERE IS NO WINDOW (PAD-127). padglhost's two headless lines are two
# different problems, and only one of them is worth a second attempt:
#
#   surface   "eglCreateWindowSurface failed 0x...; falling back to headless"
#             The X window was created and mapped; the GRAPHICS DRIVER would
#             not give a surface for it. Another driver might, so watch.sh
#             retries the whole renderer in software - the same trade PAD-117
#             made for a renderer that DIED on that driver.
#   display   "PAD_GL_WINDOW=1 but XOpenDisplay failed (...); staying headless"
#             There is no X server to put a window on. No renderer of any kind
#             can cure that, so the retry must NOT fire - it would cost a
#             second launch and print a second identical failure.
#             pad_display_state above is the function with something useful to
#             say about this one.
#
# MATCHED ON THE TAIL OF EACH LINE, never on the call that failed: item 44's
# second display prints "display N: eglCreateWindowSurface failed ...; its feed
# decodes but is not presented", and a run that says that still HAS its main
# window. "falling back to headless" and "staying headless" are the main
# window's alone.
#
# Prints nothing and returns 1 when the log holds neither - which is every
# healthy run. The caller asks this only after pad_window_line has already said
# the word headless; one that asks anyway gets no answer rather than a guess.
pad_headless_reason() {
    local log=${1:-}
    [ -n "$log" ] && [ -r "$log" ] || return 1
    if grep -aq 'falling back to headless' "$log" 2>/dev/null; then
        echo surface; return 0
    fi
    if grep -aq 'staying headless' "$log" 2>/dev/null; then
        echo display; return 0
    fi
    return 1
}

# ★ WHY THE RENDERER DIED, out of the renderer's own log (PAD-117).
#
# THE FAULT, reported 2026-09-08 against v0.194.0: a Beatles run on a WSL
# session that had been up 1190 hours ended four lines after the window opened,
# and watch.sh exited - so there was no run at all, no guest, no sound, no
# playfield:
#
#     [padglhost] window opened 1360x768 on DISPLAY=:0
#     libEGL warning: DRI3 error: Could not get DRI3 device
#     Inconsistency detected by ld.so: dl-setup_hash.c: 36: _dl_setup_hash:
#         Assertion (bitmask_nwords & (bitmask_nwords - 1)) == 0 failed!
#     [watch] the renderer died on startup:
#
# WHERE IN THE RENDERER THAT IS: main() opens the window BEFORE it asks for an
# EGL display (padglhost.c, "Open the window FIRST"), so every line after
# "window opened" is Mesa loading a driver. With GALLIUM_DRIVER=d3d12 - which
# watch.sh sets on every run - that means dri/d3d12_dri.so, and then
# libd3d12core.so out of /usr/lib/wsl/lib.
#
# THAT DIRECTORY IS NOT PART OF UBUNTU. Measured here on a live WSL 2: it is an
# overlay mount whose lower layers are /gpu_lib_packaged and /gpu_lib_inbox -
# the GPU libraries WSL injects from the Windows side - and WSL writes
# /etc/ld.so.conf.d/ld.wsl.conf itself so the loader searches it. Windows
# replaces those files on a graphics-driver or WSL update; a VM that is already
# running keeps the layer it started with. "Inconsistency detected by ld.so" is
# the loader refusing a shared object whose .gnu.hash header does not read as a
# hash table, which is the shape a stale layer gives you, and it is an abort
# rather than an error return - so no amount of care inside the renderer can
# catch it.
#
# NOTHING INSIDE LINUX CAN REPAIR IT: only a VM restart re-lays that overlay.
# So the verdict is a WORD, computed here where a test can drive it, and
# watch.sh both says what it means and carries on in software.
#
# THE SECOND ARGUMENT IS pad_gpu_refusal_mark's answer from BEFORE the attempt
# (PAD-497, below). Given, a kernel refusal that arrived since is the verdict
# gpulost; left out, the kernel is not asked.
pad_renderer_verdict() {
    local log=${1:-} mark=${2-}
    [ -n "$log" ] && [ -r "$log" ] || { echo unknown; return 0; }
    # The loader aborts before main() of anything it was asked to load, so its
    # own name is the only reliable marker; the assertion text has changed
    # spelling between glibc releases and the file:line is a glibc source path.
    if grep -aq 'Inconsistency detected by ld\.so' "$log" 2>/dev/null; then
        echo loader; return 0
    fi
    if grep -aqE 'error while loading shared libraries|cannot open shared object file' \
            "$log" 2>/dev/null; then
        echo nolib; return 0
    fi
    # ensurebuild.sh's case: no guest filesystem, so there is no directory to
    # create the ring in. It has its own repair and names the rootfs itself.
    if grep -aq 'open ring:' "$log" 2>/dev/null; then
        echo ring; return 0
    fi
    if [ -n "${2+x}" ] && pad_gpu_refused_since "$mark"; then
        echo gpulost; return 0
    fi
    echo unknown
}

# ★ WSL'S OWN GPU DRIVER SAID NO (PAD-497).
#
# THE FAULT, reported 2026-10-09 by David with a screen recording of the King
# Kong mode: "Emulator video playback is very stuttery here". The renderer had
# drawn every run on the RTX 5090 up to Oct 7; that evening every start died on
#
#     libEGL warning: egl: failed to create dri2 screen
#     eglInitialize failed
#
# and went on in software, and the kernel said why each time:
#
#     misc dxg: dxgk: dxgvmb_send_create_process: create_process failed -75
#
# /dev/dxg is how a WSL process reaches the Windows GPU, and the dxg driver
# asks Windows to register every new GPU process. Windows said no. That
# morning it had reinstalled the NVIDIA driver (System log, UserPnp 20003 for
# nvlddmkm, 09:36) under a VM that had been up 186 hours, and a VM keeps the
# GPU connection it started with (microsoft/WSL#41701 has the same kernel line,
# same card, while the GPU is reset under a running VM). As with the stale
# library above, nothing inside Linux repairs it; a VM restart does.
#
# THE RENDERER'S OWN LOG CANNOT TELL THIS FROM OTHER EGL FAILURES - Mesa prints
# the same two lines for an X server it cannot share memory with - so the
# evidence is the kernel's, and it has to be NEW: a refusal stays in the ring
# buffer for hours and says nothing about this attempt. watch.sh takes the
# mark below before it starts the renderer and the verdict compares.
#
# THE MARK IS "<count>|<last line>": the last line carries the kernel's
# timestamp, so a new refusal changes it even when the ring buffer is full and
# old ones are falling off the far end (WSL's relay floods it - David's held
# only four hours). The count is for a kernel that prints no timestamps.
#
# Root only on Ubuntu, which restricts dmesg: unreadable is an empty mark
# before and after, which is no evidence, never a verdict. PAD_KMSG_FILE
# stands in for the kernel log in the tests.
pad_kmsg() {
    if [ -n "${PAD_KMSG_FILE:-}" ]; then
        cat "$PAD_KMSG_FILE" 2>/dev/null
    else
        dmesg 2>/dev/null
    fi
}

pad_gpu_refusal_mark() {
    local k
    k=$(pad_kmsg | grep -a 'dxgk:.*create_process failed')
    [ -n "$k" ] || { echo "0|"; return 0; }
    printf '%s|%s\n' "$(printf '%s\n' "$k" | wc -l | tr -d ' ')" \
        "$(printf '%s\n' "$k" | tail -1)"
}

# 0 when the kernel has refused a GPU process since <mark> was taken.
pad_gpu_refused_since() {   # <mark>
    local was=${1:-0|} now
    now=$(pad_gpu_refusal_mark)
    [ "${now#*|}" != "" ] || return 1
    [ "${now#*|}" != "${was#*|}" ] && return 0
    [ "${now%%|*}" -gt "${was%%|*}" ] 2>/dev/null
}

# WHAT TO DO ABOUT IT, in the user's words rather than the loader's. Kept
# beside the verdict so the two cannot drift, and printed by the caller - which
# sends it to stderr, like every other diagnosis in watch.sh. One sentence per
# line, because the app's log pane is what reads this.
pad_renderer_advice() {
    case ${1:-unknown} in
        loader)
            echo "[watch]   WHAT THAT LOADER LINE MEANS: one of the graphics"
            echo "[watch]   libraries would not load - the loader judged the"
            echo "[watch]   file itself corrupt. On WSL the GPU libraries are"
            echo "[watch]   not part of Ubuntu: Windows lays them into"
            echo "[watch]   /usr/lib/wsl/lib when the VM starts, and a Windows"
            echo "[watch]   or graphics-driver update swaps them underneath a"
            echo "[watch]   VM that is already running. A session that has"
            echo "[watch]   been up for days is the one that gets caught (its"
            echo "[watch]   age is printed further up this log)."
            echo "[watch]   THE CURE IS A VM RESTART, and nothing in here can"
            echo "[watch]   do it: Stop, then 'Restart WSL...' on the Emulate"
            echo "[watch]   tab - or 'wsl --shutdown' in a Windows terminal -"
            echo "[watch]   and start again." ;;
        nolib)
            echo "[watch]   A LIBRARY THE RENDERER NEEDS IS NOT INSTALLED; the"
            echo "[watch]   line above names it. 'Set up emulator...' on the"
            echo "[watch]   Emulate tab installs the set this rig expects." ;;
        ring)
            echo "[watch]   THE RING COULD NOT BE CREATED, which means the"
            echo "[watch]   guest filesystem is not there rather than anything"
            echo "[watch]   about graphics. Pick a card image and start again"
            echo "[watch]   and it is built for you." ;;
        gpulost)
            echo "[watch]   WSL HAS LOST THE GRAPHICS CARD: its kernel refused"
            echo "[watch]   the renderer just now ('dxgk: ... create_process"
            echo "[watch]   failed' in dmesg). Windows does that to a WSL that"
            echo "[watch]   keeps running while its graphics driver is updated"
            echo "[watch]   or reset; a session that has been up for days is"
            echo "[watch]   the one that gets caught (its age is printed"
            echo "[watch]   further up this log)."
            echo "[watch]   The game is drawn in software until then, and its"
            echo "[watch]   videos stutter."
            echo "[watch]   THE CURE IS A VM RESTART: Stop, then 'Restart"
            echo "[watch]   WSL...' on the Emulate tab - or 'wsl --shutdown' in"
            echo "[watch]   a Windows terminal - and start again. If the"
            echo "[watch]   next run says this too, restart Windows." ;;
    esac
}

# A SCENE FILE THE GAME COULD NOT READ, BY NAME (PAD-159).
#
#   pad_scenefail_report <game log> <override set dir, or ""> <title>
#
# A user's Godzilla run showed the Stern logo and stopped, and the pane ended
# on libstdc++'s own words - "terminate called after throwing an instance of
# 'cereal::Exception' / what(): ... Could not find type id 993416120" - with
# nothing to say which of the title's 194 scene.radium files it was, or whether
# it was one PAD had written into the override set bound over the card. The
# shim now writes a [scenefail] line for every cereal exception: the scene the
# throwing thread was reading and the byte cereal got to (hwshim.c). This says
# the last one, and whether that path is in the override set. Silent when there
# is no such line, so an ordinary exit reads as it always has.
pad_scenefail_report() {
    local log=${1:-} ovr=${2:-} title=${3:-} line path
    [ -n "$log" ] && [ -f "$log" ] || return 0
    line=$(grep -a '^\[scenefail\] ' "$log" 2>/dev/null | tail -1)
    [ -n "$line" ] || return 0
    echo "[watch] the game could not read one of its scene files:"
    printf '%s\n' "$line" | cut -c1-300 | sed 's/^\[scenefail\] /[watch]   /'
    path=$(printf '%s\n' "$line" \
           | sed -n 's/^\[scenefail\] \(\.\/[^ ]*\.radium\) at byte .*/\1/p')
    [ -n "$path" ] || return 0
    if [ -n "$ovr" ] && [ -n "$title" ] && [ -f "$ovr/$title/${path#./}" ]; then
        echo "[watch]   that file is one of YOUR EDITS: PAD rebuilt it from what you replaced"
        echo "[watch]   in that scene. Start again with \"Apply my replaced assets on top\""
        echo "[watch]   unticked - if the game starts, that scene's edit is what it could not"
        echo "[watch]   read."
    else
        echo "[watch]   that file is the card image's own, not one of the edits applied on top."
    fi
}

# Do it. Root only, and only when there is genuinely something to bind: this
# mount ADDS the socket WSL itself put there, so it cannot take anything away,
# but a bind over a directory that already works would still be a change made
# for no reason. Verifies by asking pad_display_state again rather than by
# trusting mount's exit code.
pad_display_repair() {
    local sock
    [ "$(pad_display_state)" = masked ] || return 1
    [ "$(id -u)" = 0 ] || return 1
    sock=$(pad_x_socket) || return 1
    mkdir -p "$PAD_X11_DIR" 2>/dev/null
    mount --bind "$PAD_WSLG_X11_DIR" "$PAD_X11_DIR" 2>/dev/null || return 1
    [ "$(pad_display_state)" = ok ]
}

# WSLENV is how any of this reaches a Windows process, and it is the only way:
# nothing in this environment crosses interop unless it is named there. `/p`
# asks WSL to translate the value from a WSL path to a Windows one, so the
# playfield window receives `\\wsl.localhost\<distro>\...` without either side
# having to know how that string is spelled on this machine.
# PAD_ROOT_WSL IS NOT A DUPLICATE OF PAD_ROOT, and the difference is the whole
# point of it. PAD_ROOT crosses with `/p`, so the Windows child receives
# `\\wsl.localhost\<distro>\...` - correct for a window that opens those files
# itself, and wrong the moment that window calls BACK into WSL to drive a
# switch, because a helper on the Linux side needs the POSIX spelling again.
# Sending the translated form back would have padpath resolve a UNC string as a
# directory. So the same directory crosses twice, in both spellings, and each
# side uses the one it can open.
pad_export_win() {
    PAD_ROOT_WSL=$ROOT
    export PAD_ROOT_WSL
    WSLENV="${WSLENV:+$WSLENV:}PAD_ROOT/p:PAD_TABLES/p:PAD_LOGDIR/p:PAD_WSL_DISTRO:PAD_ROOT_WSL"
    # The slot and the label cross too: the playfield window titles itself
    # with them, keys its saved position by slot, and hands PAD_SLOT back to
    # every helper it runs in WSL so a switch press lands in ITS slot's rings.
    [ -n "${PAD_LABEL+x}" ] || { PAD_LABEL=$(pad_label); export PAD_LABEL; }
    WSLENV="$WSLENV:PAD_SLOT:PAD_LABEL"
    export WSLENV
}

# A rig path as Windows sees it. Used to launch the playfield window, which is
# a Windows process and cannot be handed a POSIX path.
pad_win() {
    wslpath -w "$1"
}

# WHERE `py` KEEPS ITS PYTHONS - the Windows launcher itself, or "".
#
# THE LAUNCHER IS THE AUTHORITY, AND PAD-94 IS WHY. A user was told "no Windows
# Python with sounddevice, run `py -m pip install sounddevice`", ran exactly
# that, pip installed it - and this rig went on saying no. His Python was an
# all-users install in `C:\Program Files\Python313`, which is what the
# python.org installer writes when "Install for all users" is ticked, and the
# glob list below had never looked there. The advice and the check were about
# two different sets of interpreters, so following the advice could not change
# the answer, and there was nothing in the message to say so.
#
# `py -0p` lists the interpreters `py` ITSELF would run, which makes the set we
# check and the set the advice changes the same set by construction, whatever
# layout a machine's installer chose.
#
# PATH FIRST: with interop on, Windows' PATH is appended to this shell's and
# carries the all-users launcher (`C:\Windows\py.exe`). The fixed paths are for
# a distro with `appendWindowsPath=false`, where nothing Windows is on PATH at
# all.
pad_win_py_launcher() {
    local c
    # PAD_WINPY_LAUNCHER is the same kind of override PAD_WINPYTHON already is,
    # one level up: it names the launcher when it is somewhere neither PATH nor
    # the two fixed paths reach - and it is how this search is tested at all,
    # since there is no Windows on the other side of a test runner.
    if [ -n "${PAD_WINPY_LAUNCHER:-}" ] && [ -x "$PAD_WINPY_LAUNCHER" ]; then
        echo "$PAD_WINPY_LAUNCHER"
        return
    fi
    c=$(command -v py.exe 2>/dev/null || true)
    if [ -n "$c" ]; then echo "$c"; return; fi
    for c in /mnt/c/Windows/py.exe \
             /mnt/c/Users/*/AppData/Local/Programs/Python/Launcher/py.exe; do
        if [ -x "$c" ]; then echo "$c"; return; fi
    done
    echo ""
}

# Every Windows Python worth trying, best first, ONE PER LINE.
#
# THE `*` LINE LEADS because that is the interpreter `py -m pip install` puts
# packages into - so the first candidate tried is the one the advice acts on.
# `py -0p` prints `-V:3.13 *        C:\...\python.exe`; the path starts at the
# drive letter and may contain spaces, so it is cut from there to the end of
# the line rather than picked out as a field. A line that is not a path at all
# (an old launcher prints a header first) survives that cut and then fails the
# -x test in pad_win_python_usable, which is where it belongs.
#
# ONE PER LINE AND READ WITH `read -r`, never a `for` over a command
# substitution: `C:\Program Files\...` is a path with a space in it, and word
# splitting would tear in half the very install this exists to find.
# Run a command under a 10 s bound WHERE A BOUND EXISTS. GNU timeout(1) is on
# every WSL/Linux host — the only place the bound matters, because the hang it
# guards (a Windows interop exec whose owning wsl.exe session already exited,
# the 2026-08-31 silent-audio wedge) can only happen there. macOS's BSD
# userland has no timeout(1), and prefixing it unconditionally broke the whole
# Windows-python search on the mac CI runner (v0.175.0 was yanked for exactly
# this) — so fall back to running unbounded where no interop boundary exists.
pad_bounded() {
    if command -v timeout >/dev/null 2>&1; then
        timeout 10 "$@"
    else
        "$@"
    fi
}

pad_win_pythons() {
    local py raw w c
    # PAD'S OWN INTERPRETER LEADS, and on Windows the app always passes it
    # (emulate_tab.rig_cmd puts it here). EVERY PACKAGED WINDOWS INSTALL SHIPS
    # ONE: an embeddable Python with pip at `{app}\python\python.exe`, which
    # WSL runs straight off /mnt/c like any other .exe. PAD-95: the search
    # below hunts only for a Python the USER installed, so a PC with none was
    # told to go and install one - while the interpreter this needs was
    # sitting in the same folder as the program printing the message.
    [ -n "${PAD_WINPYTHON:-}" ] && printf '%s\n' "$PAD_WINPYTHON"
    py=$(pad_win_py_launcher)
    if [ -n "$py" ] && command -v wslpath >/dev/null 2>&1; then
        # STDIN CLOSED, and it matters: a Windows child inherits this
        # shell's stdin across interop and can drain it - which, when the
        # caller is itself a script being fed on stdin, eats the rest of
        # that script. A probe must not consume the input of whatever
        # asked it.
        # BOUNDED: an interop exec whose owning wsl.exe session has exited
        # hangs forever (no Windows process ever starts), and a probe that can
        # hang is a chain that can wedge before its first log line — the
        # 2026-08-31 no-sound report. 10 s is geological for `py -0p`.
        raw=$(pad_bounded "$py" -0p 2>/dev/null </dev/null | tr -d '\r')
        { printf '%s\n' "$raw" | grep '\*'
          printf '%s\n' "$raw" | grep -v '\*'; } \
            | grep -o '[A-Za-z]:\\.*$' \
            | while IFS= read -r w; do wslpath -u "$w" 2>/dev/null; done
    fi
    # THE INTERPRETER WITHOUT THE LAUNCHER IN FRONT OF IT. `py` is an OPTIONAL
    # tick in the Windows installer, so a machine can carry a perfectly good
    # python.exe and answer nothing at all above - which is the second half of
    # PAD-95: the reporter's terminal said `py` wurde nicht als Name eines
    # Cmdlet erkannt, i.e. the program our advice named was not on his PC.
    # PATH carries the Windows one into this shell whenever interop is on, and
    # a Microsoft Store alias arriving this way is a zero-byte stub that
    # pad_win_python_usable already rejects.
    for w in python.exe python3.exe; do
        c=$(command -v "$w" 2>/dev/null || true)
        [ -n "$c" ] && printf '%s\n' "$c"
    done
    # THE OLD FIXED LIST STAYS, as the fallback: the launcher can be left out
    # at install time, and a distro that cannot see it can still see the
    # directories. Widened by the two `Program Files` ones - the layout that
    # started all this - and the quoting is what keeps that space from
    # splitting the pattern before the glob ever runs.
    printf '%s\n' /mnt/c/Python3*/python.exe \
        "/mnt/c/Program Files"/Python3*/python.exe \
        "/mnt/c/Program Files (x86)"/Python3*/python.exe \
        /mnt/c/Users/*/AppData/Local/Programs/Python/Python3*/python.exe
}

# Is this candidate something this shell can actually RUN?
#
# -s AS WELL AS -x: a Microsoft Store install leaves a ZERO-BYTE app-execution
# alias in `WindowsApps`, which is executable to every test /mnt/c can make and
# is not a program from here. An unmatched glob arrives as its own pattern and
# fails the same way.
pad_win_python_usable() {
    [ -n "${1:-}" ] && [ -x "$1" ] && [ -s "$1" ]
}

# A WINDOWS Python that can actually open a sound device, or "".
#
# BOTH HALVES MATTER: an interpreter without sounddevice is no use, and finding
# that out at startup is what turns a silent downgrade into an actionable
# message. playaudio.sh routes WSL audio through it because the WSLg hop is
# measurably damaged (+16 dB of error against -14.8 dB for this path; the
# measurement is in playaudio.sh's own header).
#
# IT LIVES HERE, NOT IN playaudio.sh, BECAUSE TWO PLACES NOW ASK. setupcheck.sh
# reports it so the Emulate tab can say the sound will be poor BEFORE a run
# rather than in one line of a log during one, and this rig's standing rule is
# that two scripts defining one fact eventually disagree - alive.sh and
# killgame.sh did, about what a running rig even is.
#
# AND IT NEEDS INTEROP, which is worth knowing when reading its answer: every
# candidate is a Windows .exe, so a distro that cannot start Windows programs
# answers "" here however many Pythons are installed. setupcheck.sh reports
# interop separately for exactly that reason - otherwise the advice that
# follows ("install sounddevice") is addressed to the wrong fault.
pad_win_python() {
    pad_win_pythons | while IFS= read -r c; do
        # bounded: see pad_win_pythons — a dead-interop exec hangs forever,
        # and this probe is the exact line the 2026-08-31 silent-audio wedge
        # stood on for 151 s. A healthy import answers in well under 10 s.
        if pad_win_python_usable "$c" \
           && pad_bounded "$c" -c "import sounddevice" >/dev/null 2>&1 </dev/null
        then
            echo "$c"
            break
        fi
    done
}

# The first Windows Python AT ALL, sounddevice or not, or "".
#
# THE MESSAGE NEEDS THE DIFFERENCE, which is the other half of PAD-94. "No
# Windows Python with sounddevice" is two faults in one sentence - a PC with no
# Python on it, and a PC with a Python that is missing one package - and they
# call for different actions. setupcheck.sh reports this as `winpy`, so the
# Emulate tab can name the interpreter it found instead of leaving a user to
# work out which of the two he is looking at.
pad_win_python_any() {
    pad_win_pythons | while IFS= read -r c; do
        if pad_win_python_usable "$c"; then
            echo "$c"
            break
        fi
    done
}

# ---- AND THE ONE THAT HAS TO DRAW THE PLAYFIELD WINDOW --------------------
#
# A DIFFERENT QUESTION FROM THE SOUND ONE, ASKED THE SAME WAY. The window is a
# Windows process (this WSL has no Tk at all), it is drawn with tkinter AND
# Pillow, and until PAD-99 nothing chose it: watch.sh ran whatever `pythonw.exe`
# PATH happened to hand it.
#
# WHAT THAT COST. dragonrr's PC had a python.org 3.13 on PATH, so `pythonw.exe`
# was HIS interpreter - tkinter yes, Pillow no - and playfield.py died on its
# first artwork import. He got the game window, the sound and the switches, and
# no playfield, with the fix sitting on the same disk: PAD's own bundled Python
# has both (it is what the app draws ITSELF with), it is already handed to this
# rig as PAD_WINPYTHON, and running playfield.py with it by hand opened the
# window first try. The rig simply never asked for it.
#
# So this asks the same list the sound path asks (pad_win_pythons - ours
# leads), and asks each candidate the question that actually matters: can you
# import what the window is drawn with. PATH is still in that list; it is no
# longer the whole of it.

# The GUI-subsystem twin of a Windows python.exe, when one sits beside it.
#
# WHY THE TWIN AT ALL: pythonw.exe is what keeps a black console window from
# sitting beside the playfield for the whole run, and it is also what stops
# `cmd /c start` hanging on the interop pipe (watch.sh's launch block has the
# post-mortem). But pythonw.exe cannot be PROBED - a GUI-subsystem binary
# writes its traceback nowhere - so every question above is asked of the
# console spelling and only the ANSWER is translated here.
#
# Unchanged when there is no twin (an embeddable layout always has one; a
# python3.exe alias may not), so the caller still gets something to run.
pad_win_pythonw() {
    local d
    case "${1:-}" in
        */python.exe|*/python3.exe) ;;
        *) printf '%s\n' "${1:-}"; return ;;
    esac
    d=${1%/*}
    if pad_win_python_usable "$d/pythonw.exe"; then
        printf '%s\n' "$d/pythonw.exe"
    else
        printf '%s\n' "$1"
    fi
}

# The Windows Python the playfield window is best drawn with, or "".
#
# THE WINDOW IS A WEB PAGE since the app's cut-over from Tk (2026-09-23):
# playfield.py serves it and pfweb.py shows it. pywebview is what makes it a
# NATIVE window (Edge WebView2), and Pillow composes the villain vision's
# frames - PAD's own bundled Python carries both, because the app's own window
# is drawn with them. A Python with neither still WORKS (pfweb falls back to an
# Edge app window, and the villain vision to its stills), which is why this is
# a preference and pad_win_pf_python_any() below is the fallback. PAD-99's
# lesson stands: ask for what the window really uses, not a proxy for it.
pad_win_pf_python() {
    pad_win_pythons | while IFS= read -r c; do
        # bounded and with stdin closed, for the reasons pad_win_python gives:
        # a dead-interop exec hangs forever, and a Windows child will drain the
        # stdin of whatever asked it.
        if pad_win_python_usable "$c" \
           && pad_bounded "$c" -c "import webview, PIL.Image" \
                >/dev/null 2>&1 </dev/null
        then
            pad_win_pythonw "$c"
            break
        fi
    done
}

# The first Windows Python AT ALL, in the spelling the playfield wants.
#
# THE FALLBACK, AND IT IS NOT DECORATION. If no candidate has pywebview and
# Pillow, the window still gets launched with the best one there is - and the
# web window needs nothing else: pfweb.py opens it as an Edge app window, and a
# launch that does fail leaves a traceback in the playfield log, which watch.sh
# prints. Refusing to launch would replace a working window (or a diagnosable
# failure) with a silent one, which is the state PAD-99 was reported from.
#
# "CAN BE RUN", NOT "IS A FILE", and that distinction is the whole difference
# between this and pad_win_python_any. -x and -s say the .exe is THERE; on a
# distro with interop switched off, every Windows binary under /mnt/c is there
# and none of them can be executed. watch.sh has a branch for that machine - it
# asks PAD to open the window, because the app is already on the Windows side -
# and handing it a path it cannot exec would swap that working answer for a
# launch that fails into a log. So ask each candidate to run the emptiest
# program there is, and believe the ones that answer.
pad_win_pf_python_any() {
    pad_win_pythons | while IFS= read -r c; do
        if pad_win_python_usable "$c" \
           && pad_bounded "$c" -c "" >/dev/null 2>&1 </dev/null
        then
            pad_win_pythonw "$c"
            break
        fi
    done
}

# WHAT TO DO ABOUT A MISSING sounddevice, in the words that fit THIS machine.
# One or more lines on stdout; the caller prefixes them.
#
# NEVER `py`, AND THAT IS PAD-95 ITSELF. The launcher is an optional tick in
# the Windows installer and the reporter did not have it, so the single line
# this rig and the Emulate tab both printed answered
#
#     "py" wurde nicht als Name eines Cmdlet ... erkannt
#
# and carried nothing to say what to do instead. Say the thing that is true
# HERE: which interpreter, or that PAD's own installer is the whole answer.
#
# A FULL PATH IS NOT A COMMAND IN POWERSHELL, which is the same trap one layer
# down from PAD-94's backticks: a quoted path as the first word of a
# PowerShell line is a STRING - printed, not run - and the paths that need the
# quotes are exactly the `C:\Program Files` ones. `cd` there and run
# `.\python.exe`: two lines that mean the same thing in both of Windows'
# shells.
pad_sounddevice_hint() {
    local py w d
    # Every candidate is a Windows .exe: with none startable, nothing is known
    # about sounddevice and installing it repairs nothing (PAD-2636).
    if ! pad_interop_on; then
        echo "Close the emulator and run this in a Windows terminal:"
        echo "wsl --update"
        return
    fi
    py=$(pad_win_python_any)
    if [ -n "$py" ] && [ -n "${PAD_WINPYTHON:-}" ] \
       && [ "$py" = "$PAD_WINPYTHON" ]
    then
        echo "PAD ships its own Python and that is the one to put it in."
        echo "In PAD: gear menu -> Install / repair prerequisites...,"
        echo "and tick Stern Pinball. Nothing to type."
        return
    fi
    if [ -n "$py" ]; then
        w=$(pad_win "$py" 2>/dev/null) || w=""
        if [ -n "$w" ]; then
            d=${w%\\*}
            echo "in a Windows terminal, once:"
            echo "cd \"$d\""
            echo ".\\${w##*\\} -m pip install --user sounddevice"
            return
        fi
    fi
    echo "this PC has no Windows Python. Install one from python.org"
    echo "(tick \"Add python.exe to PATH\"), then in a Windows terminal:"
    echo "python -m pip install --user sounddevice"
}

# Why no Windows Python answered, as one phrase for the run's log.
pad_no_winpython_why() {
    if pad_interop_on; then
        echo "no Windows Python with sounddevice"
    else
        echo "this WSL cannot start Windows programs"
    fi
}

# ---- AND STOPPING THAT PLAYER ---------------------------------------------
#
# The sound player is a native Windows process reached through interop, so a
# pkill in here reaches only its WSL-side stub, and killing the stub leaves the
# Windows process running: the same asymmetry the playfield has (watch.sh's
# teardown, measured 2026-08-05). So this asks Windows. It matches on the
# SCRIPT and on THIS SLOT'S PORT, never on the image name: killing every
# python.exe would take out whatever else the user runs, and another rig's
# player is on another port. `Name -like 'py*'` keeps the query from matching
# the powershell.exe running it, whose own command line carries both strings
# (observed killing the invoking WSL session outright). Bounded, because it is
# an interop exec (see pad_bounded), at 30 s rather than 10 because a busy
# PC's PowerShell can take several seconds just to start. playaudio.sh's EXIT
# trap and watch.sh's teardown both call it (PAD-510).
pad_win_stop_player() {           # [port]
    local port=${1:-${PAD_AUDIO_PORT:-45997}} t=
    command -v timeout >/dev/null 2>&1 && t="timeout 30"
    $t /mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe -NoProfile \
        -Command "Get-CimInstance Win32_Process |
                  Where-Object { \$_.Name -like 'py*' -and
                                 \$_.CommandLine -like '*padplay.py*' -and
                                 \$_.CommandLine -like '* $port *' } |
                  ForEach-Object { Stop-Process -Id \$_.ProcessId -Force }" \
        >/dev/null 2>&1 || true
}

# pad_spike3_refuse CARD TAG - succeeds (after saying why, on stderr, as
# "[TAG] ...") when CARD is a Stern Spike 3 card, which this Spike 2 rig cannot
# run: its data partitions are LUKS2-encrypted (the Spike 3 rig decrypts them
# with the user's OTP key). Reads only the MBR and a few sectors, so callers ask
# it BEFORE anything is built or copied from the card. PAD-2186: watch.sh asked
# only after ensurebuild.sh had already tried to build the guest from the card,
# so a Mac's first run died in debugfs ("Could not open card.raw?offset=...:
# No such file or directory") and the plain refusal never showed. A missing
# python3 or parts.py answers "not one", and the later guards still stand.
pad_spike3_refuse() {
    command -v python3 >/dev/null 2>&1 || return 1
    _s3=$(python3 "$RIG/parts.py" --spike3 "$1" 2>/dev/null) || return 1
    [ "${_s3#spike3: yes}" != "$_s3" ] || return 1
    echo "[$2] $(basename "$1") is a Stern Spike 3 card (${_s3#spike3: yes - })." >&2
    echo "[$2] This emulator runs Spike 2 games only, so it cannot start it." >&2
    return 0
}
