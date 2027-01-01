# project.sh - sourced by a rig's watch.sh once its stock game is unpacked (PAD-2770).
#
#   project_build <slot>    with PAD_PROJECT set (the folder the app made: the open project's changes), $BUILD becomes
#                           a copy of it, out of links, with those changes in it (lay_over.py).  The stock game is not
#                           touched.  Else nothing happens.  Returns 16 when it could not be done.
#
# PAD_PROJECT is gone afterwards: the run itself is told nothing, since a boot saved before an edit (PAD-2591) is used
# again only when the run has the same options.
project_build() {
    [ -n "${PAD_PROJECT:-}" ] || return 0
    local real
    real=$(realpath "$BUILD") || return 16
    echo "== Project =="
    echo "project: laying your changes over the game"
    python3 "$(dirname "${BASH_SOURCE[0]}")/lay_over.py" "$real" "$PAD_PROJECT" "${1:-}" || return 16
    BUILD=$real+project${1:-}
    unset PAD_PROJECT
}
