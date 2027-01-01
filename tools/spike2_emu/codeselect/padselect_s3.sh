#!/bin/sh
# padselect.sh - the boot menu's hook on a Stern Spike 3 multi-boot card
# (PAD-1263). On such a card this file IS the game: /games/game points here.
#
# A Spike 3 machine starts its game from the games partition alone:
# /etc/init.d/S95game starts conagent_monitor (a loop over /games/conagent)
# and game_monitor, which stops the boot splash and runs /games/game in a
# restart loop, reading its exit code. Nothing outside /games is changed by a
# multi-boot card: the signed boot partition and the rootfs stay Stern's.
#
# The card's games partition holds every image's games tree WHOLE, as it was
# on that image's own card, under /games/pad/img0, img1, ... (their own
# `game`, `conagent`, `data`, `spike3` links, their `<title>/` and `spk/`).
# The top level keeps only this hook, the menu and links into img0, so the
# boot splash and conagent find what they look for before the menu runs.
#
#   1. s3select draws the menu on the backbox LCD and reads the flippers,
#      START, ACTION and the coin door's buttons; it writes the chosen index to /tmp/padselect.choice;
#   2. the chosen image's tree is bind-mounted over /games, so the game sees
#      exactly the tree it shipped in, at the path it expects;
#   3. conagent is restarted (its monitor loop runs the chosen tree's own);
#   4. /games/game - now the chosen image's own link - is exec'd: the game
#      process replaces this shell, so game_monitor reads the game's own exit
#      code, and every restart after that runs the game directly;
#   5. padmenu.so goes in front of the game's LD_PRELOAD (PAD-1309): BACK held
#      5 s on the coin door restarts the machine into this menu.
#
# Any failure (no menu, no choice, no such image, the bind refused) boots
# image 0 the same way, and if even that bind fails, image 0's game straight
# from its directory: the card degrades to a stock card, never to a brick.
#
# HIGH-SCORE TABLES (PAD-2088): a `hiscores=<N>|<group>` line puts image N's
# high scores in <group>'s table. Every image plays from /data/nv/<title>, the
# store /data keeps for its game (settings, audits and the table together).
# The game plays its table from one block of that store's LKRAM (codeselect's
# scores.h), so before the chosen image's game starts:
#   a. the block in the store that booted this title last goes to that boot's
#      group (/data/nv.hs/last.<title> is `<group>|<store>`; none yet = the
#      stock table, group `shared`), saved to /data/nv.hs/<group>/<title>
#      (s3select --scores-save);
#   b. OWN SETTINGS (PAD-2148): a `scores=<N>|<name>` line gives image N a
#      store of its own, /data/nv.own/<name>/<title>, bound over
#      /data/nv/<title> for this boot (the first boot copies the shared store
#      to start it) - the Spike 2 card's own machine store;
#   c. the chosen image's group's table is loaded into the store it plays from
#      as a new LKRAM generation (--scores-load); a group with no table yet
#      starts from the table the store has;
#   d. last.<title> names the chosen image's group and store.
# A card that splits nothing has no hiscores= lines: the last group's table is
# saved, the shared one put back, and last.<title> forgotten. Never in the
# boot's way: whatever cannot be handed over leaves the table as it is, and a
# store that cannot be bound leaves the image on the shared one.
#
# PADSELECT_NOEXEC=1 (PAD's emulator only): steps 1-3 and stop - exit 0 once
# the chosen tree is bound, 3 when no bind could be made - and the caller
# starts the game itself. A checkpointable emulator run starts the game under
# an explicit qemu, which runs programs, not this script (s3run.sh).
P=${PADSELECT_DIR:-/games/pad}
GAMES=${PADSELECT_GAMES:-/games}
CONF=${PADSELECT_CONF:-$P/images.conf}
BIN=${PADSELECT_BIN:-$P/s3select}
OUT=${PADSELECT_OUT:-/tmp/padselect.choice}
MOUNT=${PADSELECT_MOUNTCMD:-mount}
PKILL=${PADSELECT_PKILL:-pkill}
# PAD-2793: on /data, so the log of a boot is still there after the power was cut (/tmp is memory). The menu
# starts it afresh and keeps the boot before as padselect.log.1; the hook's own lines are added after it.
DATA=${PADSELECT_DATA:-/data}
if [ -d "$DATA" ] && [ -w "$DATA" ]; then LOG_DEFAULT=$DATA/padselect.log; else LOG_DEFAULT=/tmp/padselect.log; fi
LOG=${PADSELECT_LOG-$LOG_DEFAULT}
# a menu that never runs never starts the log afresh: it does not grow for good either
if [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 262144 ]; then mv -f "$LOG" "$LOG.1" 2>/dev/null; fi
NV=${PADSELECT_NV:-/data/nv}
PADNET=${PADSELECT_PADNET:-/etc/init.d/padnet}
NV_HS=${PADSELECT_NV_HS:-/data/nv.hs}
NV_OWN=${PADSELECT_NV_OWN:-/data/nv.own}

log() {
    [ -n "$LOG" ] && echo "$(date '+%H:%M:%S' 2>/dev/null) padselect: $*" >> "$LOG" 2>/dev/null
    echo "padselect: $*" >&2
}

# image=<dir>|<title>|... -> <dir> of the Nth image line (0-based)
lookup() {
    awk -F'|' -v want="$1" '
        /^[ \t]*image[ \t]*=/ {
            if (i == want) {
                sub(/^[ \t]*image[ \t]*=[ \t]*/, "", $1)
                gsub(/[ \t]+$/, "", $1)
                print $1
                exit
            }
            i++
        }' "$2" 2>/dev/null
}

good_dir() {
    case "$1" in ""|.*|*/*|*[!A-Za-z0-9._-]*) return 1 ;; esac
    [ -e "$P/$1/game" ] || [ -L "$P/$1/game" ]
}

# boot image directory $1 over /games, then become its game
# PAD-1309: BACK held 3 s (Hold BACK, back_hold=) on the coin door restarts the machine into this menu.
# padmenu.so (beside the menu) is copied out of $P first - the bind below hides
# /games/pad from the game - and put in front of whatever LD_PRELOAD the game
# gets (a mode hook appends its own after it).
MENU_SO=${PADSELECT_MENU_SO:-$P/padmenu.so}
MENU_RUN=${PADSELECT_MENU_RUN:-/tmp/padmenu.so}
MENU_CONF=${PADSELECT_MENU_CONF:-/tmp/padmenu.conf}
menu_back() {
    [ -f "$MENU_SO" ] || return 0
    if cp -f "$MENU_SO" "$MENU_RUN" 2>/dev/null; then
        LD_PRELOAD="$MENU_RUN${LD_PRELOAD:+:$LD_PRELOAD}"
        export LD_PRELOAD
    # the card's back_hold=<seconds> (Menu settings; 0 = off), else padmenu's own 3 s
    _bh=$(awk -F= '/^[ \t]*back_hold[ \t]*=/ { v = $2; gsub(/[^0-9]/, "", v); print v }' "$CONF" 2>/dev/null | tail -n 1)
    [ -n "$_bh" ] && export PADMENU_HOLD_MS=$((_bh * 1000))
    # PAD-2141: the card's images.conf where padmenu.so and the mode runtime read it after the bind (the BOOT MENU
    # and BOOT MENU TIMER rows: menu_rows=, boot_menu=, timeout=)
    cp -f "$CONF" "$MENU_CONF" 2>/dev/null || log "could not copy $CONF to $MENU_CONF: the BOOT MENU rows do nothing"
        log "holding BACK (back_hold=, else 3 s) restarts into this menu ($MENU_RUN)"
    else
        log "could not copy $MENU_SO to $MENU_RUN: no way back to the menu without a power cycle"
    fi
}
boot() {
    d=$1; shift
    [ "${PADSELECT_NOEXEC:-0}" = 1 ] || menu_back
    if $MOUNT --bind "$P/$d" "$GAMES" 2>/dev/null || $MOUNT -o bind "$P/$d" "$GAMES" 2>/dev/null; then
        log "$d bound over $GAMES"
        # conagent started from img0's tree before the menu: its monitor
        # restarts it within a second, from the tree the game now sees
        $PKILL -x conagent 2>/dev/null
        cd /
        # PADSELECT_NOEXEC=1 (PAD's emulator, a checkpointable run): the
        # caller starts /games/game itself once the bind is in place
        [ "${PADSELECT_NOEXEC:-0}" = 1 ] && exit 0
        exec "$GAMES/game" "$@"
    fi
    log "binding $P/$d over $GAMES failed"
    return 1
}

# image N's `hiscores=<N>|<group>` group ("" when it has none)
hiscores_name() {
    awk -F'|' -v want="$1" '
        /^[ \t]*hiscores[ \t]*=/ {
            sub(/^[ \t]*hiscores[ \t]*=[ \t]*/, "", $1)
            gsub(/[ \t]/, "", $1); gsub(/[ \t]/, "", $2)
            if ($1 == want) g = $2
        }
        END { print g }' "$2" 2>/dev/null
}

good_name() {
    case "$1" in ""|.*|*/*|*[!A-Za-z0-9._-]*) return 1 ;; esac
}

# one --scores-save / --scores-load, its message logged
scores_call() {
    what=$1; shift
    msg=$("$BIN" "$@" </dev/null 2>/dev/null)
    rc=$?
    [ -n "$msg" ] && log "$(echo "$msg" | sed 's/^\[select\] //' | head -n 1) ($what)"
    [ "$rc" -le 1 ] || log "the high scores could not be handed over ($what, exit $rc): the table stays as it is"
}

# image N's `scores=<N>|<name>` own store name ("" when it shares the store)
scores_name() {
    awk -F'|' -v want="$1" '
        /^[ \t]*scores[ \t]*=/ {
            sub(/^[ \t]*scores[ \t]*=[ \t]*/, "", $1)
            gsub(/[ \t]/, "", $1); gsub(/[ \t]/, "", $2)
            if ($1 == want) g = $2
        }
        END { print g }' "$2" 2>/dev/null
}

# the title games tree $1 runs (its `game` link is <title>/game), or fails
tree_title() {
    _t=$(readlink "$P/$1/game" 2>/dev/null)
    _t=${_t%/game}
    good_name "$_t" || return 1
    echo "$_t"
}

# PAD-2088 / PAD-2148, BEFORE any store is bound: the table of the store that
# booted this title last goes to that boot's group (see the header).
# last.<title> is `<group>|<store>`; a card written before PAD-2148 wrote the
# group alone, and its store was always $NV/<title>.
hs_save_last() {
    HS_T=$(tree_title "$2") || { HS_T=""; return 0; }
    [ -f "$CONF" ] && [ -x "$BIN" ] || { HS_T=""; return 0; }
    last=$NV_HS/last.$HS_T
    lg="" lp=""
    [ -f "$last" ] && IFS='|' read -r lg lp < "$last"
    if [ -z "$lg" ]; then
        # nothing handed over yet: the shared store holds the stock table
        [ -n "$(hiscores_name "$1" "$CONF")" ] || return 0
        lg=shared
    fi
    [ -n "$lp" ] || lp=$NV/$HS_T
    good_name "$lg" || { log "$last names no group ('$lg'): nothing saved"; return 0; }
    case "$lp" in
        "$NV/$HS_T"|"$NV_OWN"/*/"$HS_T") ;;
        *) log "$last names no store of $HS_T ('$lp'): nothing saved"; return 0 ;;
    esac
    [ -d "$lp" ] || { log "image $1: no $lp yet: the game starts its own table"; return 0; }
    mkdir -p "$NV_HS/$lg" 2>/dev/null
    scores_call "group $lg" --scores-save --store "$lp" --to "$NV_HS/$lg/$HS_T"
    HS_LAST=$lg
}

# PAD-2148: image $1 (games tree $2) with a `scores=<N>|<name>` line keeps its
# own settings, audits and high scores: $NV_OWN/<name>/<title> is bound over
# $NV/<title> for this boot (the first boot starts it from a copy of the
# shared store). STORE_REAL is the store the game plays from.
own_store() {
    STORE_REAL=""
    [ -n "$HS_T" ] || HS_T=$(tree_title "$2") || return 0
    STORE_REAL=$NV/$HS_T
    [ -f "$CONF" ] || return 0
    name=$(scores_name "$1" "$CONF")
    [ -n "$name" ] || return 0
    good_name "$name" || { log "image $1: bad scores name '$name': it shares the machine store"; return 0; }
    store=$NV_OWN/$name/$HS_T
    if [ ! -d "$store" ]; then
        rm -rf "$store.part"
        mkdir -p "$NV_OWN/$name" 2>/dev/null \
            || { log "image $1: cannot create $NV_OWN/$name: it shares the machine store"; return 0; }
        if [ -d "$NV/$HS_T" ]; then
            if cp -a "$NV/$HS_T" "$store.part" 2>/dev/null && mv "$store.part" "$store"; then
                log "image $1: its own machine store $store, started from a copy of the shared one"
            else
                rm -rf "$store.part"
                log "image $1: copying $NV/$HS_T failed: it shares the machine store"; return 0
            fi
        else
            mkdir -p "$store" 2>/dev/null \
                || { log "image $1: cannot create $store: it shares the machine store"; return 0; }
            log "image $1: its own machine store $store, started empty (no shared store yet)"
        fi
    fi
    mkdir -p "$NV/$HS_T" 2>/dev/null
    if $MOUNT --bind "$store" "$NV/$HS_T" 2>/dev/null || $MOUNT -o bind "$store" "$NV/$HS_T" 2>/dev/null; then
        STORE_REAL=$store
        log "image $1: $store bound over $NV/$HS_T (its own settings, audits and high scores)"
    else
        log "image $1: binding $store failed: it shares the machine store"
    fi
}

# PAD-2088, AFTER the store is bound: the chosen image's group's table into the
# store it plays from, and this boot remembered as the one to save from next
hs_load() {
    [ -n "$HS_T" ] && [ -f "$CONF" ] && [ -x "$BIN" ] || return 0
    last=$NV_HS/last.$HS_T
    group=$(hiscores_name "$1" "$CONF")
    if [ -n "$group" ] && ! good_name "$group"; then
        log "image $1: bad hiscores group '$group': it plays the table the store has"
        return 0
    fi
    st=${STORE_REAL:-$NV/$HS_T}
    if [ -z "$group" ]; then
        # the card splits nothing (any more): every image plays the shared table again
        [ -z "$HS_LAST" ] || [ "$HS_LAST" = shared ] || [ ! -d "$st" ] \
            || scores_call "group shared" --scores-load --from "$NV_HS/shared/$HS_T" --store "$st"
        rm -f "$last"
        return 0
    fi
    [ "$group" = "$HS_LAST" ] || [ ! -d "$st" ] \
        || scores_call "group $group" --scores-load --from "$NV_HS/$group/$HS_T" --store "$st"
    if mkdir -p "$NV_HS" 2>/dev/null && echo "$group|$st" > "$last.part" && mv "$last.part" "$last"; then
        log "image $1: plays high-score table '$group'"
    else
        log "image $1: cannot write $last: its scores are not handed on"
    fi
}

# image $1 (games tree $2) is about to boot: the last table saved, its own
# store bound when it has one, its group's table loaded
scores_hand_over() {
    HS_T="" HS_LAST="" STORE_REAL=""
    _g=$(hiscores_name "$1" "$CONF")
    if [ -n "$_g" ] && ! good_name "$_g"; then
        # a bad group: no table is handed either way (the store still binds)
        log "image $1: bad hiscores group '$_g': it plays the table the store has"
        own_store "$1" "$2"
        return 0
    fi
    hs_save_last "$1" "$2"
    own_store "$1" "$2"
    hs_load "$1" "$2"
}

cd /
idx=""
if [ ! -f "$CONF" ]; then
    log "no $CONF: booting img0"
elif [ ! -x "$BIN" ]; then
    log "no $BIN: booting img0"
else
    rm -f "$OUT"
    # the menu and the test card on the owner's Wi-Fi with no game running (PAD-2147, core/menu_network.py):
    # padnet joins it while the menu shows and leaves it the moment a game is chosen, so the game sets up its
    # own Wi-Fi as Stern ships it. The wired port is the card's own (S40network) and stays up throughout.
    PADNET_PID=
    if [ -x "$PADNET" ]; then
        "$PADNET" start >/dev/null 2>&1 &
        PADNET_PID=$!
    fi
    "$BIN" --conf "$CONF" --out "$OUT" --input hw --audio auto ${LOG:+--log "$LOG"} </dev/null
    rc=$?
    if [ -n "$PADNET_PID" ]; then
        # logged after the menu: the menu starts its log afresh
        how="its start had finished"
        kill -0 "$PADNET_PID" 2>/dev/null && how="its start was still waiting for the Wi-Fi adapter"
        kill "$PADNET_PID" 2>/dev/null      # a start still waiting for the Wi-Fi adapter goes no further
        "$PADNET" stop >/dev/null 2>&1
        log "menu network: $PADNET ran while the menu showed ($how); stopped, the game sets up its own"
    fi
    idx=$(head -n 1 "$OUT" 2>/dev/null | tr -cd '0-9')
    log "menu built from sources $(cut -c1-12 "$P/menu.stamp" 2>/dev/null || echo unknown)"
    [ -n "$idx" ] || log "the menu left no choice (exit $rc): booting img0"
fi
dir=""
if [ -n "$idx" ]; then
    dir=$(lookup "$idx" "$CONF")
    if good_dir "$dir"; then
        log "image $idx: $dir"
    else
        log "image $idx: '$dir' is not an image directory with a game: booting img0"
        dir=""
    fi
fi
if [ -n "$dir" ]; then scores_hand_over "$idx" "$dir"; else scores_hand_over 0 img0; fi
[ -n "$dir" ] && boot "$dir" "$@"
[ "$dir" = img0 ] || boot img0 "$@"
# the last resort: img0's game from its own directory, without the bind
log "starting $P/img0/game without a bind"
[ "${PADSELECT_NOEXEC:-0}" = 1 ] && exit 3       # the caller starts img0's game
menu_back
exec "$P/img0/game" "$@"
