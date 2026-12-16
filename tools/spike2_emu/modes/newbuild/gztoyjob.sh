#!/bin/bash
# gztoyjob.sh (PAD-2185) <key> <card> - a Godzilla toy proof: MODE (mode-file lines, ';'-separated) runs in a game; PRESS (switch ids,
# ','-separated) pressed 4 game s apart; the mode log and every [coildrive] line after the start are kept.
. "$(cd "$(dirname "$0")/../.." && pwd)/rigjob.sh"
job_begin "$1" "$2"
case "$TOY" in
  magnet)   MODE="magnet 2000"; PRESS=76,76 ;;
  magnet6)  MODE="magnet 2000"; PRESS=76,76,76,76,76,76; SECS=40 ;;
  mgmagnet) MODE="coil_hold mg_magnet 2000" ;;
  bridge)   MODE="coil_hold bridge 2000 0x00100000"; PRESS=73,73 ;;
  shield)   MODE="shield toward"; PRESS=89,90,91; SECS=22; TAIL=10 ;;
  building) MODE="building 3"; SECS=20; TAIL=22 ;;
  edge)     MODE=""; PRESS=53,53,53,50,50; SECS=40; CHECK=1 ;;   # the scoop against Mecha exit top, with a TOY_PORT logging edges
  building2) MODE="building 2 0x08000000"; PRESS=48; SECS=20; TAIL=18 ;;
  *) job_fail "TOY? $TOY" ;;
esac
MODES=$RIG/modes; PORT=${TOY_PORT:-$MODES/sdk/ports/$KEY.port}; S=$JOB_OUT/stage; mkdir -p "$S"
cp "$MODES/sdk/prebuilt/mode.so" "$S/pad_mode.so" && cp "$PORT" "$S/game.port" || job_fail "could not stage"
if [ -n "${CHECK:-}" ]; then printf "the Modes tab's Check this game\n" > "$S/gamecheck.on"; fi   # every shot logged (check shot)
printf 'name TOY TEST\ngame_modes stack\nseconds %s\ntrigger 0x1 99\nshots 0x1\naward 100\n' "${SECS:-25}" > "$S/mode.cfg"
echo "$MODE" | tr ';' '\n' >> "$S/mode.cfg"
bash "$MODES/tryit.sh" install "$S" > "$JOB_OUT/install.txt" 2>&1 < /dev/null || job_fail "install: $(tail -1 "$JOB_OUT/install.txt")"
export PAD_MODE_SO=/lib/pad_mode.so PAD_COIL_PROBE=1
job_boot
job_wait_attract "${PAD_BOOT_DEADLINE:-420}" || job_fail "$JOB_WHY"
log=$DUMP/mode.log; GZ=$PAD_LOGDIR/gzwatch.log
job_start_game || job_fail "$JOB_WHY"
job_sleep 3; python3 "$RIG/plunge.py" plunge > /dev/null 2>&1 < /dev/null; job_sleep 3
mark=$(grep -c "" "$GZ")
bash "$MODES/tryit.sh" start 0 > /dev/null 2>&1 < /dev/null
job_sleep 3
for sw in $(echo "${PRESS:-}" | tr ',' ' '); do job_press "$sw"; job_sleep 4; done
job_sleep "${TAIL:-6}"
cp "$log" "$JOB_OUT/mode.log"; tail -n +"$mark" "$GZ" | grep -a "\[coildrive\]" > "$JOB_OUT/coils.txt"
job_pass "attract=${JOB_ATTRACT_S}s mode lines $(grep -ciE 'magnet|hold|shield|building|floor' "$JOB_OUT/mode.log"), coil lines $(grep -c '' "$JOB_OUT/coils.txt")"
