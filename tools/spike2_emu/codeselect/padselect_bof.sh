#!/bin/bash
# padselect.sh - the Barrels of Fun multi-boot hook (PAD-342).
#
# A multi-boot update puts this in /home/pinball/extracted/decrypt/padselect/
# and one line into ~/.bash_profile, just before the profile's loop starts the
# game: on the console, this runs first.  It shows the boot menu (bofselect,
# the same menu a Stern card and a JJP machine show), and then makes the
# chosen program THE program: /home/pinball/craze/GDCraze.x86_64, which the
# profile's ./startgame runs exactly as it always has.
#
#   images.conf   image=<program>|<title>|<subtitle>...  <program> is a file
#                 in extracted/decrypt/: GDCraze.x86_64 (image 0, the one BOF's
#                 updater installed) or pad_image1.bin ... (the install step
#                 rebuilt them, pad_install.sh)
#   programs      "<index> <file> <size> <md5> [<delta>]" per image, the
#                 builder's record; the size is what this checks every boot
#
# HOW A PROGRAM BECOMES THE GAME: a hard link.  craze/GDCraze.x86_64 is
# removed and linked to the chosen file - instant, no copy, no space - and
# craze/GAMEFILESIZE gets its size, so the profile's own check ("is the game
# the size the updater recorded?") is satisfied and never copies image 0 back
# over it.  The REMOVE comes first, always: a copy onto a hard link would
# write through it into the other image's file.
#
# EVERY FAILURE ENDS ON IMAGE 0, the machine's stock behaviour: no conf, one
# image, an update in progress, no menu program, a menu that dies or hangs
# (it is killed after its own timeout and a minute), a choice that names no
# usable program, a link that fails.  This script never exits non-zero into
# the profile and never blocks it.
#
# The root filesystem may be mounted read-only (BOF's game remounts it rw only
# around its own saves); when it is, it is made writable for the swap and put
# back read-only after.
#
# THE SWAP RUNS AS pinball, BUT BOF'S UPDATER RUNS AS ROOT (PAD-506).  A
# craze/GAMEFILESIZE the updater created is root's, so writing the size failed
# and every choice ended on image 0; an image the install step rebuilt is
# root's too, and a Linux that protects hard links will not let pinball link
# it, so it was copied (4 GB, every boot).  Before the menu opens, both are
# given to the user this runs as, with pinball's passwordless sudo.
#
# SETTINGS AND SCORES (PAD-2500).  An image with a scores= or hiscores= line in
# the conf keeps its own beside the game's folder; the store is bind-mounted over
# app_userdata/GDCraze for as long as the machine is on, so without this script the
# game is back on the shared folder.
#
# SOUND.  The menu mixes its own sounds (44100 Hz stereo, 16 bit), but it is
# one static program and cannot load the machine's sound library, so it
# streams the mix into a pipe (--audio fifo:) and the machine's own aplay
# plays it on the USB sound card the game uses.  The player starts only when
# the conf names a sound, and it is stopped and WAITED FOR before the game
# starts, so the game's sound server finds the card free.  No aplay, or no
# card: the menu is silent and nothing else changes.  aplay keeps an 80 ms
# buffer (-B), not its default half second, and the menu's mix runs 40 ms
# ahead of the clock (the BOF build's FIFO_LEAD_MS): together they are the
# lag between a flipper and its click, which was a second (David, 2026-10-04).
#
# PADSELECT_MOUNT / PADSELECT_UMOUNT replace mount and umount (the tests);
# PADSELECT_HOME moves /home/pinball (the tests); PADSELECT_NO_SUDO=1 runs the
# menu without sudo; PADSELECT_AUDIO_PLAYER replaces aplay (the tests) and
# PADSELECT_AUDIO_DEV names the ALSA device (default: the first USB sound card,
# else card 0).
H=${PADSELECT_HOME:-/home/pinball}
D=$H/extracted/decrypt
P=$D/padselect
CONF=$P/images.conf
PROGS=$P/programs
GAME=$H/craze/GDCraze.x86_64
SIZEF=$H/craze/GAMEFILESIZE
CHOICE=${PADSELECT_CHOICE:-/tmp/padselect.choice}
LOG=$P/padselect.log

[ -f "$CONF" ] || exit 0
[ -f "$LOG" ] && mv -f "$LOG" "$LOG.1" 2>/dev/null
{ exec 3>>"$LOG"; } 2>/dev/null || exec 3>/dev/null
exec 2>&3                         # nothing of this reaches the console the menu draws on
say() { echo "$(date '+%F %T') $*" >&3; }

SUDO=""
if [ -z "${PADSELECT_NO_SUDO:-}" ] && [ "$(id -u)" != "0" ] && command -v sudo >/dev/null 2>&1 \
   && sudo -n true 2>/dev/null; then
    SUDO="sudo -n"
fi

# ---- own settings and scores: this maker's folders and files ----------------------
ST_SHARED=$H/.local/share/godot/app_userdata/GDCraze
ST_DIR=$ST_SHARED.pad
ST_MOUNT=${PADSELECT_MOUNT:-mount}
ST_UMOUNT=${PADSELECT_UMOUNT:-umount}
st_log() { say "$*"; }
# the score files in store $1: the game's, and those of PAD's modes
st_files() {
    ( cd "$1" 2>/dev/null || exit 1
      for f in user_data* pad_coop.scores pad_scores_*; do [ -f "$f" ] && echo "./$f"; done; : )
}
# the machine's own values: the credits, and the sections of the settings named here.
# Nothing of either file is ever logged (the network section holds the Wi-Fi password).
st_machine() {   # st_machine FROM TO
    local f b bad=0 new=$ST_DIR/state/merge
    for f in "$1"/credit_data*; do
        [ -f "$f" ] || continue
        b=${f##*/}
        { $SUDO cp -a "$f" "$2/$b.padnew" && $SUDO mv -f "$2/$b.padnew" "$2/$b"; } 2>/dev/null || bad=1
    done
    for f in "$1"/user_settings*.cfg; do
        [ -f "$f" ] || continue
        b=${f##*/}
        [ -f "$2/$b" ] || continue
        ( umask 077; $SUDO awk '
            function own(s) { return s ~ /^\[(pricing|coils|servos|network|topper|audio)\][ \t\r]*$/ }
            /^\[[A-Za-z0-9_ ]+\][ \t\r]*$/ { sec = $0; sub(/[ \t\r]+$/, "", sec); m = own(sec) }
            NR == FNR { if (m) { if (!(sec in t)) order[++k] = sec; t[sec] = t[sec] $0 "\n" } next }
            FNR == 1 && !/^\[/ { m = 0 }
            m && (sec in t) { if (!(sec in done)) { printf "%s", t[sec]; done[sec] = 1 } next }
            { print }
            END { for (i = 1; i <= k; i++) if (!(order[i] in done)) printf "%s%s", "\n", t[order[i]] }
        ' "$f" "$2/$b" > "$new" ) 2>/dev/null || { bad=1; continue; }
        [ -s "$new" ] || { bad=1; continue; }
        { $SUDO cp -a "$2/$b" "$2/$b.padnew" && $SUDO tee "$2/$b.padnew" < "$new" >/dev/null \
            && $SUDO mv -f "$2/$b.padnew" "$2/$b"; } 2>/dev/null || bad=1
    done
    rm -f "$new"
    return $bad
}
st_modes() { :; }      # PAD's mode scores are in the store here, with the game's

# >>> own settings and scores (PAD-2500) - the same text in padselect.sh (JJP) and
# padselect_bof.sh (BoF); codeselect/test/padselect_stores_test.sh holds them alike.
#
# The conf says which images keep things of their own, in a Spike card's words:
#     scores=<N>|<name>      image N has a settings store <name> of its own
#     hiscores=<N>|<table>   image N plays into the high-score table <table>
# No scores= line: the machine's own folder ($ST_SHARED), as ever.  No hiscores= line:
# the table goes with the store.  A conf with neither changes nothing here.
#
#     $ST_DIR/stores/<name>   a store: first a copy of the shared folder, then
#                             bind-mounted over it while its image runs, so the game and
#                             the maker's scripts find it at the path they know
#     $ST_DIR/scores/<table>  a table's score files, as they were when another took over
#     $ST_DIR/state/last      "<store>|<table>" of the last boot
#     $ST_DIR/state/held.<store>   the table whose scores are in that store now
#     $ST_DIR/state/from.<table>   the store that table was saved from
#
# The machine's values (volume, prices, credits, coil strengths, network) follow the
# machine: they are copied from the store used last into the one used now (st_machine).
# "loading" in held.<store> says a hand-over was cut off by the power: what is in that
# store is not saved over a table, and the table is loaded again.
st_name() {   # st_name KEY N -> the name on that line ("" = none, or not a name)
    _v=$(tr -d '\r' < "$CONF" 2>/dev/null | awk -F'|' -v k="$1" -v want="$2" '
        { key = $1; sub(/=.*/, "", key); gsub(/[ \t]/, "", key)
          if (key != k) next
          i = $1; sub(/^[^=]*=/, "", i); gsub(/[ \t]/, "", i); gsub(/[ \t]/, "", $2)
          if (i == want) g = $2 }
        END { print g }')
    st_good "$_v" && echo "$_v"
    return 0
}
st_good() { case "$1" in ""|.*|*[!A-Za-z0-9._-]*) return 1 ;; esac; return 0; }
st_path() { if [ -n "$1" ]; then echo "$ST_DIR/stores/$1"; else echo "$ST_SHARED"; fi; }
st_get() { head -n 1 "$ST_DIR/state/$1" 2>/dev/null; }
st_put() { echo "$2" > "$ST_DIR/state/$1.new" 2>/dev/null && mv -f "$ST_DIR/state/$1.new" "$ST_DIR/state/$1" 2>/dev/null; }
st_held() {   # the table in store $1; the shared folder starts as the shared table
    _h=$(st_get "held.$1")
    [ -n "$_h" ] || [ -n "$1" ] || _h=shared
    echo "$_h"
}
st_copy() {   # st_copy FROM TO: a whole folder, under a name of its own until it is all there
    $SUDO rm -rf "$2.new" 2>/dev/null
    $SUDO cp -a "$1" "$2.new" 2>/dev/null || { $SUDO rm -rf "$2.new" 2>/dev/null; return 1; }
    sync
    $SUDO rm -rf "$2" 2>/dev/null
    $SUDO mv "$2.new" "$2" 2>/dev/null
}
st_save() {   # st_save FOLDER TABLE: the score files in FOLDER are TABLE's
    _t=$ST_DIR/scores/$2
    $SUDO rm -rf "$_t.new" 2>/dev/null
    $SUDO mkdir -p "$_t.new" 2>/dev/null || return 1
    st_files "$1" > "$ST_DIR/state/list" 2>/dev/null || return 1
    while IFS= read -r _f; do
        $SUDO mkdir -p "$_t.new/${_f%/*}" 2>/dev/null
        $SUDO cp -a "$1/$_f" "$_t.new/$_f" </dev/null 2>/dev/null || { $SUDO rm -rf "$_t.new"; return 1; }
    done < "$ST_DIR/state/list"
    sync
    $SUDO rm -rf "$_t" 2>/dev/null
    $SUDO mv "$_t.new" "$_t" 2>/dev/null
}
st_load() {   # st_load TABLE FOLDER: TABLE's score files and no others into FOLDER
    st_files "$2" > "$ST_DIR/state/list" 2>/dev/null || return 1
    while IFS= read -r _f; do $SUDO rm -rf "$2/$_f" </dev/null 2>/dev/null; done < "$ST_DIR/state/list"
    st_files "$ST_DIR/scores/$1" > "$ST_DIR/state/list" 2>/dev/null || return 1
    while IFS= read -r _f; do
        $SUDO mkdir -p "$2/${_f%/*}" 2>/dev/null
        $SUDO cp -a "$ST_DIR/scores/$1/$_f" "$2/$_f" </dev/null 2>/dev/null || return 1
    done < "$ST_DIR/state/list"
}
st_saved() {   # table $1's saved scores; a save the power cut between its two renames counts
    [ -d "$ST_DIR/scores/$1" ] && return 0
    [ -d "$ST_DIR/scores/$1.new" ] && [ "$(st_get "from.$1")" = "=saving" ] || return 1
    $SUDO mv "$ST_DIR/scores/$1.new" "$ST_DIR/scores/$1" 2>/dev/null
}
st_unbind() {   # a store left bound by an earlier run of this boot
    for _i in 1 2 3 4; do
        awk -v p="$ST_SHARED" '$2 == p { f = 1 } END { exit !f }' "${PADSELECT_PROCMOUNTS:-/proc/mounts}" 2>/dev/null || return 0
        $SUDO $ST_UMOUNT "$ST_SHARED" 2>/dev/null || return 1
    done
}
# st_boot N: image N is about to run: its store in place, its table in that store
st_boot() {
    _split=$(awk -F'|' '/^[ \t]*(scores|hiscores)[ \t]*=/ { gsub(/[ \t\r]/, "", $2); if ($2 != "") f = 1 } END { print f + 0 }' "$CONF" 2>/dev/null)
    [ "$_split" = 1 ] || [ -f "$ST_DIR/state/last" ] || return 0
    [ -d "$ST_SHARED" ] || { st_log "scores: no $ST_SHARED yet: nothing to share out"; return 0; }
    st_unbind || { st_log "scores: a store is still in place and could not be taken away: left as it is"; return 0; }
    $SUDO mkdir -p "$ST_DIR/stores" "$ST_DIR/scores" "$ST_DIR/state" 2>/dev/null
    [ -z "$SUDO" ] || $SUDO chown "$(id -u):$(id -g)" "$ST_DIR/state" 2>/dev/null
    chmod 700 "$ST_DIR/state" 2>/dev/null
    if ! ( : > "$ST_DIR/state/list" ) 2>/dev/null; then     # (a subshell: dash ends on this failing)
        st_log "scores: cannot write $ST_DIR: this boot uses the shared settings and scores"; return 0
    fi
    store=$(st_name scores "$1"); table=$(st_name hiscores "$1")
    [ -n "$table" ] || table=${store:-shared}
    lstore="" ltable=shared
    _l=$(st_get last)
    case "$_l" in *"|"*) lstore=${_l%%|*}; ltable=${_l#*|} ;; esac
    st_good "$lstore" || lstore=""
    st_good "$ltable" || ltable=shared
    src=$(st_path "$lstore"); dst=$(st_path "$store")
    # 1. the scores of the last boot go to their table, before anything is written over
    if [ -d "$src" ] && [ "$(st_held "$lstore")" = "$ltable" ] && [ "$store|$table" != "$lstore|$ltable" ]; then
        if st_put "from.$ltable" "=saving" && st_save "$src" "$ltable" && st_put "from.$ltable" "=$lstore"; then
            st_log "scores: table $ltable saved"
        else
            st_log "scores: table $ltable could not be saved (disk full?): this boot stays on the store used last"
            store=$lstore; table=$ltable; dst=$src
        fi
    fi
    # 2. the store
    seeded=0
    if [ -n "$store" ] && [ ! -d "$dst" ]; then
        if st_copy "$ST_SHARED" "$dst"; then
            seeded=1; st_put "held.$store" "=none"
            st_log "scores: store $store made, a copy of the shared one"
        else
            st_log "scores: store $store could not be made (disk full?): this boot uses the shared one"
            store=""; dst=$ST_SHARED
        fi
    fi
    # 3. the machine's values, from the store used last
    if [ "$store" != "$lstore" ] && [ -d "$src" ]; then
        st_machine "$src" "$dst" || st_log "scores: some of the machine's own values were not carried over"
    fi
    # 4. the table: what the store holds already, or the saved one, or what it starts with
    st_modes "$ltable" "$table"
    if [ "$(st_held "$store")" = "$table" ] && { [ "$store|$table" = "$lstore|$ltable" ] || [ "$(st_get "from.$table")" = "=$store" ]; }; then
        :
    else
        from=""
        if st_saved "$table"; then from=$table
        elif [ "$seeded" = 1 ] && st_saved shared; then from=shared; fi
        if [ -n "$from" ]; then
            st_put "held.$store" "=loading"
            if st_load "$from" "$dst"; then
                sync; st_put "held.$store" "$table"
                st_log "scores: table $table is in${store:+ store $store}"
            else
                st_log "scores: table $table could not be loaded whole: tried again at the next boot"
            fi
        else
            st_put "held.$store" "$table"
        fi
    fi
    # 5. the store over the shared folder; when that fails the shared one is what plays
    if [ -n "$store" ]; then
        if $SUDO $ST_MOUNT --bind "$dst" "$ST_SHARED"; then
            st_log "scores: image $1 on its own store $store, table $table"
        else
            st_log "scores: store $store could not be put in place: this boot uses the shared one"
            store=""; table=$(st_held "")
        fi
    fi
    if [ "$_split" = 1 ] || [ -n "$store" ]; then st_put last "$store|$table"
    elif [ "$(st_held "")" = shared ]; then rm -f "$ST_DIR/state/last"; st_log "scores: every image shares one table again"
    fi
    sync
}
# <<< own settings and scores

# ---- what the images are -------------------------------------------------
# image N's program: the first field of the Nth image= line
progs=()
while IFS= read -r line; do
    case "$line" in
        image=*) f=${line#image=}; progs+=("${f%%|*}") ;;
    esac
done < "$CONF"
n=${#progs[@]}
if [ "$n" -lt 2 ]; then say "$n image(s) in $CONF: no menu"; st_boot 0; exit 0; fi
if [ -f "$H/GAMEUPDATING" ]; then say "an update is running: no menu"; exit 0; fi
if pgrep -x main >/dev/null 2>&1; then say "the updater is running: no menu"; exit 0; fi

# the size the builder recorded for program file $1 ("" = none recorded)
want_size() {
    [ -f "$PROGS" ] || return 0
    while read -r idx file size rest; do
        [ "$file" = "$1" ] && { echo "$size"; return 0; }
    done < "$PROGS"
}

# is image $1 usable: its file there, the recorded size
usable() {
    local f=$D/${progs[$1]} want have
    case "${progs[$1]}" in ""|*/*|.*) return 1 ;; esac
    [ -f "$f" ] || return 1
    want=$(want_size "${progs[$1]}")
    have=$(stat -c %s "$f" 2>/dev/null) || return 1
    [ -z "$want" ] || [ "$want" = "$have" ]
}

# ---- the root filesystem, writable for the swap --------------------------
was_ro=0
if awk '$2 == "/" { split($4, o, ","); for (i in o) if (o[i] == "ro") r = 1 } END { exit !r }' /proc/mounts 2>/dev/null; then
    was_ro=1
    if $SUDO mount -o remount,rw / 2>/dev/null; then say "root was read-only: remounted rw for the swap"
    else say "root is read-only and could not be remounted"; fi
fi
put_back() {
    sync
    if [ "$was_ro" = 1 ]; then $SUDO mount -o remount,ro / 2>/dev/null && say "root back to read-only"; fi
}

# ---- the swap's files, this user's (the header's THE SWAP RUNS AS pinball) --
# GAMEFILESIZE ours and writable, every image's program ours; root needs neither
if [ "$(id -u)" != 0 ]; then
    me="$(id -un):$(id -gn)"
    if [ -e "$SIZEF" ] && { [ ! -O "$SIZEF" ] || [ ! -w "$SIZEF" ]; }; then
        say "$SIZEF: $(stat -c '%U:%G mode %a' "$SIZEF"), the swap could not write it"
        $SUDO chown "$(id -u):$(id -g)" "$SIZEF" && say "$SIZEF: owner $me" \
            || say "$SIZEF: could not chown it to $me"
        $SUDO chmod 644 "$SIZEF" && say "$SIZEF: mode 644" \
            || say "$SIZEF: could not chmod it to 644"
    fi
    for f in "${progs[@]}"; do
        case "$f" in ""|*/*|.*) continue ;; esac
        [ -f "$D/$f" ] && [ ! -O "$D/$f" ] || continue
        was=$(stat -c %U:%G "$D/$f")
        if $SUDO chown "$(id -u):$(id -g)" "$D/$f"; then say "$f: owner $me (was $was), so it can be linked"
        else say "$f: $was's, could not chown it to $me: it is copied, not linked"; fi
    done
fi

# ---- the menu --------------------------------------------------------------
timeout_s=$(sed -n 's/^timeout=\([0-9][0-9]*\).*/\1/p' "$CONF" | tail -1)
[ -n "$timeout_s" ] || timeout_s=10
[ "$timeout_s" -gt 0 ] 2>/dev/null || timeout_s=600       # 0 = wait for ever: still bounded here

# ---- sound (the header's SOUND) --------------------------------------------
# does the conf name a sound: sound_move= / sound_confirm=, or a card's music or
# confirm field (the 6th and 7th of an image= or group= line)
has_sound() {
    grep -qE '^sound_(move|confirm)=[^[:space:]]' "$CONF" && return 0
    awk -F'|' '/^(image|group)=/ { for (i = 6; i <= 7; i++) if ($i != "" && $i != "none") f = 1 }
               END { exit !f }' "$CONF"
}
AUDIO=none
FIFO=""
player=""
start_player() {
    local play=${PADSELECT_AUDIO_PLAYER:-aplay} dev=${PADSELECT_AUDIO_DEV:-} card
    if ! command -v "${play%% *}" >/dev/null 2>&1; then
        say "sound: no ${play%% *} on this machine: the menu is silent"; return 0
    fi
    if [ -z "$dev" ]; then
        card=$(awk '/USB-Audio/ { print $1; exit }' /proc/asound/cards 2>/dev/null)
        [ -n "$card" ] || card=$(awk '$1 ~ /^[0-9]+$/ { print $1; exit }' /proc/asound/cards 2>/dev/null)
        dev="plughw:${card:-0},0"
    fi
    FIFO=$(mktemp -u /tmp/padselect.audio.XXXXXX) || return 0
    if ! mkfifo -m 600 "$FIFO" 2>/dev/null; then
        say "sound: cannot make the pipe $FIFO: the menu is silent"; FIFO=""; return 0
    fi
    # bounded like the menu; the player reads the pipe until the menu closes it
    timeout -k 2 $((timeout_s + 70)) $SUDO $play -q -t raw -f S16_LE -r 44100 -c 2 -B 80000 -F 20000 \
        -D "$dev" "$FIFO" \
        </dev/null >/dev/null 2>>"$P/audio.log" &
    player=$!
    AUDIO="fifo:$FIFO"
    say "sound: $(basename "${play%% *}") on $dev, pid $player"
}
stop_player() {
    local i
    if [ -n "$player" ]; then
        # the menu closing the pipe ends the player by itself; this is for one that did not
        for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$player" 2>/dev/null || break; sleep 0.2; done
        kill "$player" 2>/dev/null
        for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$player" 2>/dev/null || break; sleep 0.2; done
        kill -9 "$player" 2>/dev/null
        wait "$player" 2>/dev/null
        say "sound: player stopped: the sound card is free for the game"
    fi
    [ -n "$FIFO" ] && rm -f "$FIFO"
    player=""; FIFO=""
}

choice=""
if [ -x "$P/bofselect" ]; then
    rm -f "$CHOICE"
    if has_sound; then start_player; else say "sound: none in the conf"; fi
    say "menu: $n images, timeout ${timeout_s}s"
    timeout -k 5 $((timeout_s + 60)) $SUDO "$P/bofselect" --input fast --conf "$CONF" --out "$CHOICE" --last "$P/last" \
        --log "$P/bofselect.log" --audio "$AUDIO" --no-invert --font "$P/font.ttf" \
        ${PADSELECT_MENU_ARGS:-} </dev/null >/dev/null 2>&1
    rc=$?
    stop_player
    choice=$(head -c 16 "$CHOICE" 2>/dev/null | tr -dc '0-9')
    say "menu exit $rc, choice '${choice}'"
else
    say "no menu program at $P/bofselect"
fi
case "$choice" in ''|*[!0-9]*) choice=0 ;; esac
[ "$choice" -lt "$n" ] || choice=0
if ! usable "$choice"; then
    say "image $choice (${progs[$choice]}) is not usable: image 0"
    choice=0
fi

# ---- the swap ---------------------------------------------------------------
swap_in() {
    local src=$D/${progs[$1]} size
    size=$(stat -c %s "$src") || return 1
    if [ -e "$GAME" ] && [ "$(stat -c %i "$GAME" 2>/dev/null)" = "$(stat -c %i "$src")" ]; then
        say "image $1 (${progs[$1]}) is already the game"
    else
        rm -f "$GAME" || return 1
        if ! ln "$src" "$GAME" 2>/dev/null; then
            say "cannot link ${progs[$1]} (another filesystem, or another user's?): copying"
            cp -f "$src" "$GAME" || { rm -f "$GAME"; return 1; }
        fi
        say "image $1 (${progs[$1]}, $size bytes) is the game"
    fi
    echo "$size" > "$SIZEF"
}
if ! swap_in "$choice"; then
    say "the swap to image $choice failed: image 0"
    failed=$choice; choice=0
    if [ "$failed" != 0 ]; then swap_in 0 || say "the swap to image 0 failed too: the profile's own check restores it"; fi
fi
# ---- the settings and scores of the image that runs (PAD-2500), while / is writable
st_boot "$choice"
put_back
exit 0
