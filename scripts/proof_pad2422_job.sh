#!/bin/bash
# PAD-2422 emulator proof: which games reach Insider Connected on a card with added modes and co-op.
#
#   PAD_SLOT=N JOB_OUT=<dir> KIT=<padagent kit dir> STAGE=<Try it stage dir> GAMES="std mode std" \
#       bash scripts/proof_pad2422_job.sh godzilla_le-1.16 <stock card .raw>
#
# The stand-in agent (padagent -v, started before the game as proof_pad2187_job.sh does) logs every message the game
# sends it. Each entry of GAMES is one whole game (balls ended by the tilt and a drain):
#   std    a standard game, nothing of ours in it          mode   a custom mode started in ball 1 (mode.start)
#   early  a custom mode asked for as the game starts      reset  a custom mode, then Start + left flipper: no game over
#   coop / team / split / ...   MENU_<name>="CO-OP PLAY": the start menu's entry of that name
#   HITS=n HIT_SW=id     in a mode game, press that switch n times (points)   REBOOT=1  one more power-up at the end
# Kept in JOB_OUT: agent_<n>_<game>.txt (what the agent got from that game's Start to the next one's), mode.log,
# padagent.log, game.log, frames.
# Run it under `unshare -n` with lo up: the game serves its agent on one fixed loopback port, and two rigs on one network
# would hand this agent the other rig's game ("Failed to start server socket with error 98").
W=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
. "$W/tools/spike2_emu/rigjob.sh"
job_begin "$1" "$2"
mountpoint -q "$ROOT" || bash "$RIG/slot.sh" up "$PAD_SLOT" > /dev/null || job_fail "slot $PAD_SLOT would not mount"
A=$DUMP/pad2422
mkdir -p "$A" "$DUMP/log/connectivity"
cp "$KIT"/{padagent,padinsider.cfg,achievements.json,properties.txt} "$A/"; chmod 755 "$A/padagent"
rm -rf "$DUMP/pad_insider" "$DUMP"/log/connectivity/padagent.log* "$DUMP/mode.log"*
cat > "$A/pregame.sh" <<'EOF'
#!/bin/sh
mkdir -p /dump/log/connectivity /connectivity
[ -e /dev/mmcblk2p1 ] || : > /dev/mmcblk2p1
[ -e /connectivity/EULA ] || echo accepted > /connectivity/EULA
(
while :; do
    /dump/pad2422/padagent -v -c /dump/pad2422 >> /dump/pad2422/agent.out 2>&1 &
    a=$!
    while ! grep -q "connected to the game" /dump/log/connectivity/padagent.log 2>/dev/null; do sleep 2; done
    sleep 20
    grep -q "picked protocol" /dump/log/connectivity/padagent.log && break
    kill -9 $a; sleep 1; rm -f /dump/log/connectivity/padagent.log
done
) &
EOF
export PAD_PREGAME=/dump/pad2422/pregame.sh
bash "$W/tools/spike2_emu/modes/tryit.sh" install "$STAGE" > "$JOB_OUT/install.txt" 2>&1 || job_fail "tryit install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so
AL=$DUMP/log/connectivity/padagent.log
ML=$DUMP/mode.log
job_boot 50
if [ -n "${NOTICE:-}" ]; then       # the power-up notice, as soon as the runtime says it is up
    job_wait_log "$ML" "notice" 400 && for i in 1 2 3; do job_shot "$JOB_OUT/notice$i.png"; sleep 1; done
fi
job_wait_attract 600 || job_fail "$JOB_WHY"
for t in 1 2 3; do                  # the game and the stand-in agent do not always shake hands: power up again
    job_wait_log "$AL" "picked protocol" 60 && break
    [ "$t" = 3 ] && job_fail "the game never took the agent: $JOB_WHY"
    job_say "no protocol line - powering up again"
    (cd "$RIG" && bash killgame.sh) > /dev/null 2>&1 < /dev/null; rm -f "$AL" "$ML"
    job_boot 50; job_wait_attract 600 || job_fail "$JOB_WHY"
done
job_sleep 20
job_shot "$JOB_OUT/attract.png"
P() { python3 "$RIG/plunge.py" "$@" > /dev/null 2>&1 < /dev/null; }

over() {                            # tilt every ball away until the game is over (as many as its players have)
    local b
    for b in 1 2 3 4 5 6 7 8 9 10 11 12; do
        job_sleep 6
        for i in 1 2 3; do job_press 38 120; job_sleep 4.5; done
        P drain; job_sleep 9
        for i in 1 2 3; do job_press 34; job_sleep 1.2; done      # initials, if asked
        grep -a "game: in_game" "$ML" | tail -1 | grep -q "1 -> 0" && job_sleep 10
        grep -a "game: in_game" "$ML" | tail -1 | grep -q "1 -> 0" && break      # no next ball: the game is over
        P plunge
    done
    job_say "played $b ball(s)"
}
n=0
for g in $GAMES; do
    n=$((n + 1)); a0=$(wc -l < "$AL"); m0=$(wc -l < "$ML")
    P coin 4; job_sleep 2
    menu=MENU_$g
    [ "$g" = early ] && echo 1 > "$DUMP/mode.start"
    if [ -n "${!menu:-}" ]; then
        up=                             # held too long, the menu takes the flippers as BACK and closes
        for ms in 2000 2400 1700 3000 1400; do
            m1=$(wc -l < "$ML")
            python3 "$RIG/swpoke.py" 59 $ms > /dev/null 2>&1 & python3 "$RIG/swpoke.py" 60 $ms > /dev/null 2>&1; wait $!
            job_sleep 1.5; up=$(tail -n +$((m1 + 1)) "$ML" | grep -a "MODE CHALLENGE shows\|BACK at the top" | tail -1)
            case $up in *shows*) break;; esac
            up=; job_sleep 10
        done
        [ -n "$up" ] || job_fail "the start menu never opened for game $n $g"
        for i in 1 2 3 4 5 6 7 8; do    # by name: a folder (CO-OP PLAY, TEAM PLAY) opens with Action, then Start picks
            grep -a "MODE CHALLENGE shows" "$ML" | tail -1 | grep -q "shows ${!menu}" && break
            job_press 59 150; job_sleep 1
        done
        grep -a "MODE CHALLENGE shows" "$ML" | tail -1 | grep -q "a folder" && { job_press 34 150; job_sleep 1.5; }
        job_shot "$JOB_OUT/menu_$n.png"; job_say "menu: $(grep -a "MODE CHALLENGE shows" "$ML" | tail -1 | cut -c1-120)"
    fi
    # on the game's Home Team select Action takes the mode (Start leaves it with nothing taken)
    [ -n "${!menu:-}" ] && grep -a "styles: the start menu shows" "$ML" | tail -1 | grep -q "Home Team game-mode select" &&
        for i in 1 2 3; do
            job_press 34 150; job_sleep 3; job_say "home team: $(grep -a "challenge menu\|styles:\|session begins" "$ML" | tail -1 | cut -c1-150)"
            tail -n +$((m0 + 1)) "$ML" | grep -qa "session begins" && break
        done
    job_press 36; job_sleep 5; job_shot "$JOB_OUT/g${n}_${g}_start.png"
    [ -n "${!menu:-}" ] && { job_press 36; job_sleep 4; job_press 36; job_sleep 4; job_shot "$JOB_OUT/g${n}_${g}_start2.png"; }
    job_press 34; job_sleep 5; job_press 34; job_sleep 5      # the game's own questions, if it asks
    [ "$g" = early ] && echo 1 > "$DUMP/mode.start"
    P plunge || { job_press 36; job_sleep 6; P plunge; }
    job_sleep 8
    case $g in mode|reset) echo 1 > "$DUMP/mode.start"; job_sleep 12;; esac
    case $g in mode|reset) for i in $(seq 1 ${HITS:-0}); do job_press "${HIT_SW:-0}" 120; job_sleep 2; done;; esac
    job_shot "$JOB_OUT/g${n}_${g}_play.png"
    if [ "$g" = reset ]; then
        python3 "$RIG/swpoke.py" 36 3000 > /dev/null 2>&1 & python3 "$RIG/swpoke.py" 60 3000 > /dev/null 2>&1; wait $!
        job_sleep 8; P drain
    else
        over
        for i in 1 2 3 4 5 6 7 8; do job_press 34; job_sleep 1.5; done      # initials, if asked
    fi
    job_sleep 25
    sed -n "$((a0 + 1)),\$p" "$AL" > "$JOB_OUT/agent_${n}_$g.txt"
    sed -n "$((m0 + 1)),\$p" "$ML" > "$JOB_OUT/mode_${n}_$g.txt"
    job_say "game $n $g: $(wc -l < "$JOB_OUT/agent_${n}_$g.txt") agent lines; $(grep -a 'insider:' "$JOB_OUT/mode_${n}_$g.txt" | tail -2 | cut -c1-160 | tr '\n' '|')"
done
if [ -n "${REBOOT:-}" ]; then       # power off and on: what the game sends by itself at power-up
    cp "$ML" "$JOB_OUT/mode_before.log"; cp "$AL" "$JOB_OUT/padagent_before.log"
    cat "$DUMP/pad_insider_scores" > "$JOB_OUT/kept.txt" 2>&1
    (cd "$RIG" && bash killgame.sh) > /dev/null 2>&1 < /dev/null; rm -f "$ML" "$AL"
    job_boot 10; job_wait_attract 600 || job_fail "$JOB_WHY"
    job_wait_log "$AL" "picked protocol" 240 || job_say "no protocol line"; job_sleep 20
    cp "$AL" "$JOB_OUT/agent_90_boot.txt"; cp "$ML" "$JOB_OUT/mode_90_boot.txt"
fi
cp "$AL" "$JOB_OUT/padagent.log"; cp "$ML" "$JOB_OUT/mode.log"; cp "$DUMP/log/connectivity/game.log" "$JOB_OUT/" 2>/dev/null
job_pass "$n games"
