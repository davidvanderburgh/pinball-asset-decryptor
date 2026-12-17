#!/bin/bash
# PAD-2177 round 6 (PokeyCat): a card whose only other setting is a screen time (clips.cfg `only`) must still add
# dex.cfg's species. As root in WSL:  SO=<mode64.so> CLIPS=1|0 FRESH=1|0 TAG=a bash clips_only.sh
# SET: the override set override_set.py staged (files/: dex.cfg, game.port, games.patch with the new species' pack).
set -u
SET=${SET:-/mnt/c/tmp/PAD-2177/e2e/set}; SLOT=${SLOT:-177}; SECS=${SECS:-240}
T=$(cd "$(dirname "$0")/../.." && pwd)
C=/mnt/d/Pinball/images/Stern/spike3/pokemon_le-0_88_0_spike3.Release.64G.sdcard-secure.raw
W=/var/tmp/pad2177/clips_$TAG; rm -rf "$W"; mkdir -p "$W"; cp -r "$SET/files" "$W/"
[ "${CLIPS:-1}" = 1 ] && printf '# PAD-1115: screens that last as long as their clip\nonly\n' > "$W/files/clips.cfg"
export PAD_SPIKE3_KEYFILE=/mnt/c/Users/david/.pad/spike3_padkeys.json
LOG=/var/tmp/pad-s3/slot$SLOT/connectivity.up/dump/mode.log
SD=/var/tmp/pad-s3/slot$SLOT
# the store is shared and full: a tree is evicted minutes after its build unless a run mounts it, so build and boot
# back to back, again when another session's build took it first; a rebuilt tree needs the slot's root overlay anew
for try in 1 2 3; do
    python3 "$T/s3store.py" path "$C" >/dev/null 2>&1 || { python3 "$T/s3store.py" build "$C" > "$W/store.out" 2>&1 \
        || { echo "store build failed"; exit 1; }; rm -rf "$SD/root.up" "$SD/root.wk" "$SD/games.wk"; }
    env PAD_LABEL=PAD-2177-clips PAD_HIDDEN=1 PAD_S3_MODE_SO="$SO" PAD_S3_MODE_FILES="$W/files" \
        bash "$T/s3run.sh" "$C" --slot "$SLOT" $([ "${FRESH:-0}" = 1 ] && echo --fresh) --bus --bridge --secs "$SECS" \
        > "$W/run.out" 2>&1
    rc=$?
    grep -q "not in the Spike 3 store" "$W/run.out" || break
    echo "== run $TAG: the tree was evicted before the boot (try $try)"
done
echo "== run $TAG (clips.cfg ${CLIPS:-1}, $SO): s3run exit $rc"
grep "retired" "$W/run.out"
tac "$LOG" | sed '/] port /q' | tac | grep -E "armed:|species:|dex|pools" | cut -c1-220
