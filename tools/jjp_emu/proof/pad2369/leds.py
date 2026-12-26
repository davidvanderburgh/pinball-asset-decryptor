#!/usr/bin/env python3
"""PAD-2369 proof: keep what every lamp of the running JJP game shows, 20 times a second.
    leds.py <out.pickle> <stop file>      as root in WSL, beside the run
Each sample: (seconds since the epoch, the LED boards' pages, the LilyPads' pages).  Only a change is kept."""
import os, pickle, sys, time  # noqa: E401
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
import jjpsw  # noqa: E402
shm = jjpsw.SwitchShm(jjpsw.DEFAULT_SHM)
out, last = [], None
while not os.path.exists(sys.argv[2]):
    now = (shm.led_pages(), shm.lily_pages())
    if now != last:
        out.append((time.time(),) + now)
        last = now
    time.sleep(0.05)
with open(sys.argv[1], "wb") as f:
    pickle.dump(out, f)
print("%d samples" % len(out))
