#!/bin/bash
# proof_pad2630_jjp.sh <dir from proof_pad2630_stage.py jjp <port>> <Title.iso> - PAD-2630: modes made from sentences, played in a
# JJP game on this PC's rig, hidden and muted, as root in Ubuntu. Every hit's payment is read from the runtime's log. The last line
# is PROOF PASS or FAIL. H0007 = this PC's key is another title's.
set -u
D=$(cd "$1" && pwd); ISO=$2; O=$D/out; V=PASS
T=$(cd "$(dirname "$0")/../tools/jjp_emu" && pwd)
bash "$T/jjplock.sh" take PAD-2630 "sentence modes on $(basename "$ISO" .iso)" || exit 75
rm -rf "$O"; mkdir -p "$O"; exec > >(tee "$O/run.txt") 2>&1
export PAD_LABEL=PAD-2630 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
. "$T/padpath.sh"
say() { echo "$(date +%T) $*"; }
bad() { say "WRONG: $*"; V=FAIL; }
M=$(dirname "$(find "$D/modes" -name title.cfg | head -1)")
LOG=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())')/jjpe/temp/jjpmodes.log
off() {
    cp "$LOG" "$O/jjpmodes.log"; bash "$T/killgame.sh"; hostname Eagle; bash "$T/jjplock.sh" release PAD-2630
}
trap 'off > /dev/null 2>&1' EXIT
bash "$T/mount.sh" "$ISO" > "$O/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -5 "$O/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$O/jjpmodes.so" bash "$T/buildmods.sh" > "$O/build.log" 2>&1
[ -f "$O/jjpmodes.so" ] && ! grep -q "^FAIL" "$O/build.log" || { say "BUILD FAILED"; tail -5 "$O/build.log"; exit 5; }
(cd "$T" && python3 mkjjpmodes.py code --modes "$M" --all) > "$O/code.log" 2>&1 || { say "MODES FAILED"; tail -5 "$O/code.log"; exit 5; }
export JJP_MODS_SO="$O/jjpmodes.so" JJP_MODS_DIR="$M"
bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; rm -f "$LOG"
unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$O/watch.log" 2>&1
hostname Eagle; PID=
for _ in $(seq 120); do
    PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break
    grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log 2> /dev/null && break; sleep 2
done
if [ -z "$PID" ] || grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log; then say "NO GAME"; grep -m3 "H0007\|KEY NOT\|FATAL" /var/tmp/jjp_game.log; exit 2; fi
say "booted, game pid $PID"
{
    printf 'wait game state 2 -> 4 300\nsleep 30\nautodrain 0\npress dswitch_coin_1\nsleep 1\npress dswitch_coin_1\nsleep 1\npress dswitch_start\n'
    printf 'wait game state \\d+ -> 5 90\nsleep 3\nplunge\nsleep 6\nshot %s/playing.png\n' "$O"
    while read -r what a pts; do
        case $what in
            tap) printf 'mark\npress %s\nsleep 1.5\n' "$a"; [ "$pts" = 0 ] || printf 'waitnew \\b%s\\b 4\n' "$pts" ;;
            starts) printf 'wait %s.*STARTED 8\nsleep 1\nshot %s/%s.png\n' "$a $pts" "$O" "$pts" ;;
            ends) printf 'wait %s.*over 60\nsleep 3\n' "$a $pts" ;;
        esac
    done < "$D/hits.txt"
} > "$O/steps.txt"
(cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$O/steps.txt") > "$O/drive.log" 2>&1 || bad "the driver gave up: $(tail -2 "$O/drive.log" | cut -c1-200)"
grep -iE "fail|timed out" "$O/drive.log" | head -5 | while read -r l; do say "WRONG: $l"; done
grep -qiE "fail|timed out" "$O/drive.log" && V=FAIL
grep -aE "SENTENCE" "$LOG" | cut -c1-190 | tail -30
echo "PROOF $V"
