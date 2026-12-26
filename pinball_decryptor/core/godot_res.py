"""Godot 4 binary resources (``.res`` / ``.scn``): the animations they hold (PAD-2499).

An exported game keeps every scene and resource in Godot's binary form (``RSRC``).  This reads just enough of it
to list the ``SpriteFrames`` in a file: each animation's name, speed, loop and pictures in play order, and, in a
scene, the name of the node that shows it.  The layout is that of Godot's own ``resource_format_binary.cpp``.

The files come from a game update, so nothing in them is trusted: every length is checked against the file, nesting
is limited, and anything unknown raises :class:`ResError`.
"""
from __future__ import annotations

import collections
import struct

#: one animation.  *node*: the scene node that shows it ("" when none was found); *name*: its name inside the
#: SpriteFrames; *speed*: pictures a second; *frames*: ``[(res path, duration), ...]``
Animation = collections.namedtuple("Animation", "node name speed loop frames")

_NAMED_IDS, _UIDS, _REAL64, _SCRIPT_CLASS = 1, 2, 4, 8
_DEPTH = 40
# variant type -> how many reals / 32-bit ints it holds
_REALS = {10: 2, 11: 4, 12: 3, 13: 4, 14: 4, 15: 6, 16: 9, 17: 12, 18: 6, 50: 4, 52: 16}
_INTS = {45: 2, 46: 4, 47: 3, 51: 4}
_REAL_ARRAYS = {35: 3, 37: 2, 53: 4}
_NODE_NAME_MASK = (1 << 18) - 1


class ResError(ValueError):
    """Not a Godot 4 binary resource this module can read."""


class _Ext(int):
    """A reference to the file's external resource of this index."""


class _Int(int):
    """A reference to the file's internal resource of this index."""


class _Reader:
    def __init__(self, data):
        self.b, self.p, self.e, self.real64, self.names = data, 0, "<", False, []

    def raw(self, n):
        if n < 0 or self.p + n > len(self.b):
            raise ResError("the file ends too soon")
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def _get(self, fmt, n):
        return struct.unpack(self.e + fmt, self.raw(n))

    def u32(self):
        return self._get("I", 4)[0]

    def u64(self):
        return self._get("Q", 8)[0]

    def count(self, size=1):
        """A number of items of at least *size* bytes each that must still fit in the file."""
        n = self.u32()
        if n * size > len(self.b) - self.p:
            raise ResError("a list is longer than the file")
        return n

    def text(self, n=None):
        return self.raw(self.u32() if n is None else n).split(b"\0")[0].decode("utf-8", "replace")

    def name(self):
        """A string of the file's name table, or one written in place."""
        n = self.u32()
        if n & 0x80000000:
            return self.text(n & 0x7FFFFFFF)
        if n >= len(self.names):
            raise ResError("a name is missing")
        return self.names[n]

    def reals(self, n):
        return self._get("%d%s" % (n, "d" if self.real64 else "f"), n * (8 if self.real64 else 4))

    def variant(self, depth=0):
        if depth > _DEPTH:
            raise ResError("nested too deep")
        t = self.u32()
        if t == 1:
            return None
        if t == 2:
            return bool(self.u32())
        if t == 3:
            return self._get("i", 4)[0]
        if t == 4:
            return self._get("f", 4)[0]
        if t in (5, 44):
            return self.text()
        if t == 40:
            return self._get("q", 8)[0]
        if t == 41:
            return self._get("d", 8)[0]
        if t in _REALS:
            return self.reals(_REALS[t])
        if t in _INTS:
            return self._get("%di" % _INTS[t], 4 * _INTS[t])
        if t == 20:
            return self._get("4f", 16)
        if t == 22:
            n, sub = self._get("HH", 4)
            return tuple(self.name() for _ in range(n + (sub & 0x7FFF)))
        if t == 23:
            return self.u32()
        if t == 24:
            kind = self.u32()
            if kind == 0:
                return None
            if kind == 1:                       # an outside file by type and path
                self.text()
                return self.text()
            if kind == 2:
                return _Int(self.u32())
            if kind == 3:
                return _Ext(self.u32())
            raise ResError("unknown object")
        if t == 26:
            out = {}
            for _ in range(self.count_masked(8)):
                k = self.variant(depth + 1)
                out[k if isinstance(k, (str, int)) else str(k)] = self.variant(depth + 1)
            return out
        if t == 30:
            return [self.variant(depth + 1) for _ in range(self.count_masked(4))]
        if t == 31:
            n = self.count()
            v = self.raw(n)
            self.raw(-n % 4)
            return v
        if t == 32:
            n = self.count(4)
            return self._get("%di" % n, 4 * n)
        if t == 33:
            return self.raw(4 * self.count(4))
        if t in (48, 49):
            return self.raw(8 * self.count(8))
        if t == 34:
            return [self.text() for _ in range(self.count(4))]
        if t == 36:
            return self.raw(16 * self.count(16))
        if t in _REAL_ARRAYS:
            return self.reals(_REAL_ARRAYS[t] * self.count(4 * _REAL_ARRAYS[t]))
        if t in (42, 43):                       # a callable or signal has no value in a file
            return None
        raise ResError("unknown value type %d" % t)

    def count_masked(self, size):
        n = self.u32() & 0x7FFFFFFF             # the top bit says "shared"
        if n * size > len(self.b) - self.p:
            raise ResError("a list is longer than the file")
        return n


def _node_names(bundle):
    """``{internal resource index: node name}``: the first node of a PackedScene each SpriteFrames is set on."""
    if not isinstance(bundle, dict):
        return {}
    names, values = bundle.get("names") or [], bundle.get("variants") or []
    nodes = bundle.get("nodes") or ()
    out, p = {}, 0
    try:
        for _ in range(int(bundle.get("node_count") or 0)):
            label = names[nodes[p + 3] & _NODE_NAME_MASK]
            n = nodes[p + 5]
            for q in range(p + 6, p + 6 + 2 * n, 2):
                v = values[nodes[q + 1]]
                if isinstance(v, _Int):
                    out.setdefault(int(v), label)
            p += 6 + 2 * n
            p += 1 + nodes[p]
    except (IndexError, TypeError):
        pass                                    # a name is only a nicety
    return out


def animations(data):
    """``[Animation, ...]`` in the binary resource *data*.  Raises :class:`ResError` when it can't be read."""
    if data[:4] != b"RSRC":
        raise ResError("not a Godot binary resource")
    if b"SpriteFrames" not in data:
        return []
    r = _Reader(data)
    r.p = 4
    if r.u32():
        r.e = ">"
    r.u32()                                     # 64-bit file offsets, unused by Godot
    if r.u32() != 4:
        raise ResError("not made by Godot 4")
    r.u32()
    r.u32()
    r.text()                                    # the main resource's type
    r.u64()
    flags = r.u32()
    r.real64 = bool(flags & _REAL64)
    r.u64()
    if flags & _SCRIPT_CLASS:
        r.text()
    r.raw(4 * 11)
    r.names = [r.text() for _ in range(r.count(4))]
    ext = []
    for _ in range(r.count(8)):
        r.text()
        ext.append(r.text())
        if flags & _UIDS:
            r.u64()
    where = [(r.text(), r.u64()) for _ in range(r.count(12))]
    found, nodes = [], {}
    for i, (_path, at) in enumerate(where):
        if at > len(data):
            raise ResError("a resource is outside the file")
        r.p = at
        kind = r.text()
        if kind not in ("SpriteFrames", "PackedScene"):
            continue
        for _ in range(r.count(8)):
            prop = r.name()
            v = r.variant()
            if kind == "SpriteFrames" and prop == "animations" and isinstance(v, list):
                found.append((i, v))
            elif kind == "PackedScene" and prop == "_bundled":
                nodes = _node_names(v)
    out = []
    for i, anims in found:
        for a in anims:
            if not isinstance(a, dict) or not isinstance(a.get("frames"), list):
                continue
            frames = []
            for f in a["frames"]:
                t = f.get("texture") if isinstance(f, dict) else None
                if isinstance(t, _Ext) and t < len(ext):
                    frames.append((ext[t], _num(f.get("duration"), 1.0)))
                elif isinstance(t, str):
                    frames.append((t, _num(f.get("duration"), 1.0)))
            out.append(Animation(nodes.get(i, ""), str(a.get("name") or ""), _num(a.get("speed"), 0.0),
                                 bool(a.get("loop")), frames))
    return out


def _num(v, default):
    ok = isinstance(v, (int, float)) and not isinstance(v, (bool, _Ext, _Int)) and v == v
    return float(v) if ok and 0 <= v < 1e6 else default
