"""PAD-2159: the screen lines a Unity game's C# code puts up, and editing
them in place in its assembly (Managed/Assembly-CSharp.dll).

Most of what a Spooky Unity game shows during play is not in its scenes:
the code sets it (``label.text = "SHOOT THE RAMPS!"``, ``popup_text("EXTRA
BALL!")``).  Those literals sit in the assembly's ``#US`` heap as UTF-16,
reached by the ``ldstr`` instruction.  The heap also holds every file path,
dictionary key, shell command and log line, and changing one of THOSE
breaks the game.  So a literal is offered only when EVERY ``ldstr`` of it
hands it, first, to a call that shows text: a ``text`` setter, a method
whose name says it puts up text (``popup_text``, ``set_topper_text``,
``ShowMessage``), or ``string.Concat`` / ``Format`` whose result goes to
one of those.  A literal stored in a variable, compared, used as a key or
passed anywhere else is left out: it cannot be told apart from data.

A line no longer than the old one is edited in place, padded with spaces
to its length.  The heap entry's trailing flag byte (ECMA-335 II.24.2.4) is
recomputed.  A LONGER line cannot go in place: the heap is a packed table
every ``ldstr`` points into by offset.  So the whole metadata block is
copied to the end of the file's last section, with the longer lines added
as new entries at the end of its ``#US`` heap, and the ``ldstr``
instructions that used the old entries are pointed at the new ones (PAD-2213:
French runs a fifth longer than English).  The old block stays, unused.
Unity's Mono does not check an assembly's PE checksum (it is recomputed
anyway), and the game's own assemblies are not strong-name signed.

This is a minimal ECMA-335 metadata reader (just what the scan needs), so
the app carries no .NET library for it.
"""

from __future__ import annotations

import re
import struct

# ---------------------------------------------------------------------------
# PE + metadata
# ---------------------------------------------------------------------------

# Coded indices: (tag bits, tables).  None = an unused tag.
_CODED = {
    "TypeDefOrRef": (2, (0x02, 0x01, 0x1B)),
    "HasConstant": (2, (0x04, 0x08, 0x17)),
    "HasCustomAttribute": (5, (0x06, 0x04, 0x01, 0x02, 0x08, 0x09, 0x0A,
                               0x00, 0x0E, 0x17, 0x14, 0x11, 0x1A, 0x1B,
                               0x20, 0x23, 0x26, 0x27, 0x28, 0x2A, 0x2C,
                               0x2B)),
    "HasFieldMarshal": (1, (0x04, 0x08)),
    "HasDeclSecurity": (2, (0x02, 0x06, 0x20)),
    "MemberRefParent": (3, (0x02, 0x01, 0x1A, 0x06, 0x1B)),
    "HasSemantics": (1, (0x14, 0x17)),
    "MethodDefOrRef": (1, (0x06, 0x0A)),
    "MemberForwarded": (1, (0x04, 0x06)),
    "Implementation": (2, (0x26, 0x23, 0x27)),
    "CustomAttributeType": (3, (None, None, 0x06, 0x0A, None)),
    "ResolutionScope": (2, (0x00, 0x1A, 0x23, 0x01)),
    "TypeOrMethodDef": (1, (0x02, 0x06)),
}

# Table columns: "u2"/"u4" = fixed sizes, "s"/"g"/"b" heaps, an int = an index
# into that table, a name = a coded index.
_TABLES = {
    0x00: ("u2", "s", "g", "g", "g"),
    0x01: ("ResolutionScope", "s", "s"),
    0x02: ("u4", "s", "s", "TypeDefOrRef", 0x04, 0x06),
    0x03: (0x04,),
    0x04: ("u2", "s", "b"),
    0x05: (0x06,),
    0x06: ("u4", "u2", "u2", "s", "b", 0x08),
    0x07: (0x08,),
    0x08: ("u2", "u2", "s"),
    0x09: (0x02, "TypeDefOrRef"),
    0x0A: ("MemberRefParent", "s", "b"),
    0x0B: ("u2", "HasConstant", "b"),
    0x0C: ("HasCustomAttribute", "CustomAttributeType", "b"),
    0x0D: ("HasFieldMarshal", "b"),
    0x0E: ("u2", "HasDeclSecurity", "b"),
    0x0F: ("u2", "u4", 0x02),
    0x10: ("u4", 0x04),
    0x11: ("b",),
    0x12: (0x02, 0x14),
    0x13: (0x14,),
    0x14: ("u2", "s", "TypeDefOrRef"),
    0x15: (0x02, 0x17),
    0x16: (0x17,),
    0x17: ("u2", "s", "b"),
    0x18: ("u2", 0x06, "HasSemantics"),
    0x19: (0x02, "MethodDefOrRef", "MethodDefOrRef"),
    0x1A: ("s",),
    0x1B: ("b",),
    0x1C: ("u2", "MemberForwarded", "s", 0x1A),
    0x1D: ("u4", 0x04),
    0x1E: ("u4", "u4"),
    0x1F: ("u4",),
    0x20: ("u4", "u2", "u2", "u2", "u2", "u4", "b", "s", "s"),
    0x21: ("u4",),
    0x22: ("u4", "u4", "u4"),
    0x23: ("u2", "u2", "u2", "u2", "u4", "b", "s", "s", "b"),
    0x24: ("u4", 0x23),
    0x25: ("u4", "u4", "u4", 0x23),
    0x26: ("u4", "s", "b"),
    0x27: ("u4", "u4", "s", "s", "Implementation"),
    0x28: ("u4", "u4", "s", "Implementation"),
    0x29: (0x02, 0x02),
    0x2A: ("u2", "u2", "TypeOrMethodDef", "s"),
    0x2B: ("MethodDefOrRef", "b"),
    0x2C: (0x2A, "TypeDefOrRef"),
}


class Assembly:
    """The parts of a .NET assembly the text scan reads."""

    def __init__(self, data):
        self.data = data
        pe = struct.unpack_from("<I", data, 0x3C)[0]
        if data[pe:pe + 4] != b"PE\0\0":
            raise ValueError("not a PE file")
        nsec = struct.unpack_from("<H", data, pe + 6)[0]
        optsz = struct.unpack_from("<H", data, pe + 20)[0]
        opt = pe + 24
        magic = struct.unpack_from("<H", data, opt)[0]
        ddir = opt + (96 if magic == 0x10B else 112)
        cli_rva = struct.unpack_from("<I", data, ddir + 14 * 8)[0]
        self._sections = []
        sec = opt + optsz
        for i in range(nsec):
            vsz, va, rsz, raw = struct.unpack_from("<IIII", data,
                                                   sec + 40 * i + 8)
            self._sections.append((va, max(vsz, rsz), raw))
        if not cli_rva:
            raise ValueError("not a .NET assembly")
        cli = self.offset(cli_rva)
        md_rva = struct.unpack_from("<I", data, cli + 8)[0]
        root = self.offset(md_rva)
        if struct.unpack_from("<I", data, root)[0] != 0x424A5342:
            raise ValueError("no .NET metadata")
        vlen = struct.unpack_from("<I", data, root + 12)[0]
        p = root + 16 + vlen
        nstreams = struct.unpack_from("<H", data, p + 2)[0]
        p += 4
        self.streams = {}
        for _ in range(nstreams):
            off, size = struct.unpack_from("<II", data, p)
            end = data.index(b"\0", p + 8)
            name = data[p + 8:end].decode("ascii")
            p = end + 1
            p += (4 - p % 4) % 4
            self.streams[name] = (root + off, size)
        self._read_tables()

    def offset(self, rva):
        for va, size, raw in self._sections:
            if va <= rva < va + size:
                return rva - va + raw
        raise ValueError("RVA 0x%x is in no section" % rva)

    def _read_tables(self):
        data = self.data
        base, _size = self.streams.get("#~") or self.streams["#-"]
        heaps = data[base + 6]
        valid = struct.unpack_from("<Q", data, base + 8)[0]
        p = base + 24
        rows = {}
        for t in range(64):
            if valid >> t & 1:
                rows[t] = struct.unpack_from("<I", data, p)[0]
                p += 4
        if heaps & 0x40:
            p += 4
        sizes = {"s": 4 if heaps & 1 else 2, "g": 4 if heaps & 2 else 2,
                 "b": 4 if heaps & 4 else 2}

        def col_size(c):
            if c in ("u2", "u4"):
                return int(c[1])
            if c in ("s", "g", "b"):
                return sizes[c]
            if isinstance(c, str):
                bits, tabs = _CODED[c]
                most = max(rows.get(t, 0) for t in tabs if t is not None)
                return 2 if most < 1 << (16 - bits) else 4
            return 2 if rows.get(c, 0) < 1 << 16 else 4

        self.tables = {}
        for t in sorted(rows):
            if t not in _TABLES:
                raise ValueError("metadata table 0x%x not understood" % t)
            cols = [col_size(c) for c in _TABLES[t]]
            width = sum(cols)
            self.tables[t] = (p, rows[t], cols)
            p += width * rows[t]
        self._sizes = sizes

    def row(self, table, index):
        """The values of row *index* (1-based) of *table*."""
        start, count, cols = self.tables[table]
        if not 1 <= index <= count:
            raise IndexError(index)
        p = start + sum(cols) * (index - 1)
        out = []
        for size in cols:
            out.append(struct.unpack_from("<H" if size == 2 else "<I",
                                          self.data, p)[0])
            p += size
        return out

    def count(self, table):
        return self.tables.get(table, (0, 0, ()))[1]

    def string(self, index):
        base, _size = self.streams["#Strings"]
        end = self.data.index(b"\0", base + index)
        return self.data[base + index:end].decode("utf-8", "replace")

    def user_string(self, index):
        """``(start, nbytes, text)`` of the ``#US`` entry at *index*: the
        UTF-16 bytes start at *start*, *nbytes* of them, then the flag."""
        base, _size = self.streams["#US"]
        p = base + index
        b = self.data[p]
        if b < 0x80:
            n, p = b, p + 1
        elif b & 0xC0 == 0x80:
            n, p = ((b & 0x3F) << 8) | self.data[p + 1], p + 2
        else:
            n = struct.unpack_from(">I", self.data, p)[0] & 0x1FFFFFFF
            p += 4
        nbytes = max(0, n - 1)
        return p, nbytes, self.data[p:p + nbytes].decode("utf-16-le",
                                                          "replace")

    def method_name(self, token):
        """The name a call/newobj token names ("" when not resolvable)."""
        table, index = token >> 24, token & 0xFFFFFF
        try:
            if table == 0x06:
                return self.string(self.row(0x06, index)[3])
            if table == 0x0A:
                return self.string(self.row(0x0A, index)[1])
            if table == 0x2B:
                coded = self.row(0x2B, index)[0]
                tag, idx = coded & 1, coded >> 1
                return self.method_name(((0x06, 0x0A)[tag] << 24) | idx)
        except (IndexError, ValueError, KeyError):
            pass
        return ""

    def method_bodies(self):
        """The IL bytes of every method that has a body."""
        for _off, code in self.method_body_spans():
            yield code

    def method_body_spans(self):
        """``(file offset, IL bytes)`` of every method that has a body."""
        for i in range(1, self.count(0x06) + 1):
            rva = self.row(0x06, i)[0]
            if not rva:
                continue
            try:
                off = self.offset(rva)
            except ValueError:
                continue
            b = self.data[off]
            if b & 3 == 2:
                yield off + 1, self.data[off + 1:off + 1 + (b >> 2)]
            else:
                hs = (struct.unpack_from("<H", self.data, off)[0] >> 12) * 4
                cs = struct.unpack_from("<I", self.data, off + 4)[0]
                yield off + hs, self.data[off + hs:off + hs + cs]


# ---------------------------------------------------------------------------
# IL
# ---------------------------------------------------------------------------

_OP1 = {}
for _a, _b, _n in ((0x00, 0x0D, 0), (0x0E, 0x13, 1), (0x14, 0x1E, 0),
                   (0x1F, 0x1F, 1), (0x20, 0x20, 4), (0x21, 0x21, 8),
                   (0x22, 0x22, 4), (0x23, 0x23, 8), (0x25, 0x26, 0),
                   (0x27, 0x29, 4), (0x2A, 0x2A, 0), (0x2B, 0x37, 1),
                   (0x38, 0x44, 4), (0x46, 0x6E, 0), (0x6F, 0x75, 4),
                   (0x76, 0x76, 0), (0x79, 0x79, 4), (0x7A, 0x7A, 0),
                   (0x7B, 0x81, 4), (0x82, 0x8B, 0), (0x8C, 0x8D, 4),
                   (0x8E, 0x8E, 0), (0x8F, 0x8F, 4), (0x90, 0xA2, 0),
                   (0xA3, 0xA5, 4), (0xB3, 0xBA, 0), (0xC2, 0xC2, 4),
                   (0xC3, 0xC3, 0), (0xC6, 0xC6, 4), (0xD0, 0xD0, 4),
                   (0xD1, 0xDC, 0), (0xDD, 0xDD, 4), (0xDE, 0xDE, 1),
                   (0xDF, 0xE0, 0)):
    for _i in range(_a, _b + 1):
        _OP1[_i] = _n
_OP2 = {0x06: 4, 0x07: 4, 0x09: 2, 0x0A: 2, 0x0B: 2, 0x0C: 2, 0x0D: 2,
        0x0E: 2, 0x12: 1, 0x15: 4, 0x16: 4, 0x19: 1, 0x1C: 4}

LDSTR = 0x72
_CALLS = (0x28, 0x6F, 0x73)                     # call, callvirt, newobj
_STORES = (0x0A, 0x0B, 0x0C, 0x0D, 0x13, 0x7D, 0x80, 0xFE0E, 0x81, 0xA4,
           0xA2)


def instructions(code):
    """``(opcode, operand bytes)`` of an IL body; raises ValueError on an
    opcode it does not know (the method is then skipped)."""
    for _at, op, arg in _walk(code):
        yield op, arg


def _walk(code):
    """``(operand position, opcode, operand bytes)`` of an IL body."""
    i, n = 0, len(code)
    while i < n:
        op = code[i]
        i += 1
        if op == 0xFE:
            if i >= n:
                raise ValueError("truncated")
            op2 = code[i]
            i += 1
            size = _OP2.get(op2, 0)
            yield i, 0xFE00 | op2, code[i:i + size]
            i += size
            continue
        if op == 0x45:                                  # switch
            count = struct.unpack_from("<I", code, i)[0]
            yield i, op, b""
            i += 4 + 4 * count
            continue
        size = _OP1.get(op)
        if size is None:
            raise ValueError("opcode 0x%02x" % op)
        yield i, op, code[i:i + size]
        i += size


# A call that SHOWS its string argument...
_SHOWN_CALL_RE = re.compile(
    r"text|title|message|msg|instruction|caption|header|heading|banner|"
    r"status|label|award|subtitle|notice|prompt|popup|display|show|toast|"
    r"announce|callout_text|marquee", re.I)
# ...unless its name says it does something else with it.
_NOT_SHOWN_CALL_RE = re.compile(
    r"debug|print|log|assert|error|warn|exception|equal|contains|starts|"
    r"ends|index|compare|item|key|value|prefs|parse|load|find|play|anim|"
    r"sound|split|replace|invoke|send|component|listener|light|path|file|"
    r"command|process|exec|run|write|read|save|url|request|serial|"
    r"lightshow|tag|layer|scene|resource|video|clip|audio", re.I)
# Calls a string goes THROUGH on its way to the one that uses it.
_JOIN = {"Concat", "Format", "Join", "Insert"}
_PASS = re.compile(r"^(ToString|ToUpper|ToLower|ToUpperInvariant|"
                   r"ToLowerInvariant|Trim|op_Implicit|get_[A-Za-z_]\w*)$")


def _consumer(asm, ins, k):
    """The name of the call that takes the string ``ldstr`` *ins[k]* pushes,
    passing through Concat/Format and calls that only push a value; "" when
    the string goes anywhere but a call."""
    joins = 0
    for op, arg in ins[k + 1:k + 24]:
        if op in _CALLS:
            name = asm.method_name(struct.unpack("<I", arg)[0])
            if _PASS.match(name or ""):
                continue
            if name in _JOIN and joins < 3:
                joins += 1
                continue
            return name
        if op in _STORES or op == 0x2A or 0x2B <= op <= 0x45 \
                or op in (0xDD, 0xDE, 0x7A):
            return ""
    return ""


def _display_call(name):
    return bool(name and _SHOWN_CALL_RE.search(name)
                and not _NOT_SHOWN_CALL_RE.search(name))


def display_strings(data):
    """``{us_index: text}``: the literals whose every use puts them on the
    screen."""
    asm = Assembly(data)
    uses = {}
    for code in asm.method_bodies():
        try:
            ins = list(instructions(code))
        except (ValueError, struct.error):
            continue
        for k, (op, arg) in enumerate(ins):
            if op != LDSTR or len(arg) != 4:
                continue
            us = struct.unpack("<I", arg)[0] & 0xFFFFFF
            ok = _display_call(_consumer(asm, ins, k))
            uses[us] = uses.get(us, True) and ok
    out = {}
    for us, ok in uses.items():
        if ok:
            try:
                out[us] = asm.user_string(us)[2]
            except (IndexError, struct.error):
                pass
    return out


def _flag(text):
    """ECMA-335 II.24.2.4: 1 when a character needs more than a byte's
    handling."""
    for ch in text:
        c = ord(ch)
        if c > 0xFF or 0x01 <= c <= 0x08 or 0x0E <= c <= 0x1F \
                or c in (0x27, 0x2D, 0x7F):
            return 1
    return 0


#: The longest a line may be, in characters (the scene boxes' limit too).
LINE_MAX = 256


def patch(data, edits):
    """*data* (assembly bytes) with each displayed literal in *edits*
    (``{original: new}``) replaced.  Returns ``(new bytes, done, refused)``;
    *refused* is ``[(original, why)]``."""
    asm = Assembly(data)
    shown = display_strings(data)
    out = bytearray(data)
    done, refused, longer = [], [], {}
    for us, text in sorted(shown.items()):
        new = edits.get(text)
        if new is None or new == text:
            continue
        if len(new) > max(LINE_MAX, len(text)):
            if text not in [r for r, _w in refused]:
                refused.append((text, "is longer than the %d characters a "
                                "line can be" % LINE_MAX))
            continue
        if len(new) > len(text):
            longer[us] = new
            continue
        start, nbytes, _old = asm.user_string(us)
        padded = new + " " * (len(text) - len(new))
        raw = padded.encode("utf-16-le")
        if len(raw) != nbytes:
            refused.append((text, "does not fit in place"))
            continue
        out[start:start + nbytes] = raw
        out[start + nbytes] = _flag(padded)
        if text not in done:
            done.append(text)
    if longer:
        try:
            out = _relocate(asm, out, longer)
        except (ValueError, struct.error) as e:
            for us in longer:
                if shown[us] not in [r for r, _w in refused]:
                    refused.append((shown[us], str(e)))
        else:
            for us in longer:
                if shown[us] not in done:
                    done.append(shown[us])
    return bytes(out), done, refused


def _us_entry(text):
    """A ``#US`` heap entry: compressed length, UTF-16, flag byte."""
    raw = text.encode("utf-16-le") + bytes([_flag(text)])
    n = len(raw)
    if n < 0x80:
        head = bytes([n])
    elif n < 0x4000:
        head = struct.pack(">H", 0x8000 | n)
    else:
        head = struct.pack(">I", 0xC0000000 | n)
    return head + raw


def _align(n, a):
    return (n + a - 1) // a * a


def _relocate(asm, out, longer):
    """*out* with its metadata copied to the end of the last section, the
    texts of *longer* (``{us index: new text}``) added to its ``#US`` heap
    and every ``ldstr`` of those entries pointed at the new ones."""
    pe = struct.unpack_from("<I", out, 0x3C)[0]
    nsec = struct.unpack_from("<H", out, pe + 6)[0]
    optsz = struct.unpack_from("<H", out, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", out, opt)[0]
    ddir = opt + (96 if magic == 0x10B else 112)
    salign, falign = struct.unpack_from("<II", out, opt + 32)
    if struct.unpack_from("<I", out, ddir + 4 * 8 + 4)[0]:
        raise ValueError("is longer than the old text, and the game file is "
                         "signed, so it can't be made bigger")
    secs = [opt + optsz + 40 * i for i in range(nsec)]
    last = max(secs, key=lambda h: struct.unpack_from("<I", out, h + 12)[0])
    vsz, va, rsz, raw = struct.unpack_from("<IIII", out, last + 8)
    if (any(struct.unpack_from("<I", out, h + 12)[0] > va for h in secs)
            or raw + rsz != len(out) or rsz < vsz):
        raise ValueError("is longer than the old text, and the game file is laid out in a way "
                         "the tool can't add to")

    cli = asm.offset(struct.unpack_from("<I", out, ddir + 14 * 8)[0])
    md_rva, md_size = struct.unpack_from("<II", out, cli + 8)
    root = asm.offset(md_rva)
    vlen = struct.unpack_from("<I", out, root + 12)[0]
    p = root + 16 + vlen
    nstreams = struct.unpack_from("<H", out, p + 2)[0]
    p += 4
    streams = []                         # [header offset, data, name]
    for _ in range(nstreams):
        off, size = struct.unpack_from("<II", out, p)
        end = out.index(b"\0", p + 8)
        name = out[p + 8:end].decode("ascii")
        streams.append([p, bytes(out[root + off:root + off + size]), name,
                        off])
        p = end + 1
        p += (4 - p % 4) % 4
    head = bytearray(out[root:p])

    us = next((s for s in streams if s[2] == "#US"), None)
    if us is None:
        raise ValueError("is longer than the old text, and the game file has "
                         "no table of text to add it to")
    heap = bytearray(us[1])
    moved = {}
    for index, text in sorted(longer.items()):
        moved[index] = len(heap)
        heap += _us_entry(text)
    if len(heap) >= 1 << 24:
        raise ValueError("is longer than the old text, and the game has no "
                         "room left for more text")
    heap += b"\0" * ((4 - len(heap) % 4) % 4)
    us[1] = bytes(heap)

    block = bytearray(head)
    for s in sorted(streams, key=lambda s: s[3]):
        block += b"\0" * ((4 - len(block) % 4) % 4)
        at = len(block)
        block += s[1]
        struct.pack_into("<II", block, s[0] - root, at, len(s[1]))
    block += b"\0" * ((4 - len(block) % 4) % 4)

    for off, code in asm.method_body_spans():
        try:
            walked = list(_walk(code))
        except (ValueError, struct.error):
            continue
        for at, op, arg in walked:
            if op == LDSTR and len(arg) == 4:
                index = struct.unpack("<I", arg)[0] & 0xFFFFFF
                if index in moved:
                    struct.pack_into("<I", out, off + at,
                                     0x70000000 | moved[index])

    place = _align(vsz, 4)
    new_vsz = place + len(block)
    new_rsz = _align(new_vsz, falign)
    body = bytes(out[raw:raw + place]).ljust(place, b"\0") + bytes(block)
    out = out[:raw] + bytearray(body.ljust(new_rsz, b"\0"))
    chars = struct.unpack_from("<I", out, last + 36)[0]
    chars = (chars & ~0x02000000) | 0x40000040   # kept, readable, data
    struct.pack_into("<II", out, last + 8, new_vsz, va)
    struct.pack_into("<II", out, last + 16, new_rsz, raw)
    struct.pack_into("<I", out, last + 36, chars)
    struct.pack_into("<I", out, opt + 56, _align(va + new_vsz, salign))
    struct.pack_into("<II", out, cli + 8, va + place, len(block))
    if struct.unpack_from("<I", out, opt + 64)[0]:
        struct.pack_into("<I", out, opt + 64, _pe_checksum(out, opt + 64))
    return out


def _pe_checksum(data, at):
    """The PE image checksum of *data* (its field at *at* left out)."""
    from array import array
    buf = bytearray(data)
    buf[at:at + 4] = b"\0\0\0\0"
    if len(buf) % 2:
        buf += b"\0"
    words = array("H")
    words.frombytes(bytes(buf))
    if words.itemsize != 2:
        raise ValueError("no 16-bit array")
    import sys
    if sys.byteorder == "big":
        words.byteswap()
    total = sum(words)
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return (total + len(data)) & 0xFFFFFFFF
