#!/usr/bin/env python3
"""blkwatch.py - says which blocks of the running Blocks modes run, and pauses and steps them (PAD-2338).

    tryit.sh watch            # one process for as long as the run is watched

Reads each ``/dump/blk_<slug>`` a watched build writes (sdk/blk_watch.h has the layout) and prints one JSON line when
something changed (core/block_watch.py takes them). Takes one command a line on stdin:

    pause          freeze the whole game
    step <slug>    let it go on to the next block of that mode, and freeze it there
    resume         let it go on

Freezing is the emulator's own Pause (PAD-204): one press more in the switch block, which padglhost serves. It is a
TOGGLE, so what is wanted is kept until the block says it is so, and pressed again only after a second and a half.

A mode that stops at a block waits by itself for up to two seconds; by then the game is frozen and no clock in it
moves. Its ``held`` stays set for as long as the game is frozen, and is cleared as it is let go - by Step, by Resume,
or by the game window's own Pause key.

When stdin ends (the app closed, or the run is over) nothing is left behind: no stop is asked for, and a game this
paused goes on.

Every read and write is a plain pread / pwrite: a mapping of a file that is made again would end this with SIGBUS.
"""
import glob
import json
import os
import select
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
import padsw                                                     # noqa: E402

MAGIC = 0x424C4B57
CTL = 48                    # cmd, held
POLL_S = 0.03
FAST_S = 0.01               # while something asked for has not happened yet
PRESS_S = 1.5               # a press not served by then is made again
NONE = 0xFFFFFFFF


def _pread(path, n, at=0):
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return b""
    try:
        return os.pread(fd, n, at)
    except OSError:
        return b""
    finally:
        os.close(fd)


def _pwrite(path, data, at):
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        return os.pwrite(fd, data, at) == len(data)
    except OSError:
        return False
    finally:
        os.close(fd)


def parse(data):
    """A watch file as a dict, or None while it is half made."""
    if len(data) < 64:
        return None
    head = struct.unpack_from("<16I", data)
    magic, version, nb, nv, nt = head[:5]
    at = 64 + 4 * nb
    end = (at + 4 * nt + 7) & ~7
    if magic != MAGIC or version != 1 or len(data) < end + 8 * nv:
        return None
    return {"hits": struct.unpack_from("<%dI" % nb, data, 64),
            "timers": struct.unpack_from("<%di" % nt, data, at),
            "vars": struct.unpack_from("<%dq" % nv, data, end),
            "on": bool(head[5]), "secs": None if head[6] == NONE else head[6], "player": head[7],
            "held": head[13] - 1 if head[13] else None}


class Rig:
    """The running game, as files: its watch files and its switch block."""

    def __init__(self, dump, sw):
        self.dump, self.sw = dump, sw
        self.paths = {}
        self.looked = -9.0

    def files(self, now):
        if now - self.looked > 0.5:
            self.looked = now
            self.paths = {os.path.basename(p)[4:]: p for p in glob.glob(os.path.join(glob.escape(self.dump), "blk_*"))}
        return self.paths

    def read(self, slug):
        return parse(_pread(self.paths.get(slug, ""), 1 << 20))

    def control(self, slug, cmd):
        _pwrite(self.paths.get(slug, ""), struct.pack("<II", cmd, 0), CTL)

    def paused(self):
        head = _pread(self.sw, 4)
        if len(head) < 4 or struct.unpack("<I", head)[0] != padsw.MAGIC:
            return None
        d = _pread(self.sw, 4, padsw.OFF_PAUSED)
        return bool(struct.unpack("<I", d)[0]) if len(d) == 4 else None

    def press(self):
        d = _pread(self.sw, 4, padsw.OFF_PAUSE_REQ)
        if len(d) == 4:
            _pwrite(self.sw, struct.pack("<I", (struct.unpack("<I", d)[0] + 1) & 0xFFFFFFFF), padsw.OFF_PAUSE_REQ)


class Watcher:
    def __init__(self, rig, say):
        self.rig, self.say = rig, say
        self.said = {}              # slug -> what was last told of it
        self.paused = None
        self.want = None            # True / False: frozen or going, until the game is
        self.pressed = -9.0
        self.froze = set()          # the modes held in a game that is frozen
        self.armed = ""             # the mode that was told to stop at its next block
        self.mine = False           # the pause is this watcher's

    def ask(self, line):
        words = line.split()
        if not words:
            return
        slug = words[1] if len(words) > 1 else ""
        if words[0] == "step" and slug in self.rig.paths:
            self._let_go(slug)
            self.armed = slug
            self.want = False
        elif words[0] in ("pause", "resume"):
            pause = words[0] == "pause"
            if not (pause and (self.froze or self.want)):        # stopped at a block already: it stays there
                self._let_go()
            self.want = pause

    def _let_go(self, step=""):
        for slug in self.rig.paths:
            self.rig.control(slug, 1 if slug == step else 0)
        self.froze.clear()
        self.armed = ""

    def _drive(self, now):
        if self.want is None or self.paused is None:
            return
        if self.paused == self.want:
            self.mine = self.want
            self.want = None
            self.pressed = -9.0
        elif now - self.pressed > PRESS_S:
            self.pressed = now
            self.rig.press()

    def poll(self, now):
        paused = self.rig.paused()
        if paused is not None and paused != self.paused:
            self.paused = paused
            self.say({"paused": paused})
        self._drive(now)
        paths = self.rig.files(now)
        for slug in [s for s in self.said if s not in paths]:
            del self.said[slug]
            self.froze.discard(slug)
            self.say({"gone": slug})
        for slug in paths:
            got = self.rig.read(slug)
            if got is None:
                continue
            if got["held"] is not None and self.want is not False:
                if self.paused:
                    self.froze.add(slug)
                elif slug in self.froze:         # the game window's own Pause key let the game go on
                    self.rig.control(slug, 0)
                    self.froze.discard(slug)
                    got["held"] = None
                elif self.want is None:
                    self.armed = ""
                    self.want = True
                    self._drive(now)
            self._tell(slug, got)

    def _tell(self, slug, got):
        was = self.said.get(slug)
        if was and any(a < b for a, b in zip(got["hits"], was["hits"])):     # the game booted again
            self.say({"gone": slug})
            was = None
        out = {}
        ran = {str(i): h for i, h in enumerate(got["hits"]) if h != (was["hits"][i] if was else 0)}
        if ran:
            out["hits"] = ran
        for key in ("vars", "on", "secs", "player", "held"):
            if was is None or got[key] != was[key]:
                out[key] = got[key]
        secs = [-1 if ms < 0 else (ms + 999) // 1000 for ms in got["timers"]]      # a second at a time
        if was is None or secs != was["shown"]:
            out["timers"] = got["timers"]
        got["shown"] = secs
        self.said[slug] = got
        if out:
            out["mode"] = slug
            self.say(out)

    def wait_s(self):
        return FAST_S if self.want is not None or self.armed else POLL_S

    def _until_so(self):
        """Waits until the game is as wanted."""
        t0 = time.monotonic()
        while self.want is not None and time.monotonic() - t0 < 4:
            p = self.rig.paused()
            self.paused = self.paused if p is None else p
            self._drive(time.monotonic())
            time.sleep(0.01)

    def leave(self):
        self._let_go()
        self._until_so()                         # a press on its way is seen through, or it would land afterwards
        if self.paused and self.mine:
            self.want = False
            self._until_so()


def main():
    def say(d):
        sys.stdout.write(json.dumps(d, separators=(",", ":")) + "\n")
        sys.stdout.flush()

    w = Watcher(Rig(os.path.dirname(padsw.PATH), padsw.PATH), say)
    buf = b""
    try:
        while True:
            w.poll(time.monotonic())
            if select.select([0], [], [], w.wait_s())[0]:
                got = os.read(0, 4096)
                if not got:
                    break
                buf += got
                *lines, buf = buf.split(b"\n")
                for line in lines:
                    w.ask(line.decode("utf-8", "replace"))
    except (BrokenPipeError, KeyboardInterrupt):
        pass
    finally:
        w.leave()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        os._exit(0)
