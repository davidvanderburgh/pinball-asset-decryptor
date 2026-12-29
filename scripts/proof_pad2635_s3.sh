#!/bin/bash
# PAD-2635 rig proof on a Spike 3 title (root, WSL; hidden, muted):
#   proof_pad2635_s3.sh <card> <port name> <out dir> [map|preset]
# Attract mode is enough: the runtime names each insert it shows in another colour. map: the project's lamp colours;
# preset: the same with a colour-blind preset that is always on (the map waits).
set -u
CARD=$1 PORT=$2 OUT=$3 LEG=${4:-map}; W=$(cd "$(dirname "$0")/.." && pwd); T=$W/tools/spike3_emu; M=$W/tools/spike2_emu/modes/sdk
mkdir -p "$OUT"; ST=$(mktemp -d /var/tmp/PAD-2635-s3.XXXX)
cp "$M/ports/spike3/$PORT.port" "$ST/game.port"
PYTHONPATH=$W python3 - "$ST" "$LEG" <<'P'
import inspect, os, sys
from pinball_decryptor.plugins.stern import accessibility as A
from pinball_decryptor.core import lamp_colours as LC
picks = dict(zip(LC.COLOURS, ("#00b4a0", "#40ff90", "#ff5aa0", "#8000ff", "#ff9050", "#ffd000", "#30c0ff", "#60ff20", "#ffb060")))
text = "# PAD-2635\n" + ("cvd\t1\t0x0\n" if sys.argv[2] == "preset" else "") + "colors\t" + ",".join("0x%06x" % c for c in LC.targets(picks)) + "\n"
open(os.path.join(sys.argv[1], "access.cfg"), "w").write(text)
P
cat "$ST/access.cfg"; python3 "$T/s3store.py" path "$CARD" >/dev/null 2>&1 || { echo "FAIL: the card is not in the rig's store"; rm -rf "$ST"; exit 3; }
N=${SLOT:-$(bash "$T/s3slot.sh" free)}; D=/var/tmp/pad-s3/slot$N/connectivity.up/dump; rm -f "$D/mode.log"; echo "slot $N"
PAD_LABEL=PAD-2635 PAD_HIDDEN=1 PAD_AUDIO=0 PAD_S3_MODE_SO=$M/prebuilt/mode64.so PAD_S3_MODE_FILES=$ST \
    bash "$T/s3run.sh" "$CARD" --slot "$N" --fresh --bus --bridge --secs 400 > "$OUT/$LEG.run.log" 2>&1 < /dev/null & RUN=$!
trap 'kill $RUN 2>/dev/null; sleep 3; bash "$T/s3slot.sh" trim "$N" >/dev/null 2>&1; rm -rf "$ST"' EXIT
for _ in $(seq 240); do [ "$(grep -ac " shown " "$D/mode.log" 2>/dev/null)" -ge 6 ] 2>/dev/null && break; kill -0 $RUN 2>/dev/null || break; sleep 1; done
sleep 5; cp "$D/mode.log" "$OUT/$LEG.mode.log" || tail -n 5 "$OUT/$LEG.run.log"
grep -aE "lamp colours|colour-blind|accessib" "$OUT/$LEG.mode.log" | cut -c1-150 | head -20
