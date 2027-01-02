"""PAD-2784: can a Send's changes go onto a Stern machine while its game runs?

The running game picks two kinds of change up by itself, the rule its saved
boot goes by too (``warm_start.py`` for Spike 2, ``warm_start3.py`` for
Spike 3): a video clip is opened each time it plays, and ``image.bin`` is
mapped whole, so a sound rewritten in place is heard at once.  :func:`sort`
looks at what a Send is about to change and says whether that is all there
is.  Anything not known to be safe is a restart.

A build with new sounds or clips also changes a few files the running game
does not read again, and those may come along:

* the card's own file list (``/games/spk/index/*.sidx``);
* on Spike 2, the table PAD keeps in the game program so that the game's NEXT
  boot finds the stock bytes of a replaced sound (engine.py's window cave).
  The game that is running has booted already, and keeps its old program;
* the update guard's note of that program's size.
"""

import hashlib
import posixpath
import struct

from ...core.warm_start import _a
from .warm_start import _what

#: PAD's own note of the programs it built (the update guard's)
GUARD = "/etc/pad-update-guard.programs"
_PROGRAMS = ("game", "game_real")
#: platform -> (name test of a sound bank, its header's length, the format of the directory offset at 0x40)
_BANKS = {
    "stern-spike2": (lambda n: n == "image.bin", 4096, "<I"),
    "stern-spike3": (lambda n: n == "image.bin" or (n.startswith("image-sc") and n.endswith(".bin")), 0x80, "<Q"),
}
_DIR_OFF = 0x40


def covers(platform):
    """Whether a Send to *platform* can go in beside the running game."""
    return platform in _BANKS  # parity: PAD-2784 each maker's game needs its own proof of what it reads again


def _is_clip(tree, path):
    e = tree.get(path)
    return (path.endswith(".asset") and e is not None and e[0] == "file"
            and bytes(tree.read_range(e[1], 0, 8))[4:8] == b"ftyp")


def _only_bodies(tree, op, header, fmt):
    """Whether *op* (a patch of a sound bank) changes nothing but sounds in front of the bank's directory."""
    node = tree.get(op.path)[1]
    off = struct.unpack(fmt, bytes(tree.read_range(node, _DIR_OFF, struct.calcsize(fmt))))[0]
    if not header <= off < node["size"]:
        return False
    return all(header <= at and at + len(b) <= off for at, b, _s in op.ranges)


def _machine_file(machine, path, build):
    """The machine's file at *path*, reading only the blocks that differ from *build* (bytes)."""
    from ...core.remote_send import DELTA_BLOCK as n
    size, have = machine.block_hashes(path)
    if len(have) != (size + n - 1) // n:
        raise ValueError("the machine's answer about %s doesn't add up" % path)
    ask = [(i * n, min(n, size - i * n)) for i, h in enumerate(have)
           if len(build[i * n:min(size, (i + 1) * n)]) != min(n, size - i * n)
           or hashlib.sha1(build[i * n:min(size, (i + 1) * n)]).hexdigest() != h]
    out = bytearray(build[:size].ljust(size, b"\0"))
    for (off, _n), b in zip(ask, machine.read_ranges(path, ask) if ask else []):
        out[off:off + len(b)] = b
    return out


def _same_program(plan, op, machine):
    """Whether the build's game program is the machine's but for PAD's sound table."""
    from .engine import _strip_pad_cave
    out_t, src_t = plan.trees[op.mount]

    def whole(tree):
        return bytearray(b"".join(bytes(c[1]) for c in tree.chunks(tree.get(op.path)[1])))
    new = whole(out_t)
    cur = getattr(op, "cur", None)
    old = (whole(src_t) if cur == op.stock and op.stock is not None else
           _machine_file(machine, op.path, bytes(new)))
    _strip_pad_cave(new)
    _strip_pad_cave(old)
    return new == old


def sort(plan, needed, machine):
    """``(ops, "")`` when every one of *needed* can go on while the game runs: *ops* is what to do, a clip to be
    changed in place made a whole new file, so that one being shown is never half rewritten.  Else
    ``(needed, why)``: *why* in plain words, for the log."""
    from ...core.remote_send import GAMES, _put_op
    if not covers(plan.platform):
        return needed, "this machine's game isn't known to pick changes up while it runs"
    is_bank, header, fmt = _BANKS[plan.platform]
    ops, seen, programs = [], False, []
    for op in needed:
        name = posixpath.basename(op.path)
        if op.kind not in ("put", "patch"):
            return needed, "files are added or taken out"
        if op.kind == "put" and (getattr(op, "cur", None) or ("",))[0] != "file":
            return needed, "a new file is added"
        tree = plan.trees[op.mount][0]
        if op.path == GUARD:
            ops.append(op)
        elif op.mount != GAMES:
            return needed, "a system file changed"
        elif _is_clip(tree, op.path):
            seen = True
            if op.kind == "patch":
                op = _put_op(tree, op.path)
                op.cur = ("file", "")
            ops.append(op)
        elif is_bank(name):
            if op.kind != "patch":
                return needed, "the sounds no longer fit where they were"
            if not _only_bodies(tree, op, header, fmt):
                return needed, "the list of sounds changed, not only the sounds"
            seen = True
            ops.append(op)
        elif name.endswith(".sidx"):
            ops.append(op)
        elif name in _PROGRAMS and op.kind == "put" and plan.platform == "stern-spike2":  # parity: only a Spike 2 build keeps a sound table in the program
            programs.append(op)
            ops.append(op)
        else:
            return needed, "%s changed" % _a(_what(op.path))
    if not seen:
        return needed, "no video clip or sound changed" if not programs else "part of the game program changed"
    for op in programs:                     # last: it may have to read from the machine
        try:
            same = _same_program(plan, op, machine)
        except Exception:                   # noqa: BLE001 - not a program we can read: a restart is always right
            same = False
        if not same:
            return needed, "part of the game program changed"
    return ops, ""
