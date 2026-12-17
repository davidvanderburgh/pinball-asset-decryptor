#!/usr/bin/env python3
"""s3speed.py - a Spike 3 rig's game speed (PAD-2151).

    s3speed.py SLOT            the speed in effect
    s3speed.py SLOT K          ask for K (0.1 to 64; 1 = the game's own), wait until the game has taken it up

s3speed.so, preloaded into the game by s3run.sh, runs every clock the game reads and every way it waits K times the
wall's (Spike 2's PAD-484 game speed, ported). It reads the speed asked for from the run's control block, a 16-byte
file in the slot (<slot>/speed, bound at /run/padspeed in the game):

    0 magic "S3SP" | 4 speed asked for, x1000 | 8 speed in effect, x1000 | 12 ms the game has been held frozen

A speed of 1 (0.001x) is HOLD: the game's clock stands still while the game runs on (its timers put by), the way a
replay pauses. Stopping the process instead (SIGSTOP) is no pause on Spike 3: the kernel runs the game's watchdog
timer on, and the game ends itself when it is let go. The frozen ms are for a harness that does stop it anyway: the
time it held it, added before it lets it go, and the game's clock does not move on by it (Spike 2's PAD-204).
"""
import os
import struct
import sys
import time

BASE = "/var/tmp/pad-s3/slot%s"
MAGIC = 0x50533353
OFF_REQ, OFF_NOW, OFF_PAUSED = 4, 8, 12
HOLD = 1
SPEEDS = (0.1, 64.0)


def path(slot):
    return os.path.join(BASE % slot, "speed")


class Block:
    """The slot's control block, opened afresh at each call: a new run makes a new file."""

    def __init__(self, slot_or_path):
        self.p = slot_or_path if os.sep in str(slot_or_path) else path(slot_or_path)

    def ok(self):
        try:
            with open(self.p, "rb") as f:
                b = f.read(16)
            return len(b) == 16 and struct.unpack_from("<I", b, 0)[0] == MAGIC
        except OSError:
            return False

    def _get(self, off):
        try:
            with open(self.p, "rb") as f:
                f.seek(off)
                b = f.read(4)
            return struct.unpack("<I", b)[0] if len(b) == 4 else None
        except OSError:
            return None

    def _put(self, off, v):
        with open(self.p, "r+b") as f:
            f.seek(off)
            f.write(struct.pack("<I", v & 0xFFFFFFFF))
            f.flush()

    def speed(self):
        """The speed in effect: 0.0 held, 1.0 when there is no block or the game has not answered."""
        return self._k(self._get(OFF_NOW))

    def asked(self):
        return self._k(self._get(OFF_REQ))

    @staticmethod
    def _k(v):
        return 0.0 if v == HOLD else v / 1000.0 if v else 1.0

    def hold(self):
        """The game's clock stands still (the game runs on); request() lets it go again."""
        self._put(OFF_REQ, HOLD)

    def request(self, k):
        k = min(SPEEDS[1], max(SPEEDS[0], float(k)))
        self._put(OFF_REQ, int(round(k * 1000)))
        return k

    def paused_ms(self):
        return self._get(OFF_PAUSED) or 0

    def add_paused(self, ms):
        """The game was held frozen `ms` more: its clock leaves them out. Called BEFORE it is let go."""
        if ms > 0:
            self._put(OFF_PAUSED, self.paused_ms() + int(ms))


def main(argv):
    if not argv:
        print(__doc__.strip().splitlines()[2])
        return 2
    b = Block(argv[0])
    if not b.ok():
        print("s3speed: slot %s has no game-speed block (%s): not a run with s3speed.so" % (argv[0], b.p))
        return 1
    if len(argv) > 1:
        k = b.request(argv[1])
        for _ in range(100):
            if abs(b.speed() - k) < 0.001:
                break
            time.sleep(0.05)
        print("s3speed: asked for %gx, in effect %gx" % (k, b.speed()))
        return 0 if abs(b.speed() - k) < 0.001 else 1
    print("s3speed: %gx (asked %gx), frozen %d ms" % (b.speed(), b.asked(), b.paused_ms()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
