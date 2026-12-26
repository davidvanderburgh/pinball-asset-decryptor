#!/bin/bash
# proof_pad2493.sh <title> <overlays dir> [build]     (as root in WSL; proof_pad2493_stage.py made the overlay)
# PAD-2493 on one game's rig, hidden and muted: the list two modes open on one shot (moved, picked, left to time out, with
# the ball held in a scoop), a mode that runs on into the next ball with its scoring shots lit, a mode a game event ends, a
# tilt and the game over with the carried mode running. REC=1 also records the list at its real speed (chooser.mp4).
# The rig, the switches and the helpers are proof_pad2492.sh's.
HERE=$(cd "$(dirname "$0")" && pwd)
eval "$(sed -n '/^set -u/,/^serve()/p' "$HERE/proof_pad2492.sh" | sed -e 's/PAD-2492/PAD-2493/; s/MM=${MM:-2}/MM=/; s/^    bj)/    bj|ed|scooby)/; s/SHOT|START|AT|QUIET|WIZ/&|SCOOP|PICK/g' \
        -e "s#\$(dirname \"\$0\")/..#$HERE/..#")"
scoop() { [ $KIND = unity ] || { sw SCOOP; return; }; python3 sw.py "$I_SCOOP" on; sleep 1.5; python3 sw.py "$I_SCOOP" off; } >/dev/null 2>&1   # its debounce is longer than a tap
rm -f "$LOG"; say "=== PAD-2493 $TK, slot $S (hidden, muted)"
[ $TK = tbl ] && [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD")
[ $KIND = unity ] && grep -rl '"BALLS PER GAME": "[12]"' "$STORE" 2>/dev/null | xargs -r sed -i 's/"BALLS PER GAME": "[12]"/"BALLS PER GAME": "3"/'   # a rig left at one ball
timeout 600 "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:|PADMODES" 150 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
sleep 14; shot ready
mark "a game starts"; sw coin; sleep 0.6; sw coin; sleep 0.6; sw coin; sleep 1; sw start; sleep 9; case $TK in ed|scooby) for k in 1 2 3; do python3 sw.py 85 pulse 200 >/dev/null 2>&1; sleep 3; done ;; esac; sw plunge; sleep 4; got 6
if want list; then
mark "the list opens; right moves it, the button picks BETA"; rec chooser 14; sleep 1.5; sw START; wl "PICK YOUR MODE" 6; sleep 1; shot list1; tap r; shot list2; sleep 1; tap l; sleep 1; tap r; sleep 1; sw PICK; wl "BETA.*(STARTED|start)" 5; sleep 1; shot picked; sleep 8; got 14
mark "again, and the time runs out: ALPHA"; sw START; wl "ALPHA.*(STARTED|started)" 14; sleep 8; got 14
if [ -n "$N_SCOOP" ]; then mark "with the ball in $N_SCOOP"; scoop; wl "PICK YOUR MODE" 6; sleep 1; shot scoop; tap r; sw PICK; wl "BETA.*(STARTED|started)" 5; sleep 8; got 16; fi
fi
if want carry; then
mark "CARRY ON, its scoring shots lit"; sw AT; wl "CARRY ON.*(STARTED|started)" 5; sleep 1; sw SHOT; sleep 1; shot carry1; got 12
mark "the ball drains and it runs on"; ballend "runs on"; sleep 1; shot between; wl "goes on in the new ball" 40; sw plunge; sleep 3; sw SHOT; sleep 1; shot carry2; wl "CARRY ON.*(ended \(|: over)" 60; sleep 1; shot carrygone; got 20
fi
if want tilt; then
mark "a tilt, then the game over with it running"; sw plunge; sleep 2; sw AT; wl "CARRY ON.*(STARTED|started)" 5; sleep 1; for k in 1 2 3; do sw tilt; sleep 1; done; sleep 2; ballend "runs on|ended \(|: over"
for k in 1 2 3 4; do sw plunge; sleep 2; sw SHOT; sleep 1; sw drain; sleep 6; done; sleep 3; shot over; got 26
fi
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; grep -a -i -E 'exception|traceback|script error|Error:' "$LOG" | sort | uniq -c | head -5 | cut -c1-250
say "=== done"
