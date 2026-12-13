"""Builds pinball_decryptor/resources/net/oui.txt.gz: the network-card makers the Networked machines tab names
devices by (Simon, 2026-12-13).  The source is the IEEE's public registry (MA-L, MA-M and MA-S):

    https://standards-oui.ieee.org/oui/oui.txt
    https://standards-oui.ieee.org/oui28/mam.txt
    https://standards-oui.ieee.org/oui36/oui36.txt

Download those three (the site refuses some automated clients: a browser works), then
``python tools/make_oui_table.py oui.txt mam.txt oui36.txt``.  Each output line is ``<hex prefix>\\t<maker>``: six hex
digits for an MA-L block, seven for MA-M, nine for MA-S (the longest matching prefix wins)."""

import gzip
import os
import re
import sys

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "pinball_decryptor", "resources", "net", "oui.txt.gz")


def read(path):
    out = {}
    base = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            m = re.match(r"^([0-9A-F]{2})-([0-9A-F]{2})-([0-9A-F]{2})\s+\(hex\)\s+(.+)$", line.strip())
            if m:
                base, name = "".join(m.group(1, 2, 3)), m.group(4).strip()
                if "oui.txt" in os.path.basename(path):
                    out[base] = name
                continue
            m = re.match(r"^([0-9A-F]{6})-([0-9A-F]{6})\s+\(base 16\)\s+(.+)$", line.strip())
            if m and base:
                lo, hi = m.group(1), m.group(2)
                n = 1 if lo[1:] == "00000" and hi[1:] == "FFFFF" else 3      # MA-M: 1 more digit; MA-S: 3
                out[base + lo[:n]] = m.group(3).strip()
    return out


def main(paths):
    table = {}
    for p in paths:
        table.update(read(p))
    text = "".join("%s\t%s\n" % (k, v) for k, v in sorted(table.items()))
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with gzip.GzipFile(OUT, "wb", mtime=0) as f:
        f.write(text.encode("utf-8"))
    print("%d makers -> %s (%d bytes)" % (len(table), OUT, os.path.getsize(OUT)))


if __name__ == "__main__":
    main(sys.argv[1:])
