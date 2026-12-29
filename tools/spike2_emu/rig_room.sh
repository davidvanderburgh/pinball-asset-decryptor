#!/bin/bash
# rig_room.sh - PAD-2616: the emulators' side of the app's drawn room (Network tab, Room lights).
#
# A game that runs PAD's code says each moment (playing, multiball, jackpot, tilt, over) in its log as "room: <moment>"
# when scorefeed.cfg has the word "room" on a line by itself.  Only these scripts write that word, and only into the
# copy an emulator run plays from: a card never gets it.
#
#   . rig_room.sh
#   room_clear RIG              at every start: nothing is known of this rig's run yet
#   room_stage RIG CFGDIR LOG   the run has PAD's code, reads CFGDIR/scorefeed.cfg and logs to LOG
#   room_again RIG LOG          a saved state was loaded: its game goes on in the same log
#
# RIG is the rig's own folder ($BOF_RIG...), one a slot.  What is known of its run is kept outside it, as a start empties
# it: $PAD_ROOM_DIR/<the folder, / as _>, two lines, the log and how long it was at the start (and "ready" on a third, when
# the log said so before that point).  room_follow.py reads it.

PAD_ROOM_DIR=${PAD_ROOM_DIR:-/var/tmp/pad_room}

_room_mark() { echo "$PAD_ROOM_DIR/$(printf '%s' "${1%/}" | tr -s / _)"; }

room_clear() { rm -f "$(_room_mark "$1")" 2>/dev/null; return 0; }

_room_write() {     # RIG LOG [ready]
    local m at
    m=$(_room_mark "$1")
    # root starts some rigs and the ordinary user others: both may write here
    [ -d "$PAD_ROOM_DIR" ] || { mkdir -p "$PAD_ROOM_DIR" && chmod 777 "$PAD_ROOM_DIR"; } 2>/dev/null
    at=$(stat -c %s "$2" 2>/dev/null || echo 0)
    { printf '%s\n%s\n%s\n' "$2" "$at" "${3:-}" > "$m.$$" && mv -f "$m.$$" "$m"; } 2>/dev/null
    return 0
}

room_stage() {      # RIG CFGDIR LOG
    local cfg=$2/scorefeed.cfg t=$2/scorefeed.cfg.$$
    [ -d "$2" ] || return 0
    # a new file, never a write into this one: it can be a hard link into a cache
    { { [ ! -f "$cfg" ] || { cat "$cfg" && echo; }; } && echo room; } > "$t" 2>/dev/null &&
        chmod 644 "$t" && mv -f "$t" "$cfg" || { rm -f "$t"; echo "rig_room.sh: could not write $cfg" >&2; return 0; }
    _room_write "$1" "$3"
}

room_again() {      # RIG LOG
    grep -aq 'room: ready' "$2" 2>/dev/null || { room_clear "$1"; return 0; }
    _room_write "$1" "$2" ready
}
