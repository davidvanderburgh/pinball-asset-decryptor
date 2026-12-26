"""PAD-2380: will a Spike 3 build fit its card, asked before the card is copied.

The room is measured at the SD card size the build is for (spike3_card_size.py), and a refusal
names the smallest bigger SD card the build does fit on, when there is one.

The room is what the grow step itself counts (``df``'s available: free blocks less the root
reserve and the kernel's own), so a build this lets through is one that step takes too.
"""

from __future__ import annotations

import os

from . import card_size as _cs
from . import spike3_card_size as _s3cs
from .mode_write import lookup


def free_bytes(reader):
    """Bytes the files of a build may still take on the games partition *reader* is open on."""
    space = _cs.p3_space(reader)
    return _cs.usable_blocks(space) * space.block_size


def _size_on_card(reader, rel):
    node = lookup(reader, rel)
    return int(node["size"]) if node is not None else 0


def _tree_bytes(reader, rel):
    """What the files in the card's folder *rel* take (0 when it is not there)."""
    node = lookup(reader, rel)
    if node is None or (node["mode"] & 0xF000) != 0x4000:
        return 0
    total = 0
    for name, ino, _t in reader._iter_dir(node):
        if name in (".", ".."):
            continue
        child = reader.read_inode(ino)
        if (child["mode"] & 0xF000) == 0x4000:
            total += _tree_bytes(reader, "%s/%s" % (rel.strip("/"), name))
        else:
            total += int(child["size"])
    return total


def growth(reader, files):
    """``[(bytes, card path)]``, biggest first: what each of *files* (``(path in /games, its new
    size)``) adds to the card. The last entry for a path is the one that goes on; a file no
    bigger than the one it replaces adds nothing."""
    last = {rel.strip("/"): int(n) for rel, n in files}
    items = [(n - _size_on_card(reader, rel), rel) for rel, n in last.items()]
    return sorted((i for i in items if i[0] > 0), reverse=True)


def _sizes(reader, original):
    """``(size the build grows the card to, the card's own size, {size: room})`` for a build of
    the card at *original*; nothing known about it is no sizes."""
    if not original:
        return None, None, {}
    try:
        current, by_size = _s3cs.room(reader, original)
        return _s3cs.target_for(original), current, by_size
    except (_cs.CardSizeError, OSError, ValueError, KeyError):
        return None, None, {}


def refusal(need, free, items, at_least=False, reader=None, original=None):
    """The refusal of a build that needs *need* bytes where *free* are left: its sentence,
    carrying the :class:`~.spike3_card_size.WontFit` the app offers a bigger SD card from.
    *at_least*: some files could not be measured yet, so the need is a floor."""
    at, current, by_size = _sizes(reader, original)
    why = _s3cs.wont_fit(need, free, items, by_size, at=at, current=current, early=at_least)
    return _cs.RefusalText(str(why), why)


def check(reader, files, freed=0, at_least=False, original=None):
    """"" when *files* fit on the card *reader* is open on, else the refusal. *freed*: bytes
    the build takes off the card before they go on. *original*: that card's own file, whose
    room is then counted at the SD card size the build is for."""
    items = growth(reader, files)
    need = sum(n for n, _rel in items) - int(freed)
    if need <= 0:
        return ""
    free = free_bytes(reader)
    if need <= free:
        return ""
    at, _current, by_size = _sizes(reader, original)
    free = by_size.get(at, free)
    return refusal(need, free, items, at_least, reader, original) if need > free else ""


def build_files(jobs, mode_files, mode_dir):
    """The ``(path in /games, size)`` list of a build: *jobs* ``[(path, host file)]`` and the
    modes' own *mode_files* ``[(name, host file, mode)]``, which go in *mode_dir*."""
    out = [(rel, os.path.getsize(src)) for rel, src in jobs if os.path.isfile(src)]
    return out + [("%s/.new/%s" % (mode_dir, name), os.path.getsize(src))
                  for name, src, _m in mode_files if os.path.isfile(src)]


def check_build(reader, jobs, mode_files=(), mode_dir="", original=None):
    """:func:`check` for a build's whole files. The modes an earlier build left on the card come
    off before this build's go on, so all of theirs count as new and the old folder as freed."""
    return check(reader, build_files(jobs, mode_files, mode_dir),
                 freed=_tree_bytes(reader, mode_dir) if mode_dir else 0, original=original)
