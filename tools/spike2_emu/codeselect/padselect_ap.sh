#!/bin/bash
# padselect.sh - the multi-boot launcher of an American Pinball machine (PAD-2374, tools/ap_emu/MULTIBOOT.md).
#
# The game's own launcher starts this at every start-up (mkapmulti.py puts the lines at its top):
#
#   padselect.sh menu
#       makes the folder of every version builds.txt names that is not there yet, shows the boot menu (dpselect on the
#       game's X server; the flippers and START through apsw.py on the game's own Python), and leaves the picked
#       version's name in pad/boot/start.  No name there = the first game, which goes on starting as it always has.
#
#   padselect.sh run <version> <folder it was started in> <command...>
#       run by `unshare -m`: lays the version's folder over the game's and its own settings over local_config, for
#       this process and what it starts alone, and becomes the game's own command.
#
#   /game/<title>/            the first game; pad/boot/ the menu and the other versions' files
#   /game/<title>/pad/boot/builds/<version>/   a version's whole folder: hard links to what it shares
#   /game/local_config/       the first game's settings and scores, as ever
#   /game/pad_boot/<version>/local_config/     another version's; a copy of the first game's when it first runs.  Out
#                             of the game's folder, so the maker's next update does not take them away
#
# EVERY FAILURE ENDS ON THE FIRST GAME: no menu program, a menu that dies or hangs (stopped after its own countdown and
# a minute), a version that cannot be made or laid over.
#
# This runs as root: every recursive delete names its folder with ${x:?}, so an empty name stops the script instead.
#
# PADSELECT_PROCSW replaces the button reader (the rig, the tests); PADSELECT_MENU_ARGS adds arguments to dpselect;
# PADSELECT_AUDIO_PLAYER replaces aplay; PADSELECT_UNSHARE replaces unshare.
B=$(cd "$(dirname "$0")" && pwd)
[ -n "$B" ] || exit 1
D=$(dirname "$(dirname "$B")")
BASE=$(dirname "$D")
LC=$BASE/local_config
KEEP=$BASE/pad_boot
CONF=$B/images.conf
UNSHARE=${PADSELECT_UNSHARE:-unshare}
mkdir -p "$KEEP" 2>/dev/null
LOG=$KEEP/padselect.log

good_name() { case "$1" in ""|.*|stock|*[!A-Za-z0-9._-]*) return 1 ;; esac; }

# ================================================================ run
if [ "${1:-}" = run ]; then
    exec 3>>"$LOG" || exec 3>/dev/null
    say() { echo "$(date '+%F %T') $*" >&3; }
    v=$2; cwd=$3
    shift 3
    W=$B/builds/$v
    # a program of the game that is running already (Hot Wheels' and Tank's video player, started before the game) is
    # the first game's: this version's own takes its place, started the same way
    again=()
    stop_players() {
        local p id exe
        for p in /proc/[0-9]*; do
            id=${p#/proc/}
            exe=$(readlink "$p/exe" 2>/dev/null) || continue
            case "$exe" in "$D"/*) ;; *) continue ;; esac
            [ "$id" = "$$" ] && continue
            again+=("$id")
            cat "$p/cmdline" > "/tmp/padboot.$id.cmd"
            readlink "$p/cwd" > "/tmp/padboot.$id.cwd"
            readlink "$p/fd/1" > "/tmp/padboot.$id.out"
            say "stopping $exe (pid $id)"
            kill "$id" 2>/dev/null
        done
        for id in "${again[@]}"; do
            for _ in 1 2 3 4 5 6 7 8 9 10; do [ -d "/proc/$id" ] || break; sleep 0.1; done
            kill -9 "$id" 2>/dev/null
        done
    }
    start_players() {
        local id out cmd a
        for id in "${again[@]}"; do
            cmd=()
            while IFS= read -r -d '' a; do cmd+=("$a"); done < "/tmp/padboot.$id.cmd"
            out=$(cat "/tmp/padboot.$id.out")
            case "$out" in /*) [ -e "$out" ] || out=/dev/null ;; *) out=/dev/null ;; esac
            ( cd "$(cat "/tmp/padboot.$id.cwd")" 2>/dev/null; exec 3>&-; exec "${cmd[@]}" >>"$out" 2>&1 </dev/null ) &
            say "started ${cmd[*]}"
        done
        sleep 0.2
        for id in "${again[@]}"; do rm -f "/tmp/padboot.$id.cmd" "/tmp/padboot.$id.cwd" "/tmp/padboot.$id.out"; done
    }
    stop_players
    ok=0
    if good_name "$v" && [ -d "$W" ] && [ -d "$KEEP/$v/local_config" ] && [ -d "$LC" ]; then
        if mount --bind "$KEEP/$v/local_config" "$LC" 2>&3; then
            if mount --bind "$W" "$D" 2>&3; then ok=1; else umount "$LC" 2>&3; fi
        fi
    fi
    if [ "$ok" = 1 ]; then
        export PAD_BOOT=$v
        say "running $v"
    else
        export PAD_BOOT=stock
        rm -f "$B/start"        # the name of the version that plays (core/maker_machines.py AP_CONFIG)
        say "cannot lay $v over the game: the first game starts"
    fi
    start_players
    cd "$cwd" 2>/dev/null || cd "$D" || exit 1
    exec 3>&-
    exec "$@"
fi

# ================================================================ menu
[ "${1:-}" = menu ] || { echo "usage: padselect.sh menu | run <version> <folder> <command...>" >&2; exit 2; }
[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1" 2>/dev/null
{ exec 3>>"$LOG"; } 2>/dev/null || exec 3>/dev/null
say() { echo "$(date '+%F %T') $*" >&3; }
first_game() { say "the first game: $*"; exit 0; }
say "menu in $D"
rm -f "$B/start"
[ -f "$CONF" ] || first_game "no $CONF"

# ---- 1. the versions' folders ---------------------------------------------
#: files the games only read, shared as hard links; everything else is copied, so nothing a version writes reaches
#: another one through a link
SHARED="png|pngx|jpg|jpeg|bmp|gif|psd|mp4|mov|avi|mkv|webm|ogv|m4a|ogg|wav|mp3|flac|ttf|ttc|otf|dmd|lampshow|rgbshow|zip|rar|deb|so"
make_build() {  # make_build <version> <the rest of its line in builds.txt>
    local v=$1 stamp=$2 W=$B/builds/$1 part=$B/builds/$1.partial rel e
    [ -n "$stamp" ] && [ "$(cat "$W/.pad_build" 2>/dev/null)" = "$stamp" ] && return 0
    [ -d "$B/files/$v" ] || { say "$v: no files/$v"; return 1; }
    say "$v: making its folder"
    rm -rf "${part:?}" "${W:?}"
    mkdir -p "$part/pad" || return 1
    for e in "$D"/* "$D"/.[!.]*; do
        { [ -e "$e" ] || [ -L "$e" ]; } || continue
        [ "$e" = "$D/pad" ] || cp -al "$e" "$part/" || return 1
    done
    for e in "$D"/pad/*; do
        [ -e "$e" ] || continue
        [ "$e" = "$B" ] || cp -al "$e" "$part/pad/" || return 1
    done
    while IFS= read -r rel; do
        case "/$rel/" in //*|*/../*) continue ;; esac
        rm -f "${part:?}/${rel:?}"
    done < "$B/removed/$v.txt"
    cp -al --remove-destination "$B/files/$v/." "$part/" || return 1
    mkdir "$part/.pad_copies" || return 1
    ( cd "$part" && find . -path ./.pad_copies -prune -o -type f -links +1 -regextype posix-extended \
        ! -iregex ".*\.($SHARED)" -print0 | xargs -0 -r cp -a --parents -t .pad_copies ) || return 1
    cp -al --remove-destination "$part/.pad_copies/." "$part/" || return 1
    rm -rf "${part:?}/.pad_copies"
    # what the machine's updater does after it unpacks: programs may run, and the settings links point where they did
    ( cd "$D" && find . -path ./pad/boot -prune -o -type f -perm -u+x -print0 ) \
        | ( cd "$part" && while IFS= read -r -d '' e; do [ -f "$e" ] && chmod +x "$e"; done )
    ( cd "$part" && find . -maxdepth 2 -type f \( -name apiav -o -name apiav.pad \) -exec chmod +x {} + )
    ( cd "$D" && find . -maxdepth 2 -type l -print0 ) | while IFS= read -r -d '' e; do
        rm -rf "${part:?}/${e:?}"
        cp -a "$D/$e" "$part/$e"
    done
    echo "$stamp" > "$part/.pad_build"
    mv "$part" "$W" || return 1
    sync
    say "$v: made"
}
known=" "
while read -r v stamp; do
    case "$v" in ""|\#*) continue ;; esac
    good_name "$v" || { say "builds.txt: '$v' is no version's name"; continue; }
    make_build "$v" "$stamp" && known="$known$v " || { rm -rf "${B:?}/builds/${v:?}.partial"; say "$v: cannot make its folder: left out"; }
done < <(cat "$B/builds.txt" 2>/dev/null)

targets=()
while IFS= read -r line; do
    case "$line" in image=*) f=${line#image=}; targets+=("${f%%|*}") ;; esac
done < "$CONF"
n=${#targets[@]}
[ "$n" -ge 2 ] || first_game "$n cards in the menu"
[ -f "$B/dpselect" ] || first_game "no menu program"
chmod +x "$B/dpselect" 2>/dev/null

# ---- 2. the menu -----------------------------------------------------------
timeout_s=$(sed -n 's/^timeout=\([0-9][0-9]*\).*/\1/p' "$CONF" | tail -1)
[ -n "$timeout_s" ] || timeout_s=15
[ "$timeout_s" -gt 0 ] 2>/dev/null || timeout_s=600

has_sound() {
    grep -qE '^sound_(move|confirm)=[^[:space:]]' "$CONF" && return 0
    awk -F'|' '/^image=/ { for (i = 6; i <= 7; i++) if ($i != "" && $i != "none") f = 1 } END { exit !f }' "$CONF"
}
AUDIO=none; FIFO=""; player=""
start_player() {
    local play=${PADSELECT_AUDIO_PLAYER:-aplay}
    command -v "${play%% *}" >/dev/null 2>&1 || { say "sound: no ${play%% *}: the menu is silent"; return 0; }
    FIFO=$(mktemp -u /tmp/padselect.audio.XXXXXX) || return 0
    mkfifo -m 600 "$FIFO" 2>/dev/null || { say "sound: no pipe: the menu is silent"; FIFO=""; return 0; }
    timeout -k 2 $((timeout_s + 70)) $play -q -t raw -f S16_LE -r 44100 -c 2 -B 80000 -F 20000 \
        "$FIFO" </dev/null >/dev/null 2>>"$KEEP/audio.log" 3>&- &
    player=$!
    AUDIO="fifo:$FIFO"
}
stop_player() {     # the sound card is the game's next
    if [ -n "$player" ]; then
        for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$player" 2>/dev/null || break; sleep 0.2; done
        kill "$player" 2>/dev/null; wait "$player" 2>/dev/null
    fi
    [ -n "$FIFO" ] && rm -f "$FIFO"
    player=""; FIFO=""
}

L=""; R=""; S=""
while IFS='=' read -r k val; do
    case "$k" in L|R|S) case "$val" in *[!A-Za-z0-9/]*) ;; *) printf -v "$k" %s "$val" ;; esac ;; esac
done < <(cat "$B/launch.conf" 2>/dev/null)
CHOICE=$(mktemp -u /tmp/padselect.choice.XXXXXX) || first_game "no /tmp"
BTN=$(mktemp -u /tmp/padselect.buttons.XXXXXX)
reader=""
if mkfifo -m 600 "$BTN" 2>/dev/null; then
    if [ -n "${PADSELECT_PROCSW:-}" ]; then
        $PADSELECT_PROCSW L="$L" R="$R" S="$S" >"$BTN" 2>>"$KEEP/buttons.log" 3>&- &
    else
        # from the game's folder: a title may bring its own pinproc
        ( cd "$D" && exec "${PAD_BOOT_PY:-python2}" "$B/apsw.py" L="$L" R="$R" S="$S" ) \
            >"$BTN" 2>>"$KEEP/buttons.log" 3>&- &
    fi
    reader=$!
    say "buttons: L=$L R=$R S=$S, reader pid $reader"
else
    say "cannot make the button pipe: no buttons"; BTN=/dev/null
fi
if has_sound; then start_player; fi
say "menu: $n versions, countdown ${timeout_s}s"
timeout -k 5 $((timeout_s + 60)) "$B/dpselect" --input pipe --conf "$CONF" --out "$CHOICE" --last "$KEEP/last" \
    --log "$KEEP/dpselect.log" --audio "$AUDIO" --font "$B/font.ttf" --media "$B/media" --no-invert \
    ${PADSELECT_MENU_ARGS:-} <"$BTN" >/dev/null 2>&1 3>&-
rc=$?
if [ -n "$reader" ]; then       # the board is the game's next
    kill "$reader" 2>/dev/null
    for _ in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$reader" 2>/dev/null || break; sleep 0.1; done
    kill -9 "$reader" 2>/dev/null; wait "$reader" 2>/dev/null
fi
[ "$BTN" != /dev/null ] && rm -f "$BTN"
stop_player
choice=$(head -c 16 "$CHOICE" 2>/dev/null | tr -dc '0-9')
rm -f "$CHOICE"
say "menu exit $rc, choice '$choice'"
case "$choice" in ''|???*) first_game "no choice" ;; esac
[ "$choice" -lt "$n" ] || first_game "no card $choice"
v=${targets[$choice]}
[ "$v" = stock ] && first_game "picked"
case "$known" in *" $v "*) ;; *) first_game "$v is no version here" ;; esac
[ -f "$B/builds/$v/.pad_build" ] || first_game "$v has no folder"

# ---- 3. the picked version's settings, and the hand-over --------------------
[ -d "$LC" ] || first_game "no $LC: $v would have nowhere to keep its settings"
if [ ! -d "$KEEP/$v/local_config" ]; then
    rm -rf "${KEEP:?}/${v:?}/local_config.partial"
    # an updated version goes on with what it had as the older one (carry.txt), a new one with the first game's
    from=$LC; whose="the first game's"
    for old in $(awk -v v="$v" '$1 == v { $1 = ""; print }' "$B/carry.txt" 2>/dev/null); do
        good_name "$old" && [ -d "$KEEP/$old/local_config" ] || continue
        from=$KEEP/$old/local_config; whose="$old's"
        break
    done
    { mkdir -p "$KEEP/$v" && cp -a "$from" "$KEEP/$v/local_config.partial" \
        && mv "$KEEP/$v/local_config.partial" "$KEEP/$v/local_config"; } \
        || first_game "cannot make $v's own settings"
    sync
    say "$v: its settings start as a copy of $whose"
fi
"$UNSHARE" -m --propagation slave true 2>&3 || first_game "this machine cannot run $v beside the first game"
# what the first game's launcher does next, before another version takes its place: PAD's remote access follows the
# update that is installed, whichever version plays
[ -f "$D/padssh/pad-install" ] && /bin/sh "$D/padssh/pad-install" >/dev/null 2>&1
echo "$v" > "$B/start"
say "picked $v"
