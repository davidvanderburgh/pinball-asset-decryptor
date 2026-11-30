#!/bin/bash
# gfxrun.sh - PAD-1655's drawing test (gfx_test_mode.c) on a Spike 3 rig, hidden and muted (PAD-1673). As root in WSL:
#
#   GT=<dir holding mode64.so (build_mode.sh -a a64 gfx_test_mode.c) and gfx_test.padgfx (gfx_set.py --placeholder)>
#   SLOT=86 TAG=a [SECS3="20 40 30"] [QUADS=300] [CARD=...] bash gfxrun.sh
#
# s3proof.sh boots the card with the runtime and plays a game (PROOF=game); once its ball is plunged the set, the
# times and the start file go into the game's /dump THROUGH ITS OWN MOUNT NAMESPACE (a file written into the overlay's
# upper layer from outside is not seen by the game). The newest frame of each phase lands in $OUT as over.png /
# cover.png / after.png, the runtime's log as mode_full.log.
set -u
SLOT=${SLOT:-$(bash "${REPO:-$(cd "$(dirname "$0")/../../.." && pwd)}/tools/spike3_emu/s3slot.sh" free)}; TAG=${TAG:-a}   # PAD-1705: the lowest free slot, reused
REPO=$(cd "$(dirname "$0")/../../.." && pwd)
GT=${GT:?the folder with mode64.so and gfx_test.padgfx}
OUT=${OUT:-/var/tmp/pad-gfxrun}/out_$TAG; rm -rf "$OUT"; mkdir -p "$OUT"
D=/var/tmp/pad-s3/slot$SLOT/connectivity.up/dump
SD=/var/tmp/pad-s3/slot$SLOT
(
  sleep 20   # s3proof's --fresh empties the slot first
  for i in $(seq 1 400); do grep -aq "plunge 1" /var/tmp/pad-s3proof/s$SLOT/play_$TAG.out 2>/dev/null && break; sleep 1; done
  echo "[gfxrun] ball plunged after ${i}s"
  sleep 3
  # into the running game's own mount namespace (writing the overlay's upper layer from outside is not seen)
  put() { local p; for p in $(pgrep -f "/games/game"); do
            [ "$(readlink /proc/$p/root)" = "$SD/root" ] && { nsenter -t "$p" -m -- cp "$1" "$SD/root/connectivity/dump/$2"; return; }
          done; echo "[gfxrun] no game process for $2"; }
  echo "${SECS3:-20 40 30} ${QUADS:-300}" > /tmp/pad1673_secs.$SLOT; : > /tmp/pad1673_start.$SLOT
  put "$GT/gfx_test.padgfx" gfx_test.padgfx
  put /tmp/pad1673_secs.$SLOT gfx_test.secs
  put /tmp/pad1673_start.$SLOT gfx_test.start
  echo "[gfxrun] started at $(date +%T)"
  for i in $(seq 1 200); do grep -aq "gfx_test: phase 1" "$D/mode.log" && break; sleep 1; done
  sleep 12; ls -t "$SD/frames" | head -1 | xargs -I{} cp "$SD/frames/{}" "$OUT/over.png"
  for i in $(seq 1 200); do grep -aq "gfx_test: phase 2" "$D/mode.log" && break; sleep 1; done
  sleep 12; ls -t "$SD/frames" | head -1 | xargs -I{} cp "$SD/frames/{}" "$OUT/cover.png"
  for i in $(seq 1 200); do grep -aq "gfx_test.*\(stopped\|ended\|time is up\)\|pm_end" "$D/mode.log" && break; sleep 1; done
  sleep 10; ls -t "$SD/frames" | head -1 | xargs -I{} cp "$SD/frames/{}" "$OUT/after.png"
  echo "[gfxrun] shots done $(date +%T)"
) > "$OUT/driver.out" 2>&1 &
SO=${SO:-$GT/mode64.so} PROOF=game HOLD=${HOLD:-200} SECS=${SECS:-330} SLOT=$SLOT TAG=$TAG OUT=$OUT \
  PAD_LABEL=PAD-1673 bash "$REPO/tools/spike3_emu/proofs/s3proof.sh"
wait
cp "$D/mode.log" "$OUT/mode_full.log" 2>/dev/null
grep -a "gfx\|screen game" "$OUT/mode_full.log" | cut -c1-260 | tail -40
cat "$OUT/driver.out"
