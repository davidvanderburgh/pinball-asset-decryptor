"""The settings house rules switch on a Pinball Brothers machine (PAD-2815): its part of :mod:`...core.house_rules`.

Alien, ABBA and Queen (FreeWPC) keep everything in one 128 KB file, ``nvram/<game>.nvr``: a directory of 32-byte entries
(block number, where it goes in memory, its length, its checksum: the 8-bit sum of its bytes), and block n at n * 4096.  The
operator settings are block 1, as the program has them in memory, so where each one is comes from the machine's own program
(:mod:`.settings`).  The volume is block 4, one byte.

A wrong checksum makes the game put EVERY setting back to the factory's: an odd file is never written."""
import struct

from ...core import live_settings as L
from ...core.maker_machines import PB_GAMEDIR
from . import settings as S

KEYS = {"balls": ("BALLS/GAME",), "extra_balls": ("MAX. EXTRA BALLS",), "ball_save": ("BALL SAVER", "BALL SAVE TIME"),
        "tilt_warnings": ("TILT CLOSURES",), "free_play": ("FREE PLAY",), "competition": ("TOURNAMENT MODE",)}
SIZE, BLOCK, ENTRY = 0x20000, 0x1000, 32
SETTINGS, VOLUME = 1, 4
#: the programs read so far, by their sha1: 9 MB that doesn't change is fetched once
_known = {}


def layout(program):
    """``({setting: (place in block 1, smallest, largest)}, the top volume)`` of a ``pinprog``."""
    elf = S._Elf(program)
    rows = {}
    for table in S._tables(elf):
        for name, _dflt, low, high, _step, _render, off in table:
            rows.setdefault(name, (struct.unpack_from("<Q", program, off + 8)[0], low, high))
    start = rows["BALLS/GAME"][0]
    at = {setting: next((rows[n] for n in names if n in rows), None) for setting, names in KEYS.items()}
    # the volume has no row: it goes as high as the row that says how low a player can turn it
    top = rows["MINIMUM VOLUME"][2] if "MINIMUM VOLUME" in rows else 0
    return {s: (r[0] - start, r[1], r[2]) for s, r in at.items() if r and 0 <= r[0] - start < BLOCK}, top


def _block(raw, number):
    """``(entry, start, length)`` of a block, its checksum right."""
    for entry in range(0, BLOCK, ENTRY):
        ident, _ver, _where, size = struct.unpack_from("<IIQQ", raw, entry)
        if ident == number and size:
            start = number * BLOCK
            if size > BLOCK or sum(raw[start:start + size]) & 255 != raw[entry + 24]:
                break
            return entry, start, size
    raise ValueError("their checksum is wrong")


class PbRules(L.FileRules):
    def __init__(self, machine, game, files, found):
        self.at, self.top = found
        super().__init__(machine, game, files)

    def read(self, data):
        raw = data[self.files.paths[0]]
        if len(raw) != SIZE:
            raise ValueError("the file has another size")
        _entry, start, size = _block(raw, SETTINGS)
        knobs = {}
        for setting, (place, low, high) in self.at.items():
            if place >= size:
                raise ValueError("a setting is past their end")
            steps = L.numbers(low, high)
            if setting == "tilt_warnings":          # the menu counts the swing that tilts, too
                steps = [(own - 1, own, str(own - 1)) for _shared, own, _word in steps]
            elif setting in ("free_play", "competition"):
                steps = L.flag(0, 1)
            knobs[setting] = L.Knob(steps, raw[start + place])
        if self.top:
            _entry, start, _size = _block(raw, VOLUME)
            # Alien's goes in twos
            knobs["volume"] = L.Knob(L.volumes(0, self.top, 2 if self.top > 100 else 1), raw[start])
        return knobs

    def edit(self, data, setting, own):
        path, = data
        raw = bytearray(data[path])
        entry, start, size = _block(raw, VOLUME if setting == "volume" else SETTINGS)
        raw[start + (0 if setting == "volume" else self.at[setting][0])] = own
        raw[entry + 24] = sum(raw[start:start + size]) & 255
        return {path: bytes(raw)}


def Rules(machine, game):
    from ...core.machine_care import _sh
    found = _sh(machine, PB_GAMEDIR + '; sha1sum "$G/pinprog" 2>/dev/null; true', 30).split()
    if not found:
        raise L.error(L.UNREAD % "its game program is not where PAD knows it")
    if found[0] not in _known:
        try:
            _known[found[0]] = layout(next(iter(L.LiveFiles(machine, PB_GAMEDIR + '; echo "$G/pinprog"').data.values())))
        except (ValueError, KeyError, IndexError, StopIteration, struct.error):
            raise L.error(L.UNREAD % "PAD doesn't know this version of the game") from None
    files = L.LiveFiles(machine, PB_GAMEDIR + '; ls -t "$G"/nvram/*.nvr | head -n 1')
    return PbRules(machine, game, files, _known[found[0]])
