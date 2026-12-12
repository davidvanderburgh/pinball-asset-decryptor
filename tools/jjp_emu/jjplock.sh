#!/bin/bash
# jjplock.sh - who holds the Jersey Jack rig (PAD-1814). The lock a session
# takes before it mounts, jails, runs, presses switches in or stops a JJP game.
#
#   jjplock.sh take <who> [what...]     the rig, or nothing (exit 1, says whose)
#   jjplock.sh take --any [--title T] <who> [what...]
#                                       the first free rig slot >= 1; prints slot=N
#   jjplock.sh take --slot N <who> [what...]   that slot; prints slot=N
#   jjplock.sh use <who> [what...]      "I am using the rig now": keep mine, take
#                                       it if free or lapsed, refuse if it is
#                                       someone else's and in use
#   jjplock.sh title <who> <title>      "I am about to run <title>": refused when
#                                       another rig runs or holds that title
#   jjplock.sh note <what...>           say what you are doing now
#   jjplock.sh release [<who>] [--force]  give it back (refused while a run is up)
#   jjplock.sh list [--json]            every rig: holder, doing, state, run
#
# Every command but take --any/--slot and list acts on the rig PAD_SLOT names
# (empty or 0 = rig 0, the one rig there was before slots).
#
# WHY. There is ONE JJP rig: one jail at /var/tmp/jjp_run, one Sentinel key,
# one display pair (:0/:1 - H0027 on any other number). Before this lock two
# tickets ran Wonka there at once (PAD-1800 and PAD-1805, 2026-12-02): the
# second run_game.sh's rm -rf + cp of JJP_MODS_SO swapped the mode library
# under the first one's running game (LampString::on segfaults), its watch.sh
# relaunched the game, and both proof drivers pressed switches in the same
# game - extra balls, extra presses, killed games. They took turns by message.
#
# THE SAME LEASE AS THE SPIKE 2 RIG (tools/spike2_emu/riglock.sh, "A LOCK IS A
# LEASE"). The rig is RUNNING while a JJP game or boot menu is up (the run
# record run_game.sh posts and beats, jjp-0.run, or live processes in the
# jail), ACTIVE for PAD_LOCK_IDLE seconds (300) after its holder last used it,
# and LAPSED after that - cleared by the next take, use or list. So nobody has
# to remember to release, and the holder's own next rig command takes the rig
# back if nobody else did (jjp_rig_use in padpath.sh, which watch.sh,
# run_game.sh, killgame.sh, stop.sh, jail.sh, unjail.sh, mount.sh,
# jjpsw_launch.sh and jjpdrive.py call before they act).
#
# A RUN NOBODY LOCKED IS STILL SOMEBODY'S (PAD-1779's rule): David's own runs
# and the app's name nobody and take no lock, so with no lock held, a fresh run
# record that names someone else refuses the rig too.
#
# RIG SLOTS (PAD-2071). Rigs 0 .. JJP_SLOTS-1, each with its own jail, display,
# boards, lock (jjp-N.lock) and run record (jjp-N.run): see padpath.sh. One
# thing they cannot split is the Sentinel key, one per title, held by the game
# while it runs: so the lock carries the title its holder runs, and a take or
# a watch.sh of a title another rig has is refused, naming who has it.
#
# The record is %USERPROFILE%\.pad-rig\jjp-N.lock, beside the run record and
# the Spike 2 rig's slot-N.lock, one line of JSON in the same shape
# {"slot","who","what","title","distro","user","taken"}. Created with set -C (O_EXCL):
# two sessions racing for the rig get one winner and one refusal.
HERE=$(cd "$(dirname "$0")" && pwd)
. "$HERE/padpath.sh"
set -u

BOARD=$(rigboard_dir)
RUN_FRESH=${PAD_RUN_FRESH:-120}
IDLE=${PAD_LOCK_IDLE:-300}
MAXSLOT=$(( ${JJP_SLOTS:-3} - 1 ))

# The rig every function below acts on; select_slot points them at another.
SLOT=0; LOCK=; RUNF=
select_slot() { SLOT=$1; LOCK=$BOARD/jjp-$1.lock; RUNF=$BOARD/jjp-$1.run; }
select_slot "$JJP_SLOT"
rig_name() { if [ "$1" = 0 ]; then echo "the JJP rig"; else echo "JJP rig $1"; fi; }

die() { echo "jjplock: $*" >&2; exit 1; }
clean() { printf '%s' "$*" | tr -d '"\\\r\n' | tr -cd '[:print:]' | cut -c1-80; }
lower() { printf '%s' "$1" | tr 'A-Z' 'a-z'; }
now() { date +%s; }
mtime() { stat -c %Y "$1" 2>/dev/null || stat -f %m "$1" 2>/dev/null || echo 0; }

write_lock() {                    # <who> <what> <taken> [title]
    printf '{"slot":%s,"emu":"jjp","who":"%s","what":"%s","title":"%s","distro":"%s","user":"%s","taken":%s}\n' \
        "$SLOT" "$1" "$2" "${4:-}" "$(clean "${WSL_DISTRO_NAME:-$(uname -n)}")" \
        "$(clean "${SUDO_USER:-$(id -un 2>/dev/null)}")" "$3"
}

held() { [ -f "$LOCK" ]; }
holder() { rigboard_field "$LOCK" who; }
lock_title() { rigboard_field "$LOCK" title; }

record_fresh() { [ -f "$RUNF" ] && [ $(( $(now) - $(mtime "$RUNF") )) -lt "$RUN_FRESH" ]; }

# Game and menu processes in the selected rig's jail.
slot_procs() {
    (
        if [ "$SLOT" != "$JJP_SLOT" ]; then
            JJP_JAIL=$(jjp_slot_jail "$SLOT")
            if [ "$SLOT" = 0 ]; then JJP_PID_FILE=/var/tmp/jjp_game.pid
            else JJP_PID_FILE=/var/tmp/jjp_slot$SLOT/jjp_game.pid; fi
        fi
        echo $(( $(jjp_game_count) + $(jjp_select_count) ))
    )
}

# Is a run up? The board's record sees a run in any distro; the jail's
# processes see one that posted no record (run_game.sh without --detach).
# PAD_JJP_NO_PROCS=1: the tests' scratch rig, which must not see a real one.
running() {
    record_fresh && return 0
    [ -n "${PAD_JJP_NO_PROCS:-}" ] && return 1
    [ -r /proc/1/stat ] || return 1
    [ "$(slot_procs)" != 0 ]
}

# Whose run is up: the label of a fresh run record ("" = David's own or the
# app's). Fails when no record is fresh.
run_owner() { record_fresh || return 1; clean "$(rigboard_field "$RUNF" label)"; }

last_use() {
    local m=0 x p
    for p in "$LOCK" "$RUNF"; do
        [ -f "$p" ] || continue
        x=$(mtime "$p"); [ "$x" -gt "$m" ] && m=$x
    done
    echo "$m"
}

state() {                         # free | running | active | lapsed
    held || { echo free; return 0; }
    if running; then echo running
    elif [ $(( $(now) - $(last_use) )) -lt "$IDLE" ]; then echo active
    else echo lapsed; fi
}

age() {
    local s=$1
    if [ "$s" -lt 60 ]; then echo "${s}s"
    elif [ "$s" -lt 3600 ]; then echo "$((s / 60))m"
    else echo "$((s / 3600))h$(( (s % 3600) / 60 ))m"; fi
}

# Take a LAPSED lock off its old holder (riglock.sh's seize): the rename is the
# atomic step, and the moved file is judged again in case its holder used the
# rig between our look and our move.
seize() {
    local tmp="$LOCK.seize.$$" prev
    held || return 0
    mv "$LOCK" "$tmp" 2>/dev/null || return 1
    if [ $(( $(now) - $(mtime "$tmp") )) -lt "$IDLE" ] || running; then
        ( set -C; cat "$tmp" > "$LOCK" ) 2>/dev/null
        rm -f "$tmp"
        return 1
    fi
    prev=$(rigboard_field "$tmp" who)
    rm -f "$tmp"
    echo "jjplock: $(rig_name "$SLOT") was ${prev:-somebody}'s, unused for $(age "$IDLE")+ - lapsed, cleared" >&2
    return 0
}

sweep() { held && [ "$(state)" = lapsed ] && seize; return 0; }

take_one() {                      # <who> <what> [title]
    if held; then
        [ "$(state)" = lapsed ] || return 1
        seize || return 1
    fi
    ( set -C; write_lock "$1" "$2" "$(now)" "${3:-}" > "$LOCK" ) 2>/dev/null
}

board_ready() {
    [ -n "$BOARD" ] || die "cannot find the rig board (%USERPROFILE%\\.pad-rig); set PAD_BOARD"
    mkdir -p "$BOARD" 2>/dev/null || die "cannot create the board at $BOARD"
    [ -w "$BOARD" ] || die "cannot write the board at $BOARD"
}

show() {
    local who what lage run="-" t st title rig=jjp
    [ "$SLOT" = 0 ] || rig=jjp-$SLOT
    t=$(now)
    who=$(holder); what=$(rigboard_field "$LOCK" what); title=$(lock_title)
    if [ -f "$RUNF" ]; then
        st=$(rigboard_field "$RUNF" started)
        if record_fresh; then
            run="$(rigboard_field "$RUNF" game) up $(age $(( t - ${st:-$t} ))) for $(rigboard_field "$RUNF" label | sed 's/^$/David or the app/')"
        else
            run="$(rigboard_field "$RUNF" game) STALE"
        fi
    elif [ -n "$title" ]; then
        run="($title)"
    fi
    if [ -n "$who" ]; then
        case "$(state)" in
            running) lage=running ;;
            active) lage="idle $(age $(( t - $(last_use) )))" ;;
            *) lage=LAPSED; who="($who)" ;;
        esac
    else who="(free)"; lage=""; fi
    printf '%-4s %-22s %-24s %-9s %s\n' "$rig" "$who" "${what:-}" "$lage" "$run"
}

cmd_list() {
    local n keep=$SLOT
    if [ "${1:-}" = --json ]; then
        sweep
        printf '{"board":"%s","slot":%s,"now":%s,"lock":%s,"run":%s,"state":"%s","last_use":%s,"idle_limit":%s}\n' \
            "$BOARD" "$SLOT" "$(now)" \
            "$( [ -f "$LOCK" ] && tr -d '\n' < "$LOCK" || echo null)" \
            "$( [ -f "$RUNF" ] && tr -d '\n' < "$RUNF" || echo null)" \
            "$(state)" "$(last_use)" "$IDLE"
        return
    fi
    # The rig as it always was, then each slot that is held or running.
    printf '%-4s %-22s %-24s %-9s %s\n' RIG HOLDER DOING STATE RUN
    for n in $(seq 0 "$MAXSLOT"); do
        select_slot "$n"; sweep
        [ "$n" = 0 ] || held || running || continue
        show
    done
    select_slot "$keep"
}

refuse_run() {                    # <who>: is someone else's unlocked run up?
    local owner whose
    held && return 0
    owner=$(run_owner) || return 0
    [ "$owner" = "$1" ] && return 0
    if [ -n "$owner" ]; then whose="$owner's run"; else whose="David's own run (or the app's)"; fi
    show >&2
    die "$(rig_name "$SLOT") has $whose up, and it is not yours - wait for it to end (jjplock.sh list)"
}

# ONE KEY PER TITLE. Who runs or holds <title> on a rig other than <skip>:
# prints "<who>|<slot>". A fresh run record names its game; a live lock names
# the title its holder said it runs (take --title, or watch.sh's `title`).
title_holder() {                  # <title> <skip>
    local want n keep=$SLOT who
    want=$(lower "$1")
    for n in $(seq 0 "$MAXSLOT"); do
        [ "$n" = "$2" ] && continue
        select_slot "$n"
        if record_fresh && [ "$(lower "$(rigboard_field "$RUNF" game)")" = "$want" ]; then
            who=$(clean "$(rigboard_field "$RUNF" label)")
            select_slot "$keep"; echo "${who:-David or the app}|$n"; return 0
        fi
        if held && [ "$(lower "$(lock_title)")" = "$want" ] && [ "$(state)" != lapsed ]; then
            who=$(holder)
            select_slot "$keep"; echo "$who|$n"; return 0
        fi
    done
    select_slot "$keep"
    return 1
}

refuse_title() {                  # <title> <skip>
    local h
    [ -n "$1" ] || return 0
    h=$(title_holder "$1" "$2") || return 0
    die "the $1 key is in use on $(rig_name "${h##*|}") by ${h%|*}. One key runs one title at a time, so wait for that run to end or run another title."
}

set_title() {                     # <title>: say it in my lock
    local who what taken
    held || return 0
    who=$(holder); what=$(rigboard_field "$LOCK" what); taken=$(rigboard_field "$LOCK" taken)
    write_lock "$who" "$what" "${taken:-$(now)}" "$1" > "$LOCK.tmp" && mv -f "$LOCK.tmp" "$LOCK"
}

cmd_take() {
    local who what any=0 want="" title="" n flags=0
    while [ $# -gt 0 ]; do
        case "$1" in
            --any) any=1; flags=1; shift ;;
            --slot)
                want=$(printf '%s' "${2:-}" | tr -cd 0-9)
                [ -n "$want" ] && [ "$want" -le "$MAXSLOT" ] \
                    || die "--slot needs a rig number, 0 to $MAXSLOT"
                want=$((10#$want)); flags=1; shift 2 ;;
            --title) title=$(clean "${2:-}"); shift 2 ;;
            *) break ;;
        esac
    done
    who=$(clean "${1:-}")
    [ -n "$who" ] || die "take needs <who>: the ticket or branch this is for"
    shift
    what=$(clean "${*:-}")
    board_ready
    if [ "$any" = 1 ]; then
        # The holder's own slot first: a second take --any is the same rig.
        for n in $(seq 1 "$MAXSLOT"); do
            select_slot "$n"; sweep
            if [ "$(holder)" = "$who" ]; then
                refuse_title "$title" "$n"
                touch -c "$LOCK"; [ -n "$title" ] && set_title "$title"
                echo "slot=$n"; return 0
            fi
        done
        refuse_title "$title" none
        for n in $(seq 1 "$MAXSLOT"); do
            select_slot "$n"; sweep
            held && continue
            running && continue
            take_one "$who" "$what" "$title" && { echo "slot=$n"; return 0; }
        done
        cmd_list >&2
        die "every JJP rig slot (1 to $MAXSLOT) is in use - wait for one (jjplock.sh list)"
    fi
    [ -n "$want" ] && select_slot "$want"
    sweep
    if [ "$(holder)" = "$who" ]; then
        refuse_title "$title" "$SLOT"
        touch -c "$LOCK"; [ -n "$title" ] && set_title "$title"
    else
        refuse_run "$who"
        refuse_title "$title" "$SLOT"
        take_one "$who" "$what" "$title" || { show >&2; die "$(rig_name "$SLOT") is $(holder)'s and in use - wait for it (jjplock.sh list)"; }
    fi
    if [ "$flags" = 0 ] && [ "$SLOT" = 0 ]; then echo "rig=jjp"; else echo "slot=$SLOT"; fi
}

cmd_use() {
    local who what cur
    who=$(clean "${1:-}")
    [ -n "$who" ] || die "use needs <who>: the ticket or branch this is for"
    shift
    what=$(clean "${*:-in use}")
    cur=$(holder)
    if [ -n "$cur" ] && [ "$cur" = "$who" ]; then
        touch -c "$LOCK" 2>/dev/null
        return 0
    fi
    board_ready
    sweep
    refuse_run "$who"
    if take_one "$who" "$what"; then
        echo "jjplock: $(rig_name "$SLOT") is $who's now (it was free)" >&2
        return 0
    fi
    show >&2
    die "$(rig_name "$SLOT") is $(holder)'s and in use, not $who's - wait for it to lapse or end (jjplock.sh list)"
}

# "I am about to run <title> on my rig": refused when another rig has it; said
# in my lock when I hold one, so a later take of that title on another rig is
# refused too. Nobody to name (David's own run) still gets the check.
cmd_title() {
    local who title
    who=$(clean "${1:-}"); title=$(clean "${2:-}")
    [ -n "$title" ] || die "title needs <who> <title>"
    refuse_title "$title" "$SLOT"
    if [ -n "$who" ] && held && [ "$(holder)" = "$who" ]; then set_title "$title"; fi
    return 0
}

cmd_note() {
    local who taken
    held || die "$(rig_name "$SLOT") is not held"
    who=$(holder); taken=$(rigboard_field "$LOCK" taken)
    write_lock "$who" "$(clean "$*")" "${taken:-$(now)}" "$(lock_title)" > "$LOCK.tmp" && mv -f "$LOCK.tmp" "$LOCK"
}

cmd_release() {
    local who="" force=0 a cur
    for a in "$@"; do
        case "$a" in --force) force=1 ;; *) who=$(clean "$a") ;; esac
    done
    cur=$(holder)
    if [ -n "$who" ] && [ -n "$cur" ] && [ "$who" != "$cur" ]; then
        die "$(rig_name "$SLOT") is held by '$cur', not '$who' - release only your own"
    fi
    if [ "$force" = 0 ] && running; then
        die "a JJP run is still up on $(rig_name "$SLOT") - stop it first (killgame.sh), or --force"
    fi
    rm -f "$LOCK"
    if [ "$SLOT" = 0 ]; then echo "released the JJP rig"; else echo "released JJP rig $SLOT"; fi
}

case "${1:-}" in
    take) shift; cmd_take "$@" ;;
    use) shift; cmd_use "$@" ;;
    title) shift; cmd_title "$@" ;;
    note) shift; cmd_note "$@" ;;
    release) shift; cmd_release "$@" ;;
    list|"") shift || true; cmd_list "$@" ;;
    *) sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
