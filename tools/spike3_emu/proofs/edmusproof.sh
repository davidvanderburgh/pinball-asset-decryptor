#!/bin/bash
# edmusproof.sh - do Music Mode and Edition work in this Spike 3 build's operator menu? (PAD-2204; first build:
# Walking Dead Remastered LE 0.95). As root in WSL, hidden and muted, on a free rig slot:
#
#   TITLE=<game> [CARD=<image name in D:\Pinball\images\Stern\spike3, or a full path>] [PORTNAME=<a .port>]
#   [STAGECARD=<the same build in the card store>] [RIGLOCK=/var/tmp/pad2204-rig.lock] [SECS=900] [SETTLE=60]
#   [TAG=<name>] OUT=<a Windows dir as /mnt/c/...> bash edmusproof.sh
#
# edmus.py stage builds the Modes tab's Try it set of a project with three music modes (Standard, a 700 Hz tone, a
# 1100 Hz tone in one request's slot) and two editions (Standard, Dark Side), and finds MUSIC MODE's and EDITION's
# rows on the grown menu by name. The card boots with it (the runtime plus sound_fire_mode.c, which fires a request
# from /dump/sound.fire). In attract, for Music Mode 3, then 1, then 2: the service buttons walk to the row and set
# it, the NVM store is read back (nvm.c), and the request is fired with the game's sound kept MUTED in pcm.<card>.
# Then EDITION is set to 2 the same way and read back. edmus.py check writes $OUT/edmus_$TAG/verdict.txt (VERDICT
# PASS / FAIL, one line per check); the log's last line is EDMUS_DONE. Exit 0 PASS, 1 FAIL, 2 not staged / no run.
# RIGLOCK is flock'ed (fd 9) for the whole run, store lookup and slot pick included: one Spike 3 rig run at a time.
# A card the store evicted is built again (export PAD_SPIKE3_KEYFILE=<your padkeys.json> for that).
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
S3=$REPO/tools/spike3_emu
SDK=$REPO/tools/spike2_emu/modes/sdk
say() { echo "[edmus] $*"; }
done_() { say "EDMUS_DONE"; exit "$1"; }
if [ -n "${TITLE:-}" ]; then
    [ -f "$HERE/titles/$TITLE.env" ] || { say "no titles/$TITLE.env"; done_ 2; }
    set -a; . "$HERE/titles/$TITLE.env"; set +a
fi
CARD=${CARD:?a Spike 3 card (TITLE= names its own)}
case $CARD in /*) ;; *) CARD=/mnt/d/Pinball/images/Stern/spike3/$CARD ;; esac
PORT=${PORT:-${PORTNAME:+$SDK/ports/spike3/$PORTNAME}}
TAG=${TAG:-${TITLE:-run}}; OUT=${OUT:-/var/tmp/pad-edmus}
C=$OUT/edmus_$TAG; ST=/var/tmp/pad-edmus/stage_$TAG     # the staged set holds the card's program: kept off Windows
rm -rf "$C" "$ST"; mkdir -p "$C/frames" /var/tmp/pad-edmus
# the lock first: the store evicts idle trees, so the card is looked up (and built when it is gone) while it is held
if [ -n "${RIGLOCK=/var/tmp/pad2204-rig.lock}" ]; then exec 9>"$RIGLOCK"; say "waiting for $RIGLOCK"; flock 9; fi
if [ -z "${STAGECARD:-}" ]; then
    STAGECARD=$(python3 -I "$S3/s3store.py" path "$CARD" 2>/dev/null)
    if [ ! -d "$STAGECARD" ]; then
        say "the card is not in the store: building it"
        python3 -I "$S3/s3store.py" build "$CARD" > "$C/store.out" 2>&1
        STAGECARD=$(python3 -I "$S3/s3store.py" path "$CARD" 2>/dev/null)
    fi
fi
[ -d "$STAGECARD" ] || { say "the card is not in the store (s3store.py path $CARD)"; done_ 2; }
python3 -I "$HERE/edmus.py" stage "$STAGECARD" "$ST" ${PORT:+--port "$PORT"} > "$C/stage.out" 2> "$C/stage.err" || {
    cat "$C/stage.out"; tail -5 "$C/stage.err"; done_ 2; }
eval "$(grep -E '^[A-Z_]+=' "$C/stage.out")"
say "request $REQ (slot $SLOT_REL, ${SECS}s); Music Mode: $MUSIC_PAGE row $MUSIC_ROW; Edition: $ED_PAGE row $ED_ROW"
REQ_SECS=$SECS; SECS=${RUN_SECS:-900}
# the runtime with sound_fire_mode.c (a rig instrument, never a card's mode), and the files the Spike 2 music job
# used: no "only" (the instrument is a mode) and an idle mode beside it
SO=/var/tmp/pad-edmus/fire64_$TAG.so
( cd "$SDK" && CC=$(bash "$S3/xgcc.sh") bash build_mode.sh -a a64 -o "$SO" mode_file.c sound_fire_mode.c ) \
    > "$C/build.out" 2>&1 || { tail -5 "$C/build.out"; done_ 2; }
sed -i '/^only$/d' "$FILES/sounds.cfg"
printf 'name IDLE TEST\ngame_modes stack\nseconds 5\ntrigger 0x1 99\nshots 0x1\naward 100\n' > "$FILES/mode.cfg"
NV=/var/tmp/pad-edmus/nvread
printf '%s\n' '#include <stdio.h>' '#include "nvm.h"' \
  'int main(int argc, char **argv){ unsigned char key[20]; char why[400]="", from[400]=""; int v=-1;' \
  '  if (argc != 3 || nvm_parse_key(argv[2], key)) return 2;' \
  '  if (nvm_read_value(argv[1], key, &v, from, sizeof from, why, sizeof why)) { printf("none (%s)\n", why); return 1; }' \
  '  printf("%d\n", v); return 0; }' > /var/tmp/pad-edmus/nvread.c
cc -O1 -I "$REPO/tools/spike2_emu/codeselect" -o "$NV" /var/tmp/pad-edmus/nvread.c "$REPO/tools/spike2_emu/codeselect/nvm.c" \
    || { say "nvread did not build"; done_ 2; }

SLOT=${SLOT:-$(bash "$S3/s3slot.sh" free)}
SD=/var/tmp/pad-s3/slot$SLOT; D=$SD/connectivity.up/dump
say "slot $SLOT"
env PAD_LABEL=${PAD_LABEL:-PAD-edmus} PAD_HIDDEN=1 PAD_S3_AUDIO_OUT=1 PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$FILES" \
    bash "$S3/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "$SECS" > "$C/run.out" 2>&1 &
RUN=$!
stop() { bash "$S3/s3launch.sh" --stop "$SLOT" > /dev/null 2>&1; wait "$RUN" 2>/dev/null; }
# the game runs in its own mount namespace: a file written into the slot's dump from outside is not seen, so the
# fire file goes in through the game's namespace (as gfxrun.sh does)
fire() { local p; printf '%s' "$1" > "/tmp/edmus_fire.$SLOT"
         for p in $(pgrep -f "/games/"); do
             [ "$(readlink /proc/$p/root)" = "$SD/root" ] || continue
             nsenter -t "$p" -m -- cp "/tmp/edmus_fire.$SLOT" "$SD/root/connectivity/dump/sound.fire" && return
         done; say "no game process to fire $1"; }
sleep 20                                                   # --fresh empties the slot first
for i in $(seq 1 600); do grep -aq "sound.fire / sound.active" "$D/mode.log" 2>/dev/null && break
                         kill -0 "$RUN" 2>/dev/null || break; sleep 1; done
if ! grep -aq "sound.fire" "$D/mode.log" 2>/dev/null; then
    say "the runtime never said it was ready"; cp "$D/mode.log" "$C/" 2>/dev/null; stop; done_ 2
fi
say "runtime ready; settling ${SETTLE:-60}s"
sleep "${SETTLE:-60}"
python3 -I -c "import sys; sys.path.insert(0, '$S3'); import s3press; s3press.gamesetup('$SLOT')"
NVD=$(ls -d "$SD"/data.up/nv/*/NVM 2>/dev/null | head -1)
say "NVM store: ${NVD:-none yet}"
: > "$C/nv.txt"; : > "$C/marks.jsonl"
readback() {   # readback <label> <key> <want>: the store's value, waited for up to 40 s
    local v=none k
    for k in $(seq 1 20); do
        NVD=$(ls -d "$SD"/data.up/nv/*/NVM 2>/dev/null | head -1)
        [ -n "$NVD" ] && v=$("$NV" "$NVD" "$2")
        [ "$v" = "$3" ] && break; sleep 2
    done
    echo "$1 $v" >> "$C/nv.txt"; say "$1: the store reads $v"
}
frm=$MUSIC_DEFAULT
for m in 3 1 2; do
    python3 -I "$HERE/edmus.py" walk "$SLOT" "$MUSIC_RANK" "$MUSIC_ROW" "$frm" "$m" "$C/frames" "music_$m"
    frm=$m
    readback "music_$m" "$MUSIC_KEY" "$m"
    sleep 8                                                # past the menu's own sounds
    python3 -I "$HERE/edmus.py" mark "$D" "$C/marks.jsonl" "fire_$m"
    fire "$REQ"
    sleep "$(awk -v s="$REQ_SECS" 'BEGIN { print s + 3 }')"
    python3 -I "$HERE/edmus.py" mark "$D" "$C/marks.jsonl" "end_$m"
done
python3 -I "$HERE/edmus.py" walk "$SLOT" "$ED_RANK" "$ED_ROW" "$ED_DEFAULT" 2 "$C/frames" edition
readback edition "$ED_KEY" 2
[ -n "$NVD" ] && rm -rf "$C/NVM" && cp -r "$NVD" "$C/NVM"
K=/var/tmp/pad-edmus/check_$TAG; rm -rf "$K"; mkdir -p "$K"   # the game's own sound is judged here, never kept on Windows
for f in "$D"/pcm.*; do [ -f "$f" ] && cp "$f" "$K/"; done
stop
grep -a '^\[s3alsa\]' "$SD/game.err" > "$C/alsa.txt" 2>/dev/null   # the PCM's rate and channels
cp "$D/mode.log" "$C/mode.log" 2>/dev/null
cp "$C/mode.log" "$C/run.out" "$C/alsa.txt" "$C/marks.jsonl" "$C/nv.txt" "$K/" 2>/dev/null
python3 -I "$HERE/edmus.py" check "$K"; rc=$?
cp "$K/verdict.txt" "$C/" 2>/dev/null
rm -f "$K"/pcm.*
done_ $rc
