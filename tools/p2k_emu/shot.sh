#!/bin/bash
# shot.sh <out.png> - a picture of this slot's game screen.
. "$(dirname "$0")/p2kpath.sh"
OUT=${1:?usage: shot.sh <out.png>}
p2k_game_alive || { echo "shot.sh: rig $P2K_SLOT not running" >&2; exit 1; }
python3 - "$P2K_RIG" "$OUT" <<'PY'
import os, socket, struct, sys, time, zlib
rig, out = sys.argv[1:]
ppm = rig + "/shot.ppm"
if os.path.exists(ppm):
    os.remove(ppm)
s = socket.socket(socket.AF_UNIX)
s.connect(rig + "/mon")
s.sendall(b"screendump %s\n" % ppm.encode())
for _ in range(50):                 # this build of the emulator writes no PNG
    time.sleep(0.1)
    try:
        with open(ppm, "rb") as fh:
            kind, wide, high, _most, dots = fh.read().split(maxsplit=4)
    except (OSError, ValueError):
        continue
    w, h = int(wide), int(high)
    if kind == b"P6" and len(dots) >= w * h * 3:
        break
else:
    sys.exit("shot.sh: the emulator made no picture")
def part(name, data):
    return (struct.pack(">I", len(data)) + name + data
            + struct.pack(">I", zlib.crc32(name + data)))
rows = b"".join(b"\0" + dots[y * w * 3:(y + 1) * w * 3] for y in range(h))
with open(out, "wb") as fh:
    fh.write(b"\x89PNG\r\n\x1a\n"
             + part(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
             + part(b"IDAT", zlib.compress(rows)) + part(b"IEND", b""))
PY
