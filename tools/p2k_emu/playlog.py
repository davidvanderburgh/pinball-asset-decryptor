#!/usr/bin/env python3
"""playlog.py <rig folder> <sound flash> - lists each recording a running Pinball 2000 game plays, for the app's Sound
and video log (PAD-2754).  run_game.sh starts it beside the emulator when PAD_PLAYLOG=1; it ends with the game.

The game tells its sound board what to play one 16-bit word at a time, and Encore keeps the last 65,536 of those words
in a ring.  Its own trace of them stops after 64, so this reads the ring out of the emulator's memory, as root.
Nothing is written there, and a game runs the same with and without it.

After the word ACE1 the words come in groups:
    <track> <volume, pan> <channel << 7 | flags>    play a track
    55AE <channels << 8>                            stop channels
    55xx <value>                                    volumes
A track is a small program in the 28F800: wait so many 7.68 ms frames, then start the recording at this address.  One
line goes to <rig>/played.jsonl for each recording as its turn comes, named as Extract names its file (``u109_1bb0c6``
is at that place in U109).  Music that goes round is listed once, each of its pieces.
"""
import json
import os
import struct
import sys
import time

LOOK_S = 0.03
FIND_S = 120
RING = 65536
FRAME = 240                     # samples of a frame of the sound board's clock
CHIPS = ((0x800000, "u110"), (0x400000, "u109"), (0, "flash"))
#: what follows the ring in Encore 0.20261111.64 (qemu/p2k-dcs-adsp.c), which encore.py pins
STATE = struct.Struct("<II60xd16xQ8xQ")         # first word waiting, words waiting; rate; samples played; words come
RATE = 31250.0

INDEX, NO_TRACK = 0x10040, 0xFFFFFF
STEP_BYTES = (0, 5, 1, None, 1, 1, 1, 2, 2, 2, 4, 4, 4, 0, 1, 0, 3, 3, 3, 1, 3)
END, PLAY, STOP, START_WAITING, LOOP, AGAIN = 0, 1, 2, 5, 14, 15
CHANNELS = 8


class Tracks:
    """The track programs in a sound flash."""

    def __init__(self, data):
        if int.from_bytes(data[INDEX:INDEX + 3], "big") != INDEX + 8:
            b = bytearray(data)                 # a dump with its bytes the other way round
            b[0::2], b[1::2] = b[1::2], b[0::2]
            data = bytes(b)
        self.data = data
        self.table = self._u24(INDEX)
        self.count = int.from_bytes(data[INDEX + 6:INDEX + 8], "big") if self.table == INDEX + 8 else 0

    def _u24(self, at):
        return int.from_bytes(self.data[at:at + 3], "big")

    def read(self, number):
        """What a track does: ``(steps, waits for, endless)``. *steps* is ``[(frame, step, its bytes)]``, a round of a
        loop once; *waits for* is the track it only makes ready, until another track starts that channel."""
        d = self.data
        at = self._u24(self.table + 3 * number) if number < self.count else NO_TRACK
        if at + 4 > len(d):
            return [], None, False
        if d[at] != 1:
            return [], int.from_bytes(d[at + 2:at + 4], "big") if d[at] == 2 else None, False
        at += 2
        out, t, loops = [], 0, []
        for _ in range(20000):
            if at + 3 > len(d):
                break
            wait, step = d[at] << 8 | d[at + 1], d[at + 2]
            at += 3
            size = STEP_BYTES[step] if step < len(STEP_BYTES) else None
            if step == END or size is None or wait == 0xFFFF:
                break
            t += wait
            args = d[at:at + size]
            at += size
            if step == LOOP:
                loops.append((t, args[0]))
            elif step == AGAIN:
                start, rounds = loops.pop() if loops else (t, 1)
                if rounds == 0:
                    return out, None, True
                t += (rounds - 1) * (t - start)
            elif step in (PLAY, STOP, START_WAITING):
                out.append((t, step, args))
        return out, None, False


def stem(address):
    base, chip = next(c for c in CHIPS if address >= c[0])
    return "%s_%06x" % (chip, address - base)


class Board:
    """The sound board's side of the talk: words in, recordings out. Time is in samples of its own clock, which stands
    still while the game is paused."""

    def __init__(self, tracks, say):
        self.tracks, self.say = tracks, say
        self.reset()

    def reset(self):
        self.talking, self.group = False, []
        self.todo, self.waiting = [[] for _ in range(CHANNELS)], {}
        self.music = {}                         # channel -> the endless track on it

    def word(self, w, now):
        if not self.talking:
            self.talking = w == 0xACE1
            self.group = []
            return
        if w == 0xACE1 and not self.group:
            return
        self.group.append(w)
        mixer = self.group[0] >> 8 == 0x55
        if len(self.group) < (2 if mixer else 3):
            return
        group, self.group = self.group, []
        if group[0] == 0x55AE:
            for ch in range(CHANNELS):
                if group[1] >> 8 & 1 << ch:
                    self.stop(ch)
        elif not mixer:
            self.track(group[0], group[2] >> 7 & 7, now)

    def stop(self, ch):
        self.todo[ch] = []
        self.music.pop(ch, None)

    def track(self, number, ch, now):
        steps, waits_for, endless = self.tracks.read(number)
        if waits_for is not None:
            self.waiting[ch] = waits_for
            return
        if not steps:
            return
        if endless and self.music.get(ch) == number:
            return                              # the same music, asked for again
        self.stop(ch)
        if endless:
            self.music[ch] = number
        plays = sum(s[1] == PLAY for s in steps)
        self.todo[ch] = [(now + t * FRAME, step, args, endless, endless and plays == 1) for t, step, args in steps]

    def tick(self, now):
        """Do what is due by *now*."""
        for ch in range(CHANNELS):
            while self.todo[ch] and self.todo[ch][0][0] <= now:
                at, step, args, music, loop = self.todo[ch].pop(0)
                if step == PLAY:
                    ev = {"k": "music" if music else "sound", "f": stem(int.from_bytes(args[1:4], "big")), "ch": ch}
                    if loop or not args[4]:
                        ev["loop"] = 1
                    self.say(ev)
                elif step == STOP and args[0] < CHANNELS and args[0] != ch:
                    self.stop(args[0])
                elif step == START_WAITING and args[0] in self.waiting:
                    self.track(self.waiting.pop(args[0]), args[0], at)


def likely(state):
    """Are these the numbers that follow the ring? The board's sample rate is among them."""
    head, count, rate, _played, _came = state
    return rate == RATE and head < RING and count <= RING


class Ring:
    """The emulator's ring of words, in its memory."""

    def __init__(self, pid):
        self.mem = open("/proc/%s/mem" % pid, "rb", buffering=0)
        self.pid, self.at, self.came, self.end = pid, None, 0, 0

    def read(self, at, size):
        self.mem.seek(at)
        return self.mem.read(size)

    def places(self):
        """The emulator's own variables: what is mapped writable right behind its file."""
        end, out = None, []
        with open("/proc/%s/maps" % self.pid) as f:
            for line in f:
                span, mode, _off, _dev, _ino, *name = line.split(None, 5)
                a, b = (int(x, 16) for x in span.split("-"))
                own = bool(name) and os.path.basename(name[0].strip()).startswith("qemu-system")
                if (own or not name and a == end) and mode.startswith("rw"):
                    out.append((a, b))
                if own or not name and a == end:
                    end = b
        return out

    def find(self):
        """The ring is where the game's first words are, with its counters behind it."""
        for a, b in self.places():
            data = self.read(a, b - a)
            p = data.find(b"\xe1\xac")
            while p >= 0:
                for start in range(p, max(-1, p - 128), -2):
                    tail = start + 2 * RING
                    if tail + STATE.size <= len(data) and (a + tail) % 8 == 4 and likely(STATE.unpack_from(data, tail)):
                        self.at = a + start
                        return True
                p = data.find(b"\xe1\xac", p + 1)
        return False

    def words(self):
        """``(the words since the last look, the clock, was the board reset)``. A reset starts the ring over, so its
        end is not where the count of words says."""
        head, count, _rate, played, came = STATE.unpack(self.read(self.at + 2 * RING, STATE.size))
        end, new = (head + count) % RING, came - self.came
        reset = new < 0 or (self.end + new) % RING != end
        new = end if reset else min(new, RING)
        self.came, self.end = came, end
        ring = self.read(self.at, 2 * RING) if new else b""
        return [struct.unpack_from("<H", ring, 2 * ((end - new + i) % RING))[0] for i in range(new)], played, reset


def main(argv):
    if len(argv) != 2:
        sys.stderr.write(__doc__)
        return 2
    rig, flash = argv
    out = open(os.path.join(rig, "played.jsonl"), "a", encoding="utf-8")

    def say(ev):
        out.write(json.dumps(dict({"s": round(time.time(), 3)}, **ev)) + "\n")
        out.flush()
    with open(flash, "rb") as f:
        board = Board(Tracks(f.read()), say)
    pid, ring, until = None, None, time.time() + FIND_S
    try:
        while pid is None:
            try:
                with open(os.path.join(rig, "game.pid")) as f:
                    pid = f.read().strip() or None
            except OSError:
                pass
            if pid is None:
                if time.time() > until:
                    return 1
                time.sleep(0.1)
        ring = Ring(pid)
        while not ring.find():
            if time.time() > until:
                raise LookupError("the words to the sound board are not in the emulator's memory")
            time.sleep(0.3)
        say({"log": "on"})
        while True:
            words, now, reset = ring.words()
            if reset:
                board.reset()
            for w in words:
                board.word(w, now)
            board.tick(now)
            time.sleep(LOOK_S)
    except (OSError, struct.error, ValueError, LookupError) as e:
        if pid and not os.path.exists("/proc/%s" % pid) or ring is not None and ring.at is not None:
            return 0                            # the game ended
        say({"log": "off", "why": "The emulator's sound commands could not be read."})
        print("playlog: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
