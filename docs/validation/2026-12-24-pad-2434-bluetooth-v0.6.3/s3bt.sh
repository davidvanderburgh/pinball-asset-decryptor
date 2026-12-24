#!/bin/bash
# PAD-2434 (root, WSL Ubuntu): the plugin's arm64 menu.so in a real Spike 3 game on the emulator, hidden and muted.
#   s3bt.sh <card .raw> <out dir> [slot]        BT_STORE=<store>/bluetooth for another release (the control)
# The archive as the app's plugin store holds it is unpacked into the running game's /usr/local/spikebt, its helper
# runs there on the demo backend, and menu.so is preloaded into the card's own game (PAD_S3_PRELOAD_FRONT).
set -u
CARD=${1:?card}; OUT=${2:?out}; SLOT=${3:-234}
export HOME=/home/david
T=$(cd "$(dirname "$0")/../../../tools/spike3_emu" && pwd)
STORE=${BT_STORE:-/mnt/c/tmp/PAD-2434/store/bluetooth}
SD=/var/tmp/pad-s3/slot$SLOT; X=/var/tmp/pad2434s3-$SLOT
rm -rf "$X"; mkdir -p "$X" "$OUT"
tar xzf "$STORE/spike-pinball-bluetooth-arm64.tar.gz" -C "$X"
( cd "$X" && sha256sum -c SHA256SUMS ) > "$OUT/sums.txt" 2>&1 || { echo "VERDICT s3 fail: SHA256SUMS"; exit 1; }
sha256sum "$STORE"/*.tar.gz > "$OUT/archives.txt"
export PAD_SPIKE3_KEYFILE=/mnt/c/Users/david/.pad/spike3_padkeys.json
python3 "$T/s3store.py" path "$CARD" > /dev/null 2>&1 || python3 "$T/s3store.py" build "$CARD" || exit 1
env PAD_LABEL=PAD-2434 PAD_HIDDEN=1 PAD_S3_PRELOAD_FRONT="$X/menu.so" PAD_GL_FRAME_EVERY=30 \
    PAD_S3_GAME_ENV="SPIKEBT_BACKEND=demo SPIKEBT_SOCKET=/dump/spikebt/demo.sock" \
    bash "$T/s3run.sh" "$CARD" --slot "$SLOT" --fresh --bus --bridge --secs "${SECS:-420}" > "$OUT/run.out" 2>&1 &
RUN=$!
GP=
T0=$SECONDS
while [ $((SECONDS - T0)) -lt 180 ]; do     # the game: the process with the preloaded front.so mapped
    for p in $(pgrep -f 'games/game'); do
        grep -q '/usr/lib/pad/front.so' /proc/$p/maps 2>/dev/null && { GP=$p; break; }
    done
    [ -n "$GP" ] && break; kill -0 $RUN 2>/dev/null || break; sleep 0.02
done
# on a machine his launcher has the helper up before the game starts: here the game is held until it is
[ -n "$GP" ] && kill -STOP "$GP"
if [ -n "$GP" ]; then
    G=/proc/$GP/root
    # in the guest's own root: /dump is a link there, and through /proc/<pid>/root it would lead out of it
    chroot "$G" /bin/sh -c 'mkdir -p /usr/local/spikebt /dump/spikebt && chmod 700 /dump/spikebt'
    cp -r "$X"/* "$G/usr/local/spikebt/"
    chroot "$G" /usr/local/spikebt/spikebt --backend=demo --socket=/dump/spikebt/demo.sock \
        --state=/dump/spikebt/demo-state.json > "$OUT/helper.log" 2>&1 &
    H=$!
    for i in $(seq 1 100); do chroot "$G" /bin/sh -c '[ -S /dump/spikebt/demo.sock ]' && break; sleep 0.1; done
    kill -CONT "$GP"
    echo "game pid $GP, helper pid $H" > "$OUT/game.txt"
    [ -n "${DRIVE:-}" ] && bash "$DRIVE" "$SLOT" "$OUT" > "$OUT/drive.txt" 2>&1
fi
wait $RUN; echo "s3run exit $?" >> "$OUT/game.txt"
[ -n "${H:-}" ] && kill "$H" 2>/dev/null
cp "$SD/game.err" "$SD/game.out" "$OUT/" 2>/dev/null
grep -ah "spikebt:" "$OUT/game.err" "$OUT/game.out" "$OUT/run.out" 2>/dev/null | sort | uniq -c > "$OUT/spikebt_lines.txt"
said=$(grep -a 'menu hooks armed\|unchanged' "$OUT/spikebt_lines.txt" | head -1)
case "$said" in
    *"menu hooks armed"*) echo "VERDICT s3 ARMED $said" ;;
    *) echo "VERDICT s3 not armed: ${said:-no line at all}" ;;
esac | tee "$OUT/verdict.txt"
rm -rf "$X"
