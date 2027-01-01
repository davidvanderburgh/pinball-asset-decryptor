# project.sh - sourced by a rig's watch.sh once its stock game is unpacked (PAD-2770).
#
#   project_build <slot> [<folder>]
#                           with PAD_PROJECT set (the folder the app made: the open project's changes), $BUILD becomes
#                           a copy of it, out of links, with those changes in it (lay_over.py).  The stock game is not
#                           touched.  Else nothing happens.  Returns 16 when it could not be done.  <folder>: the
#                           part of the update the rig unpacks, when that is not all of it.
#
# PAD_PROJECT is gone afterwards: the run itself is told nothing, since a boot saved before an edit (PAD-2591) is used
# again only when the run has the same options.
project_build() {
    [ -n "${PAD_PROJECT:-}" ] || return 0
    local real
    real=$(realpath "$BUILD") || return 16
    echo "== Project =="
    case "$PAD_PROJECT" in kept:*)      # nothing changed since it was made (project_kept.sh)
        BUILD=$real~project${1:-}
        [ "$(cat "$BUILD/.pad_project" 2>/dev/null)" = "${PAD_PROJECT#kept:}" ] || {
            echo "project.sh: the game with your changes is gone; start again" >&2; return 16; }
        local f
        for f in "$real" "$BUILD"; do for f in "$f/used" "$f/.used" "$f/.complete"; do [ -f "$f" ] && touch "$f"; done; done
        echo "project: nothing changed since the last start"
        unset PAD_PROJECT
        return 0 ;;
    esac
    echo "project: laying your changes over the game"
    python3 "$(dirname "${BASH_SOURCE[0]}")/lay_over.py" "$real" "$PAD_PROJECT" "${1:-}" "${2:-}" || return 16
    BUILD=$real~project${1:-}
    unset PAD_PROJECT
}
