#!/bin/bash
# PAD-1685: the card's device tree with the GPU/video blocks QEMU does not model switched off (their drivers hang).
set -e
command -v fdtput >/dev/null || apt-get -qq install -y device-tree-compiler >/dev/null
cd /var/tmp/pad1685/q
dtc -q -I dtb -O dts stern-spike2.dtb > card.dts
cp stern-spike2.dtb qemu.dtb
python3 - > off.txt <<'PY'
import re
path=[]; comp={}
for line in open('card.dts'):
    s=line.strip()
    m=re.match(r'([\w@,.+-]+|/) \{', s)
    if m:
        path.append(m.group(1)); continue
    if s.startswith('};'):
        path.pop(); continue
    m=re.match(r'compatible = (.*);', s)
    if m and path:
        comp['/'+'/'.join(path[1:])]=m.group(1)
kill=('busfreq','gpu','vpu','ipu','hdmi','pcie','pxp','mlb','vdoa','galcore','mipi','lcdif','ldb','v4l2','csi')
for p,c in comp.items():
    if any(k in c.lower() for k in kill):
        print(p)
PY
while read p; do fdtput -t s qemu.dtb "$p" status disabled && echo "off $p"; done < off.txt
