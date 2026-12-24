"""PAD-2381: what a Stern Spike 3 boot is made of, for ``core/warm_start.py``.

:func:`describe` sorts the owner's edited files by when the game reads them,
all measured on the Pokemon LE 0.87 and Fallout LE 0.82 rigs:

* a video clip is opened each time it plays: any size will do.  One the game
  held open when its state was saved is part of that state: a boot;
* ``image.bin`` (and the ``image-scNN.bin`` beside it) is mapped whole and read
  as each sound plays: same size only, header and directory unchanged;
* a picture is read once.  After that it lives in the saved state, as the very
  bytes the file holds, in the renderer's journal, the game's memory or both.
  A changed one of the same size is put in there (:func:`swaps` lists them,
  ``tools/spike3_emu/s3swap.py`` does it).  Anything else that differs in a
  scene (its texts, colours, layout) is a boot;
* everything else is read while booting, or is not known: a boot.

Unlike Spike 2's adapter this describes ONE file, edited or the card's own, so
the rig can compare an edit with the stock file a stock boot was made with.
"""

import collections
import hashlib
import os
import re
import struct

from ...core.warm_start import FROZEN, LATE, SAME_SIZE, SWAP, File
from .warm_start import _is_clip, _sha1, _what

#: ``image.bin``'s header (spike3_sound.py): 0x80 bytes, the directory's
#: offset a u64 at 0x40 (a u32 on Spike 2).
_BANK = re.compile(r"image(-sc\d+)?\.bin$")
_HEADER = 0x80
_HDR_DIR_OFF = 0x40

#: One picture to put into a saved state: the bytes it was made with, the bytes
#: it should have, and where it is from.
Swap = collections.namedtuple("Swap", "old new name")


def bank_digest(path):
    """A digest of all of a sound bank but the sounds themselves."""
    with open(path, "rb") as f:
        head = f.read(_HEADER)
    if len(head) < _HEADER:
        return _sha1(path)
    off = struct.unpack_from("<Q", head, _HDR_DIR_OFF)[0]
    if not _HEADER <= off < os.path.getsize(path):
        return _sha1(path)              # not a layout we know: all of it
    return _sha1(path, off, _HEADER)


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def is_picture_file(path):
    """A file that holds pictures: a scene, or a bare one (``<N>.asset``)."""
    return os.path.basename(path) == "scene.radium" or (
        path.endswith(".asset") and not _is_clip(path))


def pictures(path, data=None):
    """``[(offset, length)]`` of the pictures in a picture file."""
    if path.endswith(".asset"):         # no header: the file is the picture
        return [(0, os.path.getsize(path) if data is None else len(data))]
    from .engine import parse_radium_images
    return sorted((i["data_off"], i["length"])
                  for i in parse_radium_images(_read(path) if data is None else data))


def _around(path):
    """A digest of everything in a picture file but its pictures."""
    data = _read(path)
    places = pictures(path, data)
    h, at = hashlib.sha1(repr(places).encode()), 0
    for off, length in places:
        h.update(data[at:off])
        at = max(at, off + length)
    h.update(data[at:])
    return h.hexdigest()


def describe(path, rel, held=(), stamp=None):
    """The core ``File`` of the game file *rel* as it is at *path*.  *held*:
    the files the game had open when its state was saved.  *stamp*: tells this
    copy from another where the digest does not (default: none)."""
    size, name = os.path.getsize(path), os.path.basename(rel)
    if _is_clip(path):
        if rel in held:
            return File(FROZEN, size, _sha1(path), "video that was playing", stamp)
        return File(LATE, size, "", "video", stamp)
    if _BANK.match(name):
        return File(SAME_SIZE, size, bank_digest(path), "sound", stamp)
    if is_picture_file(path):
        return File(SWAP, size, _around(path), "picture", _sha1(path))
    return File(FROZEN, size, _sha1(path), _what(rel), None)


def swaps(old, new, name=""):
    """The :class:`Swap` of every picture that differs between two copies of
    one picture file :func:`describe` gave the same size and digest."""
    a, b = _read(old), _read(new)
    return [Swap(a[off:off + n], b[off:off + n], "%s@%#x" % (name, off))
            for off, n in pictures(new, b) if a[off:off + n] != b[off:off + n]]


def key(payload):
    return hashlib.sha1(payload).hexdigest()


def picture_index(stock, edits=None):
    """``{key(payload): how many times}`` over every picture of a card's games
    folder *stock*, with the files of *edits* in place of its own.  Two scenes
    may use the same picture; only one of them changed is for a boot."""
    out = {}
    rels = set()
    for top in filter(None, (stock, edits)):
        for folder, _dirs, names in os.walk(top):
            rels.update(os.path.relpath(os.path.join(folder, n), top) for n in names
                        if n == "scene.radium" or n.endswith(".asset"))
    for rel in rels:
        path = os.path.join(edits or stock, rel)
        if not os.path.isfile(path):
            path = os.path.join(stock, rel)
        if not os.path.isfile(path) or not is_picture_file(path):
            continue
        data = _read(path)
        for off, n in pictures(path, data):
            k = key(data[off:off + n])
            out[k] = out.get(k, 0) + 1
    return out
