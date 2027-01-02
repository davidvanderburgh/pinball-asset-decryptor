"""The switch names a Stern SAM game carries, read from its code update (PAD-2512).

Every SAM ROM holds the table its own switch test shows: 0x18-byte rows, one per
switch, each starting with a pointer to the English name (four more languages
follow).  Pointers count from 0x4000000, and the names are plain ASCII ending in a
zero.  Read in all 24 ROMs looked at, 64 switches in each.

The numbers matter for playing, not only for show: a game refuses Start while its
trough looks short of a ball, and the trough isn't the same on every machine
(most have 18-21, The Rolling Stones 17-21, Mustang 17-22 with its lane on 47).
"""

import re
import struct
from dataclasses import dataclass, field

BASE = 0x4000000
ROW = 0x18
SWITCHES = 64
#: the Start button is switch 16 on every SAM machine, which numbers the rows:
#: some ROMs have a few unrelated rows before the first switch
START = 16

#: Stern's usual places, for a file whose table can't be read
USUAL_TROUGH = (21, 20, 19, 18)
USUAL_LANE = 23


@dataclass(frozen=True)
class BallPath:
    """The coils that move a ball, and the switches beside the trough's on a Data East
    machine.  0 is "has none".  The two first are the same on every SAM game (the coil names
    in 24 of 24 ROMs) and on every Whitestar one (14 of 14)."""
    kicker: int = 1                                #: coil: a ball goes from the trough to the shooter lane
    launch: int = 2                                #: coil: the auto launcher
    lock_out: int = 0                              #: coil: a ball rolls from the trough to *release*
    release: int = 0                               #: switch: where that ball waits for the kicker
    outhole: int = 0                               #: switch: where a drained ball lands
    outhole_kick: int = 0                          #: coil: it goes from there into the trough
    game_on: int = 0                               #: coil: the flippers' relay, on when a game begins


@dataclass
class SwitchMap:
    names: dict = field(default_factory=dict)      #: number -> the game's name for it
    trough: tuple = USUAL_TROUGH                   #: trough switches, the one by the kicker first
    lane: int = USUAL_LANE
    read: bool = False                             #: the names came from the game itself
    path: BallPath = BallPath()


def _text(data, ptr):
    at = ptr - BASE
    if not 0 < at < len(data):
        return None
    end = data.find(b"\0", at, at + 40)
    if end < 0:
        return None
    raw = data[at:end]
    return raw.decode("ascii") if all(32 <= c < 127 for c in raw) else None


def _row(data, at):
    if at < 0 or at + 4 > len(data):
        return None
    return _text(data, struct.unpack_from("<I", data, at)[0])


def _tables(data):
    """Each run of rows around a pointer to ``TROUGH JAM``."""
    for m in re.finditer(rb"(?<=\0)TROUGH JAM\0", data):
        want = struct.pack("<I", m.start() + BASE)
        at = data.find(want)
        while at >= 0:
            if at % 4 == 0:
                lo = at
                while _row(data, lo - ROW) is not None:
                    lo -= ROW
                rows, x = [], lo
                while True:
                    name = _row(data, x)
                    if name is None:
                        break
                    rows.append(name)
                    x += ROW
                yield rows
            at = data.find(want, at + 1)


def read(data):
    """The :class:`SwitchMap` of a game's code (its bytes)."""
    for rows in _tables(data):
        if "START BUTTON" not in rows:
            continue                                # the coil or lamp names
        first = rows.index("START BUTTON") - START  # the row of "switch 0"
        names = {n: " ".join(rows[first + n].split())
                 for n in range(1, SWITCHES + 1)
                 if 0 <= first + n < len(rows) and rows[first + n].strip()}
        trough = {}
        lane = None
        for n, name in names.items():
            m = re.match(r"TROUGH #\s*(\d+)", name)
            if m:
                trough[int(m.group(1))] = n
            elif name == "SHOOTER LANE":
                lane = n
        if not trough or lane is None:
            return SwitchMap(names=names, read=True)
        return SwitchMap(names, tuple(trough[k] for k in sorted(trough)), lane, True)
    return SwitchMap()
