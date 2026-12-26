"""What a Chicago Gaming boot is made of, for ``core/warm_start.py`` (PAD-2502).

The games read every sound at boot and keep it in memory as the very bytes the
card holds: a WAV's sample data on the WPC remakes, the unscrambled samples of
the ``usb.so`` bank on Cactus Canyon.  So a changed sound of the same length
can be written into the saved boot (``core/criu_swap.py``).  Everything else is
used up while booting - the two boot pictures, the ROMs, the program - and a
change to it is a boot.

The settings memory (32 KB, the board's FRAM) is the game's as it runs: the
WPC remakes keep a clock and the audits in it, so it moves by itself.
:func:`fram_changes` says what a difference in it means.

Standard library, and numpy for Cactus Canyon's bank (without it: a boot).
"""
import hashlib
import os
import struct
from typing import NamedTuple

from ...core.criu_swap import Refused
from ...core.warm_start import FROZEN, SWAP, File


class Swap(NamedTuple):
    old: bytes
    new: bytes
    name: str


#: Where the settings memory holds what a played game changes, by the game's
#: program.  The frozen game has plain copies of it, so the saved boot can be
#: given the new ones.  On the WPC remakes that is the ROM's own RAM from here up
#: (audits, scores, credits); below it are the adjustments, which a boot reads.
#: Cactus Canyon's program copies all of it as it is; its adjustments change only
#: in the service menu, and a visit there is a boot anyway (cgcwarm.py, settings).
SCORES = {"emumm": (0x16A0, 0x2000), "pin": (0, 0x2000)}
#: Two copies of the scores in one frozen game: the game's own runs a little
#: ahead of the one on the board.
SCORES_DRIFT = 16

#: Files in the game's folder that are the machine's settings, not the card's.
MACHINE_FILES = frozenset(("fram.bin", "samadj.bin", "host_clock_offset.bin", "pad_settings.cfg"))

_USB = ("ccdata", "usb.so")


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _sha1(data):
    return hashlib.sha1(data).hexdigest()


def is_bank(rel):
    return tuple(rel.replace("\\", "/").split("/")[-2:]) == _USB


def is_wav(rel):
    return rel.lower().endswith(".wav")


def wav_body(data):
    """``(offset, length)`` of a WAV's sample data, or None."""
    if data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    at = 12
    while at + 8 <= len(data):
        n = struct.unpack_from("<I", data, at + 4)[0]
        if data[at:at + 4] == b"data":
            return (at + 8, min(n, len(data) - at - 8))
        at += 8 + n + (n & 1)
    return None


def bank_bodies(dec):
    """``[(offset, length)]`` of the samples in an unscrambled ``usb.so``."""
    from . import cc_usb_audio as u
    out = set()
    for i in range(struct.unpack_from("<I", dec, 0)[0]):
        off = u._BASE + i * u._REC
        at = struct.unpack_from("<I", dec, off + 0x44)[0]
        n = struct.unpack_from("<I", dec, off + 0x4C)[0]
        if n and at + n <= len(dec):
            out.add((at, n))
    return sorted(out)


def sounds(path, rel):
    """``(data, [(offset, length)])``: a sound file as the running game holds
    it, and where its samples are.  None when it cannot be taken apart."""
    if is_bank(rel):
        try:
            from .cc_usb_audio import UsbAudioError, decode_usb_so
            dec = decode_usb_so(path)
        except (ImportError, UsbAudioError, struct.error):
            return None
        return dec, bank_bodies(dec)
    data = _read(path)
    body = wav_body(data)
    return (data, [body]) if body and body[1] else None


def _around(data, places):
    """A digest of everything in a sound file but its samples."""
    h, at = hashlib.sha1(repr(places).encode()), 0
    view = memoryview(data)
    for off, n in places:
        h.update(view[at:max(at, off)])
        at = max(at, off + n)
    h.update(view[at:])
    return h.hexdigest()


def what(rel):
    """The word for a file of the game's folder in "Booting: a ... changed"."""
    name = os.path.basename(rel).lower()
    if name in ("emumm", "pin"):
        return "game program"
    if name.endswith((".raw", ".bmp")) or "/art/" in "/" + rel:
        return "picture"
    if name.endswith(".rom") or "/rom/" in "/" + rel:
        return "game ROM"
    if is_wav(rel) or is_bank(rel):
        return "sound"
    if "pad_mods/" in rel:
        return "mode"
    return "game file"


def look(path, rel):
    """``(File, keys)`` of the file *rel* of the game's folder, at *path*: the
    core ``File``, and the :func:`key` of each sound in it."""
    size = os.path.getsize(path)
    if is_wav(rel) or is_bank(rel):
        got = sounds(path, rel)
        if got:
            return (File(SWAP, size, _around(*got), "sound", _sha1(_read(path))),
                    [key(b) for b in _cut(*got)])
    return File(FROZEN, size, _sha1(_read(path)), what(rel), None), []


def describe(path, rel):
    return look(path, rel)[0]


def _cut(data, places):
    return [data[at:at + n] for at, n in places]


def bodies(path, rel):
    """The samples of a sound file, one ``bytes`` a sound."""
    return _cut(*(sounds(path, rel) or (b"", [])))


def key(payload):
    return _sha1(payload)


def swaps(old, new, rel):
    """The :class:`Swap` of every sound that differs between two copies of a
    file :func:`describe` gave the same size and digest."""
    a, b = bodies(old, rel), bodies(new, rel)
    if len(a) != len(b) or not a:
        raise Refused("a changed sound could not be read")
    return [Swap(x, y, "%s@%d" % (rel, i))
            for i, (x, y) in enumerate(zip(a, b)) if x != y]


def fram_changes(prog, was, now):
    """What the settings memory *now* means for a boot saved when it was *was*:
    ``(reason, spans)``.  A *reason* is for a boot; *spans* are the ``(offset,
    length)`` to put into the saved game's own copy of the scores."""
    if len(was) != len(now):
        return "the game's settings could not be read", []
    lo, hi = SCORES.get(prog, (0, 0))
    diff = [i for i, (a, b) in enumerate(zip(was, now)) if a != b]
    if any(not lo <= i < hi for i in diff):
        return "a game setting changed", []
    return "", [(i, 1) for i in diff]


def offered(mfr):
    """Does *mfr*'s emulator start an edited game from a saved boot?"""
    return mfr.key == "cgc"  # parity: dispatch, each maker's adapter answers for its own emulator
