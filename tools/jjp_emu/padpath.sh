#!/bin/bash
# The ONE place that knows where things live.  Every other script in this rig
# sources this and never hard-codes a path - the Spike 2 rig's hardest-won rule
# is "never let two scripts define the same fact" (the old task queue).
#
# Override any of these from the environment before sourcing.

# --- path helpers ----------------------------------------------------------

# A Windows path from the GUI's file dialog -> a WSL path.  Doing this HERE
# means every script accepts either spelling and none of them has its own idea
# of the conversion.
jjp_norm_path() {
    case "$1" in
        [A-Za-z]:*)
            printf '/mnt/%s%s\n' \
                "$(printf '%s' "${1%%:*}" | tr 'A-Z' 'a-z')" \
                "$(printf '%s' "${1#*:}" | tr '\\' '/')" ;;
        *) printf '%s\n' "$1" ;;
    esac
}

# An ISO path -> the slug its restored filesystem is cached under.
jjp_slug() {
    basename "$(jjp_norm_path "$1")" \
        | sed 's/\.[Ii][Ss][Oo]$//' \
        | tr -c 'A-Za-z0-9._-' '_' \
        | sed 's/_*$//'
}

# --- where the image lives -------------------------------------------------
#
# KEYED ON THE ISO, not a fixed directory.  It used to be a literal
# /var/tmp/jjp_wonka, which meant a second title mounted nothing: mount.sh saw
# that path already mounted and returned "already mounted" no matter which ISO
# had been asked for, so the GUI's picker appeared to do nothing at all.
#
# Each ISO therefore gets its own restore, and they coexist - switching back to
# a title you have already run is instant rather than another multi-GB restore.
#
# Scripts that are NOT given an ISO (status.sh, run_game.sh, a poll from the
# GUI) read the pointer mount.sh leaves behind, so they follow whatever was
# mounted last without having to be told again.
: "${JJP_CURRENT:=/var/tmp/jjp_current}"
: "${JJP_ISO:=}"
if [ -n "$JJP_ISO" ]; then
    : "${JJP_BASE:=/var/tmp/jjp_$(jjp_slug "$JJP_ISO")}"
elif [ -r "$JJP_CURRENT" ]; then
    : "${JJP_BASE:=$(cat "$JJP_CURRENT")}"
else
    : "${JJP_BASE:=/var/tmp/jjp_image}"
fi
: "${JJP_ROOT:=$JJP_BASE/root}"        # sda3 = the Ubuntu root + /jjpe
: "${JJP_BOOTP:=$JJP_BASE/boot}"       # sda2 = kernel/initrd
: "${JJP_PERM:=$JJP_BASE/perm}"        # sda4 = persistent (scores/video)

# Root B of a MULTI-BOOT install ISO (items 116/117): image 1's own root, restored
# from the ISO's sda5 pieces.  Mounted read-only like the others; jail.sh puts a
# tmpfs of its own over it at JJP_MULTI_B inside the jail, because root B is rw on
# the machine and the hook chowns and links inside it.
: "${JJP_ROOTB_RAW:=$JJP_BASE/sda5.raw}"
: "${JJP_ROOTB:=$JJP_BASE/rootb}"
: "${JJP_OVLB:=/var/tmp/jjp_ovlb}"
: "${JJP_MULTI_B:=/jjpe/multi/b}"     # padselect.sh's MULTI: it looks here before /dev/disk/by-uuid
# The menu switch, the same three-way as the Spike 2 rig's PAD_SELECT: unset =
# ask the image (the hook runs when root A carries it), 1 = insist on it, 0 = skip.
: "${JJP_SELECT:=}"

# The writable jail the game actually runs in.  overlayfs: the image is the
# read-only lower, a tmpfs is the upper, so a run can NEVER modify the image.
: "${JJP_JAIL:=/var/tmp/jjp_run}"
: "${JJP_OVL:=/var/tmp/jjp_ovl}"
: "${JJP_OVL_SIZE:=3G}"

# Title.  setenv.sh inside the image is authoritative and jjp_title() asks it;
# this is only the fallback for when nothing is mounted yet.
: "${JJP_GAME:=Wonka}"
: "${JJPEDIR:=/jjpe/gen1}"

# The mounted image's own title, asked of the image rather than assumed.  This
# is what makes the rig title-agnostic: nothing downstream should contain the
# word "Wonka".
jjp_title() {
    local d
    for d in "$JJP_ROOT$JJPEDIR"/*/; do
        [ -x "$d/game" ] && basename "$d" && return 0
    done
    printf '%s\n' "$JJP_GAME"
}

# The mechanism boards (LilyPad, stepper, second topper) the mounted title's
# game expects, as jjpcuse.sh node names (PAD-1954).  A real machine finds its
# LilyPads on USB and the number it wants is compiled into the encrypted game,
# so nothing in the image says it: this list is learned per title, one run at a
# time.  A title missing a board it expects puts HARDWARE ERROR on the screen
# (Godfather: "Lamp Board #1, Communication Failure"); a title not listed gets
# none, as before.  JJP_MECH_NODES, when set (even empty), overrides this.
jjp_mech_nodes() {
    case "$(jjp_title)" in
        # Ten LilyPad lamp boards, "Lamp Board #1".."#A" (2026-12-07, 02.03).
        Godfather) echo "jjplp100 jjplp101 jjplp102 jjplp103 jjplp104 jjplp105 jjplp106 jjplp107 jjplp108 jjplp109" ;;
    esac
}

# The mounted image's game version (PAD-1817): the ISO's version_info.txt
# "Version:" line, as mkjjpmodes.py writes it into a mode card's build.json
# (e.g. 03.03).  Empty when the ISO is not mounted.
jjp_version() {
    sed -n 's/^Version:[[:space:]]*//p' "$JJP_BASE/iso/version_info.txt" 2>/dev/null         | head -1 | tr -cd 'A-Za-z0-9._-'
}

# Does the mounted root A carry the boot menu - is this a multi-boot install ISO?
jjp_multiboot() {
    [ -x "$JJP_ROOT$JJPEDIR/scripts/padselect.sh" ] && [ -r "$JJP_ROOT$JJPEDIR/padselect/images.conf" ]
}

# How many selectors are RUNNING.  The menu is a live rig too: a run sits in it
# for up to the conf's timeout before a single game process exists.
jjp_select_count() {
    jjp_rig_pids jjpselect | wc -l
}

# How many game processes are actually RUNNING.
#
# NOT `pgrep -x game`: that counts zombies, and a JJP game leaves them behind.
# Its process group is reparented to WSL's /init relay when the launching
# session exits, and that relay does not wait() on them - so a stopped game
# shows up as three defunct `game` entries that no signal can clear (they are
# already dead) and that init reaps only on its own schedule.  Counting them as
# live made killgame.sh refuse to report clean over three corpses, forever.
# A zombie is a dead process; the rig must not treat it as a running one.
# Is the Sentinel key enumerated inside WSL at all?
#
# The distinction matters because H0007 does NOT mean "wrong key": it means the
# game could not open one.  With the key absent, the fix is the passthrough;
# with it present, the fix is the licence plumbing (see run_game.sh).  Defined
# here so the scripts that ask cannot disagree about the answer.
key_visible() {
    local d
    for d in /sys/bus/usb/devices/*; do
        [ -f "$d/idVendor" ] || continue
        [ "$(cat "$d/idVendor" 2>/dev/null)" = "${JJP_HASP_VIDPID%%:*}" ] && return 0
    done
    return 1
}

# The live processes named $1 that belong to THIS rig: their root is the JJP
# jail.  A Spike 2 game is ALSO called `game` (rig slots run several at once,
# rooted under ~/padslots/N/root), and a bare `pkill -x game` here SIGKILLed
# them - status.sh counted a Turtles run as a JJP game (PAD-1335).
jjp_rig_pids() {
    local p st pg root lead
    lead=$(cat "${JJP_PID_FILE:-/var/tmp/jjp_game.pid}" 2>/dev/null)
    for p in $(pgrep -x "$1" 2>/dev/null); do
        read -r st pg <<EOF
$(awk '{print $3, $5}' "${JJP_PROC:-/proc}/$p/stat" 2>/dev/null)
EOF
        [ -n "$st" ] && [ "$st" != "Z" ] || continue
        root=$(readlink "${JJP_PROC:-/proc}/$p/root" 2>/dev/null)
        if [ -n "$root" ]; then
            [ "$root" = "$JJP_JAIL" ] && echo "$p"
        # PAD-1956: the game runs as root, and only root may read its root
        # link.  The app's status poll runs as the desktop user, so it counted
        # 0 and showed "Stopped" over a running game.  Anyone may read the
        # process group: a game in the recorded run's group is ours.
        elif [ -n "$lead" ] && [ "$pg" = "$lead" ]; then
            echo "$p"
        fi
    done
}

jjp_game_count() {
    jjp_rig_pids game | awk 'END { print NR }'    # BSD wc -l pads the number
}

# Logs, on the WSL side (outside the jail) so a wedged run is still readable.
: "${JJP_LOG_DIR:=/var/tmp}"
: "${JJP_GAME_LOG:=$JJP_LOG_DIR/jjp_game.log}"
: "${JJP_PID_FILE:=$JJP_LOG_DIR/jjp_game.pid}"

# The rig board (PAD-296): tools/rigboard.sh, shared by every emulator, posts
# this rig's runs where the triage dashboard and the app can see them.
if [ -f "$(dirname "${BASH_SOURCE[0]}")/../rigboard.sh" ]; then
    . "$(dirname "${BASH_SOURCE[0]}")/../rigboard.sh"
else
    rigboard_post() { :; }; rigboard_clear() { :; }; rigboard_audio() { echo "${2:-0}"; }
    rigboard_visible() { echo "${PAD_VISIBLE:-1}"; }
fi

# Sentinel LDK (the purple dongle).  0529:0001 is the HASP HL key.
: "${JJP_HASP_VIDPID:=0529:0001}"
: "${JJP_AKSUSBD:=/usr/sbin/aksusbd_x86_64}"
: "${JJP_HASPLMD:=/usr/sbin/hasplmd_x86_64}"

# WSLg.  These are what makes a Linux game draw and speak on a Windows desktop.
: "${JJP_DISPLAY:=:0}"
: "${JJP_PULSE:=unix:/mnt/wslg/PulseServer}"
: "${JJP_PULSE_COOKIE:=/home/david/.config/pulse/cookie}"

# --- the rig lock (PAD-1814) -----------------------------------------------
#
# ONE JJP rig, and before this no lock: two tickets' runs in the one jail
# swapped each other's mode library mid-game and pressed switches in each
# other's games. jjplock.sh holds the lease; jjp_rig_use is what every script
# that changes the rig says first (Spike 2's pad_slot_use, the same rules).

#: The git branch of the checkout this rig runs from, read off the files (git
#: in WSL cannot follow a Windows worktree's .git pointer).
jjp_branch() {
    local top g head
    top=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." 2>/dev/null && pwd) || return 0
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

#: WHO IS ASKING: PAD_LABEL, else PAD_TICKET (the app's own "PAD" label names
#: nobody), else a ticket checkout's branch. Empty for David's own runs from
#: main and for an installed app - those take no lock, as before.
jjp_own_label() {
    local l=${PAD_LABEL:-}
    case "$l" in ""|PAD) l=${PAD_TICKET:-} ;; esac
    if [ -z "$l" ]; then
        l=$(jjp_branch)
        case "$l" in main|master) l= ;; ticket/*) l=${l#ticket/} ;; esac
    fi
    printf '%s' "$l" | tr -cd 'A-Za-z0-9 ._/:#+-' | cut -c1-40
}

#: "I am using the JJP rig now" [what...]: renews our lease, takes a free or
#: lapsed rig, and FAILS when it is someone else's and in use - the caller
#: stops. Skipped with nobody to name, with PAD_NO_CLAIM=1, under pytest
#: without a board of its own, and in a child of a script that already said it.
#: It also exports the label it used as PAD_LABEL, so the run record names the
#: same holder as the lock and its own killgame.sh is never refused.
jjp_rig_use() {
    local me
    [ -n "${PAD_NO_CLAIM:-}" ] && return 0
    [ -n "${JJP_RIG_USED:-}" ] && return 0
    [ -n "${PYTEST_CURRENT_TEST:-}" ] && [ -z "${PAD_BOARD:-}" ] && return 0
    me=$(jjp_own_label)
    [ -n "$me" ] || return 0
    bash "$(dirname "${BASH_SOURCE[0]}")/jjplock.sh" use "$me" "$@" < /dev/null || return 1
    PAD_LABEL=$me JJP_RIG_USED=1
    export PAD_LABEL JJP_RIG_USED
}
