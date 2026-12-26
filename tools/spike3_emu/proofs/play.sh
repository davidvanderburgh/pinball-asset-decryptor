# play.sh SLOT - plays one proof on a running Spike 3 slot (s3proof.sh starts it beside the run; PAD-1286).
# PROOF picks what is played after a game is started and its first ball plunged (explore: EXPLORE_SEQ, PAD-1292):
#   ballsave  wait out the game's own save, trigger the mode, drain inside its save, shoot the served ball, drain again
#   game      keep the ball in play HOLD s (a probe mode does the rest: place_probe_mode.c)
#   mb        trigger the mode, plunge the balls it serves, shoot, drain them one by one
#   coil      trigger the mode, shoot through its holds
#   mode      trigger the mode, score its shots, keep the ball up until its clock ends it (PAD-1288..1290)
#   census    press every switch in CENSUS_NAMES once, print the id each reached the modes with (s3census.sh)
#   sweep     (PAD-1727) SWEEP_BALLS balls: every switch in SWEEP_NAMES (one name a line) pressed, then a drain and the
#             next ball plunged - the sound census of s3soundcensus.sh (the sound log hears what the game plays)
#   clock     the same as `mode`'s wait-out-the-clock play (PAD-1290, PAD-1291: 54 shots for 54 presses with allshots.cfg),
#             reachable by its own name: `coil|mode)` above is the case bash runs for PROOF=mode
#   stackmb   start the game's own multiball, trigger a `stack no` mode inside it, drain until it starts
#   parts     (PAD-2505, partsproof.sh) a mode's own sounds, lights and its wait for the game's own multiball
#   edge      (PAD-1322) the flipper buttons in attract, then in play the trigger, the scoring shots, a slingshot, a
#             pop bumper and the flipper buttons: with `value switch_edge_log N` in the port, every edge is logged
#   challenge (PAD-1506) with MENU_PICK (a mode.log regex: the start-menu entry the right flipper steps to before the
#             second Start): wait out the picked game's first ball, then DRAINS drains (a mode's own challenge, or
#             Prolonged Competition's entry with EXTRA=comp.cfg)
#   teams     (PAD-2002) with MENU_PICK (the start menu's CO-OP PLAY / TEAM PLAY entry) and EXTRA=coop.cfg: COOP_ADDS
#             more Starts (co-op teammates), then DRAINS turns, each shot, its save waited out and drained
#   spare     (PAD-1329) with spare_sweep_mode.c in the runtime (SO=): close the input its `sweep:` line names on the
#             board (s3press.py set) twice, 3 s each; its shot pulses the spare output it names (the bridge's nbtrace)
# The title's switch names (Star Wars ELG 1.10's by default) - each list is `|`-separated:
TRIGGER_SW=${TRIGGER_SW:-TOP LANE CENTER}                   # the mode files' trigger (0x40 x3 on ELG)
SHOT_SWS=${SHOT_SWS:-CENTER TARGET|HIDDEN TARGET|LEFT LUKE ORBIT}  # three of its scoring shots (0x20000138)
EARLY_SWS=${EARLY_SWS:-LEFT LUKE ORBIT|HIDDEN TARGET}       # starts the game's own ball save right after the plunge
GAME_MB_SW=${GAME_MB_SW:-DEATH STAR TARGET}                 # x3 starts the game's own multiball
GAME_MB_SWS=${GAME_MB_SWS:-}                                # or these, once each in turn (a title's lock sequence)
GAME_MB_TIMES=${GAME_MB_TIMES:-3}                            # GAME_MB_SW (a | list: in turn) played this many times (PAD-1291)
FLIP_SWS=${FLIP_SWS:-L FLIPPER BUTTON|R FLIPPER BUTTON}      # the flipper buttons (PROOF=edge)
NOHANDLER_SWS=${NOHANDLER_SWS:-LEFT SLINGSHOT|RIGHT POP BUMPER}   # switches the drain runs no handler for (PROOF=edge)
START_HOLD_MS=${START_HOLD_MS:-6000}                        # ELG's first-boot GAME SETUP screen takes a held Start
ATTRACT_WAIT=${ATTRACT_WAIT:-${SETTLE_S:-20}}               # after the runtime is up, before the first Start (WDR: ~60)
COINS=${COINS:-0}                                           # credits first (Walking Dead Remastered's fresh settings: 4; Pokemon LE is not on free play)
AFTER_START_SWS=${AFTER_START_SWS:-}                        # pressed after each Start (a character select)
SLOT=${1:-88}
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
P="python3 $REPO/tools/spike3_emu/s3press.py"
L=/var/tmp/pad-s3/slot$SLOT/connectivity.up/dump/mode.log
B=/var/tmp/pad-s3/slot$SLOT/bridge.log
sws() { local list s; IFS='|' read -r -a list <<< "$1"; for s in "${list[@]}"; do $P sw "$SLOT" "$s"; sleep "${2:-2}"; done; }
plunge() { $P plunge "$SLOT" 2>&1 | tail -1; }
drain() { $P drain "$SLOT" 2>&1 | tail -1; }
# startmode.go: ask the runtime for one of the game's own modes ("rule 1", "gmode 4"; armed by s3proof.sh)
ask() { local p; for p in $(pgrep -x game); do [ "$(readlink /proc/$p/root)" = "/var/tmp/pad-s3/slot$SLOT/root" ] || continue
    echo "$1" > "/tmp/startall.$SLOT"
    nsenter -t "$p" -m -- cp "/tmp/startall.$SLOT" "/var/tmp/pad-s3/slot$SLOT/root/connectivity/dump/startmode.go"; return; done; echo "[play] no game process"; }

# PAD-2003: PICK_FROM=eject (PROOF=handicap) - the pick's flipper presses come from a watcher of the bridge's live log,
# a second after the first ball leaves the trough: Fallout's dumped mode log trails its game by ~14 s, which held this
# script's own steps back, and its game auto-launches the ball ~7 s after the eject
if [ "${PICK_FROM:-}" = eject ]; then
  ( IFS='|' read -r -a wf <<< "$FLIP_SWS"; tail -n0 -F "$B" 2>/dev/null | grep -aqm1 "trough eject: a ball leaves"; sleep 1
    echo "[play] eject seen at $(date +%T.%N | cut -c1-12): the pick's presses"
    $P sw "$SLOT" "${wf[0]}" 300; sleep 1; $P sw "$SLOT" "${wf[0]}" 300; sleep 1; $P sw "$SLOT" "${wf[1]}" 300
    echo "[play] flippers pressed by $(date +%T.%N | cut -c1-12)" ) &
fi
sleep 5; for i in $(seq 1 240); do grep -q "ready on\|\[mode\]\|armed" $L 2>/dev/null && break; sleep 1; done
echo "[play] ready after ${i}s"; sleep "${ATTRACT_WAIT:-20}"   # Walking Dead Remastered takes a Start only ~60 s on
if [ "${PROOF:-game}" = edge ]; then
  echo "[play] attract: the flipper buttons at $(date +%T)"; IFS='|' read -r -a fl <<< "$FLIP_SWS"
  for s in "${fl[@]}"; do $P sw "$SLOT" "$s" 400; sleep 2; done
fi
# SETUP_HOLD_MS (PAD-2002): a held Start before any credit, to leave Star Wars ELG's first-boot GAME SETUP screen (its
# flipper buttons set the volume there, so the start menu cannot open until it is gone; PAD-1804: 6000)
[ "${SETUP_HOLD_MS:-0}" -gt 0 ] && { $P sw "$SLOT" "START BUTTON" "$SETUP_HOLD_MS"; sleep 5; }
[ "$COINS" -gt 0 ] && { $P coin "$SLOT" "$COINS"; sleep 3; }
# PAD-1506: a start menu that opens in attract (MENU_OPEN=flippers: both flipper buttons held at once, as Bond's and
# Pokemon's CHOOSE YOUR MODE OF PLAY): open it, step it to MENU_PICK, and the Start below picks it
if [ -n "${MENU_PICK:-}" ] && [ "${MENU_OPEN:-}" = flippers ]; then
  for t in 1 2 3; do
    # FLIP_HOLDS: ms per FLIP_SWS button. Star Wars ELG, Walking Dead and others close the menu when both are let
    # go at once: FLIP_HOLDS="2500|1500" (or MENU_STAGGER=1) lets the right one go a second first (PAD-2002, PAD-2003)
    IFS='|' read -r -a fl <<< "$FLIP_SWS"; IFS='|' read -r -a fh <<< "${FLIP_HOLDS:-}"
    [ "${MENU_STAGGER:-0}" = 1 ] && [ -z "${FLIP_HOLDS:-}" ] && fh=(2500 1500)
    for i in "${!fl[@]}"; do $P sw "$SLOT" "${fl[$i]}" "${fh[$i]:-1500}" & done; wait; sleep 3
    for m in $(seq 1 10); do grep -aqE "${MENU_SEEN:-appended|on the start menu as entry}" $L && break 2; sleep 1; done
  done
  echo "[play] attract menu after $t try(s): $(grep -aE "${MENU_SEEN:-appended|on the start menu as entry}" $L | tail -1 | cut -c1-160)"
  # PAD-2141: MENU_FOLDER (a mode.log regex: a folder entry on the way, PRACTICE's GAME MODES) is opened with ACTION_SW
  opened=0
  for m in $(seq 1 ${MENU_STEPS:-16}); do grep -aqE "$MENU_PICK" $L && break
    if [ -n "${MENU_FOLDER:-}" ] && [ $opened = 0 ] && grep -aqE "$MENU_FOLDER" $L; then
      opened=1; echo "[play] folder at $(date +%T): Action opens it"; $P sw "$SLOT" "${ACTION_SW:-ACTION BUTTON}"; sleep 3; continue
    fi
    $P sw "$SLOT" "${MENU_SW:-RIGHT FLIPPER BUTTON}"; sleep 2; done
  echo "[play] menu after $m step(s) at $(date +%T): $(grep -aE "$MENU_PICK" $L | tail -1 | cut -c1-160)"
  [ -n "${SHOTS:-}" ] && { sleep 1.5; F=$(ls /var/tmp/pad-s3/slot$SLOT/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1)
    [ -n "$F" ] && cp "$F" "$SHOTS/menu_pick.png"; }
fi
for k in $(seq 1 8); do
  # a retry drops its coins again: coins dropped while the game is still booting are not counted (PAD-1289, Pokemon)
  [ "$COINS" -gt 0 ] && [ "$k" -gt 1 ] && $P coin "$SLOT" "$COINS" > /dev/null 2>&1
  [ "$START_HOLD_MS" -gt 0 ] && { $P sw "$SLOT" "START BUTTON" "$START_HOLD_MS"; sleep 7; }
  $P sw "$SLOT" "START BUTTON"; sleep 8
  [ -n "$AFTER_START_SWS" ] && sws "$AFTER_START_SWS" 3
  # PAD-1506: the start menu comes once the game has started and its own start film has played (Pokemon): wait for
  # the runtime's menu line (MENU_SEEN), step it (MENU_SW) until it logs MENU_PICK, then Start
  if [ -n "${MENU_PICK:-}" ] && [ "${MENU_OPEN:-}" != flippers ] && grep -aq "in_game 0 -> 1" $L; then
    for m in $(seq 1 30); do grep -aqE "${MENU_SEEN:-appended|on the start menu as entry}" $L && break; sleep 1; done
    echo "[play] menu up after ${m}s: $(grep -aE "${MENU_SEEN:-appended|on the start menu as entry}" $L | tail -1 | cut -c1-160)"
    for m in $(seq 1 ${MENU_STEPS:-16}); do grep -aqE "$MENU_PICK" $L && break; $P sw "$SLOT" "${MENU_SW:-RIGHT FLIPPER BUTTON}"; sleep 2; done
    echo "[play] menu after $m step(s): $(grep -aE "$MENU_PICK" $L | tail -1 | cut -c1-160)"; $P sw "$SLOT" "START BUTTON"; sleep 8
  fi
  grep -q "in_game 0 -> 1\|\[probe\] in game${GAME_SEEN:+\|$GAME_SEEN}" $L && break   # GAME_SEEN: a mode's own line (PAD-1673)
done
echo "[play] game after $k start press(es)"; sleep 3
# PLUNGE=0 (PAD-1673): the first ball is left in the shooter lane (a screen game holds it there)
[ "${PLUNGE:-1}" = 1 ] && for k in $(seq 1 6); do out=$(plunge); echo "[play] plunge $k: $out"; echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
grep -a "turned round" $B | tail -1 | sed 's/^/[play] /'

case ${PROOF:-game} in
ballsave)
  sleep 2; sws "$EARLY_SWS" 1
  echo "[play] waiting out the game's own ball save"
  # PAD-2204: Stern's save timer pauses with no playfield switch for ~6 s; SAVE_TICK=1 presses EARLY_SWS every 3 s
  # while it runs down (tried on Transformers 1.00, whose save still never ran out in the rig)
  if [ "${SAVE_TICK:-0}" = 1 ]; then
    for k in $(seq 1 $(( ${GAME_SAVE_WAIT:-40} / 3 ))); do sws "$EARLY_SWS" 1 >/dev/null; sleep 3; done
  else sleep "${GAME_SAVE_WAIT:-40}"; fi
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] triggers in"; sleep 3
  grep -E "START|BALL SAVE|ball save" $L | tail -3
  echo "[play] drain inside the save at $(date +%T): $(drain)"; sleep 8
  grep -a "\[ball\]" $B | grep -v keep-alive | tail -4
  echo "[play] plunge after: $(plunge)"; sleep 2
  sws "$SHOT_SWS"; sleep 6
  echo "[play] drain after the save at $(date +%T): $(drain)"; sleep 12
  grep -E "END|end of ball|ball ended" $L | tail -4 ;;
game)
  sleep "${HOLD:-70}" ;;
handicap)
  # PAD-2003 (with PLUNGE=0 and a handicap.cfg in EXTRA): ball 1 waits in the shooter lane, so player 1's pick opens;
  # the left flipper twice and the right once walk it to -1, the plunge and a scoring shot take it, then a drain past
  # the ball save ends the ball (the game reads its adjustments at the ball's start and end)
  IFS='|' read -r -a fl <<< "$FLIP_SWS"
  # PICK_FROM=eject: from the bridge's live log, a second after the ball leaves the trough (Fallout: the dumped mode
  # log trails its game by ~14 s, and its game auto-launches the ball ~7 s after the eject)
  for k in $(seq 1 $(( ${PICK_WAIT:-150} * 5 ))); do grep -aq "pick is open" $L && break; sleep 0.2; done
  echo "[play] pick at $(date +%T.%N | cut -c1-12): $(grep -a "pick is open\|pick waits" $L | tail -1 | cut -c1-160)"
  # PICK_SHOT=1: the glass before the presses and after each (pick_<TAG>_<n>.png; the second-newest frame, as the
  # newest can be half written)
  glass() { [ "${PICK_SHOT:-0}" = 1 ] || return 0; sleep 1.5
    F=$(ls /var/tmp/pad-s3/slot$SLOT/frames/frame_*.png 2> /dev/null | sort -t_ -k2 -n | tail -2 | head -1)
    [ -n "$F" ] && cp "$F" "$OUT/pick_${TAG}_$1.png" && echo "[play] the glass ($1): $OUT/pick_${TAG}_$1.png"; }
  if [ "${PICK_FROM:-}" != eject ]; then   # else the watcher above pressed them
    glass 0
    $P sw "$SLOT" "${fl[0]}" 300; glass 1; sleep 1; $P sw "$SLOT" "${fl[0]}" 300; glass 2; sleep 1
    $P sw "$SLOT" "${fl[1]}" 300; glass 3; sleep 1
    echo "[play] flippers pressed by $(date +%T.%N | cut -c1-12)"
    # PAD-2378: PICK_TAKE (AC/DC: ACTION BUTTON) takes the pick; then the flippers and that button are the game's own
    # choice's: the right flipper steps it, the button picks
    if [ -n "${PICK_TAKE:-}" ]; then
      $P sw "$SLOT" "$PICK_TAKE" 300; glass 4; echo "[play] taken: $(grep -a "takes" $L | tail -1 | cut -c1-160)"
      $P sw "$SLOT" "${fl[1]}" 300; glass 5; $P sw "$SLOT" "$PICK_TAKE" 300; glass 6
    fi
  fi
  for k in $(seq 1 6); do out=$(plunge); echo "[play] plunge $k: $out"; echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
  sleep 2; sws "$EARLY_SWS" 1; sws "$SHOT_SWS" 2
  echo "[play] waiting out the ball save"; sleep "${SAVE_WAIT:-42}"
  echo "[play] drain at $(date +%T): $(drain)"; sleep "${HOLD:-20}"
  grep -a "handicap" $L | tail -6 ;;
coophand)
  # PAD-2003 (PLUNGE=0, coop.cfg and handicap.cfg in): Start with the right flipper held adds teammate 2, then each ball:
  # a pick walked with the flippers if one is open, the plunge, the shots, the ball save waited out and a drain, over
  # DRAINS drains (the turn changes are where co-op and the handicaps once stopped ELG's game)
  IFS='|' read -r -a fl <<< "$FLIP_SWS"
  $P sw "$SLOT" "${fl[1]}" 4000 & sleep 1; $P sw "$SLOT" "START BUTTON"; wait; sleep 3
  echo "[play] teammates: $(grep -a "co-op" $L | grep -a "join\|teammate" | tail -1 | cut -c1-160)"
  for d in $(seq 1 "${DRAINS:-5}"); do
    for k in $(seq 1 40); do grep -a "pick is open" $L | wc -l | grep -qx "$d" && break; sleep 0.5; done
    echo "[play] ball $d pick at $(date +%T): $(grep -a "pick is open" $L | tail -1 | cut -c1-140)"
    $P sw "$SLOT" "${fl[0]}" 300; sleep 1; $P sw "$SLOT" "${fl[1]}" 300; sleep 1; $P sw "$SLOT" "${fl[0]}" 300; sleep 1
    for k in $(seq 1 6); do out=$(plunge); echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
    echo "[play] plunge $d: $out"
    sleep 2; sws "$EARLY_SWS" 1; sws "$SHOT_SWS" 2
    sleep "${SAVE_WAIT:-42}"
    echo "[play] drain $d at $(date +%T): $(drain)"; sleep 14
    grep -a "co-op: ball\|game is over" $L | tail -1 | sed 's/^/[play] /' | cut -c1-170
    grep -aq "the game's end counts" $L && { echo "[play] game over after $d drain(s)"; break; }
  done
  grep -a "handicap\|co-op: ball" $L | tail -14 ;;
fullgame)
  # PAD-1804: a whole game for the input trace (a "machine" game to replay): each ball gets the early and scoring
  # shots, its ball save waited out (SAVE_WAIT), then a drain, up to DRAINS drains, until the runtime says the game is
  # in the trace (`input trace: game N is in`); a drain the game served back is drained again
  for d in $(seq 1 "${DRAINS:-8}"); do
    sleep 2; sws "$EARLY_SWS" 1; sws "$SHOT_SWS" 2
    sleep "${SAVE_WAIT:-42}"
    echo "[play] drain $d at $(date +%T): $(drain)"; sleep 14
    grep -aq "input trace: game [0-9]* is in" $L && { echo "[play] game over after $d drain(s)"; break; }
    for k in $(seq 1 6); do out=$(plunge); echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
    echo "[play] plunge after drain $d: $out"
  done
  sleep 6 ;;
mb)
  sleep 4
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] triggers in at $(date +%s)"
  for k in $(seq 1 8); do sleep 3; echo "[play] mb plunge $k: $(plunge)"; done
  sws "$SHOT_SWS"
  grep -E "multiball|balls" $L | tail -5
  for round in 1 2 3 4 5 6; do
    echo "[play] drain $round: $(drain)"; sleep 8
    grep -E "TEST.*END|ended|ours is over" $L | tail -1
  done
  sleep 10 ;;
coil|mode)
  sleep 4
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] triggers in at $(date +%s)"
  for r in $(seq 1 8); do sleep 4; sws "$SHOT_SWS" 1; done
  sleep 10 ;;
clock)
  sleep 4
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] triggers in at $(date +%s)"; sleep 2
  for r in 1 2; do sws "$SHOT_SWS" 2; done
  echo "[play] shots in at $(date +%s); waiting out the clock"
  for k in $(seq 1 90); do grep -qE "END|ended" $L && break; sleep 1; done
  grep -E "START|END|ended|score" $L | tail -8
  sleep 10 ;;
census)
  sleep 6
  while IFS= read -r n; do
    [ -n "$n" ] || continue
    b=$(grep -c "\[probe\] shot" $L); $P sw "$SLOT" "$n" < /dev/null > /dev/null 2>&1; sleep 1.6
    m=$(grep "\[probe\] shot" $L | tail -n +$((b+1)) | head -1 | awk '{print $NF}')
    [ -n "$m" ] && echo "[census] $(python3 -c 'import sys; print(int(sys.argv[1].replace("_", ""), 16).bit_length() - 1 + 64 * int(sys.argv[2]))' "$m" "${CENSUS_HALF:-0}") $n"       || echo "[census] - $n"
  done < "$CENSUS_NAMES" ;;
sweep)
  for b in $(seq 1 "${SWEEP_BALLS:-6}"); do
    sleep 3; n=0
    while IFS= read -r s; do [ -n "$s" ] && { $P sw "$SLOT" "$s" < /dev/null > /dev/null 2>&1; n=$((n+1)); sleep 1.2; }; done < "$SWEEP_NAMES"
    echo "[play] ball $b: $n switches pressed at $(date +%T); drain: $(drain)"; sleep 14
    for k in $(seq 1 4); do out=$(plunge); echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
    echo "[play] ball $((b+1)) plunged: $out"
  done
  sleep 10 ;;
stackmb)
  sleep 4
  if [ -n "${GAME_MB_SWS:-}" ]; then sws "$GAME_MB_SWS" 2; else for k in $(seq 1 "${GAME_MB_TIMES:-3}"); do sws "$GAME_MB_SW" 2; done; fi
  echo "[play] the game's own multiball asked for at $(date +%s)"
  for k in $(seq 1 6); do sleep 3; echo "[play] mb plunge $k: $(plunge)"; done
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] the mode's trigger inside the game's multiball at $(date +%s)"; sleep 4
  for round in 1 2 3 4 5 6; do
    echo "[play] drain $round: $(drain)"; sleep 8
    $P sw "$SLOT" "$TRIGGER_SW"; sleep 3
    grep -q "STACK MB START" $L && { echo "[play] started after drain $round"; break; }
  done
  sleep 25 ;;
explore)   # PAD-1292: what starts a title's own multiball - EXPLORE_SEQ="SWITCH*hits|..." , the trough after each
  sleep 4; IFS='|' read -r -a steps <<< "$EXPLORE_SEQ"
  for e in "${steps[@]}"; do
    s=${e%\**}; n=${e##*\*}; [ "$n" = "$e" ] && n=1
    for k in $(seq 1 "$n"); do $P sw "$SLOT" "$s"; sleep 2; done
    sleep 3; echo "[play] after $s x$n: $(plunge)"
  done
  sleep 10 ;;
edge)
  sleep 4
  for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
  echo "[play] triggers in at $(date +%T)"; sleep 3
  for r in 1 2; do
    echo "[play] round $r: shots"; sws "$SHOT_SWS" 2
    echo "[play] round $r: no-handler switches"; sws "$NOHANDLER_SWS" 2
    echo "[play] round $r: flipper buttons"; IFS='|' read -r -a fl <<< "$FLIP_SWS"
    for s in "${fl[@]}"; do $P sw "$SLOT" "$s" 600; sleep 2; done
  done
  sleep 10 ;;
practice)   # PAD-2141 (MENU_FOLDER + MENU_PICK: one of the game's own modes under PRACTICE): the game's own Start of the
  # mode, the mode running HOLD s, the ball drained, then the practice menu; SHOTS (a dir) gets the glass at each step
  shot() { [ -n "${SHOTS:-}" ] || return 0; sleep 1.5
    F=$(ls /var/tmp/pad-s3/slot$SLOT/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1)
    [ -n "$F" ] && cp "$F" "$SHOTS/$1.png"; }
  for k in $(seq 1 120); do grep -aqE "start a mode: .*started|is running" $L && break; sleep 1; done
  echo "[play] mode after ${k}s: $(grep -aE "start a mode|is running" $L | tail -1 | cut -c1-180)"; shot started
  sws "$SHOT_SWS" 2; sleep "${HOLD:-25}"; shot running
  for d in $(seq 1 ${DRAINS:-1}); do echo "[play] drain $d at $(date +%T): $(drain)"; sleep 10; done
  for k in $(seq 1 90); do grep -aqE "practice mode: (the )?menu|practice menu" $L && break; sleep 1; done
  sleep 4; shot menu
  grep -aE "practice|start a mode|PRACTICE" $L | grep -av "row found\|armed\|waits in\|a pick is" | cut -c1-200 | tail -24 ;;
parts)   # PAD-2505 (partsproof.sh): one mode with its own sounds, lights and `stack no`, started once with one ball up, then
  # asked for inside the game's own multiball (MB_MODES, "rule 1|gmode 4": the first that puts two balls up) and drained
  started() { grep -ac "PARTS TEST START (" $L; }; ended() { grep -acE "PARTS TEST (END|OVER)" $L; }
  sleep 4
  for k in 1 2 3 4 5 6; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; [ "$(started)" -gt 0 ] && break; done
  echo "[play] mode starts: $(started) at $(date +%T)"; sleep 2; sws "$SHOT_SWS" 2
  for k in $(seq 1 60); do [ "$(ended)" -gt 0 ] && break; sleep 1; done
  echo "[play] mode ends: $(ended) at $(date +%T)"; sleep 4
  IFS='|' read -r -a ml <<< "${MB_MODES:-}"
  for m in "${ml[@]}"; do
    ask "$m"; sleep 3; echo "[play] $m: $(grep -a 'start a mode:' $L | tail -1 | cut -c1-160)"
    for k in 1 2 3; do sleep 3; echo "[play] mb plunge $k: $(plunge)"; done; sleep 4
    for k in 1 2 3; do $P sw "$SLOT" "$TRIGGER_SW"; sleep 2; done
    grep -aq "PARTS TEST not started (" $L && break
    [ "$(started)" -gt 1 ] && { echo "[play] the mode started: $m put no two balls up"
      for k in $(seq 1 60); do [ "$(ended)" -gt 1 ] && break; sleep 1; done; }
  done
  echo "[play] held back: $(grep -a 'PARTS TEST not started (' $L | tail -1)"; n=$(started)
  for round in 1 2 3 4 5 6 7 8; do
    echo "[play] drain $round: $(drain)"; sleep 8; $P sw "$SLOT" "$TRIGGER_SW"; sleep 3
    [ "$(started)" -gt "$n" ] && { echo "[play] started after drain $round"; break; }
  done
  sleep 12 ;;
rules)   # PAD-2506 (rulesproof.sh): RULE_X placed over, counted as completed, RULE_Y held off, then let through
  n() { grep -acE "$1" $L; }; ANS="start a mode: .* (not )?started|start a mode: .*(turned away|did not|no answer)"
  seen() { local k; for k in $(seq 1 "$3"); do [ "$(n "$1")" -gt "$2" ] && return 0; sleep 1; done; return 1; }
  res() { echo "[rules] $1: $([ "$2" = 0 ] && echo PASS || echo FAIL) $(grep -aE "$3" $L | tail -1 | cut -c1-190)"; }
  if [ "$RULES" = own ]; then
    seen "OWN TEST START" 0 30; res "a mode of ours is the game" $? "OWN TEST START"
    b=$(n "block: "); ask "$RULE_Y"; seen "block: " "$b" 15; res "$RULE_Y held off in our game" $? "block: "
    sleep 6; [ "$(n "follow: .*\(it runs now\)")" = 0 ]; res "none of the game's modes ran" $? "follow: "
  elif [ "$RULES" = done ]; then
    ask "$RULE_X"; seen "start a mode: .* started" 0 15; res "$RULE_X starts" $? "start a mode: .*"
    for k in $(seq 1 "${DONE_ROUNDS:-6}"); do [ "$(n "DONE TEST START")" -gt 0 ] && break; sws "${DONE_SWS:-$SHOT_SWS}" "${DONE_GAP:-2}"; done
    for k in 1 2 3; do seen "DONE TEST START" 0 8 && break; drain > /dev/null; done
    seen "DONE TEST START" 0 2; res "DONE TEST after $RULE_X completed" $? "DONE TEST START"
  elif [ "$RULES" = wizard ]; then
    sws "${TRIGGER_SW:-$SHOT_SWS}|$SHOT_SWS" 1; seen "WIZ TEST START" 0 10; res "WIZ TEST starts" $? "WIZ TEST START"
    # nothing of the game's in its way: it starts at once; else it waits, and the shots go on
    for k in 1 2 3 4 5; do seen "game wizard .*: started for player" 0 8 && break; sws "$SHOT_SWS" 1; done
    seen "game wizard .*: started for player" 0 1; res "the game's mini-wizard handed over" $? "game wizard .*player"
    sleep 12; pgrep -x game > /dev/null; res "the game plays on" $? "game wizard .*player"
  elif [ "$RULES" = extras ]; then   # the mode's own start, then its shots one by one, then its end
    sws "${TRIGGER_SW:-$SHOT_SWS}|$SHOT_SWS" 1; seen "EXTRAS TEST START" 0 10; res "EXTRAS TEST starts" $? "EXTRAS TEST START"
    sleep 6; sws "$SHOT_SWS" 6; seen "EXTRAS TEST (END|OVER)" 0 40; res "EXTRAS TEST ends" $? "EXTRAS TEST (END|OVER)"
    sleep 8; pgrep -x game > /dev/null; res "the game plays on" $? "EXTRAS TEST (END|OVER)"
  else
    w=0; if [ "$RULES" != with ]; then
    ask "$RULE_X"; seen "PLACE TEST START" 0 15; res "ours in place of $RULE_X" $? "PLACE TEST START"
    seen "DONE TEST START" 0 25; res "DONE TEST after it completed" $? "DONE TEST START"
    b=$(n "block: "); w=$(n "WITH TEST START"); ask "$RULE_Y"; seen "block: " "$b" 8; res "$RULE_Y held off while ours runs" $? "block: "
    sleep 4; [ "$(n "WITH TEST START")" = "$w" ] && [ "$(n "block: ")" -gt "$b" ]; res "$RULE_Y did not start" $? "start a mode: .*"
    seen "DONE TEST (END|OVER)" 0 25
    fi
    sleep 2; ask "$RULE_Y"; seen "WITH TEST START" "$w" 12; res "control: $RULE_Y starts, WITH TEST beside it" $? "WITH TEST START"
    sleep 5
    # a mode may end with the ball, or last to its own end: drained past the ball save, up to the game's end
    for k in $(seq 1 "${WITH_DRAINS:-4}"); do [ "$(n "WITH TEST (END|OVER)")" -gt 0 ] && break
      if [ "${TILT:-0}" = 1 ]; then for t in 1 2 3 4; do $P sw "$SLOT" "TILT PENDULUM"; sleep 2; done   # a tilted ball is not served back
      else sws "$EARLY_SWS" 1; sws "$SHOT_SWS" 1; fi; seen "WITH TEST (END|OVER)" 0 "${SAVE_WAIT:-25}" && break; echo "[play] drain $k: $(drain)"; sleep 8; done
    [ "$(n "WITH TEST (END|OVER)")" -gt 0 ]; res "WITH TEST ends with it" $? "WITH TEST (END|OVER)"
  fi
  sleep 4; touch "/tmp/rules_done.$SLOT" ;;
startall)   # PAD-2379 (MODE_LIST="rule 1|gmode 4|...", s3shots.py writes it): every mode of the game's the port lists,
  # started one after another in this one game by its own start (startmode.go), SHOT_SW pressed before and in each
  # MODE_RETRY=1: a mode turned away (a longer one still runs) or not answered (a video mode is up) is asked for once more in a new game
  [ -n "${SHOT_SW:-}" ] && { echo "[play] $SHOT_SW before any mode"; $P sw "$SLOT" "$SHOT_SW"; sleep 3; grep -a "game mode shot sounds: switch" $L | tail -1; }
  IFS='|' read -r -a ml <<< "$MODE_LIST"; ok=0
  start1() { local n0 k; n0=$(grep -ac "start a mode: .* \(not \)\?started" $L); ask "$1"
    for k in $(seq 1 32); do [ "$(grep -ac "start a mode: .* \(not \)\?started" $L)" -gt "$n0" ] && break; sleep 0.5; done
    ln=$(grep -a "start a mode: .* \(not \)\?started" $L | tail -1); [ "$k" -lt 32 ] || ln="no answer"; }
  for m in "${ml[@]}"; do
    start1 "$m"
    if [ "${MODE_RETRY:-0}" = 1 ] && echo "$ln" | grep -q "not started\|no answer"; then
      over() { grep -a "in_game . -> ." $L | tail -1 | grep -q "$1"; }
      for k in $(seq 1 6); do drain > /dev/null; sleep 9; over "1 -> 0" && break; plunge > /dev/null; sleep 20; done   # past the ball save
      for k in $(seq 1 8); do over "0 -> 1" && break
        [ "$COINS" -gt 0 ] && $P coin "$SLOT" "$COINS" > /dev/null 2>&1; $P sw "$SLOT" "START BUTTON"; sleep 8
        [ -n "$AFTER_START_SWS" ] && sws "$AFTER_START_SWS" 3; done
      plunge > /dev/null; sleep 4; start1 "$m"; m="$m (new game)"
    fi
    echo "[play] $m: ${ln#*start a mode: }" | cut -c1-200; echo "$ln" | grep -q " started (" && ok=$((ok+1))
    [ -n "${SHOT_SW:-}" ] && { sleep "${MODE_WAIT:-2}"; $P sw "$SLOT" "$SHOT_SW" > /dev/null; sleep 1; }
    pgrep -x game > /dev/null || { echo "[play] the game stopped"; break; }
  done
  echo "[play] startall: $ok of ${#ml[@]} started"; grep -a "game mode shot sounds" $L | cut -c1-230 | tail -"${SHOT_LINES:-40}" ;;
challenge)   # PAD-1506 (MENU_PICK picked the entry): wait out the picked game's first ball, then drain to its end
  for k in $(seq 1 120); do grep -aqE "END|ended" $L && break; sleep 1; done
  for d in $(seq 1 ${DRAINS:-3}); do echo "[play] drain $d: $(drain)"; sleep 8; plunge > /dev/null; sleep 4; done
  grep -aE "challenge|competition|START|END|one ball|extra ball|high score" $L | tail -14
  sleep 5 ;;
teams)   # PAD-2002 (EXTRA=coop.cfg, MENU_PICK the start menu's CO-OP PLAY / TEAM PLAY entry): COOP_ADDS more Starts in
         # ball 1 (teammates), then each turn its shots, the save waited out (SAVE_WAIT) and a drain, up
         # to DRAINS drains or the game's end                 
  sleep 6; for k in $(seq 1 "${COOP_ADDS:-0}"); do   # a credit and AFTER_START_SWS for each
    [ "$COINS" -gt 0 ] && { $P coin "$SLOT" "$COINS" > /dev/null 2>&1; sleep 3; }; $P sw "$SLOT" "START BUTTON"; sleep 4; [ -n "$AFTER_START_SWS" ] && sws "$AFTER_START_SWS" 3; done
  if [ -n "${STYLE_STEPS:-}" ]; then   # PAD-2002: a card with characters asks NORMAL / CHARACTERS / ENHANCED first:
    # the right flipper steps STYLE_STEPS on, then Action takes it (no ACTION_SW: the one shown is taken after 20 s)
    for k in $(seq 1 180); do grep -aq "styles: the chooser is up" $L && break; sleep 1; done
    echo "[play] style chooser up after ${k}s"; RF=${FLIP_SWS##*|}
    for k in $(seq 1 "$STYLE_STEPS"); do sleep 1.5; $P sw "$SLOT" "$RF"; done
    sleep 1.5; if [ -n "${ACTION_SW:-}" ]; then $P sw "$SLOT" "$ACTION_SW"; else sleep 22; fi
    sleep 4; grep -a "styles:" $L | tail -3
  fi
  for d in $(seq 1 "${DRAINS:-4}"); do
    sleep 2; sws "$EARLY_SWS" 1; sws "$SHOT_SWS" 2
    if [ -n "${ACTION_SW:-}" ]; then   # PAD-2002: a character's Action x2 power (its save or added ball), past its pick,
      # the two presses from one process (the runtime wants them 600 ms apart at most), 5 s before the drain: a save
      # catches it, and the game counts its ball save
      sleep $(( ${SAVE_WAIT:-42} > 6 ? ${SAVE_WAIT:-42} - 5 : 1 ))
      python3 -c "import sys, time; sys.path.insert(0, '$REPO/tools/spike3_emu'); import s3press as S
S.sw_by_name($SLOT, sys.argv[1], 150); time.sleep(0.2); S.sw_by_name($SLOT, sys.argv[1], 150)" "$ACTION_SW"
      echo "[play] Action x2 at $(date +%T)"; sleep 5
    else
      sleep "${SAVE_WAIT:-42}"
    fi
    echo "[play] drain $d at $(date +%T): $(drain)"; sleep 14
    grep -aq "the game is over" $L && { echo "[play] game over after $d drain(s)"; break; }
    for k in $(seq 1 6); do out=$(plunge); echo "$out" | grep -q "nothing in the shooter" || break; sleep 4; done
    echo "[play] plunge after drain $d: $out"
  done
  grep -aE "teams:|co-op:" $L | tail -24
  sleep 5 ;;
spare)
  for i in $(seq 1 60); do grep -q "sweep: input" $L && break; sleep 1; done
  ln=$(grep -a -m1 "sweep: input" $L); echo "[play] $ln"
  io=$(echo "$ln" | sed -n 's/.*sweep: input \([0-9]*\):\([0-9]*\) .*/\1 \2/p')
  [ -n "$io" ] || { echo "[play] no spare input chosen"; exit 0; }
  for r in 1 2; do
    echo "[play] round $r: spare input $io closed at $(date +%T)"; $P set "$SLOT" $io 1; sleep 3
    echo "[play] round $r: spare input $io open at $(date +%T)"; $P set "$SLOT" $io 0; sleep 6
  done
  sleep 5 ;;
esac
echo "[play] done"
