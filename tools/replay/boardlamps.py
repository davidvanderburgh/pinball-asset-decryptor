"""A game's lights, for a video of a recorded game (PAD-2376).

../spike2_emu/clipcap.py loads this (--lamps .../replay/boardlamps) and asks for every light's colour each tick. The
video shows the ones the game lights in rows, as for a Spooky game (../spooky_emu/spkcliplamps.py).

RR_LAMPS says where the rig keeps them: a file of {name: [r, g, b]} (American Pinball's lights.json), or the board's
control socket, whose `leds` answers {name: "rrggbb"} (Barrels of Fun, Pinball Brothers)."""
import json
import os
import socket
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "spooky_emu"))
import spkcliplamps as SP  # noqa: E402


def colour(v):
    """[r, g, b] or "rrggbb" -> (r, g, b)."""
    if isinstance(v, str):
        return tuple(bytes.fromhex(v))
    return tuple(int(c) for c in v[:3])


def order(name):
    """Numbers in a name count as numbers: 1:9 before 1:10."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p) for p in name.replace(":", " ").split()]


class Board:
    def __init__(self, where):
        self.where, self.sock, self.buf, self.was = where, None, b"", None
        self.names = sorted(self.read() or {}, key=order)

    def ask(self):
        if self.sock is None:
            self.sock, self.buf = socket.socket(socket.AF_UNIX), b""
            self.sock.settimeout(2)
            self.sock.connect(self.where)
        self.sock.sendall(b"leds\n")
        while b"\n" not in self.buf:
            got = self.sock.recv(65536)
            if not got:
                raise OSError("the rig closed the connection")
            self.buf += got
        line, _, self.buf = self.buf.partition(b"\n")
        return line

    def read(self):
        try:
            if self.where.endswith(".sock"):
                raw = self.ask()
            else:
                with open(self.where, "rb") as f:
                    raw = f.read()
            return {k: colour(v) for k, v in json.loads(raw).items()}
        except (OSError, ValueError, TypeError, AttributeError):
            self.sock = None
            return None

    def tick(self, _speed=1.0):
        now = self.read()
        if now is not None:
            self.was = [SP.light(*now.get(n, (0, 0, 0))) for n in self.names]
        return self.was


class Lamps(SP.Lamps):
    def relist(self):
        """layout() again, as the part to record starts: a board names a light once the game has set it."""
        self.board.names = sorted(self.board.read() or {}, key=order)
        return self.layout()


def open_lamps():
    return Lamps(Board(os.environ["RR_LAMPS"]))
