"""PAD-2533: what a grown Spike 1 game program was before its modes went in, kept at the end of the program itself.

``tools/padvm/s1grow.py`` adds the video mode and the custom modes to the game program as a segment of its own and turns
the game's calls into theirs. A program is grown once: there is one spare program header, and the custom modes are only
built for the maker's own program. So a card PAD had put modes on could not be written again with modes.

:func:`attach` adds a record after the last byte the machine loads: the size before, the words changed with what they
were, and the SHA-256 of the maker's program it all started from. :func:`undone` takes the modes out again. The Text
tab's edits are made in place and never touch those words, so they stay, also when made after the modes went in.
"""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from collections import namedtuple

MAGIC = b"PADUNDO1"
_TAIL = struct.Struct("<II8s")                          # bytes of the packed record, their CRC-32, MAGIC
_ALIGN = 4096
_MAX = 1 << 20

#: ``size``: the program's before; ``words``: ``[(file offset, grown word, word before)]``; ``stock``: a SHA-256
Record = namedtuple("Record", "size words stock")


def changed_words(before, grown):
    """``[(file offset, grown word, word before)]`` over the bytes *before* has (the last word padded with zeros)."""
    out, step = [], 1 << 12
    for at in range(0, len(before), step):
        a, b = before[at:at + step], grown[at:min(at + step, len(before))]
        if a == b:
            continue
        for i in range(0, len(a), 4):
            if a[i:i + 4] != b[i:i + 4]:
                out.append((at + i, b[i:i + 4], a[i:i + 4]))
    return out


def attach(path, before, stock=""):
    """Add the record to the grown program at *path*; *before* is the program it was grown from, *stock* the SHA-256 of
    the maker's own (*before* itself when not given)."""
    with open(path, "rb") as f:
        grown = f.read()
    words = changed_words(before, grown)
    body = zlib.compress(json.dumps({
        "size": len(before), "stock": stock or hashlib.sha256(before).hexdigest(),
        "words": [[at, new.hex(), old.hex()] for at, new, old in words]}, separators=(",", ":")).encode("ascii"), 9)
    pad = -len(grown) % _ALIGN
    with open(path, "ab") as f:
        f.write(b"\0" * pad + body + _TAIL.pack(len(body), zlib.crc32(body), MAGIC))


def record(raw):
    """The :class:`Record` at the end of the program *raw*, or None."""
    if len(raw) < _TAIL.size or raw[-8:] != MAGIC:
        return None
    n, crc, _m = _TAIL.unpack(raw[-_TAIL.size:])
    body = raw[-_TAIL.size - n:-_TAIL.size] if 0 < n <= min(_MAX, len(raw) - _TAIL.size) else b""
    if not body or zlib.crc32(body) != crc:
        return None
    try:
        d = json.loads(zlib.decompressobj().decompress(body, 16 * _MAX))
        rec = Record(int(d["size"]), [(int(a), bytes.fromhex(n), bytes.fromhex(o)) for a, n, o in d["words"]],
                     str(d["stock"]))
    except (ValueError, KeyError, TypeError, zlib.error):
        return None
    if not 0 < rec.size < len(raw) or any(not 0 <= a <= a + len(o) <= rec.size or len(n) != len(o)
                                          for a, n, o in rec.words):
        return None
    return rec


def undone(raw):
    """``(program without PAD's modes, SHA-256 of the maker's program it started from)``; ``(raw, "")`` for a program
    with no record, or one whose changed words are no longer the ones PAD wrote."""
    rec = record(raw)
    if rec is None or any(raw[a:a + len(n)] != n for a, n, _o in rec.words):
        return raw, ""
    out = bytearray(raw[:rec.size])
    for a, _n, o in rec.words:
        out[a:a + len(o)] = o
    return bytes(out), rec.stock
