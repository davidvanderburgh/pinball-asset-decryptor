#!/bin/bash
# s3slot.sh - the Spike 3 rig's slot keeper (PAD-1705). Run as root, like s3run.sh.
#
#   bash s3slot.sh free               the lowest free ad-hoc slot (6 and up), reserved for
#                                      the caller: SLOT=$(bash s3slot.sh free)
#   bash s3slot.sh trim N             drop slot N's scratch (s3run.sh does it when a run ends)
#   bash s3slot.sh reap [--except N]  clear every dead slot (s3run.sh starts it at each run)
#   bash s3slot.sh status             each slot: live or idle, its age and size
#
# WHY: every run's slot dir (/var/tmp/pad-s3/slot<N>) stayed for ever. A run builds its
# /games patch there (a 1-2 GB copy of the card's image.bin for a mode's own sounds),
# dumps frames, the GL ring and the video feed, and a save state is unpacked beside it
# (slot<N>.load, ~1.2 GB) - and the proof scripts picked a new slot number each time
# (none was ever freed), so 111 dead slots held 74 GB and filled Ubuntu's disk.
#
# A RUN'S END (s3run.sh, and s3launch.sh --stop for a run killed from outside) trims its
# slot: the scratch goes, the game's own state (the /data, / and /connectivity upper
# layers: settings, audits, NVRAM - a few MB) and the run's logs stay, so the app's next
# run on that rig keeps its settings and a proof script can still read bridge.log or
# mode.log after its run.
#
# THE REAPER (at every run's start, in the background) clears what a run killed outright
# or crashed left: a slot with no live run and untouched for PAD_S3_REAP_GRACE minutes
# (10). The app's rig slots (1..PAD_S3_APP_SLOTS, 5: riglock's) are trimmed, keeping
# the game's state; any other slot is an ad-hoc proof run's and is removed whole.
#
# LIVE = its lock is held (s3run.sh holds .lock/slot<N> for the run's life, and every
# helper it starts inherits it) or any process still names the slot or runs inside its
# root. Lock files are never deleted (0 bytes, and with slots reused there are few).
set -u
BASE=${PAD_S3_SLOTS:-/var/tmp/pad-s3}
GRACE=${PAD_S3_REAP_GRACE:-10}
APP=${PAD_S3_APP_SLOTS:-5}
LOCKS=$BASE/.lock

# the scratch of a slot: rebuilt by every run, never read after one
SCRATCH="games.up games.wk root.wk data.wk connectivity.wk root frames padgl.ring padvid.shm s3vid.feed audio spi.in spi.out games.patched aside s3held"

s3slot_lockfile() { mkdir -p "$LOCKS" 2>/dev/null; echo "$LOCKS/slot$1"; }

# s3slot_live N [held]: 0 when a run (or a helper of one) is still on slot N; "held" =
# the caller holds the slot's lock itself, so only the processes tell
s3slot_live() {
    local n=$1 sd=$BASE/slot$1 lf p r
    lf=$LOCKS/slot$n
    if [ "${2:-}" != held ] && [ -e "$lf" ] && ! flock -n -x "$lf" true 2>/dev/null; then return 0; fi
    pgrep -f "s3run\.sh .*--slot $n( |\$)|$sd(/| |\$)|s3press\.py (auto|watch)guide $n( |\$)|s3keys\.py $n( |\$)" \
        2>/dev/null | grep -vqx "$$" && return 0
    for p in /proc/[0-9]*; do
        r=$(readlink "$p/root" 2>/dev/null) || continue
        case "$r" in "$sd/root"|"$sd/root/"*) return 0 ;; esac
    done
    return 1
}

# s3slot_recent N: 0 when slot N (or its save-state unpack) changed within the grace
s3slot_recent() {
    local sd=$BASE/slot$1
    [ -n "$(find "$sd" "$sd.load" -maxdepth 1 -mmin "-$GRACE" -print -quit 2>/dev/null)" ]
}

s3slot_trim() {
    local sd=$BASE/slot$1 x
    [ -d "$sd" ] || [ -d "$sd.load" ] || return 0
    for x in $SCRATCH; do
        [ -e "$sd/$x" ] && rm -rf --one-file-system "${sd:?}/$x"
    done
    rm -rf --one-file-system "$sd.load"
    rm -f "/dev/shm/padvidhd-s3-$1"        # the bigger video frames (PAD-2532): memory, not disk
    return 0
}

s3slot_mb() { du -sm "$@" 2>/dev/null | awk '{ s += $1 } END { print s + 0 }'; }

s3slot_reap() {
    local except=${1:-} d n sd lf mb gone=0 trimmed=0 freed=0
    [ -d "$BASE" ] || return 0
    for d in "$BASE"/slot*; do
        n=${d##*/slot}; n=${n%.load}
        case "$n" in ""|*[!0-9]*) continue ;; esac
        [ "$n" = "$except" ] && continue
        sd=$BASE/slot$n
        # each slot once (slot<N> and slot<N>.load both lead here)
        [ "$d" = "$sd.load" ] && [ -e "$sd" ] && continue
        [ -e "$sd" ] || [ -e "$sd.load" ] || continue      # went with its slot already
        s3slot_live "$n" && continue
        s3slot_recent "$n" && continue
        lf=$(s3slot_lockfile "$n")
        # under the slot's lock, so a run starting on it now waits for this
        exec 7>"$lf"
        if flock -n -x 7; then
            if ! s3slot_live "$n" held && ! s3slot_recent "$n"; then
                mb=$(s3slot_mb "$sd" "$sd.load")
                if [ "$n" -ge 1 ] && [ "$n" -le "$APP" ]; then
                    s3slot_trim "$n"
                    mb=$(( mb - $(s3slot_mb "$sd") ))
                    [ "$mb" -gt 0 ] && { trimmed=$((trimmed + 1)); freed=$((freed + mb)); \
                        echo "[s3slot] slot $n (an app rig): scratch cleared, ${mb} MB; its game state kept"; }
                else
                    rm -rf --one-file-system "${sd:?}" "$sd.load"
                    rm -f "/dev/shm/padvidhd-s3-$n"
                    gone=$((gone + 1)); freed=$((freed + mb))
                    echo "[s3slot] slot $n: no run on it, removed (${mb} MB)"
                fi
            fi
        fi
        exec 7>&-
    done
    # loose files the proof scripts left at the top (run outputs, raw dumps), after a day,
    # and their folders (frame sets, table dumps) once nothing in one changed for two days
    find "$BASE" -maxdepth 1 -type f ! -name reap.log -mtime +0 -delete 2>/dev/null
    for d in "$BASE"/*/; do
        d=${d%/}
        [ -d "$d" ] || continue                            # no folders: the pattern itself
        case "${d##*/}" in slot[0-9]*|.lock) continue ;; esac
        [ -n "$(find "$d" -mmin -2880 -print -quit 2>/dev/null)" ] && continue
        mb=$(s3slot_mb "$d"); rm -rf --one-file-system "${d:?}"
        echo "[s3slot] ${d##*/}: a proof's leftover folder, untouched for 2 days, removed (${mb} MB)"
        freed=$((freed + mb))
    done
    # the reaper's own log, kept short
    [ -f "$BASE/reap.log" ] && [ "$(wc -l < "$BASE/reap.log")" -gt 2000 ] && \
        { tail -500 "$BASE/reap.log" > "$BASE/reap.log.new" && mv "$BASE/reap.log.new" "$BASE/reap.log"; }
    [ $((gone + trimmed)) -gt 0 ] && \
        echo "[s3slot] $(date '+%F %T') reaped: $gone slot(s) removed, $trimmed trimmed, ${freed} MB freed"
    return 0
}

s3slot_free() {
    local n=$((APP + 1)) sd
    mkdir -p "$BASE" "$LOCKS"
    exec 6>"$LOCKS/alloc"
    flock -w 30 -x 6
    while :; do
        sd=$BASE/slot$n
        if ! s3slot_live "$n" && ! { [ -d "$sd" ] && s3slot_recent "$n"; }; then
            mkdir -p "$sd" && touch "$sd"          # reserved: recent now, for the grace
            echo "$n"
            break
        fi
        n=$((n + 1))
    done
    exec 6>&-
}

s3slot_status() {
    local d n state
    [ -d "$BASE" ] || { echo "no slots ($BASE)"; return 0; }
    for d in "$BASE"/slot*; do
        [ -d "$d" ] || continue
        n=${d##*/slot}; n=${n%.load}
        case "$n" in ""|*[!0-9]*) continue ;; esac
        if s3slot_live "$n"; then state=live; elif s3slot_recent "$n"; then state=recent; else state=idle; fi
        printf '%-14s %-6s %6s MB  %s\n' "${d##*/}" "$state" "$(s3slot_mb "$d")" "$(date -r "$d" '+%F %R')"
    done
    echo "total $(s3slot_mb "$BASE") MB in $BASE"
}

# sourced: the functions only
(return 0 2>/dev/null) && return 0

case "${1:-}" in
    free)   s3slot_free ;;
    trim)   s3slot_trim "${2:?usage: s3slot.sh trim N}" ;;
    reap)   [ "${2:-}" = --except ] && s3slot_reap "${3:-}" || s3slot_reap "" ;;
    status) s3slot_status ;;
    *)      sed -n 2,8p "$0"; exit 2 ;;
esac
