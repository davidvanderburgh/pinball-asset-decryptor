"""Quiet hours on a Stern Spike 2 card (PAD-2339): the QUIET HOURS row and the mode runtime's ``quiet.cfg``.

:mod:`pinball_decryptor.core.quiet_hours` holds the times and the volume. The runtime (pad_mode_runtime.c "quiet
hours") reads the machine's local time through the game's own function and, inside the hours with the row On:

* caps the speakers and the cabinet at the night volume (the headphones are left alone), and
* answers 0, "off", when the game reads the settings that fire the knocker and the shaker. The stored settings are
  never written, so everything is as it was when the hours end.
"""
import struct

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


def find_clock(elf):
    """The address of the game's local time function in program *elf*, 0 when it is not there exactly once."""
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
    """``(clock address, off_settings)`` of game program *elf*; ValueError when quiet hours cannot run on it."""
    from .adjustments import AdjustmentTable
    clock = find_clock(elf)
    if not clock:
        raise ValueError("the machine's clock was not found in this game's program")
    return clock, off_settings(AdjustmentTable(elf))


def percent(level):
    """The mixer's percent the game itself sets for volume *level* (0 to 63)."""
    return int(100 * (max(0, min(Q.VOLUME_MAX, int(level))) / Q.VOLUME_MAX) ** 0.2)


def cfg_text(live, spec, clock, off):
    """``quiet.cfg``: the row's value word *live* (the game's address of the value, or the runtime's shared word on
    the MORE SETTINGS rows), the hours and volume of *spec* (:func:`core.quiet_hours.clean`), and :func:`facts`."""
    lines = ["row\t0x%08x" % (int(live) & 0xffffffff), "start %d" % Q.minutes(spec["start"]),
             "end %d" % Q.minutes(spec["end"]), "percent %d" % percent(spec["volume"]), "clock 0x%x" % clock]
    lines += ["off %d" % at if value is None else "off %d %d" % (at, value) for at, value in off]
    return "\n".join(lines) + "\n"
