#!/bin/bash
# sgrun.sh - PAD-1656's screen game state on a Spike 3 rig (PAD-1673), hidden and muted. As root in WSL:
#
#   SG=<a mode64.so built from screen_game_test_mode.c (build_mode.sh -a a64)> SLOT=86 TAG=a \
#     [TITLE=<titles/<game>.env> BTNS="<left> <right> <action or 0> <start> <service>" ACTION_SW="ACTION BUTTON"] \
#     bash sgrun.sh
#
# s3proof.sh boots the title (Star Wars ELG 1.10 by default) with the runtime, its port and a buttons.cfg naming the
# cabinet's buttons (BTNS: the ids cabinet_buttons.switch_ids reads off the program), and starts a game whose first
# ball is LEFT IN THE SHOOTER LANE (PLUNGE=0). Then, through the game's own mount namespace (gfxrun.sh's way): sg.on
# (screen game: the buttons hidden, the flippers off, the ball kept in the lane), the button sequence (taps of each,
# holds, an alternating run, Start mashed, and Action tapped, held and mashed where the title has one), 15 s more,
# sg.off; then the flippers pressed, the ball plunged, its save waited out and the ball drained: the next ball must be
# player 1's (the seven hidden Starts added no one). CONTROL=1 is the control run: no Start in it (the right flipper
# instead), one Start after sg.off, and the next ball is player 2's (a Start the game hears adds a player).
# The bridge logs the node boards' flipper rules as the game arms, clears and fires them, and the ball model's moves.
# The verdict is sgcheck64.py's (beside this script).
set -u
SLOT=${SLOT:-$(bash "${REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}/tools/spike3_emu/s3slot.sh" free)}; TAG=${TAG:-a}   # PAD-1705: the lowest free slot, reused
REPO=${REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}   # REPO= when run from a copy (an edit mid-run breaks bash)
HERE=$REPO/tools/spike3_emu/proofs
SG=${SG:?a mode64.so built from screen_game_test_mode.c}
if [ -n "${TITLE:-}" ]; then set -a; . "$HERE/titles/$TITLE.env"; set +a; fi
FLIP_SWS=${FLIP_SWS:-L FLIPPER BUTTON|R FLIPPER BUTTON}
IFS='|' read -r LF RF <<< "$FLIP_SWS"
read -r B_L B_R B_A B_S B_V <<< "${BTNS:-50 49 0 60 17}"   # Star Wars ELG 1.10: no Action
OUT=${OUT:-/var/tmp/pad-sgrun}/out_$TAG; rm -rf "$OUT"; mkdir -p "$OUT"
SD=/var/tmp/pad-s3/slot$SLOT
D=$SD/connectivity.up/dump
P="python3 $REPO/tools/spike3_emu/s3press.py"
{ echo "input left $B_L"; echo "input right $B_R"; [ "$B_A" != 0 ] && echo "input action $B_A"
  echo "input start $B_S"; echo "input service $B_V"; } > "$OUT/buttons.cfg"
(
  sleep 20   # s3proof's --fresh empties the slot first
  for i in $(seq 1 700); do grep -aq "\[play\] game after" /var/tmp/pad-s3proof/s$SLOT/play_$TAG.out 2>/dev/null && break; sleep 1; done
  # SG_TRIGGER=sg.arm: the screen game on the first step a ball sits in the shooter lane; sg.save: below
  echo "[sgrun] game started after ${i}s"; [ "${SG_TRIGGER:-sg.on}" = sg.on ] && sleep 6
  put() { local p; for p in $(pgrep -f "/games/"); do
            [ "$(readlink /proc/$p/root)" = "$SD/root" ] && { : > /tmp/pad1673_t.$SLOT; nsenter -t "$p" -m -- cp /tmp/pad1673_t.$SLOT "$SD/root/connectivity/dump/$1" 2>/dev/null && return; }
          done; echo "[sgrun] no game process for $1"; }
  mark() { echo "[sgrun] $1 at $(date +%T.%N | cut -c1-12)"; }
  sw() { $P sw "$SLOT" "$1" "${2:-150}" > /dev/null 2>&1; sleep "${3:-0.6}"; }
  # PRE=release: both flippers pressed and let go first (a button the rig left closed); PRE=hold: the right flipper
  # held across the screen game's start and let go 2 s in (a player holding it as a video mode begins)
  [ "${PRE:-}" = release ] && { sw "$LF" 100 0.3; sw "$RF" 100 0.3; }
  if [ "${PRE:-}" = hold ]; then mark "right flipper held"; $P sw "$SLOT" "$RF" 4000 > /dev/null 2>&1 & sleep 1.5; fi
  mark "sg.on"; put "${SG_TRIGGER:-sg.on}"
  [ "${PRE:-}" = hold ] && wait
  # SG_TRIGGER=sg.save (a title whose auto plunger launches its first ball at once: Fallout LE 0.82): the screen game
  # begins with the ball in play; it is drained inside its ball save, and the ball the game serves back must stay
  if [ "${SG_TRIGGER:-}" = sg.save ]; then sleep 2; mark "save drain"; echo "[sgrun] $($P drain "$SLOT" 2>&1 | tail -1)"; sleep 12; fi
  for i in $(seq 1 30); do grep -aq "SG ON\|screen game: .*refused" "$D/mode.log" && break; sleep 1; done
  sleep 2
  ST="START BUTTON"; [ "${CONTROL:-0}" = 1 ] && ST="$RF"     # the control run presses no Start in it
  mark "taps"; sw "$LF"; sw "$RF"; sw "$ST"
  mark "holds"; sw "$LF" 700 1; sw "$RF" 1500 1
  mark "alternating"; for k in $(seq 1 12); do sw "$LF" 80 0.15; sw "$RF" 80 0.15; done
  mark "start mash"; for k in $(seq 1 6); do sw "$ST" 80 0.2; done
  if [ "$B_A" != 0 ]; then
    mark "action"; sw "${ACTION_SW:-ACTION BUTTON}"; sw "${ACTION_SW:-ACTION BUTTON}" 1000 1
    for k in $(seq 1 4); do sw "${ACTION_SW:-ACTION BUTTON}" 80 0.2; done
  fi
  sleep 15
  mark "sg.off"; put sg.off; sleep 4
  mark "flipper after"; sw "$LF" 300 1; sw "$RF" 300 1
  # the game's: it adds player 2 (a title not on free play spent its credits on player 1: COINS buys player 2's)
  [ "${CONTROL:-0}" = 1 ] && { [ "${COINS:-0}" -gt 0 ] && { $P coin "$SLOT" "$COINS" > /dev/null 2>&1; sleep 3; }
    mark "control start"; sw "START BUTTON" 150 4; }
  HIT=${SHOT_SWS:-CENTER TARGET|HIDDEN TARGET|LEFT LUKE ORBIT}; HIT=${HIT%%|*}    # a scoring switch: the ball is in play
  mark "plunge"; echo "[sgrun] $($P plunge "$SLOT" 2>&1 | tail -1)"; sleep 3; sw "$HIT"; sleep 40   # past its ball save
  # the ball's end: drained (again if a save served it back) until the next ball starts
  for k in 1 2 3; do
    mark "drain $k"; echo "[sgrun] $($P drain "$SLOT" 2>&1 | tail -1)"; sleep 20
    [ "$(grep -ac "SG BALL START" "$D/mode.log")" -ge 2 ] && break
    echo "[sgrun] $($P plunge "$SLOT" 2>&1 | tail -1)"; sleep 3; sw "$HIT"; sleep 10
  done
  mark "done"
) > "$OUT/driver.out" 2>&1 &
GAME_SEEN="SG TEST START" PLUNGE=0 PROOF=game HOLD=${HOLD:-150} SECS=${SECS:-480} SO="$SG" BTNCFG="$OUT/buttons.cfg" \
  SLOT=$SLOT TAG=$TAG OUT=$OUT PAD_LABEL=PAD-1673 bash "$HERE/s3proof.sh"
wait
python3 "$HERE/sgcheck64.py" "$OUT" "$TAG"
