"""Screen text in Python 2.7 bytecode (``.pyc``), found and edited (PAD-2159).

American Pinball's older titles (Hot Wheels, Houdini, Oktoberfest, Legends
of Valhalla) ship their game as Python 2.7 ``.pyc`` files with no source.
The lines they show are string constants in those code objects, so this
reads the 2.7 marshal format, follows the bytecode to the constants a
display call or a text field takes, and splices edited ones back.

A marshal string carries its own length and nothing in the file points at
byte offsets, so an edited constant may be longer or shorter than before.
Interned strings (``t``) are left alone: later ``R`` records refer back to
them by number, and they are identifiers rather than words anyway.

``spans(data, show_calls, value_calls, field_re)`` gives
``[(start, end, text)]`` of the constants that go on screen, and
``encode(old_record, text)`` the bytes to put in a span's place.
"""
from __future__ import absolute_import

import struct

MAGIC = b"\x03\xf3\x0d\x0a"
_HEADER = 8

# Python 2.7 opcodes
_HAVE_ARGUMENT = 90
_EXTENDED_ARG = 145
_LOAD_CONST, _LOAD_NAME, _LOAD_ATTR, _LOAD_GLOBAL = 100, 101, 106, 116
_LOAD_FAST, _LOAD_DEREF = 124, 136
_STORE_NAME, _STORE_ATTR, _STORE_GLOBAL, _STORE_FAST = 90, 95, 97, 125
_CALLS = (131, 140, 141, 142)
_NAME_LOADS = (_LOAD_NAME, _LOAD_ATTR, _LOAD_GLOBAL)


class _Str(object):
    __slots__ = ("kind", "raw", "start", "end")

    def __init__(self, kind, raw, start, end):
        self.kind, self.raw, self.start, self.end = kind, raw, start, end

    def text(self):
        if self.kind == b"u":
            return self.raw.decode("utf-8")
        try:
            return self.raw.decode("utf-8")
        except UnicodeDecodeError:
            return self.raw.decode("latin-1")


class _Code(object):
    __slots__ = ("code", "consts", "names", "varnames")


class _Reader(object):
    def __init__(self, data):
        self.d, self.i, self.interned = data, _HEADER, []

    def u32(self):
        v = struct.unpack_from("<i", self.d, self.i)[0]
        self.i += 4
        return v

    def obj(self):
        start = self.i
        t = self.d[self.i:self.i + 1]
        self.i += 1
        if t in (b"T", b"F"):
            return t == b"T"
        if t in (b"0", b"N", b"S", b"."):
            return None
        if t == b"i":
            return self.u32()
        if t == b"I" or t == b"g":
            self.i += 8
            return None
        if t == b"y":
            self.i += 16
            return None
        if t == b"f":
            self.i += 1 + self.d[self.i]
            return None
        if t == b"x":
            for _ in range(2):
                self.i += 1 + self.d[self.i]
            return None
        if t == b"l":
            # a Python 2 long: base-2**15 digits (older PyInstaller builds,
            # Bride of Pinbot 2.0's, keep their module offsets as these)
            n = struct.unpack_from("<i", self.d, self.i)[0]
            self.i += 4
            v = 0
            for k in range(abs(n)):
                v |= struct.unpack_from("<H", self.d, self.i + 2 * k)[0] << (
                    15 * k)
            self.i += 2 * abs(n)
            return -v if n < 0 else v
        if t in (b"s", b"t", b"u"):
            n = self.u32()
            raw = bytes(self.d[self.i:self.i + n])
            if len(raw) != n:
                raise ValueError("truncated string")
            self.i += n
            s = _Str(t, raw, start, self.i)
            if t == b"t":
                self.interned.append(s)
            return s
        if t == b"R":
            return self.interned[self.u32()]
        if t in (b"(", b"[", b"<", b">"):
            return [self.obj() for _ in range(self.u32())]
        if t == b"{":
            while self.d[self.i:self.i + 1] != b"0":
                self.obj()
                self.obj()
            self.i += 1
            return None
        if t == b"c":
            self.i += 16
            c = _Code()
            c.code = self.obj()
            c.consts = self.obj()
            c.names = self.obj()
            c.varnames = self.obj()
            for _ in range(4):                 # free, cell, filename, name
                self.obj()
            self.i += 4
            self.obj()                         # lnotab
            return c
        raise ValueError("unknown marshal type %r at %d" % (t, start))


def _ops(code):
    out, i, ext = [], 0, 0
    while i < len(code):
        op = code[i]
        if op >= _HAVE_ARGUMENT:
            arg = code[i + 1] | (code[i + 2] << 8) | ext
            i += 3
            if op == _EXTENDED_ARG:
                ext = arg << 16
                continue
            ext = 0
            out.append((op, arg))
        else:
            i += 1
            out.append((op, None))
    return out


def _name(seq, i):
    try:
        s = seq[i]
    except (IndexError, TypeError):
        return ""
    return s.text() if isinstance(s, _Str) else ""


def _walk(c, show_calls, value_calls, field_re, out):
    consts = c.consts or []

    def const(arg):
        try:
            s = consts[arg]
        except (IndexError, TypeError):
            return None
        return s if isinstance(s, _Str) and s.kind != b"t" else None

    ops = _ops(c.code.raw) if isinstance(c.code, _Str) else []
    for k, (op, arg) in enumerate(ops):
        if op in _NAME_LOADS:
            name = _name(c.names, arg)
            if name in show_calls or name in value_calls:
                args = []
                for op2, arg2 in ops[k + 1:]:
                    if op2 in _CALLS:
                        break
                    if op2 == _LOAD_CONST:
                        args.append(const(arg2))
                if name in value_calls:
                    args = args[1:]
                out.extend(a for a in args if a is not None)
        elif op == _LOAD_CONST and k + 1 < len(ops):
            s = const(arg)
            op2, arg2 = ops[k + 1]
            if s is None:
                continue
            if op2 in (_STORE_ATTR, _STORE_NAME, _STORE_GLOBAL):
                target = _name(c.names, arg2)
            elif op2 == _STORE_FAST:
                target = _name(c.varnames, arg2)
            elif op2 == _LOAD_CONST:
                # a keyword argument: its name, then its value
                kw, nxt = s.text(), const(arg2)
                if nxt and kw.isidentifier() and field_re.search(kw):
                    out.append(nxt)
                continue
            else:
                continue
            if target and field_re.search(target):
                out.append(s)
    for sub in consts:
        if isinstance(sub, _Code):
            _walk(sub, show_calls, value_calls, field_re, out)


def is_pyc(data):
    return data[:4] == MAGIC


def spans(data, show_calls, value_calls, field_re):
    """``[(start, end, text)]`` of the constants that go on screen."""
    if not is_pyc(data):
        return []
    r = _Reader(data)
    top = r.obj()
    if not isinstance(top, _Code):
        return []
    found = []
    _walk(top, show_calls, value_calls, field_re, found)
    seen, out = set(), []
    for s in found:
        if s.start not in seen:
            seen.add(s.start)
            out.append((s.start, s.end, s.text()))
    return sorted(out)


def encode(old, text):
    """The marshal record for *text* in the place of record *old* (bytes):
    a ``u`` string stays UTF-8, an ``s`` one is UTF-8 bytes too (plain
    ASCII for everything the game's fonts are likely to have)."""
    raw = text.encode("utf-8")
    return old[:1] + struct.pack("<i", len(raw)) + raw
