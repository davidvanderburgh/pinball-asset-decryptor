# project_cache.sh - sourced by a rig's cache.sh: the copies of an unpacked game that carry a project's changes
# (project.sh, <game>~project<slot>, PAD-2770).  They are made of links, so the Cache window shows one row a game: the
# copies count with it, a file once, and go with it.
project_copy() {        # <folder>: is it such a copy, of a game that is still here?
    local d=${1%/}
    case "$d" in *~project*) [ -d "${d%~project*}" ] ;; *) return 1 ;; esac
}
project_kb() {          # <folder>: its size with its copies
    local d=${1%/}
    du -sckx "$d" "$d"~project* 2>/dev/null | tail -1 | cut -f1
}
project_names() {       # <name> a running game plays -> it, and the game it is a copy of
    [ -n "${1:-}" ] || return 0
    echo "$1"
    case "$1" in *~project*) echo "${1%~project*}" ;; esac
}
project_drop() {        # <folder>: its copies go
    local d=${1%/}
    [ -n "$d" ] && rm -rf --one-file-system "$d"~project*
}
