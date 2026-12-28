"""PAD-2580 proof: how many of Queen's lamps are lit, twice a second, read from the running game program (lamp_modes and
the light shows' own). python3 proof_pad2580_pb_lamps.py <port.json>, in the game's pid namespace."""
import glob
import json
import os
import struct
import sys
import time

port = json.load(open(sys.argv[1], encoding="utf-8")) if os.path.exists(sys.argv[1]) else {}
where = [int(str(port.get(k) or d), 16) for k, d in (("lamp_modes", "8b9880"), ("leff_modes", "8b9220"))]
while True:
    for p in glob.glob("/proc/[0-9]*/exe"):
        try:
            if "pinprog" not in os.readlink(p):
                continue
            with open(p[:-3] + "mem", "rb") as m:
                got = []
                for a in where:
                    m.seek(a)
                    got.append(sum(v != 0 for v in struct.unpack("<385I", m.read(385 * 4))))
            print("%.1f lit %d, in shows %d" % (time.monotonic(), *got), flush=True)
            break
        except OSError:
            pass
    time.sleep(0.5)
