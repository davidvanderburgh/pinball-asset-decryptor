# PAD-2470, sourced by proof_pad2470_job.sh (FULL=1) with the PIN's game in play and the clock moved inside the hours.
TILT=${TILT:-38}
PLAYERS=$(sed -n 's/^data *coop_players *\(0x[0-9a-f]*\).*/\1/p' "$ST/game.port" | head -1)
players() { mem read "$PLAYERS" 2>/dev/null; }
# game_over: tilt each ball and drain it until <command> says the game is over
game_over() {
    local b
    for b in 1 2 3 4 5 6 7 8; do
        python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 4
        for _ in 1 2 3 4; do job_press "$TILT" 120; job_sleep 2.5; done
        job_sleep 4; python3 "$RIG/plunge.py" drain > /dev/null 2>&1 < /dev/null
        job_sleep 12
        "$@" && return 0
        job_dead && return 1
    done
    return 1
}
pin_over() { [ "$(count "the PIN's game is over")" -ge 1 ]; }

# 1. the PIN's game ends: the lock is back
echo 0 > "$DUMP/clock_offset"; n=$(count 'outside the hours')
job_sleep 3
game_over pin_over || bail "the PIN's game never ended"
job_say "the PIN's game is over"
job_sleep 12
# 2. Action, both flippers with Start, no button, the coin door
p0=$(players)
if [ "${A:-0}" -gt 0 ]; then
    press_for "$A" 'PIN panel opens (Action)' || bail "Action opened no PIN panel"
    job_shot "$JOB_OUT/action.png"
    job_wait_log "$LOG" 'closes \(no button\)' 40 || bail "the panel never closed by itself"
fi
RIG=$RIG python3 - "$L" "$R" "$S" "${A:-0}" <<'PY' > "$JOB_OUT/flippers.txt" 2>&1
import os, sys
sys.path.insert(0, os.environ["RIG"])
import padsw as p
p.set_source("p")
m = p.open_block()
l, r, s, a = map(int, sys.argv[1:])
for x in (l, r): p.set_confirmed(m, x, 1)
p.game_sleep(m, 5)
for x in (s, a):
    if x:
        p.set_confirmed(m, x, 1); p.game_sleep(m, .3); p.set_confirmed(m, x, 0); p.game_sleep(m, 2)
for x in (l, r): p.set_confirmed(m, x, 0)
PY
job_sleep 6; job_shot "$JOB_OUT/flippers.png"
[ "$(count 'the PIN is right')" = 1 ] || bail "a PIN was taken from held flippers"
job_sleep 16
press_for "$S" 'PIN panel opens (Start)' || bail "no panel before the coin door"
RIG=$RIG python3 - "$D" <<'PY' >> "$JOB_OUT/flippers.txt" 2>&1
import os, sys
sys.path.insert(0, os.environ["RIG"])
import padsw as p
p.set_source("p")
m = p.open_block()
d = int(sys.argv[1])
p.take(m, [d]); p.set_confirmed(m, d, 0); p.game_sleep(m, 3); p.set_confirmed(m, d, 1)
PY
job_wait_log "$LOG" 'the coin door is open' 10 || bail "the coin door did not close the panel"
job_say "Action, flippers, no button and coin door done; players $p0 -> $(players)"
# 3. inside the hours: no PIN; then the hours end in the game
panels=$(count 'panel opens'); echo 43200 > "$DUMP/clock_offset"; job_sleep 4
job_start_game || bail "$JOB_WHY"
[ "$(count 'panel opens')" = "$panels" ] || bail "a PIN was asked inside the hours"
job_sleep 3; job_shot "$JOB_OUT/late0.png"; one=$(players); echo 0 > "$DUMP/clock_offset"; job_sleep 4
job_press "$S"; job_sleep 3; job_press "$S" 3000; job_sleep 4
job_shot "$JOB_OUT/late.png"
[ "$(count 'panel opens')" = "$panels" ] || bail "a panel opened over a running game"
[ "$(players)" = "$one" ] || bail "Start after closing time changed the players: $one -> $(players)"
[ "$(count 'the PIN is right')" = 1 ] || bail "the PIN count is off"
job_say "the game plays on with $one player(s)"
