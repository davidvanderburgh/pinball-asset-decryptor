#!/bin/dash
# padselect.sh - the jjpselect hook for a JJP machine's rungame.sh on a
# multi-boot install (item 115; the selector is item 114, the builder that
# stages both is item 116).
#
# THE ONE LINE the builder adds to root A's /jjpe/gen1/scripts/rungame.sh,
# right after `$JJPEDIR/scripts/runonce.sh` and before `while true`:
#
#     [ -x $JJPEDIR/scripts/padselect.sh ] && $JJPEDIR/scripts/padselect.sh
#
# EXECUTED, not sourced: rungame.sh runs under jjp.service with Restart=always,
# and an `exit` inside a sourced file would take rungame.sh down and loop the
# service.  A child's exit is nothing.  Its mounts are in the same namespace,
# which is all rungame.sh needs.
#
# What it does, in order:
#   1. images.conf under /jjpe/gen1/padselect names the images (the same v2
#      grammar as the Stern card; conf.h).  Fewer than two: nothing, exit 0.
#   2. JJP's updater is MASKED (jjp_update=refuse, the default with two
#      images): updater.sh writes the OTHER root slot - which is image 1 -
#      and then swapgrub.sh -p b, so a JJP update would overwrite the second
#      image and boot it with no menu.  A tiny script is bind-mounted over
#      /jjpe/gen1/scripts/updater.sh for the life of the boot (a namespace
#      change: nothing new on the disk), and it tells the game's update screen
#      why.  jjp_update=allow in the conf leaves the updater alone.
#   3. jjpselect draws the menu on the X server xinit already started, reads
#      the cabinet buttons off /dev/jjpio100 and writes ONE integer to the
#      choice file.  Exit 0 = a choice; anything else = boot image 0 untouched.
#      Its sound goes to the onboard (pci) PulseAudio sink by name - the one
#      JJP's own scripts/audio/setup.pl moves the game's stream to - because
#      the server's DEFAULT sink on a machine with the headphone kit is the
#      kit's USB codec (2026-09-14: five silent sticks).
#   4. The chosen image's device token, from its image= line:
#        rootA          the primary's own tree: nothing to mount
#        rootB          root B (p5), the second JJP install: mounted rw by the
#                       UUID in the card's OWN scripts/fs_uuids.sh at
#                       /jjpe/multi/b; the game tree is /jjpe/multi/b/jjpe/gen1
#        rootB:<sub>    a directory <sub> at root B's top holding <GAMENAME>/
#                       (a tree the builder put beside the second install)
#      The mount is skipped when the tree is already there - the rig pre-mounts
#      root B into its jail, so ONE script serves both worlds.
#   5. mount --bind <tree>/<GAMENAME> /jjpe/gen1/<GAMENAME>, then what
#      runonce.sh did on the tree the game now sees (the vf link into
#      /jjpe/perm, chown, +x).  Any failure unwinds the bind and the mount, so
#      rungame.sh runs image 0 - a dead menu never keeps a pinball machine
#      from booting.
#   3a. A MAINTENANCE REBOOT repeats the last choice without the menu: the
#      game exits 68 / 69 after a fresh install and rungame.sh reboots, and the
#      menu asked again on the way back (David, 2026-09-14: "too confusing to
#      see it twice").  The builder's second patch of rungame.sh runs
#      `padselect.sh --maintenance-reboot` before those reboots - a timed mark
#      in /jjpe/perm - and the next boot consumes it, once, while it is fresh.
#   5a. The settings and scores (PAD-2500): an image with a scores= or
#      hiscores= line keeps its own on the perm partition; for whichever image
#      boots, its store and its table are put in place on the way out.
#   6. One line into /jjpe/temp/padselect.log (JJP's own log partition; the
#      previous file is kept as .1 once it passes 1 MiB).  The selector's own
#      verbose log only with a `log=<path>` line in the conf (the builder's
#      --debug-log), exactly as select.sh does on the Stern card.
#
#   padselect.sh                    the hook
#   padselect.sh --lookup N [conf]  print image N's device token (test / builder)
#
# dash, the shell rungame.sh itself is written for.  The PADSELECT_* variables
# exist for the tests (a fake selector, fake mount/umount/chown, plain
# directories for the partitions); the hook runs with the defaults.

JJPEDIR=${JJPEDIR:-/jjpe/gen1}
if [ -z "${GAMENAME:-}" ] && [ -r "$JJPEDIR/setenv.sh" ]; then . "$JJPEDIR/setenv.sh"; fi
GAMENAME=${GAMENAME:-}
GAMEDIR=${GAMEDIR:-$JJPEDIR/$GAMENAME}

DIR=${PADSELECT_DIR:-$JJPEDIR/padselect}
CONF=${PADSELECT_CONF:-$DIR/images.conf}
BIN=${PADSELECT_BIN:-$DIR/jjpselect}
TEMP=${PADSELECT_TEMP:-/jjpe/temp}
PERM=${PADSELECT_PERM:-/jjpe/perm}
OUT=${PADSELECT_OUT:-$TEMP/padselect.choice}
LAST=${PADSELECT_LAST:-$PERM/padselect.last}
HOOKLOG=${PADSELECT_HOOKLOG:-$TEMP/padselect.log}
MULTI=${PADSELECT_MULTI:-/jjpe/multi/b}
UUIDS=${PADSELECT_UUIDS:-$JJPEDIR/scripts/fs_uuids.sh}
BYUUID=${PADSELECT_BYUUID:-/dev/disk/by-uuid}
UPDATER=${PADSELECT_UPDATER:-$JJPEDIR/scripts/updater.sh}
RUNDIR=${PADSELECT_RUNDIR:-/run/padselect}
MOUNT=${PADSELECT_MOUNT:-mount}
PACTL=${PADSELECT_PACTL:-pactl}
UMOUNT=${PADSELECT_UMOUNT:-umount}
CHOWN=${PADSELECT_CHOWN:-chown}
AWK=${AWK:-awk}
LOGCAP=${PADSELECT_LOGCAP:-1048576}
MAINT=${PADSELECT_MAINT:-$PERM/padselect.maint}      # the maintenance-reboot mark (3a)
MAINT_MAX_S=${PADSELECT_MAINT_MAX_S:-3600}           # ...honoured this long after it was written

# ---- the hook's own one line per boot --------------------------------------
hooklog() {
    echo "padselect.sh: $*"
    [ -n "$HOOKLOG" ] || return 0
    d=${HOOKLOG%/*}
    [ "$d" != "$HOOKLOG" ] && mkdir -p "$d" 2>/dev/null
    if [ -f "$HOOKLOG" ]; then
        sz=$(stat -c %s "$HOOKLOG" 2>/dev/null || echo 0)
        [ "$sz" -gt "$LOGCAP" ] && mv -f "$HOOKLOG" "$HOOKLOG.1" 2>/dev/null
    fi
    echo "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null) $*" >> "$HOOKLOG" 2>/dev/null
    [ -n "$SLOG" ] && echo "$(date '+%Y-%m-%d %H:%M:%S' 2>/dev/null) padselect.sh: $*" >> "$SLOG" 2>/dev/null
    return 0
}

# ---- the conf ----------------------------------------------------------------
conf_key() {   # conf_key KEY [conf] -> the value ("" when absent)
    $AWK -v k="$1" '
        index($0, "=") {
            key = $0; sub(/=.*/, "", key); gsub(/^[ \t]+|[ \t]+$/, "", key)
            if (key == k) { v = $0; sub(/^[^=]*=[ \t]*/, "", v); sub(/[ \t]+$/, "", v); print v; exit }
        }' "${2:-$CONF}" 2>/dev/null
}
count_images() {
    $AWK '/^[ \t]*image[ \t]*=/ { n++ } END { print n + 0 }' "${1:-$CONF}" 2>/dev/null
}
# image N's device token, split at ':' - prints "<dev>" or "<dev> <sub>"
lookup() {
    $AWK -F'|' -v want="$1" '
        /^[ \t]*image[ \t]*=/ {
            if (i == want) {
                sub(/^[ \t]*image[ \t]*=[ \t]*/, "", $1)
                gsub(/[ \t]+$/, "", $1)
                n = split($1, a, ":")
                if (n > 1) print a[1] " " a[2]
                else print a[1]
                exit
            }
            i++
        }' "${2:-$CONF}" 2>/dev/null
}

case "${1:-}" in
    --lookup)
        [ -n "${2:-}" ] || { echo "usage: padselect.sh --lookup N [conf]" >&2; exit 1; }
        set -- $(lookup "$2" "${3:-$CONF}")
        echo "${1:-}${2:+:$2}"
        exit 0
        ;;
esac

SLOG=${PADSELECT_SELECT_LOG-$(conf_key log)}
if [ -n "$SLOG" ]; then
    d=${SLOG%/*}
    [ "$d" != "$SLOG" ] && mkdir -p "$d" 2>/dev/null
fi

# ---- rungame.sh's maintenance reboot (the builder's second patch of it) -------
if [ "${1:-}" = "--maintenance-reboot" ]; then
    d=${MAINT%/*}
    [ "$d" != "$MAINT" ] && mkdir -p "$d" 2>/dev/null
    date +%s > "$MAINT" 2>/dev/null
    last=$(head -n 1 "$LAST" 2>/dev/null | tr -cd '0-9')
    hooklog "maintenance reboot: image ${last:-?} again at the next boot, no menu"
    exit 0
fi

# ---- PAD-1309: back to the menu without switching off ------------------------------
# The game exits 254 when Escape is pressed (a USB keyboard on the machine), and stock
# rungame.sh just starts it again.  The builder's third patch of rungame.sh calls this from
# that case: the machine restarts, and the menu comes up as at power-up (a maintenance mark
# left over would skip it, so it goes).  PADSELECT_REBOOT replaces `reboot` (the tests).
# It does not return before the reboot takes it: rungame.sh would start the game again.
if [ "${1:-}" = "--menu-reboot" ]; then
    [ -r "$CONF" ] || exit 0                   # not a multi-boot install: the stock behaviour
    rm -f "$MAINT" 2>/dev/null
    hooklog "Escape pressed in the game: restarting the machine into the boot menu"
    sync
    ${PADSELECT_REBOOT:-reboot}
    sleep "${PADSELECT_REBOOT_WAIT:-99}"
    exit 0
fi

[ -r "$CONF" ] || exit 0                       # not a multi-boot install: silence

# ---- own settings and scores: this maker's folders and files ----------------------
ST_DIR=$PERM/padstore
ST_SHARED=$PERM/vf
ST_MOUNT=$MOUNT
ST_UMOUNT=$UMOUNT
SUDO=""
st_log() { hooklog "$*"; }
# the score files in store $1: the tables, each mode's champions and their photos
st_files() {
    ( cd "$1" 2>/dev/null || exit 1
      for f in misc/*high_scores* misc/*champ* misc/photos; do [ -e "$f" ] && echo "$f"; done; : )
}
# the machine's own settings in store $1, by the game's own list of its settings
# (info/adj_info.json, which it writes at every start: each with its menu and heading),
# and by name for a store without that list
st_adj() {
    for f in "$1"/info/adj_info.json; do
        [ -f "$f" ] && $AWK -F'"' '
            /^  "[^"]*":[ \t\r]*$/ { sec = $2 }
            $2 == "filename" { file = $4 }
            $2 == "subhead" && file != "" {
                h = $4; m = 0
                if (sec == "pricing" || sec == "coil" || sec == "redemption" || sec ~ /^network/) m = 1
                else if (sec == "hidden") m = (h == "" || h == "DEVICES")
                else if (sec == "audio") m = (h == "SOUND")
                else if (sec == "game") m = (h == "DEVICES")
                else if (sec == "system") m = (h ~ /MONITOR|KNOCKER|CAMERA|LED/)
                if (m && file !~ /\// && file !~ /^\./) print file
                file = ""
            }' "$f"
    done
    ( cd "$1/adj" 2>/dev/null || exit 0
      for f in credits money servicecredits currency* freeplay moneylimit creditlimit coin[0-9]*pulseamt \
               coindoorcardreader pricinglevels costl[0-9]* creditsl[0-9]* mastervol headphonevol bluetoothvol \
               fpvolcontrol *_duty *_holdduty troughduty autolaunchduty maxshaker knocker* mon_* lampintensity \
               ledrevision sensorautocal* timezonesetfromnet nwtandc_* netdlmirror enablebetaupdates \
               pcoptout pcremoteaccess; do [ -f "$f" ] && echo "$f"; done; : )
}
st_machine() {   # st_machine FROM TO
    st_adj "$1" | sort -u > "$ST_DIR/state/list" 2>/dev/null
    from=$1 to=$2
    set --
    while IFS= read -r f; do [ -f "$from/adj/$f" ] && set -- "$@" "$from/adj/$f"; done < "$ST_DIR/state/list"
    st_bring "$to/adj" "$@" || return 1
    set --
    for f in "$from"/misc/maint* "$from"/misc/prox* "$from"/misc/swalrm* "$from"/misc/eq* "$from"/misc/dtzfile; do
        [ -f "$f" ] && set -- "$@" "$f"
    done
    st_bring "$to/misc" "$@"
}
st_bring() {   # st_bring FOLDER FILE...: all there first, then each by a rename
    to_d=$1; shift
    [ $# -gt 0 ] || return 0
    rm -rf "$ST_DIR/state/bring"; mkdir -p "$ST_DIR/state/bring" "$to_d" 2>/dev/null
    cp -a "$@" "$ST_DIR/state/bring/" 2>/dev/null || { rm -rf "$ST_DIR/state/bring"; return 1; }
    sync
    mv -f "$ST_DIR/state/bring"/* "$to_d/" 2>/dev/null; r=$?
    rm -rf "$ST_DIR/state/bring"
    return $r
}
# the score files of PAD's own modes are the card's, beside the stores: table $1's go,
# table $2's come (saved.progress is the machine's and stays)
st_modes() {
    m=$PERM/padmodes
    [ -d "$m" ] || return 0
    h=$(st_get modes); [ -n "$h" ] || h=$1
    [ "$h" != "$2" ] || return 0
    if [ "$h" != "=loading" ]; then
        rm -rf "$ST_DIR/modes/$h.new"; mkdir -p "$ST_DIR/modes/$h.new" 2>/dev/null || return 0
        for f in "$m"/*.scores; do
            [ -f "$f" ] || continue
            cp -a "$f" "$ST_DIR/modes/$h.new/" 2>/dev/null || { rm -rf "$ST_DIR/modes/$h.new"; return 0; }
        done
        sync
        rm -rf "$ST_DIR/modes/$h"; mv "$ST_DIR/modes/$h.new" "$ST_DIR/modes/$h" || return 0
    fi
    if [ -d "$ST_DIR/modes/$2" ]; then
        st_put modes "=loading"
        rm -f "$m"/*.scores
        for f in "$ST_DIR/modes/$2"/*.scores; do [ -f "$f" ] && cp -a "$f" "$m/" 2>/dev/null; done
        sync
    fi
    st_put modes "$2"
}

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

# every way out below boots an image: 0 until another one's tree is in place
BOOTS=0
trap 'st_boot "$BOOTS"' EXIT

n=$(count_images)
[ "$n" -ge 2 ] || exit 0                       # one image: nothing to choose, nothing to mask

# ---- 2. JJP's updater -----------------------------------------------------------
policy=$(conf_key jjp_update)
[ -n "$policy" ] || policy=refuse
case "$policy" in
    allow) ;;
    *)
        if [ -f "$UPDATER" ]; then
            mkdir -p "$RUNDIR" 2>/dev/null
            cat > "$RUNDIR/updater.sh" <<EOF
#!/bin/dash
# padselect.sh: this is a multi-boot install.  JJP's updater writes the OTHER
# root slot - the second image - and then boots it, menu and all gone.
# Refused for the life of this boot (jjp_update=allow in images.conf lifts it).
echo 'update refused: multi-boot install (PAD)' > "$TEMP/rprogress" 2>/dev/null
echo 'update refused: multi-boot install (PAD)' > "$TEMP/pcprogress" 2>/dev/null
echo "padselect.sh: update refused: multi-boot install" >&2
exit 1
EOF
            chmod 755 "$RUNDIR/updater.sh" 2>/dev/null
            if $MOUNT --bind "$RUNDIR/updater.sh" "$UPDATER"; then
                hooklog "updater masked ($n images, jjp_update=$policy)"
            else
                hooklog "could not mask $UPDATER: a JJP update would overwrite image 1"
            fi
        fi
        ;;
esac

# ---- 3. the menu ----------------------------------------------------------------
[ -x "$BIN" ] || { hooklog "no $BIN: booting image 0"; exit 0; }
[ -n "$GAMENAME" ] || { hooklog "no GAMENAME ($JJPEDIR/setenv.sh): booting image 0"; exit 0; }
rm -f "$OUT"
idx=
# ---- 3a. a maintenance reboot: the same image again, no menu --------------------
# The mark is consumed here - once, and only while it is fresh (MAINT_MAX_S), so a
# mark a power failure left behind cannot hide the menu some other day; a clock a
# little behind the mark (the RTC at boot) is allowed.  No last choice = the menu.
if [ -f "$MAINT" ]; then
    stamp=$(tr -cd '0-9' < "$MAINT" 2>/dev/null)
    rm -f "$MAINT"
    now=$(date +%s 2>/dev/null | tr -cd '0-9')
    age=$(( ${now:-0} - ${stamp:-0} ))
    last=$(head -n 1 "$LAST" 2>/dev/null | tr -cd '0-9')
    if [ -n "$last" ] && [ "$age" -ge -300 ] && [ "$age" -le "$MAINT_MAX_S" ]; then
        idx=$last
        hooklog "maintenance reboot ${age}s ago: image $idx again, no menu"
    else
        hooklog "maintenance mark ignored (age ${age}s, last choice '${last:-none}'): the menu"
    fi
fi
if [ -z "$idx" ]; then
    # THE SINK (2026-09-14 evening, the GNR's silent menu).  PulseAudio's default sink on
    # a machine with JJP's headphone kit is the kit's USB codec - pulse ranks usb above
    # pci - and JJP's own scripts/audio/setup.pl, run once the GAME is up, moves the
    # game's stream to the onboard pci sink and makes that the default.  The menu runs
    # before setup.pl, so its stream went to the kit and the speakers stayed silent
    # through five sticks, while every rig proof - one sink - heard it.  So: what
    # setup.pl does, for the selector's stream.  PULSE_SINK is libpulse's default
    # device, honoured by the selector's own pulse sink and by ALSA's pulse plugin
    # alike; the match is setup.pl's ("pci" in the name, "analog" on the line).  No
    # pci sink - the rig, with WSLg's one sink - means the default, as before.
    # jjp.service is After= pulseaudio.service, not after it is READY, and setup.pl itself
    # waits up to 10 s for the daemon: so ask again for that long while pactl FAILS (no
    # server yet) - only when there is a pactl at all, and an answer is final whatever it
    # names (the cards are detected before the socket opens; the rig's one sink must not
    # cost 10 s a run).
    if [ -z "${PULSE_SINK:-}" ]; then
        pci_sink=
        if command -v "$PACTL" >/dev/null 2>&1; then
            tries=${PADSELECT_PACTL_TRIES:-20}
            while [ "$tries" -gt 0 ]; do
                if sinks=$($PACTL list short sinks 2>/dev/null); then
                    pci_sink=$(printf '%s\n' "$sinks" | $AWK -F'\t' '$2 ~ /pci/ && $0 ~ /analog/ { print $2; exit }')
                    break
                fi
                tries=$((tries - 1))
                [ "$tries" -gt 0 ] && sleep 0.5
            done
        fi
        if [ -n "$pci_sink" ]; then
            PULSE_SINK=$pci_sink
            export PULSE_SINK
            hooklog "menu sound to $pci_sink (the pci sink, where JJP's setup.pl sends the game's)"
        else
            hooklog "no pci sink named by $PACTL: the menu's sound goes to the default sink"
        fi
    fi
    # --learn only with learn=1 in the conf (the builder's --learn; off by default since
    # 2026-09-15, everything working): the cabinet frame into the log whenever a bit
    # changes - one line a press, nothing while idle - so a machine whose buttons sit
    # elsewhere in the frame (the GNR's outside volume toggle and its Action button,
    # 2026-09-14) is read, not guessed
    learn=$(conf_key learn)
    [ "$learn" = 1 ] || learn=
    "$BIN" --conf "$CONF" --input jjpio ${learn:+--learn} --out "$OUT" --last "$LAST" ${SLOG:+--log "$SLOG"} \
        ${PADSELECT_AUDIO_DUMP:+--audio-dump "$PADSELECT_AUDIO_DUMP"}
    rc=$?
    [ "$rc" -eq 0 ] || { hooklog "selector exit $rc: booting image 0"; exit 0; }
    idx=$(head -n 1 "$OUT" 2>/dev/null | tr -cd '0-9')
    [ -n "$idx" ] || { hooklog "no choice in $OUT: booting image 0"; exit 0; }
fi
if [ "$idx" -eq 0 ]; then
    hooklog "image 0 chosen: the primary, already in place"
    exit 0
fi

# ---- 4. the device token -------------------------------------------------------
set -- $(lookup "$idx")
dev=${1:-}
sub=${2:-}
[ -n "$dev" ] || { hooklog "image $idx has no device in $CONF: booting image 0"; exit 0; }
case "$sub" in
    */*|.*) hooklog "image $idx: bad subdirectory '$sub': booting image 0"; exit 0 ;;
esac
mounted=0
case "$dev" in
    rootA)
        hooklog "image $idx names rootA: the primary's own tree, nothing to mount"
        BOOTS=$idx
        exit 0
        ;;
    rootB)
        if [ -n "$sub" ]; then tree=$MULTI/$sub; else tree=$MULTI/jjpe/gen1; fi
        if [ ! -e "$tree/$GAMENAME/game" ]; then
            # not pre-mounted: root B by the UUID the card itself declares
            [ -r "$UUIDS" ] || { hooklog "no $UUIDS: cannot find root B: booting image 0"; exit 0; }
            . "$UUIDS"
            [ -n "${FS_UUID_ROOTB:-}" ] || { hooklog "$UUIDS names no FS_UUID_ROOTB: booting image 0"; exit 0; }
            blk=$BYUUID/$FS_UUID_ROOTB
            if [ -z "${PADSELECT_NO_BLKCHECK:-}" ] && [ ! -e "$blk" ]; then
                hooklog "no $blk (root B): booting image 0"; exit 0
            fi
            mkdir -p "$MULTI" 2>/dev/null
            if ! $MOUNT -o rw,noatime,discard "$blk" "$MULTI"; then
                hooklog "mount of root B ($blk) at $MULTI failed: booting image 0"; exit 0
            fi
            mounted=1
        fi
        ;;
    *)
        hooklog "image $idx: unknown device token '$dev': booting image 0"
        exit 0
        ;;
esac

undo() {   # undo WHY
    hooklog "$1: booting image 0"
    $UMOUNT "$JJPEDIR/$GAMENAME" 2>/dev/null
    [ "$mounted" = 1 ] && $UMOUNT "$MULTI" 2>/dev/null
    exit 0
}

# ---- 5. the bind ----------------------------------------------------------------
[ -e "$tree/$GAMENAME/game" ] || undo "image $idx: no $tree/$GAMENAME/game"
$MOUNT --bind "$tree/$GAMENAME" "$JJPEDIR/$GAMENAME" || undo "image $idx: bind of $tree/$GAMENAME failed"
[ -e "$GAMEDIR/game" ] || undo "image $idx: $GAMEDIR/game is not there after the bind"
# what runonce.sh did for the primary's tree, for the one the game now sees
mkdir -p "$PERM/vf" 2>/dev/null
ln -s -f -T "$PERM/vf" "$GAMEDIR/vf" 2>/dev/null
$CHOWN -R root:root "$GAMEDIR"/* 2>/dev/null
chmod --silent +x "$GAMEDIR/game" 2>/dev/null
if [ "$mounted" = 1 ]; then how="root B mounted at $MULTI"; else how="root B was already at $MULTI"; fi
hooklog "image $idx: $dev${sub:+:$sub} - $tree/$GAMENAME bound over $JJPEDIR/$GAMENAME ($how)"
BOOTS=$idx
exit 0
