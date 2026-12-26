#!/bin/sh
# padselect_pb.sh - the multi-boot launcher of a Pinball Brothers machine (PAD-2374, tools/pbio_emu/MULTIBOOT.md).
#
# Installed twice, as /game/padboot/pinprog and /game/padboot/vidprog: with a boot menu on the machine,
# /etc/pinball.conf says gamedir=/game/padboot, so the machine's own S02pinprog and S11vidprog start these two instead
# of the game's.  They run in every order and again whenever the machine restarts one of them:
#
#   vidprog   (S11, the X server is up) makes the folder of every version builds.txt names that is not there yet, shows
#             the menu (dpselect; the flippers and START through pbiosw), notes what was picked, becomes the picked
#             version's vidprog
#   pinprog   (S02) waits for the note, so the board is the menu's alone until then, and becomes that version's pinprog
#
#   /game/<title>/            the first game, where the maker's own updates go too
#   /game/<title>-<version>/  another version: hard links to the pictures, films and sounds it shares with the first
#                             game, its own programs, and its own nvram/ (settings, scores)
#   /game/padboot/            the menu, files/<version>/, removed/<version>.txt; `current` -> the folder that plays
#   /tmp/padboot.<boot id>    the note: one pick for each power-up
#
# EVERY FAILURE ENDS ON THE FIRST GAME: no menu program, a menu that dies or hangs, no screen (pinprog waits a minute
# and a half for one), a version whose folder cannot be made.
#
# POSIX sh (the machine's is busybox).  It runs as root: every recursive delete names its folder with ${x:?}.
#
# PADSELECT_DIR, PADSELECT_TMP and PADSELECT_BOARD ("<tty> <tty>") move what it uses, for the tests;
# PADSELECT_MENU_ARGS adds arguments to dpselect; PADSELECT_WAIT is pinprog's patience in seconds, PADSELECT_XWAIT vidprog's
# for the screen in fifths of one.
ME=${0##*/}
B=${PADSELECT_DIR:-/game/padboot}
GAMES=${B%/*}
TMP=${PADSELECT_TMP:-/tmp}
CONF=$B/images.conf
LOG=$B/padselect.log
T=$(sed -n 's/^title=\([a-z0-9]*\)$/\1/p' "$B/launch.conf" 2>/dev/null | head -n 1)
[ -n "$T" ] || { echo "$B/launch.conf names no game" >&2; sleep 5; exit 1; }
STOCK=$GAMES/$T
PICK=$TMP/padboot.$(cat /proc/sys/kernel/random/boot_id 2>/dev/null)

say() { echo "$(date '+%F %T') $ME: $*" >> "$LOG" 2>/dev/null; }
good_name() { case "$1" in ""|.*|stock|*[!A-Za-z0-9._-]*) return 1 ;; esac; }

decide() {      # the first one to say it wins: vidprog, or a pinprog that has waited long enough
    echo "$1" > "$PICK.$$"
    ln "$PICK.$$" "$PICK" 2>/dev/null && say "this power-up plays: $1 ($2)"
    rm -f "$PICK.$$"
    # a /tmp that takes neither: never a machine that waits for ever
    [ -f "$PICK" ] || { echo "$1" > "$PICK"; }
}

become_game() {
    v=$(cat "$PICK" 2>/dev/null)
    G=$STOCK
    if good_name "$v"; then
        if [ -f "$GAMES/$T-$v/.pad_build" ] && [ -f "$GAMES/$T-$v/$ME" ]; then G=$GAMES/$T-$v
        else say "$v has no $ME: the first game's"; fi
    fi
    [ "$(readlink "$B/current" 2>/dev/null)" = "$G" ] || { rm -f "$B/current"; ln -s "$G" "$B/current"; } 2>/dev/null
    # PAD's video modes and custom modes, for the version they were made for (what their own pinball.conf does)
    P=$STOCK/pad
    if [ -f "$P/padvm_pbio.so" ] && [ -d "$P/vm" ] && [ -f "$G/pinprog" ] \
        && [ "$(md5sum < "$G/pinprog" | cut -d' ' -f1)" = "$(cat "$P/pinprog.md5" 2>/dev/null)" ]; then
        export PADVM_DIR="$P/vm" LD_PRELOAD="$P/padvm_pbio.so"
    fi
    cd "$G" || exit 1
    exec "./$ME" "$@"
}

# ================================================================ pinprog: wait for the pick
if [ "$ME" = pinprog ]; then
    n=0; patience=$(( ${PADSELECT_WAIT:-90} * 5 ))
    while [ ! -f "$PICK" ]; do
        m=$(cat "$PICK.menu" 2>/dev/null)
        if [ -n "$m" ] && kill -0 "$m" 2>/dev/null; then n=0        # the menu's own countdown ends it
        else
            n=$((n + 1))
            [ "$n" -ge "$patience" ] && decide stock "no menu came up"
        fi
        sleep 0.2
    done
    become_game "$@"
fi
[ "$ME" = vidprog ] || { echo "run as pinprog or vidprog" >&2; exit 2; }
[ -f "$PICK" ] && become_game "$@"

# ================================================================ vidprog: the menu
echo $$ > "$PICK.menu"
rm -f "$TMP"/padboot.buttons.* "$TMP"/padboot.audio.* "$TMP"/padboot.choice.* 2>/dev/null
[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1" 2>/dev/null
menu=""; reader=""; player=""; BTN=$TMP/padboot.buttons.$$; FIFO=$TMP/padboot.audio.$$; CHOICE=$TMP/padboot.choice.$$
ended() {       # ended <pid>: gone, or stopped after two seconds
    [ -n "$1" ] || return 0
    kill "$1" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$1" 2>/dev/null || break; sleep 0.2; done
    kill -9 "$1" 2>/dev/null
    wait "$1" 2>/dev/null
}
# `S11vidprog stop` kills this by name, and by force a tenth of a second later
trap 'kill -9 $menu $reader $player 2>/dev/null; exit 1' TERM INT HUP
play() {        # play <version> <why> <the program's arguments...>
    pv=$1; pw=$2; shift 2
    decide "$pv" "$pw"
    become_game "$@"
}
say "menu for $STOCK"

# ---- 1. the versions' folders
#: files the games only read stay shared; everything else is copied, so nothing one version writes reaches another
make_build() {  # make_build <version> <the rest of its line in builds.txt>
    W=$GAMES/$T-$1; part=$W.partial; F=$B/files/$1; stamp=$2
    [ ! -d "$W" ] && [ -d "$W.old" ] && mv "$W.old" "$W"        # the power went between two steps below
    [ -n "$stamp" ] && [ "$(cat "$W/.pad_build" 2>/dev/null)" = "$stamp" ] && return 0
    [ -d "$F" ] || { say "$1: no $F"; return 1; }
    say "$1: making its folder"
    rm -rf "${part:?}"
    cp -al "$STOCK" "$part" 2>>"$LOG" || return 1
    rm -rf "${part:?}/pad" "${part:?}/nvram"
    if [ -f "$B/removed/$1.txt" ]; then
        while IFS= read -r rel; do
            case "/$rel/" in //*|*/../*) continue ;; esac
            rm -f "${part:?}/${rel:?}"
        done < "$B/removed/$1.txt"
    fi
    ( cd "$F" && find . -type f ) | while IFS= read -r rel; do
        d=$part/${rel%/*}
        [ -d "$d" ] || mkdir -p "$d" || exit 1
        rm -f "${part:?}/${rel:?}"
        ln "$F/$rel" "$part/$rel" 2>/dev/null || cp -p "$F/$rel" "$part/$rel" || exit 1
    done || return 1
    find "$part" -type f ! -name '*.png' ! -name '*.jpg' ! -name '*.mp4' ! -name '*.ogg' ! -name '*.wav' \
        ! -name '*.mp3' ! -name '*.ttf' | while IFS= read -r f; do
        cp -p "$f" "$f.padcopy" && mv -f "$f.padcopy" "$f" || exit 1
    done || return 1
    # its own settings: the ones it has, or a copy of those it had as an older version (carry.txt), or of the first game's
    from=$STOCK/nvram
    if [ -d "$W/nvram" ]; then from=$W/nvram
    else
        for old in $(awk -v v="$1" '$1 == v { $1 = ""; print }' "$B/carry.txt" 2>/dev/null); do
            good_name "$old" && [ -d "$GAMES/$T-$old/nvram" ] || continue
            from=$GAMES/$T-$old/nvram; say "$1: its settings and scores come from $old"
            break
        done
    fi
    if [ -d "$from" ]; then cp -RpL "$from" "$part/nvram" 2>>"$LOG" || return 1
    else mkdir "$part/nvram" || return 1; fi        # the game saves nothing without the folder
    echo "$stamp" > "$part/.pad_build" || return 1
    sync
    rm -rf "${W:?}.old"
    [ ! -d "$W" ] || mv "$W" "$W.old" || return 1
    mv "$part" "$W" || return 1
    rm -rf "${W:?}.old"
    say "$1: made"
}
known=" "
# when this update was unpacked: running the stick again makes the folders again, from an install that got to its end
when=$(stat -c %Z "$B/builds.txt" 2>/dev/null)
if [ -f "$B/builds.txt" ]; then
    while read -r v stamp; do
        case "$v" in ""|\#*) continue ;; esac
        good_name "$v" || { say "builds.txt: '$v' is no version's name"; continue; }
        if make_build "$v" "$stamp $when"; then known="$known$v "
        else rm -rf "${GAMES:?}/$T-${v:?}.partial"; say "$v: cannot make its folder: left out"; fi
    done < "$B/builds.txt"
fi
# versions an earlier menu had: their settings stay (the version may come back), the rest makes room
if [ "$known" != " " ]; then
    for W in "$GAMES/$T"-*; do
        [ -f "$W/.pad_build" ] || continue
        v=${W#"$GAMES/$T-"}
        good_name "$v" || continue
        grep -q "^$v " "$B/builds.txt" && continue
        say "$v: no longer in the menu: only its settings stay"
        rm -f "${W:?}/.pad_build"
        for e in "$W"/* "$W"/.[!.]*; do
            [ "$e" = "$W/nvram" ] || [ ! -e "$e" ] || rm -rf "${e:?}"
        done
        rm -rf "${B:?}/files/${v:?}"; rm -f "$B/removed/$v.txt"
    done
fi

# ---- 2. the menu
n=$(grep -c '^image=' "$CONF" 2>/dev/null)
[ "${n:-0}" -ge 2 ] || play stock "${n:-0} cards in the menu" "$@"
[ -f "$B/dpselect" ] || play stock "no menu program" "$@"
timeout_s=$(sed -n 's/^timeout=\([0-9][0-9]*\).*/\1/p' "$CONF" | tail -n 1)
[ -n "$timeout_s" ] || timeout_s=15
[ "$timeout_s" -gt 0 ] || timeout_s=86400

export DISPLAY="${DISPLAY:-:0}"
i=0             # S11 starts the X server and this in the same second
while [ ! -S "/tmp/.X11-unix/X${DISPLAY#*:}" ] && [ "$i" -lt "${PADSELECT_XWAIT:-100}" ]; do sleep 0.2; i=$((i + 1)); done

L=$(sed -n 's/^L=\([0-9]*\)$/\1/p' "$B/launch.conf"); R=$(sed -n 's/^R=\([0-9]*\)$/\1/p' "$B/launch.conf")
S=$(sed -n 's/^S=\([0-9]*\)$/\1/p' "$B/launch.conf")
rm -f "$BTN" "$FIFO" "$CHOICE"
mkfifo "$BTN" 2>/dev/null || { say "cannot make the button pipe: no buttons"; BTN=/dev/null; }
AUDIO=none
if grep -q '^sound_[a-z]*=[^ ]' "$CONF" || awk -F'|' '/^image=/ { for (i = 6; i <= 7; i++) if ($i != "" && $i != "none") f = 1 }
        END { exit !f }' "$CONF"; then
    if command -v aplay >/dev/null 2>&1 && mkfifo "$FIFO" 2>/dev/null; then
        aplay -q -t raw -f S16_LE -r 44100 -c 2 -B 80000 -F 20000 "$FIFO" </dev/null >/dev/null 2>&1 &
        player=$!
        AUDIO=fifo:$FIFO
    else say "no aplay: the menu is silent"; fi
fi
say "menu: $n versions, countdown ${timeout_s}s, buttons L=$L R=$R S=$S"
tries=0
while :; do
    if [ "$BTN" != /dev/null ]; then    # it ends with the menu it writes to
        # shellcheck disable=SC2086
        "$B/pbiosw" "L=$L" "R=$R" "S=$S" ${PADSELECT_BOARD:-/dev/ttyACM0 /dev/ttyUSB0} > "$BTN" 2>>"$B/buttons.log" &
        reader=$!
    fi
    # shellcheck disable=SC2086
    "$B/dpselect" --input pipe --conf "$CONF" --out "$CHOICE" --last "$B/last" --log "$B/dpselect.log" \
        --audio "$AUDIO" --font "$B/font.ttf" --media "$B/media" --no-invert ${PADSELECT_MENU_ARGS:-} \
        < "$BTN" >/dev/null 2>&1 &
    menu=$!
    i=0
    while kill -0 "$menu" 2>/dev/null && [ "$i" -lt $(((timeout_s + 60) * 5)) ]; do sleep 0.2; i=$((i + 1)); done
    ended "$menu"; menu=""
    ended "$reader"; reader=""          # the board is the game's next
    # one that is gone at once found no screen yet: X is still starting
    [ -s "$CHOICE" ] || [ "$i" -gt 10 ] || [ "$tries" -ge 4 ] && break
    tries=$((tries + 1)); sleep 1
done
if [ -n "$player" ]; then               # and so is the sound card
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$player" 2>/dev/null || break; sleep 0.2; done
    ended "$player"; player=""
fi
choice=$(head -c 16 "$CHOICE" 2>/dev/null | tr -dc '0-9')
rm -f "$CHOICE" "$FIFO"; [ "$BTN" = /dev/null ] || rm -f "$BTN"
case "$choice" in ''|???*) play stock "the menu ended without a choice" "$@" ;; esac
v=$(sed -n 's/^image=\([^|]*\).*/\1/p' "$CONF" | sed -n "$((choice + 1))p")
[ "$v" = stock ] && play stock picked "$@"
case "$known" in *" $v "*) play "$v" picked "$@" ;; esac
play stock "card $choice ($v) has no folder" "$@"
