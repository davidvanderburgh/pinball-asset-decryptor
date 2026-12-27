#!/bin/bash
# proof_pad2496.sh <title> <overlays dir> [build]     (as root in WSL; proof_pad2496_stage.py made the overlay)
# PAD-2496 on one game's rig, hidden and muted: a two-player co-op game with edited handicap levels. Each player picks a
# character at their first ball (player 1 with the buttons, player 2 by launching), player 1 wins a mode, the game is played
# out and the award cards show. REC=1 also records the list and the cards at their real speed (pick.mp4, cards.mp4).
# The rig, the switches and the helpers are proof_pad2492.sh's.
HERE=$(cd "$(dirname "$0")" && pwd)
eval "$(sed -n '/^set -u/,/^serve()/p' "$HERE/proof_pad2492.sh" | sed -e 's/PAD-2492/PAD-2496/; s/MM=${MM:-2}/MM=/; s/^    bj)/    bj|ed|scooby)/; s/SHOT|START|AT|QUIET|WIZ/&|SCOOP|PICK/g' \
        -e "s#\$(dirname \"\$0\")/..#$HERE/..#")"
rm -f "$LOG"; say "=== PAD-2496 $TK, slot $S (hidden, muted)"
[ $TK = tbl ] && [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD")
[ $KIND = unity ] && grep -rl '"BALLS PER GAME": "[1245]"' "$STORE" 2>/dev/null | xargs -r sed -i 's/"BALLS PER GAME": "[1245]"/"BALLS PER GAME": "3"/'
timeout 600 "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:|PADMODES" 150 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
sleep 14; shot ready; grep -a -E "award\(s\)|character\(s\)|handicap|refused|SKIPPED|rror" "$LOG" | head -8 | cut -c1-220 | sed 's/^/    /'
W="co-op|character|ball save|ALPHA|handicap|game start|game over"
gotw() { tail -n +$((M + 1)) "$LOG" | grep -a -E "$W" | grep -v -a "lamps:" | cut -c1-210 | head -"$1" | sed 's/^/    /'; }
mark "two players join"; for _ in 1 2 3 4 5 6; do sw coin; sleep 0.6; done; sleep 1; sw start; sleep 4; sw start; sleep 2
case $TK in ed|scooby) for k in 1 2 3; do python3 sw.py 85 pulse 200 >/dev/null 2>&1; sleep 3; done ;; esac
rec pick 12; wl "characters?: player 1 picks" 15; sleep 1; shot pick1; tap r; sleep 0.5; shot pick2; sw PICK; wl "characters?: player 1 is" 25; sleep 1; shot picked; gotw 16
mark "player 1 plays: ALPHA has 75 % of the shots its level leaves, and the game's own save is longer"
sw plunge; sleep 4; sw START; wl "ALPHA.*(STARTED|started|start)" 6; sleep 1; shot mode
for k in 1 2 3 4 5 6 7 8; do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "ALPHA.*(COMPLETE|complete|WON|won|finished)" && break; sw SHOT; sleep 0.9; done; shot won; sleep 3; gotw 14
mark "the ball drains: player 2 picks by launching"
ballend "characters?: player 2 picks"; sleep 1.5; shot pick_p2; sw plunge; wl "characters?: player 2 is" 25; sleep 2; sw START; sleep 1; sw SHOT; sleep 1; shot mode_p2; gotw 14
[ "${ONLY:-}" = pick ] && { say "=== done"; exit 0; }
mark "the rest of the game, then the awards"
for k in $(seq 1 24); do tail -n +$((M + 1)) "$LOG" | grep -a -q -E "co-op: award" && break; sw drain; sleep 6; tail -n +$((M + 1)) "$LOG" | grep -a -q -E "co-op: award" && break; sw plunge; sleep 2; sw SHOT; sleep 1; done
wl "in attract for|award card 1 of" 30; rec cards 26; for k in 01 02 03 04 05 06 07 08 09 10 11 12; do shot "card$k"; sleep 1.7; done; gotw 40
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"; grep -a -i -E 'exception|traceback|script error|Error:' "$LOG" | sort | uniq -c | head -5 | cut -c1-250
wait $(jobs -p | grep -v -w "$KEEP") 2>/dev/null; say "=== done"
