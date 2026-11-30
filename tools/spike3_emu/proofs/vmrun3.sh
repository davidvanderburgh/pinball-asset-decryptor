#!/bin/bash
# vmrun3.sh - PAD-1673: the worked example (Night Harbour) played inside a real game on a Spike 3 rig, hidden and muted.
# As root in WSL, after `python scripts/proof_pad1673_rig.py <out> stage` (the card's files as Try it stages them):
#
#   OUT=/mnt/c/.../<out> SLOT=89 [CARD=...] [LIVE_S=240] bash vmrun3.sh
#
# The card boots with the Try it set (PAD_S3_MODE_SO = <out>/mode.so, PAD_S3_MODE_FILES = <out>/files: the port, the
# buttons.cfg, the video mode's .assets and .padgfx, its sounds and scenes), a game is started (play.sh, its first ball
# left in the shooter lane), and in the game's own mount namespace each recording is played through the runtime:
# <slug>.inputs (one input word a step), .replay ("seed 1 level 0 offset 0"), .holds (the chosen steps), then Start
# mode now (<slug>.start). At each "held at step N" the newest frame of the glass is copied to <out>/rig_<run>_<N>.png
# and <slug>.go lets it on; its END line goes to <out>/rig.json. Then a LIVE play: Start mode now with no recording, the
# cabinet's buttons pressed (flippers, Start: ELG's Action) until the mode ends by itself or LIVE_S passes; then the
# flippers are pressed (they must flip again: the bridge's [rule] lines). The runtime's log is <out>/mode_vm.log, the
# bridge's <out>/bridge_vm.log.
set -u
SLOT=${SLOT:-$(bash "${REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}/tools/spike3_emu/s3slot.sh" free)}   # PAD-1705: the lowest free slot, reused
OUT=${OUT:?the proof folder (stage first)}
SLUG=${SLUG:-night_harbour}
REPO=${REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}
HERE=$REPO/tools/spike3_emu/proofs
CARD=${CARD:-/mnt/d/Pinball/images/Stern/spike3/star_wars_elg-1_10_0_spike3.Release.64G.sdcard-secure.raw}
SD=/var/tmp/pad-s3/slot$SLOT
D=$SD/connectivity.up/dump
W=/var/tmp/pad1673/vm$SLOT; rm -rf "$W"; mkdir -p "$W/files"
cp "$OUT/mode.so" "$W/mode64.so"; cp -r "$OUT/files/." "$W/files/"
P="python3 $REPO/tools/spike3_emu/s3press.py"
rm -f "$D/mode.log"
(
  sleep 20
  for i in $(seq 1 700); do grep -aq "\[play\] game after" "$W/play.out" 2>/dev/null && break; sleep 1; done
  echo "[vm] game started after ${i}s"; sleep 6
  gpid() { local p; for p in $(pgrep -f "/games/"); do [ "$(readlink /proc/$p/root)" = "$SD/root" ] && { echo "$p"; return; }; done; }
  put() { nsenter -t "$(gpid)" -m -- cp "$1" "$SD/root/connectivity/dump/$2"; }
  rmd() { nsenter -t "$(gpid)" -m -- rm -f "$SD/root/connectivity/dump/$1"; }
  touchd() { : > "$W/t"; put "$W/t" "$1"; }
  lines() { grep -ac "" "$D/mode.log"; }
  json="{"
  for run in win loss; do
    holds=$(python3 -c "import json;print(' '.join(str(s) for s in json.load(open('$OUT/holds.json'))['$run']))")
    echo "seed 1 level 0 offset 0" > "$W/replay"; echo "$holds" > "$W/holds"
    for f in go start stop; do rmd "$SLUG.$f"; done
    put "$OUT/$run.inputs" "$SLUG.inputs"; put "$W/replay" "$SLUG.replay"; put "$W/holds" "$SLUG.holds"
    from=$(lines); touchd "$SLUG.start"
    echo "[vm] $run: started at $(date +%T)"
    end=""
    for t in $(seq 1 900); do
      new=$(tail -n +"$((from + 1))" "$D/mode.log")
      n=$(echo "$new" | grep -ao "held at step [0-9]*" | tail -1 | grep -o "[0-9]*$")
      if [ -n "$n" ] && [ ! -f "$OUT/rig_${run}_$(printf %05d "$n").png" ]; then
        sleep 1.5
        f=$(ls -t "$SD/frames" | sed -n 2p)      # the newest may be half written; the held step is in both
        cp "$SD/frames/$f" "$OUT/rig_${run}_$(printf %05d "$n").png"
        echo "[vm] $run: held at $n, frame $f"
        from=$(lines); rmd "$SLUG.go"; touchd "$SLUG.go"
        continue
      fi
      end=$(echo "$new" | grep -ao "END steps=[0-9]* hash=[0-9a-f]* outcome=-\?[0-9]* score=-\?[0-9]*" | tail -1)
      [ -n "$end" ] && break
      echo "$new" | grep -aq "vm $SLUG: not started" && { echo "[vm] $run: $(echo "$new" | grep -a "not started" | tail -1)"; break; }
      sleep 1
    done
    echo "[vm] $run: $end"
    for f in inputs holds go replay; do rmd "$SLUG.$f"; done
    json="$json\"$run\": {\"end\": $(python3 -c "
import sys;e='$end'.split()[1:];print('{'+', '.join('\"%s\": \"%s\"' % tuple(x.split('=')) for x in e)+'}' if e else 'null')")},"
    sleep 8
  done
  # the live play: the cabinet's buttons, no recording
  from=$(lines); touchd "$SLUG.start"; echo "[vm] live: started at $(date +%T)"
  t0=$(date +%s); presses=0; end=""
  while [ $(( $(date +%s) - t0 )) -lt "${LIVE_S:-240}" ]; do
    case $((RANDOM % 5)) in
      0|1) $P sw "$SLOT" "L FLIPPER BUTTON" $((60 + RANDOM % 400)) > /dev/null 2>&1 ;;
      2|3) $P sw "$SLOT" "R FLIPPER BUTTON" $((60 + RANDOM % 400)) > /dev/null 2>&1 ;;
      4) $P sw "$SLOT" "START BUTTON" $((60 + RANDOM % 900)) > /dev/null 2>&1 ;;
    esac
    presses=$((presses + 1)); sleep 0.$((2 + RANDOM % 6))
    end=$(tail -n +"$((from + 1))" "$D/mode.log" | grep -ao "END steps=[0-9]* hash=[0-9a-f]* outcome=-\?[0-9]* score=-\?[0-9]*" | tail -1)
    [ -n "$end" ] && break
  done
  echo "[vm] live: $presses presses, $end"
  json="$json\"live\": {\"presses\": $presses, \"end\": \"$end\"}}"
  echo "$json" > "$OUT/rig.json"
  sleep 4; echo "[vm] flippers after at $(date +%T)"
  $P sw "$SLOT" "L FLIPPER BUTTON" 300 > /dev/null 2>&1; sleep 1; $P sw "$SLOT" "R FLIPPER BUTTON" 300 > /dev/null 2>&1
  sleep 3; echo "[vm] done at $(date +%T)"
) > "$OUT/driver_vm.out" 2>&1 &
DRV=$!
( PLUNGE=0 PROOF=game HOLD=3000 bash "$HERE/play.sh" "$SLOT" > "$W/play.out" 2>&1 ) &
PLAY=$!
env PAD_LABEL=PAD-1673 PAD_HIDDEN=1 PAD_S3_BALLS_TRACE=1 PAD_S3_MODE_SO="$W/mode64.so" PAD_S3_MODE_FILES="$W/files" \
    bash "$REPO/tools/spike3_emu/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "${SECS:-1000}" \
    > "$W/run.out" 2>&1
pkill -P "$PLAY" 2>/dev/null; kill "$PLAY" 2>/dev/null    # play.sh's long sleep: the game is over
wait "$DRV"
cp "$D/mode.log" "$OUT/mode_vm.log" 2>/dev/null
cp "$SD/bridge.log" "$OUT/bridge_vm.log" 2>/dev/null
cp "$W/play.out" "$OUT/play_vm.out" 2>/dev/null
cat "$OUT/driver_vm.out"
