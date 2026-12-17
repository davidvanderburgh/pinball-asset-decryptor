"""PAD-2140: factory settings of Spooky's Unity games (Halloween, Ultraman).

These games keep their settings in JSON files on the machine
(``/game/_machine_standard.json`` and friends, one per settings class).  On
start-up each class (``IOFeature.Load``) reads its saved file; when there is
none it reads ``/game/code/config/<same name>`` - shipped by the update - then
deletes it and saves.  So a ``config/_machine_*.json`` in the update becomes
a fresh machine's starting settings, and a machine with saved settings keeps
its own.

The stock values live only in each class's constructor in the game program
(``uptest/main_Data/Managed/Assembly-CSharp.dll``)::

    balls_per_game = new setting_options(new object[2] {1, 5}, 3, 1, "BALLS PER GAME");

``options`` is a ``{min, max}`` pair when ``increments`` > 0 (then ``which``
is the value itself) and a list of choices otherwise (then ``which`` is the
index).  :func:`read_rows` walks the constructor IL of each class with a
small ECMA-335 metadata reader and gives the tab's rows; :func:`bake_files`
writes the JSON files in the shape the game's own ``Save()`` writes.
"""
import json
import os
import struct

DLL_REL = "uptest/main_Data/Managed/Assembly-CSharp.dll"
CONFIG_DIR = "config"

# settings class -> (row group, file the game keeps it in)
CLASSES = (
    ("Machine_Standard", "Standard"),
    ("Machine_Pricing", "Pricing"),
    ("Machine_Replay", "Replay"),
    ("Game_Features", "Game features"),
)


def file_of(cls):
    return "_%s.json" % cls.lower()


# ---------------------------------------------------------------- metadata

class _Meta:
    """The bits of an ECMA-335 assembly the constructor walk needs."""

    def __init__(self, data):
        self.d = data
        self._pe()
        self._streams()
        self._tables()

    # -- PE / CLI header
    def _pe(self):
        d = self.d
        if d[:2] != b"MZ":
            raise ValueError("not a .NET program")
        pe = struct.unpack_from("<I", d, 0x3C)[0]
        if d[pe:pe + 4] != b"PE\0\0":
            raise ValueError("not a .NET program")
        nsec, = struct.unpack_from("<H", d, pe + 6)
        optsz, = struct.unpack_from("<H", d, pe + 20)
        opt = pe + 24
        magic, = struct.unpack_from("<H", d, opt)
        dirs = opt + (96 if magic == 0x10B else 112)
        cli_rva, _ = struct.unpack_from("<II", d, dirs + 14 * 8)
        self.secs = []
        s = opt + optsz
        for i in range(nsec):
            vsz, va, rsz, raw = struct.unpack_from("<IIII", d, s + i * 40 + 8)
            self.secs.append((va, max(vsz, rsz), raw))
        cli = self.off(cli_rva)
        md_rva, _ = struct.unpack_from("<II", d, cli + 8)
        self.md = self.off(md_rva)

    def off(self, rva):
        for va, sz, raw in self.secs:
            if va <= rva < va + sz:
                return rva - va + raw
        raise ValueError("bad RVA %#x" % rva)

    def _streams(self):
        d, m = self.d, self.md
        if struct.unpack_from("<I", d, m)[0] != 0x424A5342:
            raise ValueError("no .NET metadata")
        vlen, = struct.unpack_from("<I", d, m + 12)
        p = m + 16 + vlen
        n, = struct.unpack_from("<H", d, p + 2)
        p += 4
        self.st = {}
        for _ in range(n):
            o, sz = struct.unpack_from("<II", d, p)
            e = d.index(b"\0", p + 8)
            name = d[p + 8:e].decode("ascii")
            p = (e + 4) & ~3
            self.st[name] = (m + o, sz)

    # -- #~ tables (only what is needed to reach MemberRef)
    def _tables(self):
        d = self.d
        t, _ = self.st.get("#~") or self.st["#-"]
        hs = d[t + 6]
        valid, = struct.unpack_from("<Q", d, t + 8)
        p = t + 24
        self.rows = [0] * 64
        for i in range(64):
            if valid >> i & 1:
                self.rows[i], = struct.unpack_from("<I", d, p)
                p += 4
        if hs & 0x20:
            p += 4
        S = 4 if hs & 1 else 2
        G = 4 if hs & 2 else 2
        B = 4 if hs & 4 else 2

        def ix(tab):
            return 4 if self.rows[tab] > 0xFFFF else 2

        def cx(tabs, bits):
            return 4 if max(self.rows[x] for x in tabs) >= 1 << (16 - bits) else 2

        rs = cx((0x00, 0x1A, 0x23, 0x01), 2)
        tdr = cx((0x02, 0x01, 0x1B), 2)
        mrp = cx((0x02, 0x01, 0x1A, 0x06, 0x1B), 3)
        S_ = S
        layout = {
            0x00: [2, S_, G, G, G],
            0x01: [rs, S_, S_],
            0x02: [4, S_, S_, tdr, ix(0x04), ix(0x06)],
            0x03: [ix(0x04)],
            0x04: [2, S_, B],
            0x05: [ix(0x06)],
            0x06: [4, 2, 2, S_, B, ix(0x08)],
            0x07: [ix(0x08)],
            0x08: [2, 2, S_],
            0x09: [ix(0x02), tdr],
            0x0A: [mrp, S_, B],
        }
        self.tab = {}
        for i in range(0x0B):
            cols = layout[i]
            self.tab[i] = (p, cols, sum(cols))
            p += self.rows[i] * sum(cols)
        self.mrp_bits = 3

    def row(self, tab, i):
        """Columns of 1-based row *i* of table *tab*."""
        base, cols, size = self.tab[tab]
        p = base + (i - 1) * size
        out = []
        for c in cols:
            out.append(struct.unpack_from("<H" if c == 2 else "<I", self.d, p)[0])
            p += c
        return out

    def s(self, i):
        b, _ = self.st["#Strings"]
        return self.d[b + i:self.d.index(b"\0", b + i)].decode("utf-8", "replace")

    def _blob_at(self, heap, i):
        b, _ = self.st[heap]
        p = b + i
        n, p = _cint(self.d, p)
        return self.d[p:p + n]

    def blob(self, i):
        return self._blob_at("#Blob", i)

    def us(self, i):
        raw = self._blob_at("#US", i)
        return raw[:len(raw) & ~1].decode("utf-16-le")

    # -- names
    def type_name(self, i):
        return self.s(self.row(0x02, i)[1])

    def method_owner(self, mi):
        """TypeDef row that owns MethodDef row *mi*."""
        n = self.rows[0x02]
        owner = None
        for t in range(1, n + 1):
            if self.row(0x02, t)[5] <= mi:
                owner = t
            else:
                break
        return owner

    def method(self, tok):
        """(owner type name, method name, signature) of a call token."""
        tab, i = tok >> 24, tok & 0xFFFFFF
        if tab == 0x06:
            r = self.row(0x06, i)
            return self.type_name(self.method_owner(i)), self.s(r[3]), self.blob(r[4])
        if tab == 0x0A:
            cls, name, sig = self.row(0x0A, i)
            kind, idx = cls & 7, cls >> 3
            if kind == 0:
                owner = self.type_name(idx)
            elif kind == 1:
                owner = self.s(self.row(0x01, idx)[1])
            else:
                owner = "?"
            return owner, self.s(name), self.blob(sig)
        raise _Unknown("call token %#x" % tok)

    def field(self, tok):
        if tok >> 24 == 0x04:
            return self.s(self.row(0x04, tok & 0xFFFFFF)[1])
        if tok >> 24 == 0x0A:
            return self.s(self.row(0x0A, tok & 0xFFFFFF)[1])
        raise _Unknown("field token %#x" % tok)

    def ctor_code(self, type_name):
        """IL bytes of *type_name*'s instance constructor."""
        n = self.rows[0x02]
        for t in range(1, n + 1):
            r = self.row(0x02, t)
            if self.s(r[1]) != type_name:
                continue
            end = self.row(0x02, t + 1)[5] if t < n else self.rows[0x06] + 1
            for mi in range(r[5], end):
                m = self.row(0x06, mi)
                if self.s(m[3]) == ".ctor" and m[0]:
                    return self._body(self.off(m[0]))
        return None

    def _body(self, p):
        d = self.d
        if d[p] & 3 == 2:
            return d[p + 1:p + 1 + (d[p] >> 2)]
        size, = struct.unpack_from("<I", d, p + 4)
        hdr = (struct.unpack_from("<H", d, p)[0] >> 12) * 4
        return d[p + hdr:p + hdr + size]


class _Unknown(Exception):
    pass


def _cint(d, p):
    b = d[p]
    if b & 0x80 == 0:
        return b, p + 1
    if b & 0xC0 == 0x80:
        return (b & 0x3F) << 8 | d[p + 1], p + 2
    return (b & 0x1F) << 24 | d[p + 1] << 16 | d[p + 2] << 8 | d[p + 3], p + 4


def _sig(sig):
    """(has this, parameter count, returns a value) of a method signature."""
    cc = sig[0]
    p = 1
    if cc & 0x10:
        _, p = _cint(sig, p)
    n, p = _cint(sig, p)
    return bool(cc & 0x20), n, sig[p] != 0x01


class _Arr(list):
    pass


def _walk(meta, code):
    """The ``setting_options`` built in one constructor, in order:
    ``[(property, options, which, increments, display)]``."""
    st, out, p = [], [], 0
    pending = None
    i32 = lambda q: struct.unpack_from("<i", code, q)[0]
    while p < len(code):
        op = code[p]
        p += 1
        if op == 0x00:
            continue
        if 0x02 <= op <= 0x05:          # ldarg.0-3
            st.append("arg")
        elif 0x06 <= op <= 0x09:        # ldloc.0-3
            st.append(None)
        elif 0x0A <= op <= 0x0D:        # stloc.0-3
            st.pop()
        elif op in (0x11, 0x12):        # ldloc.s, ldloca.s
            p += 1
            st.append(None)
        elif op == 0x13:                # stloc.s
            p += 1
            st.pop()
        elif op == 0xFE and code[p] == 0x16:    # constrained. <type>
            p += 5
        elif op == 0x0E:                # ldarg.s
            p += 1
            st.append("arg")
        elif op == 0x14:
            st.append(None)
        elif 0x15 <= op <= 0x1E:        # ldc.i4.m1 .. ldc.i4.8
            st.append(op - 0x16)
        elif op == 0x1F:
            st.append(struct.unpack_from("<b", code, p)[0])
            p += 1
        elif op == 0x20:
            st.append(i32(p))
            p += 4
        elif op == 0x21:
            st.append(struct.unpack_from("<q", code, p)[0])
            p += 8
        elif op == 0x22:
            st.append(struct.unpack_from("<f", code, p)[0])
            p += 4
        elif op == 0x23:
            st.append(struct.unpack_from("<d", code, p)[0])
            p += 8
        elif op == 0x25:
            st.append(st[-1])
        elif op == 0x26:
            st.pop()
        elif op == 0x2A:
            break
        elif op == 0x72:                # ldstr
            st.append(meta.us(i32(p) & 0xFFFFFF))
            p += 4
        elif op in (0x28, 0x6F, 0x73):  # call, callvirt, newobj
            tok = i32(p) & 0xFFFFFFFF
            p += 4
            owner, name, sig = meta.method(tok)
            this, n, ret = _sig(sig)
            args = [st.pop() for _ in range(n)][::-1] if n else []
            if op == 0x73:
                if owner == "setting_options" and len(args) == 4:
                    pending = tuple(args)
                    st.append(pending)
                else:
                    st.append(None)
                continue
            if this:
                st.pop()
            if name.startswith("set_") and args and isinstance(args[0], tuple):
                out.append((name[4:],) + args[0])
            if ret:
                # Enum.ToString() on a constant: the name is not in the IL.
                st.append(None)
        elif op == 0x7D:                # stfld
            name = meta.field(i32(p) & 0xFFFFFFFF)
            p += 4
            v = st.pop()
            st.pop()
            if isinstance(v, tuple):
                out.append((name,) + v)
        elif op in (0x7B,):             # ldfld
            p += 4
            st.pop()
            st.append(None)
        elif op == 0x7E:                # ldsfld
            p += 4
            st.append(None)
        elif op == 0x80:                # stsfld
            p += 4
            st.pop()
        elif op == 0x8C:                # box
            p += 4
        elif op == 0x8D:                # newarr
            p += 4
            st.append(_Arr([None] * st.pop()))
        elif op == 0xA2:                # stelem.ref
            v, idx, arr = st.pop(), st.pop(), st.pop()
            if isinstance(arr, _Arr):
                arr[idx] = v
        elif op == 0x8E:                # ldlen
            st.pop()
            st.append(None)
        else:
            raise _Unknown("opcode %#x" % op)
    return out


def _label(text):
    t = " ".join(str(text).split())
    if t.isupper() or t == t.upper():
        t = t.capitalize()
        for w in ("Mb", "Sfx"):
            t = t.replace(" %s" % w.lower(), " " + w.upper())
            if t.startswith(w):
                t = w.upper() + t[len(w):]
        t = t.replace("(mins)", "(minutes)")
    return t


def _choice(v):
    s = str(v)
    return s.capitalize() if s.isupper() or s.islower() else s


def read_settings(dll_bytes):
    """``{class: [(property, options, which, increments, display)]}`` of the
    settings classes in a Halloween / Ultraman game program."""
    meta = _Meta(dll_bytes)
    found = {}
    for cls, _group in CLASSES:
        code = meta.ctor_code(cls)
        if code is None:
            continue
        try:
            found[cls] = _walk(meta, code)
        except (_Unknown, IndexError, KeyError, struct.error):
            continue
    return found


def rows_from(settings):
    rows = []
    for cls, group in CLASSES:
        for prop, options, which, inc, display in settings.get(cls, ()):
            if not isinstance(options, list) or not isinstance(which, int) \
                    or not isinstance(inc, int):
                continue
            row = {"name": "%s:%s" % (file_of(cls), prop),
                   "label": _label(display or prop), "group": group,
                   "help": ""}
            if inc > 0:
                if len(options) != 2 or not all(isinstance(v, int) for v in options):
                    continue
                lo, hi = options
                row.update(kind="number", min=lo, max=hi, step=inc,
                           default=which)
            else:
                if any(v is None for v in options) or not 0 <= which < len(options):
                    continue
                row.update(kind="enum", labels=[_choice(v) for v in options],
                           default=which, min=0, max=len(options) - 1, step=1)
            rows.append(row)
    return rows


def read_rows(project):
    """Rows of the game program inside extracted project folder *project*,
    or ``[]`` when there is none or it is not one of these games."""
    path = os.path.join(project, *DLL_REL.split("/"))
    if not os.path.isfile(path):
        return []
    with open(path, "rb") as f:
        data = f.read()
    try:
        return rows_from(read_settings(data))
    except (ValueError, IndexError, KeyError, struct.error):
        return []


def bake_files(project, values):
    """``{config/<file>: bytes}`` carrying *values* (``{row name: int}``),
    one file per settings class with a changed value.  Each file lists every
    setting of its class, as the game's ``Save()`` writes them, so the game
    reads the stock value for every row that was not changed."""
    path = os.path.join(project, *DLL_REL.split("/"))
    if not values or not os.path.isfile(path):
        return 0, {}
    with open(path, "rb") as f:
        settings = read_settings(f.read())
    out = {}
    n = 0
    for cls, _group in CLASSES:
        fname = file_of(cls)
        mine = {k.split(":", 1)[1]: v for k, v in values.items()
                if k.startswith(fname + ":")}
        if not mine:
            continue
        doc = {"filename": fname}
        for prop, options, which, inc, display in settings.get(cls, ()):
            if not isinstance(options, list) or None in options:
                continue    # choices the game builds at run time: leave stock
            if prop in mine:
                lo = options[0] if inc > 0 else 0
                hi = options[1] if inc > 0 else len(options) - 1
                v = int(mine[prop])
                if lo <= v and (v <= hi or (inc > 0 and hi == 0)):
                    which = v
                    n += 1
            value = which if inc > 0 else options[which]
            doc[prop] = {"options": list(options), "increments": inc,
                         "which": which, "display_string": display,
                         "value": value}
        out["%s/%s" % (CONFIG_DIR, fname)] = json.dumps(doc, indent=2).encode()
    return n, out
