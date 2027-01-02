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

# --- rig slots (PAD-2071) ---------------------------------------------------
#
# PAD_SLOT=N (N >= 1) runs a JJP game on rig N, beside rig 0 (the one rig there
# was before, PAD_SLOT empty or 0, whose every path below is unchanged) and the
# other slots: its own jail, logs, run record, lock, switch block, boards and
# display, so two DIFFERENT titles run at once without touching each other.
# The image caches (/var/tmp/jjp_<slug>) and the licence daemons are shared:
# one restore per ISO, one daemon pair for every key attached.
#
# THE DISPLAY.  The game shows hardware error H0027 on any display but :0 or
# :1 (PAD-1318), so every rig's game must see DISPLAY=:1.  A slot's X server
# runs on :1N1 (:111 for rig 1, :121 for rig 2) and pad_xslot.so, preloaded in
# the slot's jail, turns the game's connect to display 1 into a connect to that
# server: the game still reads ":1".  The game runs in the slot's network
# namespace, beside its own licence daemons (see jjp_lm_ns below), where the
# abstract X sockets can't be reached, so that connect goes to a socket file
# that socat carries to the server (run_game.sh).
#
# THE BOARDS.  A slot's CUSE boards are /dev/pad<N>jjpio100 and so on; the
# slot's game runs with a private /dev (jjpslotdev.sh) where they are
# /dev/jjpio100 again, and where rig 0's and the other slots' boards are not.
#
# ONE KEY PER TITLE.  A Sentinel key opens one title, and the game holds it
# while it runs: two rigs run Godfather and Wonka side by side, never two
# Godfathers.  jjplock.sh refuses a title another rig has (watch.sh asks).
JJP_SLOT=$(printf '%s' "${PAD_SLOT:-}" | tr -cd 0-9)
JJP_SLOT=$((10#${JJP_SLOT:-0}))
: "${JJP_SLOTS:=3}"                     # rigs 0 .. JJP_SLOTS-1
export JJP_SLOT                         # tags every process a slot starts (jjp_slot_pgrep)
if [ "$JJP_SLOT" -gt 0 ]; then
    : "${JJP_SLOT_DIR:=/var/tmp/jjp_slot$JJP_SLOT}"
    : "${JJP_CURRENT:=$JJP_SLOT_DIR/current}"
    : "${JJP_JAIL:=$JJP_SLOT_DIR/run}"
    : "${JJP_OVL:=$JJP_SLOT_DIR/ovl}"
    : "${JJP_OVLB:=$JJP_SLOT_DIR/ovlb}"
    : "${JJP_LOG_DIR:=$JJP_SLOT_DIR}"
    : "${JJP_NESTED:=:$((100 + 10 * JJP_SLOT + 1))}"
    : "${JJP_DISPLAY:=$JJP_NESTED}"
    : "${JJP_UI_DISPLAY:=:0}"
    : "${JJP_SHM_NAME:=/jjp_switches_$JJP_SLOT}"
    : "${JJP_DEV_PREFIX:=pad$JJP_SLOT}"
    : "${JJP_CUSE_BIN:=$JJP_SLOT_DIR/jjpcuse}"
    : "${JJP_SHIM_SO:=$JJP_SLOT_DIR/jjphwshim.so}"
    : "${JJP_DEVICES_JSON:=$JJP_SLOT_DIR/jjp_devices.json}"
    : "${JJP_DEVICES_DIR:=$JJP_SLOT_DIR/jjp_dump}"
    : "${JJP_CABINET_JSON:=$JJP_SLOT_DIR/jjp_devices_cabinet.json}"
    : "${JJP_MATRIX_MODE_FILE:=$JJP_SLOT_DIR/jjp_matrix_mode}"
    : "${JJP_PERM_SAVE:=$JJP_SLOT_DIR/jjp_perm_before_replay.tar}"
    : "${JJP_BALL_PLAN:=$JJP_SLOT_DIR/jjp_balls.json}"
    mkdir -p "$JJP_SLOT_DIR" 2>/dev/null
    export JJP_SLOT_DIR JJP_CURRENT JJP_JAIL JJP_OVL JJP_OVLB JJP_LOG_DIR JJP_NESTED \
        JJP_DISPLAY JJP_UI_DISPLAY JJP_SHM_NAME JJP_DEV_PREFIX JJP_CUSE_BIN JJP_SHIM_SO \
        JJP_DEVICES_JSON JJP_DEVICES_DIR JJP_CABINET_JSON JJP_MATRIX_MODE_FILE JJP_PERM_SAVE \
        JJP_BALL_PLAN
fi
: "${JJP_DEV_PREFIX:=}"

#: The jail of rig <n> (the default paths; rig 0's may be moved by JJP_JAIL).
jjp_slot_jail() {
    if [ "$1" = "$JJP_SLOT" ]; then echo "${JJP_JAIL:-/var/tmp/jjp_run}"
    elif [ "$1" = 0 ]; then echo /var/tmp/jjp_run
    else echo "/var/tmp/jjp_slot$1/run"; fi
}

#: Which rig a live process belongs to: the JJP_SLOT it was started with (0 when
#: none - rig 0's, and anything started before slots).
jjp_proc_slot() {
    local s
    s=$(tr '\0' '\n' < "${JJP_PROC:-/proc}/$1/environ" 2>/dev/null | sed -n 's/^JJP_SLOT=//p' | head -1)
    echo "${s:-0}"
}

#: `pgrep -f <pattern>`, only this rig's processes (never the caller itself).
#: Every rig runs the same tools (jjpsw.py, jjpvol.py ...), so a bare pkill of
#: one would stop all of them.
jjp_slot_pgrep() {
    local p
    for p in $(pgrep -f "$1" 2>/dev/null); do
        [ "$p" = "$$" ] && continue
        [ "$(jjp_proc_slot "$p")" = "$JJP_SLOT" ] && echo "$p"
    done
}
jjp_slot_pkill() {                     # [-SIG] <pattern>
    local sig=-TERM p
    case "$1" in -*) sig=$1; shift ;; esac
    p=$(jjp_slot_pgrep "$1")
    [ -n "$p" ] && kill "$sig" $p 2>/dev/null
    return 0
}

#: Live game or menu processes of the OTHER rigs: their root is another rig's
#: jail.  The licence daemons are shared, so they are never restarted under one.
jjp_other_games() {
    local p st root
    for p in $(pgrep -x game 2>/dev/null) $(pgrep -x jjpselect 2>/dev/null); do
        st=$(awk '{print $3}' "/proc/$p/stat" 2>/dev/null)
        [ -n "$st" ] && [ "$st" != Z ] || continue
        root=$(readlink "/proc/$p/root" 2>/dev/null) || continue
        [ "$root" = "$JJP_JAIL" ] && continue
        case "$root" in /var/tmp/jjp_run|/var/tmp/jjp_slot*/run) echo "$p" ;; esac
    done
}

#: Does another rig's jail stand on image <base> (an overlay over <base>/root)?
#: Then this rig must not unmount or restore it.
jjp_image_used_elsewhere() {
    findmnt -rn -t overlay -o TARGET,OPTIONS 2>/dev/null | while read -r tgt opts; do
        [ "$tgt" = "$JJP_JAIL" ] && continue
        # with a project's changes over it the image is the last of two (PAD-2785)
        case ",$opts," in *",lowerdir=$1/root,"*|*":$1/root,"*) echo "$tgt"; exit 0 ;; esac
    done | grep -q .
}

# Each slot's own licence daemons (PAD-2071).  With two keys on one hasplmd the
# game opens only the first key it is offered: Guns N' Roses booted, Godfather
# beside it got H0007 though the daemon listed both keys.  So a slot runs its
# own aksusbd + hasplmd, chrooted in its jail, told about one key only, in a
# network namespace of its own (their port 1947 is then private) - and the
# game runs in that namespace too (run_game.sh): reached through a relay from
# outside, the daemon served it but the game stopped with exit 255.  Ubuntu's
# Xvfb has abstract X sockets only, which do not cross namespaces, so
# pad_xslot.so sends the game's X to a socket file that socat carries over.
jjp_lm_ns()   { echo "padjjp${JJP_SLOT:-0}"; }
# The Sentinel ID of each key the licence daemon on 127.0.0.1:1947 sees
# (PAD-2216).  Every JJP key has the same USB IDs (0529:0001) and Windows
# names a key by its USB port, but this ID is the key's own, wherever it is
# plugged in.  The daemon's admin page also lists a "placeholder" entry of
# its own, which is not a key.
jjp_key_ids() {
    curl -s -m 3 http://127.0.0.1:1947/_int_/tab_dev.html 2>/dev/null |
        awk -F'"' '/"typ"/ {t = $4} /"haspid"/ {h = $4}
                   /^}/ {if (h != "" && t != "placeholder") print h; h = ""; t = ""}'
}
# One "KEYID: <id>" line per key, for the Emulate tab to remember which game
# a key opens.  The daemon lists a key a moment after it answers, so retry.
jjp_say_key_ids() {
    local i ids
    for i in $(seq 25); do
        ids=$(jjp_key_ids)
        [ -n "$ids" ] && break
        sleep 0.2
    done
    for i in $ids; do echo "KEYID: $i"; done
    return 0
}
jjp_netns_pids() {   # <netns file>: every pid inside that network namespace
    local want p
    want=$(stat -L -c %i "$1" 2>/dev/null) || return 0
    for p in /proc/[0-9]*; do
        [ "$(stat -L -c %i "$p/ns/net" 2>/dev/null)" = "$want" ] && echo "${p#/proc/}"
    done
}
jjp_host_lm_pids() {  # the licence daemons in THIS (the normal) network namespace
    local me p
    me=$(stat -L -c %i /proc/self/ns/net)
    for p in $(pgrep -x aksusbd_x86_64; pgrep -x hasplmd_x86_64); do
        [ "$(stat -L -c %i "/proc/$p/ns/net" 2>/dev/null)" = "$me" ] && echo "$p"
    done
}
jjp_xbridge_stop() {  # the socat X bridges run_game.sh starts for a slot
    local f="$JJP_SLOT_DIR/x.bridge"
    [ -r "$f" ] && kill -9 $(cat "$f") 2>/dev/null
    rm -f "$f"
    return 0
}
jjp_lm_stop() {       # this slot's licence daemons, X bridges and namespace
    local ns="/run/netns/$(jjp_lm_ns)"
    jjp_xbridge_stop
    rm -f "$JJP_SLOT_DIR/lm.key"
    [ -e "$ns" ] || return 0
    kill -9 $(jjp_netns_pids "$ns") 2>/dev/null
    ip netns del "$(jjp_lm_ns)" 2>/dev/null
    return 0
}
jjp_lm_owned_keys() { # keys another live slot's licence daemon holds
    local d s
    for d in /var/tmp/jjp_slot[0-9]*; do
        s=${d##*/jjp_slot}
        [ "$s" = "${JJP_SLOT:-0}" ] && continue
        [ -r "$d/lm.key" ] || continue
        [ -n "$(jjp_netns_pids "/run/netns/padjjp$s")" ] && cat "$d/lm.key"
    done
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
