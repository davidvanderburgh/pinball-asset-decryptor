#!/bin/bash
# PAD-2497: themes on a Jersey Jack title, hidden and muted.  As root in Ubuntu, on the first JJP rig, with the title's key:
#   bash proof_pad2497_jjp.sh <out dir> <iso> <mode folder: proof_pad2497_stage.py's try>
# Theme 1 in attract, theme 2 picked while it runs (clips and music mode change), a power up (pictures too) and a game,
# then theme 3 (the black and white look), then theme 1 again: the row's files are the game's own.
set -u
OUT=$1; ISO=$2; MODES=$3
D=$(cd "$(dirname "$0")" && pwd); T=$(cd "$D/../tools/jjp_emu" && pwd); WHO=PAD-2497; TITLE=$(basename "$ISO" .iso | sed "s/-v.*//")
bash "$T/jjplock.sh" take "$WHO" "themes on $TITLE" || exit 75
rm -rf "$OUT"; mkdir -p "$OUT"; exec > >(tee "$OUT/run.txt") 2>&1
export PAD_LABEL=$WHO PAD_HIDDEN=1 JJP_ISO=$ISO; unset PAD_AUDIO JJP_PULSE PAD_SLOT
. "$T/padpath.sh"
say() { echo "[$(date +%T)] $*"; }
KEEP=; VERDICT=PASS
JAIL=$(cd "$T" && python3 -c 'import jjpslot; print(jjpslot.jail())'); LOG=$JAIL/jjpe/temp/jjpmodes.log
finish() { cp -f "$LOG" "$OUT/jjpmodes.log" 2>/dev/null; rm -f "$JAIL"/jjpe/gen1/*/vf/adj/pad_theme "$JAIL"/jjpe/gen1/*/vf/adj/pad_musicmode
           bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; kill $KEEP 2>/dev/null
           bash "$T/jjplock.sh" release "$WHO" > /dev/null 2>&1; say "cleaned up"; }
trap finish EXIT
( while sleep 60; do bash "$T/jjplock.sh" use "$WHO" "themes on $TITLE" > /dev/null 2>&1; done ) & KEEP=$!
bash "$T/mount.sh" "$ISO" > "$OUT/mount.log" 2>&1 || { say "MOUNT FAILED"; tail -n 5 "$OUT/mount.log"; exit 3; }
JJP_MODS_LIBDIR="$JJP_ROOT/lib/x86_64-linux-gnu" JJP_MODS_SO="$OUT/jjpmodes.so" bash "$T/buildmods.sh" > "$OUT/build.log" 2>&1
{ [ -f "$OUT/jjpmodes.so" ] && ! grep -q "^FAIL" "$OUT/build.log"; } || { say "BUILD FAILED"; tail -n 5 "$OUT/build.log"; exit 5; }
export JJP_MODS_SO="$OUT/jjpmodes.so" JJP_MODS_DIR="$MODES"
bash "$T/jjplock.sh" title "$WHO" "$TITLE" || exit 75
rm -f "$JAIL"/jjpe/gen1/*/vf/adj/pad_theme "$JAIL"/jjpe/gen1/*/vf/adj/pad_musicmode
check() { if [ "$2" = 1 ]; then say "  ok: $1"; else say "  FAIL: $1"; VERDICT=FAIL; fi; }
drive() { cat > "$OUT/steps.txt"; (cd "$T" && JJP_DISPLAY=${JJP_NESTED:-:1} python3 jjpdrive.py "$OUT/steps.txt") >> "$OUT/drive.log" 2>&1; }
shots() { for i in $(seq "$2"); do printf 'shot %s\nsleep %s\n' "$OUT/$1_$i.png" "${3:-3}"; done | drive; }
row() { python3 "$D/proof_pad2131_jjp_setrow.py" "$PID" "$1" theme 2>&1 | grep SETROW | sed 's/^/    /'
        # the row's file, as the game's own Adjustment::set leaves it (the poke only reaches the memory)
        python3 -c 'import struct,sys; open(sys.argv[2],"wb").write(struct.pack("<q",int(sys.argv[1])))' "$1" "$(ls -d "$JAIL"/jjpe/gen1/*/vf/adj | head -1)/pad_theme"; sleep 2; }
boot() {
    bash "$T/killgame.sh" > /dev/null 2>&1; hostname Eagle; : > "$LOG"
    unshare -u setpriv --bounding-set -sys_boot bash "$T/watch.sh" > "$OUT/watch.log" 2>&1; hostname Eagle; PID=
    for _ in $(seq 1 60); do PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")'); [ -n "$PID" ] && break; sleep 2; done
    [ -n "$PID" ] && ! grep -q "H0007\|KEY NOT" /var/tmp/jjp_game.log || { say "NO GAME"; tail -n 4 /var/tmp/jjp_game.log; exit 2; }
    say "booted, pid $PID"; echo 'wait game state 2 -> 4 300' | drive || say "attract not seen"; sleep 8; }
n() { grep -ac "$1" "$LOG"; }
boot; grep -a "themes:\|row pad_theme\|row pad_musicmode" "$LOG" | cut -c1-170 | head -8
check "the Theme row is on the page" "$(grep -aq 'row pad_theme' "$LOG" && echo 1)"
check "nothing changed in theme 1" "$([ "$(n 'themes: .* shows \|themes: clip')" = 0 ] && echo 1)"
shots t1 6
say "theme 2, live"; row 1
check "it brings its music mode" "$(grep -aq 'picked, with its music mode' "$LOG" && echo 1)"
F=$(ls "$JAIL"/jjpe/gen1/*/vf/adj/pad_musicmode 2>/dev/null | head -1); check "Music Mode is saved as 2" "$([ -n "$F" ] && [ "$(od -An -tu1 -N1 "$F" | tr -d ' ')" = 1 ] && echo 1)"
shots t2live 6; say "clips swapped while it runs: $(n 'themes: clip')"; check "clips change at once" "$([ "$(n 'themes: clip')" -gt 0 ] && echo 1)"
say "power up in theme 2"; boot
grep -a "themes:" "$LOG" | cut -c1-170 | head -6; shots t2 9
check "up in theme 2, pictures its own" "$(grep -aq 'themes: .* shows ' "$LOG" && echo 1)"
printf 'autodrain 0\nmark\npress dswitch_start\nwaitnew ball in play 120\nplunge\nsleep 4\n' | drive; say "game: rc=$?"; shots t2game 4 2
say "theme 3, live"; row 2; shots t3game 4 2
say "clips so far: $(n 'themes: clip'), could not load or open: $(n 'could not load\|would not open')"
check "nothing failed to load" "$([ "$(n 'could not load\|would not open')" = 0 ] && echo 1)"
say "power up in theme 3"; boot; shots t3 6
row 0; boot; check "theme 1 again: the game's own" "$([ "$(n 'themes: .* shows \|themes: clip')" = 0 ] && echo 1)"; shots t1again 2
say "PROOF $VERDICT"
