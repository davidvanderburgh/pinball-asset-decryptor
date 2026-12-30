# condaenv.sh - SOURCED. The rigs' conda-forge environments, made from pinned lists (PAD-2706).
#
#   . "$AP_TOOLS/condaenv.sh"
#   cenv_lock  <root> <ready test...>     one set-up at a time; exits 0 when another one just finished it
#   cenv_begin <root> <name> <prefix>     start making <prefix> from locks/<name>.txt, in the background
#   cenv_wait  <root>                     wait for them all, saying how far the download is
#
# Used by tools/ap_emu (American Pinball, and Spooky's P-ROC games through it) and tools/pb_emu.
#
# THE LISTS ARE PINNED. locks/<name>.txt names every package by its exact file and checksum, so
# nothing is worked out on the user's PC, the environments can be made side by side, and what a
# PC gets is what was tested. A list's second line, "# <n> MB", is its download. To change one:
# make the environment by name with micromamba, play a game on it, then write the list again with
#   echo @EXPLICIT; micromamba list -p <prefix> --explicit --md5 | grep ^http
# (@EXPLICIT has to be the first line: micromamba 2.10 crashes without it.)
#
# Left out of the lists on purpose: packages no kept library links to and nothing here runs
# (llvm, clang, openvino's plugins, database clients, gettext's tools, headers).

CENV_HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
CENV_LOCKS=${CENV_LOCKS:-$CENV_HERE/locks}
#: micromamba itself, by exact build. conda-forge keeps every build it ever published.
CENV_MM_URL=https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.10.0-1.tar.bz2
CENV_MM_SHA256=ac4e93e4e20c41525042e7c789efc6a3a615a954dfed52afebe83ddafe4199ad
CENV_PIDS="" CENV_TOTAL=0 CENV_SAID=0

cenv_mb() { sed -n '2s/^# \([0-9]*\) MB.*/\1/p' "$CENV_LOCKS/$1.txt"; }

#: MB downloaded so far under <root>, whichever process is downloading.
cenv_have() {
    # pkgs/https/<host>/conda-forge/<platform>/: the archives, each with its unpacked folder beside it
    find "$1"/mamba.* -maxdepth 6 -type f \( -name '*.conda*' -o -name '*.tar.bz2*' \) -printf '%s\n' 2>/dev/null \
        | awk '{ n += $1 } END { printf "%d", n / 1000000 }'
}

cenv_say() {            # <root> - one line, only when it has moved
    local n
    n=$(cenv_have "$1")
    [ "${n:-0}" -gt $(( CENV_SAID + 24 )) ] || return 0
    CENV_SAID=$n
    [ "$CENV_TOTAL" = 0 ] || [ "$n" -le "$CENV_TOTAL" ] || n=$CENV_TOTAL      # the lists' sizes are rounded
    echo "setup.sh: downloaded $n$([ "$CENV_TOTAL" = 0 ] || echo " of $CENV_TOTAL") MB"
}

#: A game picked on the Emulate tab starts the set-up; Start then comes here too, and waits for it.
cenv_lock() {           # <root> <command that says it is ready>...
    local root=$1
    shift
    mkdir -p "$root"
    exec 9> "$root/setup.lock"
    if ! flock -n 9; then
        echo "setup.sh: the set-up is already under way - waiting for it"
        # (CENV_QUIET: the app is already showing the other one's lines)
        until flock -w 5 9; do [ -n "${CENV_QUIET:-}" ] || cenv_say "$root"; done
    fi
    if "$@"; then echo "setup.sh: ready"; exit 0; fi
}

cenv_tool() {           # <root> - micromamba, checked
    local mm=$1/bin/micromamba t
    [ -x "$mm" ] && [ "$(cat "$mm.sha256" 2>/dev/null)" = "$CENV_MM_SHA256" ] && return 0
    mkdir -p "$1/bin"
    t=$(mktemp "$1/bin/mm.XXXXXX")
    curl -fsSL --retry 3 -o "$t" "$CENV_MM_URL"
    if [ "$(sha256sum < "$t" | cut -d' ' -f1)" != "$CENV_MM_SHA256" ]; then
        rm -f "$t"
        echo "setup.sh: the download of micromamba is damaged (its checksum is wrong) - try again" >&2
        return 1
    fi
    # PAD-Runtime has no bzip2 binary; python's tarfile reads it.
    python3 -c "import tarfile,sys; tarfile.open(sys.argv[1]).extract('bin/micromamba', sys.argv[2], filter='data')" "$t" "$1"
    rm -f "$t"
    chmod 755 "$mm"
    echo "$CENV_MM_SHA256" > "$mm.sha256"
}

#: Each environment has its own package folder: two micromambas sharing one take turns.
cenv_make() {           # <root> <name> <prefix>
    local root=$1 name=$2 prefix=$3 want i
    want=$(sha256sum < "$CENV_LOCKS/$name.txt" | cut -d' ' -f1)
    [ "$(cat "$prefix/.made" 2>/dev/null)" = "$want" ] && return 0      # an interrupted set-up goes on
    for i in 1 2 3; do
        rm -rf "$prefix"
        if MAMBA_ROOT_PREFIX=$root/mamba.$name "$root/bin/micromamba" create -y -q --no-rc -p "$prefix" \
                -f "$CENV_LOCKS/$name.txt" > "$root/setup-$name.log" 2>&1 < /dev/null; then
            # the packages are linked into the environment; only the archives and the spare names go
            rm -rf "$root/mamba.$name"
            echo "$want" > "$prefix/.made"
            return 0
        fi
        sleep 3                       # what did arrive is kept: the next try goes on from there
    done
    echo "setup.sh: could not make $prefix:" >&2
    tail -n 5 "$root/setup-$name.log" >&2
    return 1
}

cenv_begin() {          # <root> <name> <prefix>
    local mb
    [ -n "$CENV_PIDS" ] || cenv_tool "$1" || return 1
    cenv_make "$@" &
    CENV_PIDS="$CENV_PIDS $!"
    mb=$(cenv_mb "$2")
    CENV_TOTAL=$(( CENV_TOTAL + ${mb:-0} ))
}

cenv_wait() {           # <root>
    local p rc=0 up=1
    echo "setup.sh: downloading $CENV_TOTAL MB"
    while [ $up = 1 ]; do
        up=0
        for p in $CENV_PIDS; do kill -0 "$p" 2>/dev/null && up=1; done
        [ $up = 0 ] || { sleep 1; cenv_say "$1"; }
    done
    for p in $CENV_PIDS; do wait "$p" || rc=1; done
    CENV_PIDS=""
    return $rc
}
