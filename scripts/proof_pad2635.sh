#!/bin/bash
# proof_pad2635.sh <title> <overlays dir> [build]     (as root in WSL; proof_pad2635_stage.py made the overlays)
# PAD-2635 on one game's rig, hidden and muted, in two boots.  map: the game's lamps show the picked colours in attract
# and in a game, and ALPHA's lamps keep its own ff2000.  preset: Red-Green shows and the map waits.
# ONLY=map or ONLY=preset runs one boot.  The rig, the switches and the helpers are proof_pad2492.sh's.
HERE=$(cd "$(dirname "$0")" && pwd)
if [ -z "${LEG:-}" ]; then
    rc=0; for LEG in ${ONLY:-map preset}; do LEG=$LEG bash "$0" "$1" "$2/$LEG" "${3:-}" || rc=1; done; exit $rc
fi
MM=
eval "$(sed -n '/^set -u/,/^serve()/p' "$HERE/proof_pad2492.sh" | sed -e 's/PAD-2492/PAD-2635/; s/MM=${MM:-2}/MM=/; s/^    bj)/    bj|ed|scooby|tcm)/' \
        -e "s#\$(dirname \"\$0\")/..#$HERE/..#")"
rm -f "$LOG"; say "=== PAD-2635 $TK, $LEG, slot $S (hidden, muted)"
[ $TK = tbl ] && [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD")
[ -z "$BUILD" ] && [ -n "${SPKUPD:-}" ] && RUN=(bash "$T/watch.sh" "$SPKUPD")
timeout ${BOOT:-900} "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:|PADMODES|modes: [0-9]+ modes? for this game" 150 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
sleep 14; shot ready
LC="lamp colours|colour-blind"
mark "a game starts, then ALPHA"; sw coin; sleep 0.6; sw coin; sleep 0.6; sw coin; sleep 1; sw start; sleep 9
case $TK in ed|scooby) for k in 1 2 3; do sw plunge; sleep 3; done ;; esac
sw plunge; sleep 4; sw START; wl "ALPHA.*(STARTED|started|start)" 8; sleep 2; shot mode; sleep 2
grep -a -E "$LC|ALPHA" "$LOG" | cut -c1-220 | head -40 | sed 's/^/    /'
shown=$(grep -a -c "lamp colours: .*shown" "$LOG"); keeps=$(grep -a -E -c "keeps (our|the mode's) own" "$LOG"); cvd=$(grep -a -c "colour-blind.*shown\|colour-blind.*for" "$LOG")
say "RESULT $TK $LEG: map lines $shown, own-colour lines $keeps, preset lines $cvd, PAD errors $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"
grep -a -i -E 'exception|traceback|script error' "$LOG" | sort | uniq -c | head -4 | cut -c1-200
