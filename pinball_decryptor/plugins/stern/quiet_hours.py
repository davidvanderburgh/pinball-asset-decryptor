"""Quiet hours on a Stern Spike 2 (PAD-2339) or Spike 3 (PAD-2415) card: the QUIET HOURS row and the mode runtime's
``quiet.cfg``.

:mod:`pinball_decryptor.core.quiet_hours` holds the times and the volume. The runtime (pad_mode_runtime.c "quiet
hours") reads the machine's local time through the game's own function and, inside the hours with the row On:

* caps the speakers and the cabinet at the night volume (the headphones are left alone), and
* answers 0, "off", when the game reads the settings that fire the knocker and the shaker. The stored settings are
  never written, so everything is as it was when the hours end.

Spike 2 sets its volume through alsa-lib, which the runtime catches by name. A Spike 3 game sets its amplifier itself,
so :func:`facts_wide` finds that function too, and the places that read the knocker and shaker settings to fire them:
the KNOCKER settings page reads its setting the same way and must go on showing what is stored.
"""
import struct
from collections import namedtuple

from ...core import quiet_hours as Q

KEY = "quiet_hours"
MENU_NAMES = ("Off", "On")
MENU_VALUES = len(MENU_NAMES)
#: menu_settings counts a default from 1: 1 is Off
MENU_DEFAULT = 1
#: the help line on the machine (63 characters at most)
MENU_HELP = "Plays quietly at night, with the knocker and shaker off."
#: beside the mode runtime on the card (/usr/local/padmode), read by the runtime
CFG_NAME = "quiet.cfg"
#: the Service menu tab's words for the row
WHERE = ("Turns the machine down between the two times you pick here, with the knocker and shaker off. Off by default: "
         "the operator turns it on in the menu. It goes by the machine's own clock, and headphones stay as they are.")

#: the settings that fire something: (name, the only value to silence or None for any)
#: Q24 is a coil the operator may give a knocker (2) or another accessory such as a coin meter (1, which must go on)
OFF_SETTINGS = (("AD_KNOCKER_VOLUME", None), ("AD_Q24_OPTION", 2), ("AD_SHAKER_MOTOR", None),
                ("AD_DRAGON_BOT_SHAKER", None), ("AD_REEL_SHAKER_MOTOR", None))
#: the runtime's room for them
OFF_MAX = 6

#: the start of the game's "local time now" function, the same in every Spike 2 game (branch targets, literals and
#: immediates masked out): (word, mask)
_CLOCK = ((0xe92d4070, 0xffffffff), (0xe1a04000, 0xffffffff), (0xe24dd008, 0xffffffff), (0xe3a00000, 0xffffffff),
          (0xe1a06001, 0xffffffff), (0xeb000000, 0xff000000), (0xe2505000, 0xffffffff), (0x0a000000, 0xff000000),
          (0xe1a00004, 0xffffffff), (0xeb000000, 0xff000000), (0xe1d430b0, 0xffffffff), (0xe3560000, 0xffffffff),
          (0xe2833e7d, 0xffffffff), (0xe1c430b0, 0xffffffff), (0x0a000000, 0xff000000), (0xe1a00005, 0xffffffff),
          (0xe28dd008, 0xffffffff), (0xe8bd8070, 0xffffffff), (0xe59f3000, 0xfffff000), (0xe8b30003, 0xffffffff))


_X = 0xffffffff
#: Spike 3: the body of the game's "local time now" after its localtime call (the C library's fields put in the game's
#: own), the same in every program read. The function starts _CLOCK64_IN bytes before it, with _CLOCK64_THIRD (its
#: stack frame) as the third word
_CLOCK64 = tuple((w, _X) for w in (
    0xb9401802, 0x79402801, 0x11000442, 0x39000a62, 0x111db021, 0xb9401002, 0x11000442, 0x39000e62, 0xb9400c02,
    0x39001262, 0xb9400802, 0x39001662, 0xb9400402, 0x39001a62, 0xb9400000, 0x79000261, 0x39001e60))
_CLOCK64_IN = 0xe8
_CLOCK64_THIRD = 0xd10143ff
#: Spike 3: the whole of the amplifier's "set channel to dB" (branch targets, the table's address and offset masked out)
_AMP64 = ((0x12001c00, _X), (0x71000c1f, _X), (0x54000008, 0xff00001f), (0x52b859e1, _X), (0x1e270021, _X),
          (0x1e212010, _X), (0x5400000c, 0xff00001f), (0x1e204020, _X), (0x90000001, 0x9f00001f),
          (0x91000021, 0xffc003ff), (0x8b200821, _X), (0xbd000020, 0xffc003ff), (0x14000000, 0xfc000000))
#: how far before the Q24 OPTION read the knocker's own reads are, where the game fires it: Spike 3's two sit within
#: this, Spike 2's one is exactly one of these in every program read (the first on Metallica)
_FIRES_WITHIN = range(4, 0x404, 4)
_FIRES_SPIKE2 = (0x2a8, 0x2e4)
#: the runtime's room for the places that read them
READERS_MAX = 16

#: what :func:`facts_wide` finds in a Spike 3 program (addresses as the file has them): the local time function, the
#: amplifier's set, the dB it keeps for each channel, :func:`off_settings`, and ``[(setting id, return address)]``
Wide = namedtuple("Wide", "clock amp levels off readers")


def find_clock(elf):
    """The address of the game's local time function in 32-bit program *elf*, 0 when it is not there exactly once."""
    if elf[:4] != b"\x7fELF" or elf[4] != 1:
        return 0
    head = struct.pack("<5I", *(w for w, _m in _CLOCK[:5]))
    phoff, phsize, phnum = struct.unpack_from("<I", elf, 28)[0], *struct.unpack_from("<2H", elf, 42)
    hits = []
    for i in range(phnum):
        kind, off, va, _pa, size, _mem, flags = struct.unpack_from("<7I", elf, phoff + i * phsize)
        if kind != 1 or not flags & 1:
            continue
        at = elf.find(head, off, off + size)
        while at >= 0:
            if (at - off) % 4 == 0 and at + 4 * len(_CLOCK) <= off + size:
                words = struct.unpack_from("<%dI" % len(_CLOCK), elf, at)
                if all(w & m == want for w, (want, m) in zip(words, _CLOCK)):
                    hits.append(va + at - off)
            at = elf.find(head, at + 1, off + size)
    return hits[0] if len(hits) == 1 else 0


def off_settings(table):
    """``[(setting id, the only value to silence or None)]`` of the game whose settings are *table*
    (:class:`.adjustments.AdjustmentTable`): the ones it has, that can be 0."""
    out = []
    for name, value in OFF_SETTINGS:
        at = table.by_name.get(name)
        if at is not None and table.entry(at)["min"] == 0:
            out.append((at, value))
    return out[:OFF_MAX]


def facts(elf):
    """``(clock address, off_settings, knocker_readers)`` of Spike 2 game program *elf*; ValueError when quiet hours
    cannot run on it."""
    from .adjustments import AdjustmentTable
    clock = find_clock(elf)
    if not clock:
        raise ValueError("the machine's clock was not found in this game's program")
    table = AdjustmentTable(elf)
    return clock, off_settings(table), knocker_readers(elf, table)


def _code64(elf):
    """``[(address, its words)]`` of the 64-bit program *elf*'s code, numpy arrays."""
    import numpy as np
    if elf[:4] != b"\x7fELF" or elf[4] != 2:
        raise ValueError("this is not a Spike 3 (64-bit) game program")
    phoff = struct.unpack_from("<Q", elf, 32)[0]
    phsize, phnum = struct.unpack_from("<2H", elf, 54)
    out = []
    for i in range(phnum):
        kind, flags, off, va, _pa, size = struct.unpack_from("<2I4Q", elf, phoff + i * phsize)
        if kind == 1 and flags & 1:
            size = min(size, len(elf) - off)
            out.append((va, np.frombuffer(elf, "<u4", size // 4, off)))
    return out


def _find64(code, pattern):
    """The addresses in *code* (:func:`_code64`) where the ``(word, mask)`` *pattern* is."""
    import numpy as np
    exact = [k for k, (_w, m) in enumerate(pattern) if m == _X]
    out = []
    for va, words in code:
        room = len(words) - len(pattern) + 1
        if room <= 0:
            continue
        at = np.nonzero(words[exact[0]:exact[0] + room] == pattern[exact[0]][0])[0]
        for k, (want, mask) in enumerate(pattern):
            at = at[words[at + k] & mask == want]
        out += [va + 4 * int(i) for i in at]
    return out


def _word64(code, at):
    for va, words in code:
        if va <= at < va + 4 * len(words):
            return int(words[(at - va) // 4])
    return 0


def _clock64(code):
    hits = _find64(code, _CLOCK64)
    at = hits[0] - _CLOCK64_IN if len(hits) == 1 else 0
    return at if at and _word64(code, at + 8) == _CLOCK64_THIRD else 0


def _amp64(code):
    """``(the amplifier's set, the dB it keeps for its channels)``, (0, 0) when it is not there exactly once."""
    hits = _find64(code, _AMP64)
    if len(hits) != 1:
        return 0, 0
    page, low, store = (_word64(code, hits[0] + 4 * k) for k in (8, 9, 11))
    pages = (page >> 5 & 0x7ffff) << 2 | page >> 29 & 3
    if pages >> 20:
        pages -= 1 << 21
    table = ((hits[0] + 32) & ~0xfff) + (pages << 12) + (low >> 10 & 0xfff) + ((store >> 10 & 0xfff) << 2)
    return hits[0], table


def _asks64(code, ids):
    """``{function called: {setting id: [return address, ...]}}`` of every call made with one of *ids*, a plain number
    in w0."""
    import numpy as np
    out = {}
    for i in ids:
        move = 0x52800000 | i << 5                      # mov w0, #i
        for va, words in code:
            for at in np.nonzero(words == move)[0]:
                for k in range(int(at) + 1, min(int(at) + 13, len(words))):
                    w = int(words[k])
                    if w >> 26 == 0x25:                 # bl
                        to = (w & 0x3ffffff) - ((w & 0x2000000) << 1)
                        pc = va + 4 * k
                        out.setdefault(pc + 4 * to, {}).setdefault(i, []).append(pc + 4)
                        break
                    if w >> 26 == 5 or w == 0xd65f03c0 or w & 0xff80001f == 0x52800000:   # b, ret, w0 set again
                        break
    return out


def _asks32(elf, ids):
    """:func:`_asks64` for a 32-bit program: ``mov`` or ``movw r0, #id``, then the ``bl``."""
    import numpy as np
    code = []
    if elf[:4] != b"\x7fELF" or elf[4] != 1:
        return {}
    phoff = struct.unpack_from("<I", elf, 28)[0]
    phsize, phnum = struct.unpack_from("<2H", elf, 42)
    for i in range(phnum):
        kind, off, va, _pa, size, _mem, flags = struct.unpack_from("<7I", elf, phoff + i * phsize)
        if kind == 1 and flags & 1:
            code.append((va, np.frombuffer(elf, "<u4", min(size, len(elf) - off) // 4, off)))
    out = {}
    for i in ids:
        moves = {0xe3000000 | (i & 0xf000) << 4 | i & 0xfff}            # movw
        for rot in range(0, 32, 2):                                    # mov: 8 bits turned right by rot
            low = (i << rot | i >> (32 - rot)) & _X if rot else i
            if low < 256:
                moves.add(0xe3a00000 | rot << 7 | low)
        for va, words in code:
            for at in np.nonzero(np.isin(words, list(moves)))[0]:
                for k in range(int(at) + 1, min(int(at) + 13, len(words))):
                    w = int(words[k])
                    if w >> 24 == 0xeb:                 # bl
                        pc = va + 4 * k
                        to = pc + 8 + 4 * ((w & 0xffffff) - ((w & 0x800000) << 1))
                        out.setdefault(to, {}).setdefault(i, []).append(pc + 4)
                        break
                    if w >> 24 == 0xea or w in moves:
                        break
    return out


def _knocker_fires(asks, knocker, q24, apart):
    """The return addresses among one function's *asks* where the KNOCKER setting is read to fire it: *apart* bytes
    before a Q24 OPTION one. The KNOCKER settings page reads it the same way elsewhere, and is left out."""
    return [a for a in asks.get(knocker, ()) if any(q - a in apart for q in asks.get(q24, ()))]


def knocker_readers(elf, table):
    """``[(setting id, return address)]`` of the knocker's firing reads in a Spike 2 program, [] when they are not found
    in exactly one way (the runtime then answers every read made with a plain number, the settings page's too)."""
    knocker, q24 = table.by_name.get("AD_KNOCKER_VOLUME"), table.by_name.get("AD_Q24_OPTION")
    if knocker is None or q24 is None:
        return []
    found = [_knocker_fires(a, knocker, q24, _FIRES_SPIKE2) for a in _asks32(bytes(elf), (knocker, q24)).values()]
    found = [f for f in found if f]
    return [(knocker, a) for a in found[0]] if len(found) == 1 and len(found[0]) <= READERS_MAX else []


def _readers64(code, table, off):
    """``[(setting id, return address)]``: where a Spike 3 game reads the settings *off* to fire something
    (:func:`_knocker_fires`). ValueError when one of them has no such place."""
    ids = [i for i, _v in off]
    knocker, q24 = table.by_name.get("AD_KNOCKER_VOLUME"), table.by_name.get("AD_Q24_OPTION")
    if knocker not in ids or q24 not in ids:
        raise ValueError("the game has no knocker setting")
    found = []
    for asks in _asks64(code, ids).values():
        fires = _knocker_fires(asks, knocker, q24, _FIRES_WITHIN)
        if fires and all(asks.get(i) for i in ids):
            found.append([(i, a) for i in ids for a in (fires if i == knocker else asks[i])])
    if len(found) != 1 or len(found[0]) > READERS_MAX:
        raise ValueError("the code that fires the knocker and shaker was not found in this game's program")
    return found[0]


def facts_wide(elf):
    """:class:`Wide` of the Spike 3 game program *elf*; ValueError when quiet hours cannot run on it."""
    from .adjustments import AdjustmentTable
    elf = bytes(elf)
    code = _code64(elf)
    clock = _clock64(code)
    if not clock:
        raise ValueError("the machine's clock was not found in this game's program")
    amp, levels = _amp64(code)
    if not amp:
        raise ValueError("the machine's volume was not found in this game's program")
    table = AdjustmentTable(elf, wide_ok=True)
    off = off_settings(table)
    return Wide(clock, amp, levels, off, _readers64(code, table, off))


def percent(level):
    """The mixer's percent the game itself sets for volume *level* (0 to 63)."""
    return int(100 * (max(0, min(Q.VOLUME_MAX, int(level))) / Q.VOLUME_MAX) ** 0.2)


def cfg_text(live, spec, clock, off, readers=()):
    """``quiet.cfg``: the row's value word *live* (the game's address of the value, or the runtime's shared word on
    the MORE SETTINGS rows), the hours and volume of *spec* (:func:`core.quiet_hours.clean`), and :func:`facts`."""
    lines = ["row\t0x%08x" % (int(live) & 0xffffffff), "start %d" % Q.minutes(spec["start"]),
             "end %d" % Q.minutes(spec["end"]), "percent %d" % percent(spec["volume"]), "clock 0x%x" % clock]
    lines += ["off %d" % at if value is None else "off %d %d" % (at, value) for at, value in off]
    lines += ["reader %d 0x%x" % r for r in readers]
    return "\n".join(lines) + "\n"


def cfg_text_wide(live, spec, wide):
    """``quiet.cfg`` for a Spike 3 card, from :func:`facts_wide`: the night volume as the machine's own level (the
    runtime turns it into dB as the game does), the amplifier, and the places whose reads are answered."""
    lines = ["row\t0x%x" % int(live), "start %d" % Q.minutes(spec["start"]), "end %d" % Q.minutes(spec["end"]),
             "level %d" % max(0, min(Q.VOLUME_MAX, int(spec["volume"]))), "clock 0x%x" % wide.clock,
             "amp 0x%x" % wide.amp, "levels 0x%x" % wide.levels]
    lines += ["off %d" % at if value is None else "off %d %d" % (at, value) for at, value in wide.off]
    lines += ["reader %d 0x%x" % r for r in wide.readers]
    return "\n".join(lines) + "\n"
