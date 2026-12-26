#!/usr/bin/env python3
"""silence.py <rig folder> - read the game's sound pipe and throw it away, at the
speed it would be heard (PAD-2502). The pipe paces the game, so somebody has to
read it, also when nobody is to hear it. Ends with the game."""
import os
import sys
import time

RATE = 48000 * 4            # s16 stereo
rig = sys.argv[1]
fd = os.open(os.path.join(rig, "audio.fifo"), os.O_RDWR | os.O_NONBLOCK)
due, looked = time.monotonic(), 0.0
while True:
    now = time.monotonic()
    if now - looked > 2:
        looked = now
        try:
            with open(os.path.join(rig, "game.pid")) as f:
                if not os.path.exists("/proc/" + f.read().strip()):
                    break
        except OSError:
            if not os.path.isdir(rig):
                break
    try:
        due += len(os.read(fd, 4096)) / RATE
    except BlockingIOError:
        due = now + 0.005
    if due > now:
        time.sleep(due - now)
    elif now - due > 0.2:
        due = now
