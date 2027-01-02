"""A Spooky game's lights, for a video of a replay (PAD-2469).

tools/spike2_emu/clipcap.py loads this (--lamps .../spkcliplamps) and asks for every light's colour each tick. Nothing
says where a Spooky game's lights sit on its playfield, so the video shows the ones the game lights in rows.

SPK_LAMPS_RIG is the rig's folder; SPK_LAMPS_PROC=1 for Rick and Morty and Alice Cooper, whose P-ROC board is asked."""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RADIUS, GLOW = 5.5, 11.0
SLOTS, HEAD = 1024, 16                  # vpxhw.state: its head, the switches, then r g b a light (spkwarden.py)
DARK = (0, 0, 0, 0, 0)


def light(r, g, b):
    """The light as the composer draws it: its colour at full strength, and how strong it is."""
    top = max(r, g, b)
    if top <= 2:
        return DARK
    return (r * 255 // top, g * 255 // top, b * 255 // top, (top / 255.0) ** 0.6, RADIUS)


class Warden:
    def __init__(self, rig):
        self.path, self.last, self.was = os.path.join(rig, "vpxhw.state"), b"", None
        self.names = ["LED %d" % i for i in range(SLOTS)]

    def tick(self, _speed=1.0):
        try:
            with open(self.path, "rb") as f:
                raw = f.read()
        except OSError:
            return self.was
        rgb = raw[HEAD + SLOTS:HEAD + SLOTS * 4]
        if len(rgb) == SLOTS * 3 and rgb != self.last:
            self.last = rgb
            self.was = [light(*c) if any(c) else DARK for c in struct.iter_unpack("3B", rgb)]
        return self.was


class Proc:
    def __init__(self, rig, slot):
        sys.path.insert(0, os.path.join(HERE, "proc"))
        import sppctl
        self.rig = sppctl.Adapter(sppctl.Board(slot), rig)
        self.names, self.was = sorted(self.rig.lights()), None

    def tick(self, _speed=1.0):
        try:
            now = self.rig.lights()
        except (OSError, ValueError):
            return self.was
        self.was = [light(*now.get(n, (0, 0, 0))) for n in self.names]
        return self.was


class Lamps:
    def __init__(self, board):
        self.board = board

    def layout(self):
        if not self.board.names:
            return None
        return {"base": [0, 0], "art": None, "names": self.board.names, "lamps": [], "radius": RADIUS, "glow": GLOW}

    def tick(self, _speed=1.0):
        return self.board.tick()


def open_lamps():
    rig = os.environ["SPK_LAMPS_RIG"]
    return Lamps(Proc(rig, os.environ.get("PAD_SLOT", "")) if os.environ.get("SPK_LAMPS_PROC") else Warden(rig))
