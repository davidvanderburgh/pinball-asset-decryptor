#!/bin/bash
# PAD-1927: prove the LED channel -> page/triplet rule live on one JJP title.
#   wsl -u root -e bash ledrule.sh /mnt/d/Pinball/images/JJP/<Title>.iso [out_dir]
# Boots the title hidden and muted, waits for attract, runs
# `jjpdevices.py ledcheck` for 30 s, stops the game.  Takes the JJP rig lock
# FIRST and gives up if another ticket holds it.  KEEP=1 leaves the game
# running afterwards (stop it with killgame.sh).
T=$(cd "$(dirname "$0")/../.." && pwd)
ISO=$1; OUT=${2:-/var/tmp/pad1927}; mkdir -p "$OUT"
NAME=$(basename "$ISO" .iso)
export PAD_LABEL=PAD-1927 PAD_HIDDEN=1 JJP_ISO=$ISO
unset PAD_AUDIO JJP_PULSE
bash "$T/jjplock.sh" take PAD-1927 "LED rule check on $NAME" || exit 75
echo "== $NAME: boot"
unshare -m -u --propagation private setpriv --bounding-set -sys_boot \
    bash "$T/watch.sh" > "$OUT/$NAME.watch.log" 2>&1
echo "watch rc=$?"; tail -n 4 "$OUT/$NAME.watch.log"
hostname Eagle
PID=
for i in $(seq 1 120); do
    PID=$(cd "$T" && python3 -c 'import swdump; print(swdump.find_pid() or "")')
    [ -n "$PID" ] && break; sleep 2
done
if [ -z "$PID" ]; then
    echo "== $NAME: NO GAME"; tail -n 8 /var/tmp/jjp_game.log
    bash "$T/killgame.sh" >/dev/null 2>&1; exit 2
fi
echo "== $NAME: game pid $PID, waiting for attract"; sleep 75
(cd "$T" && python3 jjpdevices.py ledcheck --pid "$PID" --elf /proc/$PID/exe \
    --seconds 30 --out "$OUT/$NAME.ledcheck.json") > "$OUT/$NAME.ledcheck.txt" 2>&1
RC=$?
python3 - "$OUT/$NAME.ledcheck.json" <<'PY'
import json, sys
try: r = json.load(open(sys.argv[1]))
except Exception as e: print('no report', e); sys.exit()
print('VERDICT', 'PASS' if r['passed'] else 'FAIL', r.get('error', ''),
      'lamps', r['lamps'], 'channels', r['channels'], r.get('channel_range'),
      'chan=index', r.get('channel_is_index'), 'lilypad', len(r.get('lilypad_channels') or []),
      'no_chan', r.get('no_channel'), 'kinds', r.get('kinds'),
      'buf', r.get('buffer'), 'samples', r.get('samples'))
for name, b in (r.get('boards') or {}).items():
    print('  BOARD', name, 'PASS' if b['passed'] else 'FAIL', b.get('error', ''),
          'shim', b['shim_board'], 'from', b['first_channel'], 'per', b['per_page'],
          'lamps', b['channels'], b['channel_range'], 'order', b['byte_order'], b.get('order_from'),
          'expected', b['expected_order'], 'pages', len(b['pages_seen']),
          'lit_rate', b.get('lit_rate'), 'miss', b.get('lit_miss_rate'),
          'best_control', b.get('best_control_rate'), 'ctrl_miss', b.get('least_control_miss_rate'))
    for k, t in b['variants'].items(): print('    ', k, t)
PY
echo "ledcheck rc=$RC"
[ -n "$KEEP" ] && { echo "KEEP: game $PID left running"; exit $RC; }
bash "$T/killgame.sh" 2>&1 | tail -n 2
hostname Eagle
echo RUN-DONE
