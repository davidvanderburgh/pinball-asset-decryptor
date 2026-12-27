#!/bin/sh
# PAD-2497: avtheme.sh <pad folder> <program> [args...]
# An American Pinball apiav title's themes: apiav takes its assets folder as "-d <folder>" and is started before the
# game.  With themes.cfg or sounds.cfg in <pad>/modes, it is given a folder of links instead: the game's own assets,
# with the saved theme's pictures and clips and the saved music mode's sounds over them.  padmodes_proc.py points the
# links at others when the operator changes the row.  Anything wrong here and the program starts as it was asked to.
pad=$1; shift
cfg=
for f in themes sounds; do [ -f "$pad/modes/$f.cfg" ] && cfg="$cfg $f"; done
tree=/tmp/pad-avtheme-$(id -u)
TAB=$(printf '\t')

# mk <folder under assets>: a real folder in the tree, everything in it a link to the game's own.  Its parents first:
# through a parent that is still a link, the folder there is the game's own, and nothing may be written in that.
mk() {
    case $1 in ..|../*|*/..|*/../*) return 1 ;; esac
    case $1 in */*) mk "${1%/*}" || return 1 ;; esac
    if [ -L "$tree/$1" ]; then
        [ -d "$real/$1" ] && rm -f "$tree/$1" && mkdir "$tree/$1" && ln -s "$real/$1"/* "$tree/$1/" || return 1
    fi
    [ -d "$tree/$1" ] && [ "$(cd "$tree/$1" && pwd -P)" = "$(cd "$tree" && pwd -P)/$1" ]
}

build() {
    real=$(cd "$1" 2>/dev/null && pwd) || return 1
    game=$(cd "$pad/.." && pwd) || return 1
    set=$game/config/pad_settings.cfg
    [ -d "$game/config" ] || set=$game/pad_settings.cfg
    theme=$(sed -n 's/^ *theme *= *\([0-9][0-9]*\).*/\1/p' "$set" 2>/dev/null | tail -n 1)
    music=$(sed -n 's/^ *musicmode *= *\([0-9][0-9]*\).*/\1/p' "$set" 2>/dev/null | tail -n 1)
    rm -rf "$tree"
    mkdir "$tree" && ln -s "$real"/* "$tree/" || return 1
    for f in $cfg; do
        while IFS=$TAB read -r kind n key file; do
            case $kind in picture|clip) on=${theme:-1} ;; set) on=${music:-1} ;; *) continue ;; esac
            rel=${key#*assets/}
            case $rel in */*) mk "${rel%/*}" || continue ;; esac
            [ "$n" = "$on" ] && [ -L "$tree/$rel" ] && [ -f "$pad/modes/$f/$file" ] && ln -sfn "$pad/modes/$f/$file" "$tree/$rel"
        done < "$pad/modes/$f.cfg"
    done
    printf '%s\n' "$real" > "$tree/.pad_real"
}

if [ -n "$cfg" ]; then
    prog=$1; shift
    left=$#; was=
    while [ "$left" -gt 0 ]; do                 # the arguments again, the one after -d changed
        a=$1; shift; left=$((left - 1))
        if [ "$was" = -d ] && build "$a"; then set -- "$@" "$tree"; else set -- "$@" "$a"; fi
        was=$a
    done
    exec "$prog" "$@"
fi
exec "$@"
