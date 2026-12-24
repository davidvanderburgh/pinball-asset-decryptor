#!/bin/bash
# the three pinHeck games side by side; arg: seconds the game stands still
I="C:/Users/david/Documents/development/pinball-asset-decryptor/images/Spooky"; O=/c/tmp/pad2392_ph; mkdir -p $O
S=${1:-10}
for x in "jetsons-V004 Jetsons_Code.zip" "dominos-V006 DOM_v6.zip" "rob_zombie-V026 rzupdate_V26.zip"; do set -- $x
  python scripts/proof_pad2392.py pinheck $1 "$I/$2" C:/tmp/pad2392_ph/$1 $S > $O/$1.log 2>&1 & done; wait
for f in $O/*.log; do echo "== $f"; grep -v "^  File" $f | tail -n 16 | cut -c1-230; done
