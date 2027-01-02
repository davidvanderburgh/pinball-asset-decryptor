#!/bin/bash
# menuproof.sh - drive a Spike 3 game's start menu on the emulator, step by step (PAD-2371). As root in WSL, hidden
# and muted, on the lowest free slot:
#
#   TITLE=pokemon_le CARD=<card> FILES=<menuproof.py's files dir> OUT=<dir> STEPS="open shot:top R shot:two S" \
#   TAG=<name> [SECS=300] bash menuproof.sh
#
# Steps: open (both flipper buttons, let go one after the other), L / R (a flipper button), A (Action), S (Start), hold
# (both flippers together), coin, w<seconds>, store (what the modes saved, PAD-2829), shot:<name> (the glass, to $OUT/<name>.png), until:<regex> (a line of the
# runtime's log, 60 s at most), set:<address>:<value> (a setting's live value, menuproof.py's LIVE_<key>), film:<name>:<seconds> (every frame of that long, to $OUT/<name>/, while the next steps run), drain, plunge.
set -u
HERE=$(cd "$(dirname "$0")" && pwd); REPO=$(cd "$HERE/../../.." && pwd); S3=$REPO/tools/spike3_emu
SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}; TAG=${TAG:-menu}; OUT=${OUT:-/var/tmp/pad-menuproof/$TAG}
[ -f "$HERE/titles/$TITLE.env" ] && { set -a; . "$HERE/titles/$TITLE.env"; set +a; }
FLIP_SWS=${FLIP_SWS:-L FLIPPER BUTTON|R FLIPPER BUTTON}; IFS='|' read -r LF RF <<< "$FLIP_SWS"
SD=/var/tmp/pad-s3/slot$SLOT; L=$SD/connectivity.up/dump/mode.log; P="python3 $S3/s3press.py"
mkdir -p "$OUT"; rm -f "$L"
sw() { $P sw "$SLOT" "$@" > /dev/null 2>&1; }
last() { ls "$SD"/frames/frame_*.png 2>/dev/null | sort -t_ -k2 -n | tail -2 | head -1; }
# a setting's 32-bit live value in the slot's running game (the program is loaded at a moved base)
poke() { python3 - "$SLOT" "$1" "$2" <<'PY'
import glob, os, re, struct, sys
slot, at, v = sys.argv[1], int(sys.argv[2], 0), int(sys.argv[3])
mine, seen = re.compile(r"slot%s(?!\d)" % slot), []
for p in glob.glob("/proc/[0-9]*"):
    try:
        maps = open(p + "/maps").read()
        if "mode.so" not in maps: continue
        about = open(p + "/mountinfo").read() + os.readlink(p + "/root") + open(p + "/environ").read() + open(p + "/cgroup").read()
        seen.append(p[6:])
        if not mine.search(about): continue
        spot = at + min(int(x.split("-")[0], 16) for x in maps.splitlines() if re.search(r"/game( \(deleted\))?$", x))
        with open(p + "/mem", "r+b", 0) as m:
            m.seek(spot); was = struct.unpack("<i", m.read(4))[0]
            m.seek(spot); m.write(struct.pack("<i", v))
        print("pid %s: 0x%x was %d, now %d" % (p[6:], at, was, v), end="; ")
        seen.append("set")
    except (OSError, ValueError, struct.error) as e: seen.append(str(e))
if "set" not in seen: print("not set, looked at", seen[:6])
PY
}
say() { echo "[menu] $(date +%T.%N | cut -c1-12) $*"; }
play() {
  for i in $(seq 1 240); do grep -q "ready on\|\[mode\]\|armed" "$L" 2>/dev/null && break; sleep 1; done
  say "runtime up after ${i}s"; sleep "${ATTRACT_WAIT:-20}"
  [ "${SETUP_HOLD_MS:-0}" -gt 0 ] && { sw "START BUTTON" "$SETUP_HOLD_MS"; sleep 5; }
  for s in $STEPS; do
    say "$s"
    case $s in
      open) sw "$LF" 2500 & sw "$RF" 1500 & sleep 3 ;;
      hold) sw "$LF" 1500 & sw "$RF" 1500 & sleep 2 ;;
      L) sw "$LF" 150; sleep 1.5 ;;
      R) sw "$RF" 150; sleep 1.5 ;;
      A) sw "${ACTION_SW:-ACTION BUTTON}" 150; sleep 2 ;;
      S) sw "START BUTTON" 150; sleep 2 ;;
      coin) $P coin "$SLOT" "${COINS:-4}" > /dev/null 2>&1; sleep 2 ;;
      drain|plunge) say "$($P "$s" "$SLOT" 2>&1 | tail -1)"; sleep 2 ;;
      w*) sleep "${s#w}" ;;
      store) cp "$SD/connectivity.up/dump/pad_saved_progress" "$OUT/store.txt"; say "$(tr '\n' ';' < "$OUT/store.txt")" ;;
      until:*) for k in $(seq 1 240); do grep -aqE "${s#until:}" "$L" && break; sleep 0.25; done; say "seen: $(grep -aE "${s#until:}" "$L" | tail -1 | cut -c1-170)" ;;
      set:*) IFS=: read -r _ at v <<< "$s"; say "$(poke "$at" "$v")" ;;
      shot:*) sleep 0.7; f=$(last); [ -n "$f" ] && cp "$f" "$OUT/${s#shot:}.png" ;;
      film:*) IFS=: read -r _ n secs <<< "$s"; mkdir -p "$OUT/$n"; end=$(( $(date +%s) + secs )); prev=
        while [ "$(date +%s)" -lt "$end" ]; do f=$(last); [ -n "$f" ] && [ "$f" != "$prev" ] && cp "$f" "$OUT/$n/$(date +%s%3N).png" && prev=$f; sleep 0.05; done & ;;
    esac
  done
  touch "$OUT/done"
}
rm -f "$OUT/done"
env PAD_LABEL=${PAD_LABEL:-PAD-menuproof} PAD_HIDDEN=1 PAD_S3_MODE_FILES="$FILES" \
    PAD_S3_MODE_SO="${SO:-$REPO/tools/spike2_emu/modes/sdk/prebuilt/mode64.so}" \
    bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "${SECS:-300}" > "$OUT/run.out" 2>&1 &
RUN=$!
sleep 8; play 2>&1 | tee "$OUT/play.out"
cp "$L" "$OUT/mode.log"
kill -INT $RUN 2>/dev/null; wait $RUN
echo "[menu] run over ($OUT)"
