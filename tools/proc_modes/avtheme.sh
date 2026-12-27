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

# began <mmdd from> <mmdd to>: the day (yyyymmdd) the run of those dates that $today falls in began; fails outside them.
# PAD-2577: a theme with dates is worn on those days, every year (padcalendar.h says how it goes).
in_year() {                     # <mmdd> <year>: 29 February is the 28th in a year without one
    if [ "$1" = 229 ] && { [ $(($2 % 4)) != 0 ] || { [ $(($2 % 100)) = 0 ] && [ $(($2 % 400)) != 0 ]; }; }; then echo 228; else echo "$1"; fi
}
began() {
    year=${today%????}; md=${today#????}; md=${md#0}
    a=${1#0}; b=${2#0}                  # no leading 0: that would be an octal number
    f=$(in_year "$a" "$year"); t=$(in_year "$b" "$year"); at=
    if [ "$f" -le "$t" ]; then
        [ "$md" -ge "$f" ] && [ "$md" -le "$t" ] && at=$year
    elif [ "$md" -ge "$f" ]; then at=$year
    elif [ "$md" -le "$t" ]; then at=$((year - 1))
    fi
    [ -n "$at" ] && printf '%s%04d\n' "$at" "$(in_year "$a" "$at")"
}
# worn: "<theme>:<the day its run began>" of the theme whose dates hold today, and the operator has not picked another since they began; else nothing
worn() {
    [ "${today%????}" -ge 2024 ] || return 0            # an earlier year is a clock nobody set
    while IFS=$TAB read -r kind n from to; do
        [ "$kind" = dates ] || continue
        day=$(began "$from" "$to") || continue
        case ,$skip, in *,"$n:$day",*) continue ;; esac
        echo "$n:$day"
        return 0
    done < "$pad/modes/themes.cfg"
}
saved() { sed -n "s/^ *$1 *= *\([0-9:,]*\).*/\1/p" "$set" 2>/dev/null | tail -n 1; }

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
    today=$(date +%Y%m%d); skip=$(saved theme_skip); on=
    [ -f "$pad/modes/themes.cfg" ] && on=$(worn)
    if [ -n "$on" ]; then               # its music with it, unless the operator picked another during these dates
        theme=${on%:*}
        m=$(sed -n "s/^music$TAB$theme$TAB\([0-9][0-9]*\).*/\1/p" "$pad/modes/themes.cfg" | tail -n 1)
        case ,$(saved music_skip), in *,"$on",*) m= ;; esac
        [ -n "$m" ] && music=$m
    fi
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
