#!/bin/bash
# proof_pad2690.sh <title> <overlays dir> <feed port> [build]     (as root in WSL; proof_pad2690_stage.py made the overlay)
# PAD-2690 on one game's rig, hidden and muted: two players whose saved names bring +2 and -2, the operator's rows at 0. Each
# one's first ball and the 20 s mode ALPHA on it, then the names are cleared and ALPHA starts again as written.
# The rig, the switches and the helpers are proof_pad2492.sh's; the app and the phone are proof_pad2655_*.py.
HERE=$(cd "$(dirname "$0")" && pwd); PORT=$3; set -- "$1" "$2" "${4:-}"
eval "$(sed -n '/^set -u/,/^serve()/p' "$HERE/proof_pad2492.sh" | sed -e 's/PAD-2492/PAD-2690/; s/MM=${MM:-2}/MM=/' -e "s#\$(dirname \"\$0\")/..#$HERE/..#")"
rm -f "$LOG"; say "=== PAD-2690 $TK, slot $S (hidden, muted)"
[ $TK = tbl ] && [ -n "$BUILD" ] && RUN=(bash "$T/run_game.sh" "$BUILD")
find "$STORE" -maxdepth 8 -name pad_settings.cfg -exec sed -i '/^hcap/d; /^difficulty/d; /^co_*op/d; /^competition/d' {} + 2>/dev/null
SRV=; ns() { if [ $KIND = rm ]; then nsenter -t "$(cat "$SPP_RIG/ns.pid")" -n "$@"; else "$@"; fi; }
phone() { ns python3 "$HERE/proof_pad2655_phone.py" "$PORT" "$@" | sed 's/^/    phone: /'; }
trap 'kill $SRV 2>/dev/null; done_' EXIT
rm -f "$A/server.jsonl" "$A/players.json"
timeout 600 "${RUN[@]}" > "$A/boot.out" 2>&1; say "started, rc $?"
M=0; wl "PadRuntime added|joined the game|PadModes joined|modes: settings page ready|modes: game types:|PADMODES" 150 || { tail -5 "$A/boot.out" | cut -c1-200; exit 3; }
[ $KIND = dp ] && wl "the game has loaded" 180
ns python3 "$HERE/proof_pad2655_server.py" "$PORT" "$A" > "$A/server.out" 2>&1 < /dev/null & SRV=$!
sleep 12; phone Ann:2 Bob:-2; grep -a -E "handicap|score feed|refused|rror" "$LOG" | head -5 | cut -c1-200 | sed 's/^/    /'
gotw() { tail -n +$((M + 1)) "$LOG" | grep -a -E "with the name|ball save: player|\"?ALPHA.*(handicap|START|start)|player [1-4]'s turn" | cut -c1-230 | head -"$1" | sed 's/^/    /'; }
alpha() { local k; for k in 1 2 3 4; do sw START; wl "ALPHA.*handicap" 4 >/dev/null && break; done; sleep 1; shot "$1"; }
if [ $KIND = bof ]; then    # its ball save hands a drained ball back: tilt it out first
    ballend() { local k; M=$(n); for k in 1 2 3 4 5 6; do sw tilt; sleep 4.5; tail -n +$((M + 1)) "$LOG" | grep -a -q "room: tilt" && break; done; sleep 3; sw drain; wl "$1" 40; }
fi
mark "two players join"; for _ in 1 2 3 4 5 6; do sw coin; sleep 0.6; done; sleep 1; sw start; sleep 4; sw start; sleep 3
sw plunge; sleep 5; mark "ANN, +2, ball 1"; M=0; alpha ann; gotw 12
mark "BOB, -2"; ballend "names: player 2"; sleep 1; sw plunge; sleep 5; alpha bob; gotw 12
mark "the names are cleared: the next ball is as written"; phone; sleep 1
ballend "names: player 1|ball [23]|ball_start|turn"; sleep 6; sw plunge; sleep 5; M=$(n); alpha none; gotw 8
say "app: $(grep -c '"levels": true' "$A/server.jsonl") answers asked with levels, $(grep -c '"levels": \[' "$A/server.jsonl") gave some"
say "PAD errors: $(grep -a -c -i -E 'exception|traceback|script error' "$LOG")"
say "=== done"
