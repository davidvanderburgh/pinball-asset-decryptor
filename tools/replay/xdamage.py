#!/usr/bin/env python3
"""xdamage.py - how many pictures a game draws on its X display (PAD-2803): what a video made faster than the game was
played is judged by (../spike2_emu/clipcap.py DrawnPace).

    xdamage.py DISPLAY SECONDS [NETNS_PID]      pictures a second, for a look by hand

The X server tells it (the DAMAGE extension), so nothing is read back and the game does not notice. Spoken straight over
the display's socket: the rigs have no library for it. What is drawn before the server was told that the last was seen
counts as one picture.
"""
import ctypes
import os
import re
import select
import socket
import struct
import sys
import threading
import time

CLONE_NEWNET = 0x40000000


def number(display):
    """":3.0+1366,0" -> "3"."""
    return re.search(r":(\d+)", display).group(1)


def connect(n, netns=None):
    """The display's socket: the abstract one first, which belongs to a network namespace (*netns*: a process in it)."""
    got = []

    def go():
        try:
            if netns:
                with open("/proc/%s/ns/net" % netns) as f:
                    if ctypes.CDLL(None, use_errno=True).setns(f.fileno(), CLONE_NEWNET):
                        raise OSError(ctypes.get_errno(), "setns")
            for a in ("\0/tmp/.X11-unix/X%s" % n, "/tmp/.X11-unix/X%s" % n):
                s = socket.socket(socket.AF_UNIX)
                s.settimeout(5)
                try:
                    s.connect(a)
                    got.append(s)
                    return
                except OSError:
                    s.close()
        except OSError as e:
            got.append(e)
    t = threading.Thread(target=go)         # the namespace is the thread's own, and ends with it
    t.start()
    t.join()
    if got and isinstance(got[0], socket.socket):
        return got[0]
    raise got[0] if got else OSError("no display :%s" % n)


class Damage:
    """Counts a display's pictures from now on: ``n``."""

    def __init__(self, display, netns=None):
        self.n, self.buf, self.error = 0, b"", None
        s = self.s = connect(number(display), netns)
        s.sendall(struct.pack("<BxHHHHxx", 0x6C, 11, 0, 0, 0))
        head = self._take(8)
        body = self._take(struct.unpack_from("<H", head, 6)[0] * 4)
        if head[0] != 1:
            raise OSError("the display refused: %s" % body[:head[1]].decode("latin-1"))
        base, = struct.unpack_from("<I", body, 4)
        vendor, = struct.unpack_from("<H", body, 16)
        root, = struct.unpack_from("<I", body, 32 + (vendor + 3) // 4 * 4 + 8 * body[21])
        name = b"DAMAGE"
        s.sendall(struct.pack("<BxHHxx", 98, 4, len(name)) + name + b"\0\0")        # QueryExtension
        r = self._take(32)
        if r[0] != 1 or not r[8]:
            raise OSError("the display does not say when it is drawn on (no DAMAGE)")
        self.op, self.event, self.id = r[9], r[10], base + 1
        s.sendall(struct.pack("<BBHII", self.op, 0, 3, 1, 1))                       # QueryVersion 1.1
        self._take(32)
        s.sendall(struct.pack("<BBHIIBxxx", self.op, 1, 4, self.id, root, 3))       # Create, NonEmpty
        s.settimeout(None)
        threading.Thread(target=self._follow, daemon=True).start()

    def _take(self, n):
        b = b""
        while len(b) < n:
            got = self.s.recv(n - len(b))
            if not got:
                raise OSError("the display went away")
            b += got
        return b

    def events(self, data):
        """Whether *data*, more of what the server says, tells of a drawing."""
        self.buf += data
        hit = False
        while len(self.buf) >= 32:
            e, self.buf = self.buf[:32], self.buf[32:]
            if e[0] == 0:
                raise OSError("X error %d" % e[1])
            hit |= (e[0] & 127) == self.event
        return hit

    def _follow(self):
        try:
            while True:
                select.select([self.s], [], [])
                got = self.s.recv(65536)
                if not got:
                    raise OSError("the display went away")
                if self.events(got):
                    self.n += 1
                    self.s.sendall(struct.pack("<BBHIII", self.op, 3, 4, self.id, 0, 0))    # Subtract: seen, tell me of the next
        except OSError as e:
            self.error = e

    def count(self):
        """The pictures so far. OSError when the display cannot say any more."""
        if self.error:
            raise self.error
        return self.n


if __name__ == "__main__":
    d = Damage(sys.argv[1], int(sys.argv[3]) if len(sys.argv) > 3 else None)
    time.sleep(float(sys.argv[2]))
    print("%.1f pictures a second" % (d.count() / float(sys.argv[2])), flush=True)
    os._exit(0)
