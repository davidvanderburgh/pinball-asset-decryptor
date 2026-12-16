#!/bin/bash
# PAD-2177 rig run: boot Pokemon LE 0.88 with PROG (game_edited | game_stock) put in whole as the game program,
# under the patched qemu's gdb stub; picklog.py logs every Discover pick. As root in WSL.
#   WHICH=edited|stock SLOT=177 SECS=3000 bash run.sh
set -u
WHICH=${WHICH:-edited}; SLOT=${SLOT:-177}; SECS=${SECS:-3000}; PORT=${PORT:-12177}
K=/mnt/c/tmp/PAD-2177/rig
T=/mnt/c/Users/david/Documents/development/pad-triage/work/tickets/PAD-2177/tools/spike3_emu
C=/mnt/d/Pinball/images/Stern/spike3/pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw
OUT=$K/out_$WHICH${TAG:-}; mkdir -p "$OUT"
W=/var/tmp/pad2177/$WHICH; rm -rf "$W"; mkdir -p "$W/files/games.patch"
export PAD_SPIKE3_KEYFILE=/mnt/c/Users/david/.pad/spike3_padkeys.json
TREE=$(python3 $T/s3store.py path $C) || { python3 $T/s3store.py build $C; TREE=$(python3 $T/s3store.py path $C); } || exit 1
REL=$(readlink "$TREE/games/game"); REL=${REL#/games/}
echo "[run] tree $TREE, program /games/$REL <- game_$WHICH"
cp "$K/game_$WHICH" "$W/files/games.patch/game"
echo "$REL|whole|game|" > "$W/files/games.patch/patches"
# PCK=<host main.pck>: a rebuilt Godot pack (an owner's own species) put in whole too
if [ -n "${PCK:-}" ]; then
    cp "$PCK" "$W/files/games.patch/main.pck"
    echo "pokemon_le/assets/godot/main.pck|whole|main.pck|" >> "$W/files/games.patch/patches"
fi
PICKLOG=$OUT/picks.log; : > "$PICKLOG"
(   # the gdb side: attach as soon as the game's qemu waits on the port
    for i in $(seq 1 600); do
        QP=$(pgrep -f "\.pad-qemu -g $PORT" | head -1); [ -n "$QP" ] && break; sleep 1
    done
    echo "[run] game qemu pid ${QP:-none} after ${i}s"
    [ -n "$QP" ] || exit 1
    sleep 1
    NAMES=${NAMES:-0} PROPS=${PROPS:-0} ROTATE=${ROTATE:-0} PICKLOG=$PICKLOG TEXT_VA=480000 nsenter -t "$QP" -n gdb-multiarch -q -batch -nx \
        -ex "set pagination off" -ex "set confirm off" \
        -ex "file $K/game_$WHICH" -ex "target remote 127.0.0.1:$PORT" -ex "source $K/picklog.py" \
        > "$OUT/gdb.out" 2>&1
    echo "[run] gdb exit $?"
) &
# phase 2: MODESO=<host mode64.so> preloads the runtime; dexfiles/ (dex.cfg, game.port) goes to /dump
if [ -n "${MODESO:-}" ]; then cp "$K"/dexfiles/* "$W/files/"; export PAD_S3_MODE_SO=$MODESO; fi
env PAD_LABEL=PAD-2177-rig PAD_HIDDEN=1 PAD_S3_QEMU=/home/david/.pad-s3/qemu-aarch64 PAD_S3_GDB=$PORT \
    PAD_S3_MODE_FILES="$W/files" ${GLX:+GALLIUM_DRIVER=llvmpipe PAD_GL_ADAPTER=default} \
    bash $T/s3run.sh "$C" --slot "$SLOT" --fresh --bus --bridge --secs "$SECS" > "$OUT/run.out" 2>&1
echo "[run] s3run exit $?"
SD=/var/tmp/pad-s3/slot$SLOT
cp "$SD/bridge.log" "$OUT/" 2>/dev/null; cp "$SD"/game.err "$SD"/game.out "$OUT/" 2>/dev/null
wait
echo "[run] done"
