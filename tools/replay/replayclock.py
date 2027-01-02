#!/usr/bin/env python3
"""replayclock.py - a rig's game speed (PAD-2151 on Spike 3, PAD-2376 for every rig on the PC's own processor).

    replayclock.py BLOCK          the speed in effect
    replayclock.py BLOCK K        ask for K (0.1 to 64; 1 = the game's own), wait until the game has taken it up

padspeed.c, preloaded into the game, runs every clock the game reads and every way it waits K times the wall's. It
reads the speed asked for from the run's control block, a small file (PAD_SPEED in the game's environment):

    0 magic "S3SP" | 4 speed asked for, x1000 | 8 speed in effect, x1000 | 12 ms the game has been held frozen
    16 ms of the game's time between two passes of its main loop (PAD's runtime in the game writes it; 0 = not told)

A speed of 1 (0.001x) is HOLD: the game's clock stands still while the game runs on (its timers put by), the way a
replay pauses. The frozen ms are for a harness that stops the process instead (SIGSTOP): the time it held it, added
before it lets it go, and the game's clock does not move on by it.
"""
import os
import struct
import sys
import time

MAGIC = 0x50533353
OFF_REQ, OFF_NOW, OFF_PAUSED, OFF_GAP = 4, 8, 12, 16
HOLD = 1
SPEEDS = (0.1, 64.0)
JUMP_SPEED = 4.0
GAP_MS = 80.0       # a game further apart than this between two passes sees its switches late and its timers slip
EASE_S = 0.25       # how often Pace looks


def make(path):
    """A new block for a run about to start, 1x asked: any user's game can map it."""
    with open(path, "wb") as f:
        f.write(struct.pack("<8I", MAGIC, 1000, 0, 0, 0, 0, 0, 0))
    os.chmod(path, 0o666)
    return path


class Block:
    """A control block, opened afresh at each call: a new run makes a new file."""

    def __init__(self, path):
        self.p = path

    def ok(self):
        try:
            with open(self.p, "rb") as f:
                b = f.read(16)
            return len(b) == 16 and struct.unpack_from("<I", b, 0)[0] == MAGIC
        except OSError:
            return False

    def answered(self):
        """A game has mapped it and runs on its clock: the block says the speed in effect."""
        return self.ok() and bool(self._get(OFF_NOW))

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

    def gap(self):
        """ms of the game's time between two passes of its main loop, 0 when the game does not say."""
        return self._get(OFF_GAP) or 0

    def paused_ms(self):
        return self._get(OFF_PAUSED) or 0

    def add_paused(self, ms):
        """The game was held frozen `ms` more: its clock leaves them out. Called BEFORE it is let go."""
        if ms > 0:
            self._put(OFF_PAUSED, self.paused_ms() + int(ms))


class GameClock:
    """The game's ms since go, as the feeder reckons it: each look adds the real time since the last, times the
    speed in effect (the block's; 1 without one), and nothing while held (swreplay.py's RigClock, PAD-2151)."""

    def __init__(self, speed=lambda: 1.0, clock=time.monotonic):
        self.speed, self.clock = speed, clock
        self.game, self.real, self.held = 0.0, clock(), False

    def now(self):
        r = self.clock()
        if not self.held and r > self.real:
            self.game += (r - self.real) * 1000.0 * self.speed()
        self.real = r
        return self.game

    def hold(self, held):
        self.now()
        self.held = held


def seconds(block):
    """A game's clock for its boards: the real seconds times the speed in effect in *block*, standing still while it
    is held. Without a block there yet it is the real clock."""
    game = GameClock(Block(block).speed)
    return lambda: game.now() / 1000.0


class Pace:
    """A replay's time and its orders: the game's ms (now()), and speed, pause, resume, jump and stop (order()).

    `block`: the game's control block, or None on a run without the shim, whose speed and jump are refused and whose
    pause is `freeze(on)` alone. `where()`: the record's ms now, for a jump, which only goes on, never back.

    Above 1x the game runs no faster than it can keep up with: at 4x a loop that takes 100 ms of real time looks at its
    switches every 400 ms of the game's, and a replay fed on time is then played late. step() eases the speed down to
    where the game's passes are GAP_MS apart (Block.gap()), never under 1x, and up again as it can. A `steady` order ends
    that (clipcap.py, PAD-2803)."""

    def __init__(self, block, where, freeze=None, speed=1.0, clock=time.monotonic, say=None):
        self.block = block
        self.where, self.freeze = where, freeze
        self.say = say or (lambda text: print("replay: " + text, flush=True))
        self.jump = self.back = None
        self.go_on = 1.0                 # the speed a paused game goes on at
        self.paused = False
        self.want = speed or 1.0         # what was asked for; the game may run slower (step())
        self.eased, self.look = False, 0.0
        self.steady = False              # no easing: a video is being recorded, whose recorder judges the game itself
        self.real = clock
        if block:
            # asked at 1x too: it puts every wait the game makes from here on the shim's clock, so a pause can hold it
            block.request(speed or 1.0)
        self.clock = GameClock(block.speed if block else (lambda: 1.0), clock)

    def now(self):
        return self.clock.now()

    def speed(self):
        """The speed the game runs at, or goes on at when paused."""
        return (self.go_on if self.paused else self.block.speed()) if self.block else 1.0

    def info(self):
        return dict(speed=self.speed(), paused=self.paused, jump=self.jump, speeds=bool(self.block))

    def _ask(self, k):
        self.clock.now()                 # what has passed went at the old speed
        self.want = k
        self.block.request(k)

    def pause(self, on):
        if on == self.paused:
            return
        if on:
            if self.block:
                self.go_on = self.want
                self.block.hold()
            elif self.freeze:
                self.freeze(True)
        elif self.block:
            self._ask(self.go_on)
        elif self.freeze:
            self.freeze(False)
        self.clock.hold(on)
        self.paused = on

    def order(self, what, arg=None):
        """Do one order of the control file. True when it is `stop`."""
        if what in ("pause", "resume"):
            if self.paused != (what == "pause"):
                self.pause(what == "pause")
                self.say("%s at %d ms" % ("paused" if self.paused else "resumed", self.where()))
        elif what == "stop":
            self.end()
            return True
        elif what == "steady":
            self.steady = True
            if self.block and not self.paused:
                self._ask(self.want)
        elif what in ("speed", "jump") and not self.block:
            self.say("this rig runs the game at its own speed only (%s refused)" % what)
        elif what == "speed":
            if self.jump is not None:
                self.back = arg          # taken up when the jump lands
            elif self.paused:
                self.go_on = arg         # taken up on resume
            else:
                self._ask(arg)
            self.say("speed %gx" % arg)
        elif what == "jump":
            if arg <= self.where():
                self.say("%d ms is behind; a replay only jumps on" % arg)
            else:
                if self.jump is None:
                    self.back = self.go_on if self.paused else self.want
                self.jump = arg
                self.go_on = JUMP_SPEED
                if self.paused:
                    self.pause(False)
                else:
                    self._ask(JUMP_SPEED)
                self.say("on to %d ms at %gx" % (arg, JUMP_SPEED))
        return False

    def step(self):
        """Look at the jump: over once the record has come to its moment."""
        if self.jump is not None and self.where() >= self.jump:
            self._land()
        self._ease()

    def _ease(self):
        """Run at what was asked for, or as fast as the game keeps up with."""
        r = self.real()
        if not self.block or self.steady or self.paused or self.want <= 1.0 or r - self.look < EASE_S:
            return
        self.look = r
        gap, k, asked = self.block.gap(), self.block.speed(), self.block.asked()
        if not gap or not k or abs(k - asked) > 0.01:
            return
        best = min(self.want, max(1.0, k * GAP_MS / gap), asked * 1.25)
        if best < asked * 0.95 or best > asked * 1.05 or (best == self.want != asked):
            self.clock.now()
            self.block.request(best)
        if best < self.want * 0.9 and not self.eased:
            self.eased = True
            self.say("the game can't keep up with %gx here (%d ms between two passes); running at %.1fx" %
                     (self.want, gap, best))

    def _land(self):
        self._ask(self.back or 1.0)
        self.say("at %d ms; back to %gx" % (self.jump, self.back or 1.0))
        self.jump = None

    def end(self):
        """The feed is over or stopped: a held game goes on, a jump lands."""
        self.pause(False)
        if self.jump is not None:
            self._land()

    def wait(self, ms):
        """Sleep until about `ms` more of the game's time, a tenth of a second at most, so orders are heard."""
        time.sleep(0.1 if self.paused else min(0.1, max(0.001, ms / 1000.0 / max(0.25, self.speed()))))


def main(argv, block=None):
    if not argv:
        print("replayclock.py BLOCK [K]")
        return 2
    b = block or Block(argv[0])
    if not b.ok():
        print("padspeed: no game-speed block at %s: not a run with the speed shim" % b.p)
        return 1
    if len(argv) > 1:
        k = b.request(argv[1])
        for _ in range(100):
            if abs(b.speed() - k) < 0.001:
                break
            time.sleep(0.05)
        print("padspeed: asked for %gx, in effect %gx" % (k, b.speed()))
        return 0 if abs(b.speed() - k) < 0.001 else 1
    print("padspeed: %gx (asked %gx), frozen %d ms" % (b.speed(), b.asked(), b.paused_ms()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
