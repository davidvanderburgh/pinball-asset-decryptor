# copylock.sh - the machine's ONE copy lock: every bulk read of a card image off a Windows drive takes turns.
# Sourced (no `set -e` here); s3store.py's copy_lock_path() keeps the same path rules (a test pins both).
#
# WHY ONE LOCK (PAD-420/484/649, PAD-2207): the card images sit on one spinning disk (D:) read through 9p. Alone a
# copy runs at ~150 MB/s; two readers at once seek against each other and BOTH crawl (2-3 MB/s on 2026-12-18, when a
# Spike 3 store build and a Spike 2 card copy ran together). So card copies (cardstage.sh, precache.sh, a plain
# boot's copier in cardmount.sh), Spike 3 store builds (s3store.py) and Pinball Brothers restores (prepare.sh) all
# flock this one file and go one at a time.
# OPENED READ-ONLY, made once for everyone (PAD-484): it was `exec 9> lock`, and /tmp is sticky with
# fs.protected_regular=2 on Ubuntu, so a root batch could not open a lock the desktop user's batch had made (nor the
# user a root one, 0644) - "Permission denied", then "flock: 9: Bad file descriptor", and the two copied at once
# anyway. flock needs no write access.
# ON /mnt/wsl, SHARED BY EVERY DISTRO (PAD-649): /tmp is each distro's own, and 2026-10-20's two library sweeps
# ran in two distros (PAD-643 in PAD-Runtime, PAD-645 in Ubuntu) - each held its own lock and both copied off the
# one spinning disk at once. WSL mounts one tmpfs at /mnt/wsl in every distro (one kernel, one superblock), so a
# flock there is one lock for the machine. /tmp where there is no /mnt/wsl (plain Linux, the tests);
# PAD_COPY_LOCK names another.
# FD 9, INHERITED = HELD: a child of a holder (cardstage's $( copy_lock; cardmount.sh --cache-now ) and the copier
# it starts) already has the lock through fd 9; opening the file again would be a new lock that waits on its own
# parent for ever. So a process whose fd 9 is the lock file goes straight on.
# WHO HOLDS IT: "<lock>.who/holder" says, so a waiter can tell what it waits for. A directory made with umask 0
# (0777, not sticky): /mnt/wsl is 1777 with fs.protected_regular=2, so one shared file could not be rewritten by
# another user. Each holder writes its own temp file and renames it over "holder".

pad_copy_lock_path() {
    if [ -n "${PAD_COPY_LOCK:-}" ]; then
        echo "$PAD_COPY_LOCK"
    elif [ -d /mnt/wsl ] && [ -w /mnt/wsl ]; then
        echo /mnt/wsl/pad-cardstage-copy.lock
    else
        echo /tmp/pad-cardstage-copy.lock
    fi
}

# 0 when <img> is read through 9p (a Windows drive under /mnt, not the shared /mnt/wsl tmpfs or a Linux disk)
pad_copy_lock_needed() {   # <img>
    local p
    p=$(readlink -f "$1" 2>/dev/null) || p=$1
    case "$p" in
        /mnt/wsl/*) return 1 ;;
        /mnt/*) return 0 ;;
    esac
    return 1
}

pad_copy_lock_holder() {   # what the holder note says, or "holder unknown"
    local note line pid distro
    note="$(pad_copy_lock_path).who/holder"
    line=$(head -1 "$note" 2>/dev/null)
    [ -n "$line" ] || { echo "holder unknown"; return; }
    pid=$(printf '%s' "$line" | sed -n 's/.*(pid \([0-9]*\), distro \([^)]*\)).*/\1/p')
    distro=$(printf '%s' "$line" | sed -n 's/.*(pid \([0-9]*\), distro \([^)]*\)).*/\2/p')
    if [ -n "$pid" ] && [ "$distro" = "${WSL_DISTRO_NAME:-$(uname -n)}" ] && [ ! -d "/proc/$pid" ]; then
        echo "holder unknown"; return     # an old note: its writer is gone
    fi
    echo "$line"
}

_PAD_COPY_LOCK_OURS=0
pad_copy_lock_note() {   # <what> - say who holds the lock now (this process)
    local d who
    d="$(pad_copy_lock_path).who"
    who=${PAD_LABEL:-${PAD_TICKET:-}}
    if [ -z "$who" ] && type pad_label >/dev/null 2>&1; then who=$(pad_label 2>/dev/null); fi
    ( umask 0; mkdir -p "$d" ) 2>/dev/null
    printf '%s copying %s since %s (pid %s, distro %s)\n' "${who:-a run}" "$(basename "${1:-a card}")" "$(date +%T)" \
        "$BASHPID" "${WSL_DISTRO_NAME:-$(uname -n)}" > "$d/holder.tmp.$BASHPID" 2>/dev/null \
        && mv -f "$d/holder.tmp.$BASHPID" "$d/holder" 2>/dev/null
    rm -f "$d/holder.tmp.$BASHPID" 2>/dev/null
    return 0
}

pad_copy_lock() {   # <what> - take the machine copy lock on fd 9 (waits, saying for whom)
    local lock t0
    lock=$(pad_copy_lock_path)
    [ -e "$lock" ] || ( umask 0; : > "$lock" ) 2>/dev/null
    _PAD_COPY_LOCK_OURS=0
    # $BASHPID, not $$: inside $( ) $$ is the parent, whose fd 9 is not ours
    if [ -e "/proc/$BASHPID/fd/9" ] && [ "/proc/$BASHPID/fd/9" -ef "$lock" ]; then
        pad_copy_lock_note "$1"; return 0        # held by whoever started us (above)
    fi
    exec 9< "$lock" || return 0                  # no lock to be had: go on as before PAD-420
    if ! flock -n 9; then
        t0=$(date +%s)
        # PAD_COPY_LOCK_WAITFILE: a file that exists only while this waits (cardmount.sh's cache_wait reads it)
        [ -n "${PAD_COPY_LOCK_WAITFILE:-}" ] && : > "$PAD_COPY_LOCK_WAITFILE"
        echo "[copy] waiting for the machine's copy lock: $(pad_copy_lock_holder)" >&2
        flock 9
        [ -n "${PAD_COPY_LOCK_WAITFILE:-}" ] && rm -f "$PAD_COPY_LOCK_WAITFILE"
        echo "[copy] got the copy lock after $(( $(date +%s) - t0 )) s" >&2
    fi
    _PAD_COPY_LOCK_OURS=1
    pad_copy_lock_note "$1"
    return 0
}

pad_copy_unlock() {   # let go of what pad_copy_lock took (an inherited lock stays with its owner)
    local note
    note="$(pad_copy_lock_path).who/holder"
    grep -q "(pid $BASHPID, " "$note" 2>/dev/null && rm -f "$note" 2>/dev/null
    if [ "$_PAD_COPY_LOCK_OURS" = 1 ]; then
        flock -u 9 2>/dev/null
        exec 9<&-
    fi
    _PAD_COPY_LOCK_OURS=0
    return 0
}
