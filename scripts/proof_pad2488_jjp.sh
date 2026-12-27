#!/bin/bash
# PAD-2488: prove Quiet Hours on a JJP title, hidden and muted.  Run as root in Ubuntu:
#   bash proof_pad2488_jjp.sh <out dir> <iso> [<game> <knock switch> <shake switch>]
# The hours start 3 minutes from now and last 5: a game before them (KNOCK and SHAKE fire the game's knocker and
# shaker), the same inside them, the row Off and On again, then their end.  The gain is read out of Allegro's own mixer
# object in the running game (proof_pad2488_jjp_gain.py), not out of our log.
set -u
OUT=$1; ISO=$2; GAME=${3:-GunsNRoses}; SW1=${4:-switch_spinner_center}; SW2=${5:-dswitch_l_flipper_lo}
D=$(cd "$(dirname "$0")" && pwd); T=$(cd "$D/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2488 "quiet hours on $(basename "$ISO" .iso)" || exit 75
mkdir -p "$OUT"; exec > >(tee "$OUT/jjp_run.txt") 2>&1
MODES=$OUT/modes; rm -rf "$MODES"; mkdir -p "$MODES"
NOW=$(date +%s); S=$((NOW - NOW % 60 + ${LEAD:-3} * 60)); E=$((S + 5 * 60))
mode() { printf 'name = %s\ntitle = %s\nstart = %s\nseconds = 5\npoints = 1000\ncoil_start = %s\n' "$1" "$1" "$2" "$3" > "$MODES/$1.mode"; }
mode KNOCK "$SW1" "${KNOCKER:-coil_knocker}"; mode SHAKE "$SW2" "coil_motor_shaker 200"
export PAD_LABEL=PAD-2488 PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
finish() { bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null
           bash "$T/jjplock.sh" release PAD-2488 > /dev/null 2>&1; say "cleaned up: game killed, lock released"; }
trap finish EXIT
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
rm -f "$OUT/jjpmodes.so"
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; grep -m5 "error\|FAIL" "$OUT/build.log"; exit 5; }
hm() { chroot "$JAIL" /bin/date -d "@$1" +%H:%M; }     # the machine's own time zone, not this computer's
say "the machine's clock says $(hm "$(date +%s)")"
printf '# PAD-2488 proof\ngame = %s\nquiet_hours = %s %s\n' "$GAME" "$(hm $S)" "$(hm $E)" > "$MODES/title.cfg"
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
boot() {
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle; PID=
    for _ in $(seq 1 60); do PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2; done
    [ -n "$PID" ] && ! grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log || { say "NO GAME"; tail -n 4 /var/tmp/jjp_game.log; exit 2; }
    say "booted, pid $PID"; echo 'wait game state 2 -> 4 300' > "$OUT/b.txt"
    (cd "$T" && python3 jjpdrive.py "$OUT/b.txt") > "$OUT/drive_boot.log" 2>&1 || say "attract not seen"; sleep 5; }
VERDICT=PASS
check() { if [ "$2" = 1 ]; then say "  ok: $1"; else say "  FAIL: $1"; VERDICT=FAIL; fi; }
gain() { python3 "$D/proof_pad2488_jjp_gain.py" "$PID" "$OUT/jjpmodes.so" "$1"; }      # gain <the volume it must be>
row() { python3 "$D/proof_pad2131_jjp_setrow.py" "$PID" "$1" quiet 2>&1 | grep SETROW | sed 's/^/    /'; sleep 3; }
fire() { printf 'autodrain 0\npress %s\nsleep 7\npress %s\nsleep 7\n' "$SW1" "$SW2" > "$OUT/f.txt"
         (cd "$T" && python3 jjpdrive.py "$OUT/f.txt") > "$OUT/drive_fire.log" 2>&1; }
till() { local w=$(($1 - $(date +%s))); [ $w -gt 0 ] && sleep $w; }
boot; grep "quiet hours\|title.cfg\|coil" "$LOG" | sed 's/^/    /' | cut -c1-170 | head -12
check "the row starts Off" "$(grep -q 'quiet hours: the row is Off' "$LOG" && echo 1)"
row 1
printf 'autodrain 0\nmark\npress dswitch_start\nwaitnew ball in play 120\nplunge\nsleep 4\n' > "$OUT/s.txt"
(cd "$T" && python3 jjpdrive.py "$OUT/s.txt") > "$OUT/drive_start.log" 2>&1; say "game: drive rc=$?"
say "before the hours"; check "$(gain 26)" $((1 - $?)); fire
check "both modes started" "$([ "$(grep -c '"KNOCK" STARTED\|"SHAKE" STARTED' "$LOG")" -ge 2 ] && echo 1)"
check "nothing held yet" "$(grep -q 'not fired' "$LOG" || echo 1)"
[ "$(date +%s)" -lt "$S" ] || say "LATE: the hours began before the first part was done"
till $((S + 4)); say "inside the hours"
check "$(gain 13)" $((1 - $?)); fire
check "the knocker was held" "$(grep -q 'knocker not fired' "$LOG" && echo 1)"
check "the shaker was held" "$(grep -q 'shaker not fired' "$LOG" && echo 1)"
row 0; check "row Off: $(gain 26)" $((1 - $?))
row 1; check "row On again: $(gain 13)" $((1 - $?))
if [ -n "${RESTART:-1}" ]; then
    # the row's file, as the game's own Adjustment::set leaves it (the poke above only reaches the memory)
    python3 -c 'import struct,sys; open(sys.argv[1],"wb").write(struct.pack("<q",1))' "$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj | head -1)/pad_quiet"
    boot; check "after a restart the row is still On" "$(tail -n 400 "$LOG" | grep -q 'quiet hours: the row is On' && echo 1)"
    sleep 5; check "in attract: $(gain 13)" $((1 - $?))
fi
till $((E + 4)); say "after the hours"; check "$(gain 26)" $((1 - $?))
grep "quiet hours\|STARTED\|coil" "$LOG" | sed 's/^/    /' | cut -c1-170 | tail -30
say "PROOF $VERDICT"
