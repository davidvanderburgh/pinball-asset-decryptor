"""PAD-2533: the project for PAD on a Spike 1 card, one file in the top folder of the games partition.

The file is the one every maker's Write makes (``core/project_carrier``); the machine never opens it. It goes on last,
into the room the build left free, and a build is as good without it: whatever stops it is said in the log.
"""

from __future__ import annotations

import hashlib

from ...core import ext4_grow, project_carrier as PC
from . import spike1 as S
from . import spike1_early as E
from .spike3_room import _size_on_card, free_bytes

#: left free beside it, as on Chicago Gaming's cards
HEADROOM = 16 << 20


def _games(disk, card):
    """The reader open on the partition the game is on."""
    from .formats import spike1_linux_partitions
    parts = spike1_linux_partitions(card)
    if not parts:
        raise S.Spike1Error("no ext partitions found in the card image")
    # parity: dispatch, the early card keeps its game in the system's partition
    return E.Card(disk, parts).reader if E.on_early(parts) else S.locate_assets(disk, parts)[0]


def _look(card):
    """``(the partition's offset, bytes free, bytes an earlier project takes)``."""
    with open(S._lp(card), "rb") as disk:
        r = _games(disk, card)
        return r.base, free_bytes(r), _size_on_card(r, PC.NAME)


def _quiet(*_a, **_k):
    pass


def _put(card, off, jobs, remove=()):
    ext4_grow.grow_files_pinned(card, off, jobs, ext4_grow.partition_epoch(card, off), log=_quiet, remove=remove)


def clear(card, log):
    """Take an earlier build's project off the copy *card*, before anything else goes on."""
    try:
        off, _free, old = _look(card)
        if old:
            _put(card, off, [], [PC.NAME])
    except Exception as e:                              # noqa: BLE001 - it only takes room
        log("The project an earlier build put on the card could not be taken off: %s" % e, "warning")


def _digest(chunks):
    h = hashlib.sha256()
    for c in chunks:
        h.update(c)
    return h.digest()


def _read(f):
    return iter(lambda: f.read(1 << 20), b"")


def _landed(card, path):
    with open(S._lp(card), "rb") as disk:
        segs = PC._in_disk(disk)
        if not segs:
            return False
        with open(path, "rb") as f:
            return _digest(_read(PC.Pieces(disk, segs))) == _digest(_read(f))


def put(card, carry, log):
    """Put *carry*'s project on the finished card *card*, in place of an earlier build's. Returns whether one is on."""
    if carry is None:
        return False
    try:
        clear(card, log)
        off, free, _old = _look(card)
        path = carry.packed(room=max(0, free - HEADROOM))
        if not path:
            return False
        _put(card, off, [(PC.NAME, path)])
        if _landed(card, path):
            return True
        log("The project was not put on the card for PAD: it did not land whole.", "warning")
        clear(card, log)
    except Exception as e:                              # noqa: BLE001 - the build is as good without it
        log("The project was not put on the card for PAD: %s" % e, "warning")
        clear(card, log)                                # nor half of it
    return False
