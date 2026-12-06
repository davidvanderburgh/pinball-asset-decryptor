#!/bin/bash
# Fresh jail + re-boot GnR WITH the key (restarts the Sentinel daemons), so we
# can read the envelope's resolved GOT.
export HOME=/home/david PAD_LABEL=PAD-1932 PAD_SLOT=0 PAD_HIDDEN=1
R=/mnt/c/Users/david/Documents/development/pinball-asset-decryptor/tools/jjp_emu
echo "== unjail (drop the overlay that has GnR.free in it) =="
bash "$R/unjail.sh" 2>&1 | tail -3
echo "== watch.sh (stock game, with key) =="
bash "$R/watch.sh" /mnt/d/Pinball/images/JJP/GunsNRoses-v03.03.iso 2>&1 | tail -20
