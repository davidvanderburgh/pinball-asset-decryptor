"""PAD-2380: will a Spike 3 build fit its card, asked before the card is copied.

A Spike 3 card's partitions are LUKS volumes of the size Stern made them, and PAD does not
grow them (unlike a Spike 2 card, card_size.py), so the only answer to "too big" is fewer or
smaller replacements: no refusal here names a bigger SD card.

The room is what the grow step itself counts (``df``'s available: free blocks less the root
reserve and the kernel's own), so a build this lets through is one that step takes too.
"""

from __future__ import annotations

import os

from . import card_size as _cs
from .mode_write import lookup

#: how many of the biggest files a refusal names
_NAMED = 5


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


def refusal(need, free, items, at_least=False):
    """The sentence for a build that needs *need* bytes where *free* are left.
    *at_least*: some files could not be measured yet, so the need is a floor."""
    w = _cs.size_words
    text = ("This build does not fit the card. It adds %s%s and the card's games partition has "
            "%s free, so it is %s%s too big. Use fewer or smaller replacements. A Spike 3 card's "
            "partitions can't be made bigger, so a bigger SD card does not help."
            % ("at least " if at_least else "", w(need), w(free),
               "at least " if at_least else "", w(need - free)))
    if items:
        text += " Biggest: %s." % ", ".join("%s (+%s)" % (rel, w(n)) for n, rel in items[:_NAMED])
    return text


def check(reader, files, freed=0, at_least=False):
    """"" when *files* fit on the card *reader* is open on, else the refusal. *freed*: bytes
    the build takes off the card before they go on."""
    items = growth(reader, files)
    need = sum(n for n, _rel in items) - int(freed)
    if need <= 0:
        return ""
    free = free_bytes(reader)
    return refusal(need, free, items, at_least) if need > free else ""


def build_files(jobs, mode_files, mode_dir):
    """The ``(path in /games, size)`` list of a build: *jobs* ``[(path, host file)]`` and the
    modes' own *mode_files* ``[(name, host file, mode)]``, which go in *mode_dir*."""
    out = [(rel, os.path.getsize(src)) for rel, src in jobs if os.path.isfile(src)]
    return out + [("%s/.new/%s" % (mode_dir, name), os.path.getsize(src))
                  for name, src, _m in mode_files if os.path.isfile(src)]


def check_build(reader, jobs, mode_files=(), mode_dir=""):
    """:func:`check` for a build's whole files. The modes an earlier build left on the card come
    off before this build's go on, so all of theirs count as new and the old folder as freed."""
    return check(reader, build_files(jobs, mode_files, mode_dir),
                 freed=_tree_bytes(reader, mode_dir) if mode_dir else 0)
