"""Read and patch Godot 4 compiled GDScript (``.gdc``, the token buffer).

Barrels of Fun ship their scripts as Godot's binary token form: ``GDSC``,
a u32 tokenizer version (100 for Godot 4.0-4.4, 101 for 4.5), a u32
decompressed size (0 = stored) and a zstd frame. Inside: the counts, the
identifier table (UTF-32, each byte XOR 0xB6), the constant table (Godot
``encode_variant``), token line and column maps, then the tokens. A token
is 8 bytes (u32 type | index << 8 | 0x80, u32 line) or 5 bytes (u8 type,
u32 line); IDENTIFIER and LITERAL tokens carry an index into the tables.

Changing a literal never moves a token: ``set_literal`` appends a new
constant and re-points the token's index, so line maps and token counts
stay as they were. Only the subset of Variant types a script literal can be
(nil, bool, int, float, String, StringName, NodePath) is handled.
"""
from __future__ import annotations

import struct

TOKEN_BYTE_MASK = 0x80
TOKEN_BITS = 8
TOKEN_MASK = 0x7F

# Token types that matter here; both versions share these numbers.
IDENTIFIER, LITERAL = 2, 3
MINUS, EQUAL = 23, 28
_NAMES_COMMON = (
    "EMPTY ANNOTATION IDENTIFIER LITERAL LESS LESS_EQUAL GREATER GREATER_EQUAL "
    "EQUAL_EQUAL BANG_EQUAL AND OR NOT AMPERSAND_AMPERSAND PIPE_PIPE BANG "
    "AMPERSAND PIPE TILDE CARET LESS_LESS GREATER_GREATER PLUS MINUS STAR "
    "STAR_STAR SLASH PERCENT EQUAL PLUS_EQUAL MINUS_EQUAL STAR_EQUAL "
    "STAR_STAR_EQUAL SLASH_EQUAL PERCENT_EQUAL LESS_LESS_EQUAL "
    "GREATER_GREATER_EQUAL AMPERSAND_EQUAL PIPE_EQUAL CARET_EQUAL IF ELIF ELSE "
    "FOR WHILE BREAK CONTINUE PASS RETURN MATCH WHEN AS ASSERT AWAIT BREAKPOINT "
    "CLASS CLASS_NAME CONST ENUM EXTENDS FUNC IN IS NAMESPACE PRELOAD SELF "
    "SIGNAL STATIC SUPER TRAIT VAR VOID YIELD BRACKET_OPEN BRACKET_CLOSE "
    "BRACE_OPEN BRACE_CLOSE PARENTHESIS_OPEN PARENTHESIS_CLOSE COMMA SEMICOLON "
    "PERIOD PERIOD_PERIOD").split()
_NAMES_TAIL = ("COLON DOLLAR FORWARD_ARROW UNDERSCORE NEWLINE INDENT DEDENT "
               "CONST_PI CONST_TAU CONST_INF CONST_NAN VCS_CONFLICT_MARKER "
               "BACKTICK QUESTION_MARK ERROR EOF").split()


def token_names(version: int) -> list:
    """Token type names, index = type number, for a tokenizer version."""
    mid = ["PERIOD_PERIOD_PERIOD"] if version >= 101 else []
    return _NAMES_COMMON + mid + _NAMES_TAIL


class GdcError(ValueError):
    pass


class NodePath(str):
    """A ``^"path"`` literal, kept apart from a plain String."""


class StringName(str):
    """A ``&"name"`` literal, kept apart from a plain String."""


def _pad4(n: int) -> int:
    return (4 - n % 4) % 4


def _dec_str(b: bytes, o: int):
    n = struct.unpack_from("<I", b, o)[0]
    s = b[o + 4:o + 4 + n].decode("utf-8")
    return s, o + 4 + n + _pad4(n)


def decode_variant(b: bytes, o: int):
    """(value, new offset) for one encode_variant record."""
    head = struct.unpack_from("<I", b, o)[0]
    typ, f64 = head & 0xFF, bool(head & (1 << 16))
    o += 4
    if typ == 0:
        return None, o
    if typ == 1:
        return bool(struct.unpack_from("<I", b, o)[0]), o + 4
    if typ == 2:
        if f64:
            return struct.unpack_from("<q", b, o)[0], o + 8
        return struct.unpack_from("<i", b, o)[0], o + 4
    if typ == 3:
        if f64:
            return struct.unpack_from("<d", b, o)[0], o + 8
        return struct.unpack_from("<f", b, o)[0], o + 4
    if typ == 4:
        s, o = _dec_str(b, o)
        return s, o
    if typ == 21:
        s, o = _dec_str(b, o)
        return StringName(s), o
    if typ == 22:
        nn = struct.unpack_from("<I", b, o)[0]
        if not nn & 0x80000000:
            raise GdcError("old-style NodePath constant")
        nn &= 0x7FFFFFFF
        ns, flags = struct.unpack_from("<II", b, o + 4)
        o += 12
        parts = []
        for _ in range(nn + ns):
            s, o = _dec_str(b, o)
            parts.append(s)
        names, subs = parts[:nn], parts[nn:]
        path = ("/" if flags & 1 else "") + "/".join(names)
        if subs:
            path += ":" + ":".join(subs)
        return NodePath(path), o
    raise GdcError("constant of Variant type %d is not handled" % typ)


def encode_variant(v) -> bytes:
    if v is None:
        return struct.pack("<I", 0)
    if isinstance(v, bool):
        return struct.pack("<II", 1, int(v))
    if isinstance(v, int):
        if -2**31 <= v < 2**31:
            return struct.pack("<Ii", 2, v)
        return struct.pack("<Iq", 2 | 1 << 16, v)
    if isinstance(v, float):
        if struct.unpack("<f", struct.pack("<f", v))[0] == v:
            return struct.pack("<If", 3, v)
        return struct.pack("<Id", 3 | 1 << 16, v)
    if isinstance(v, (StringName, str)) and not isinstance(v, NodePath):
        raw = v.encode("utf-8")
        typ = 21 if isinstance(v, StringName) else 4
        return struct.pack("<II", typ, len(raw)) + raw + b"\0" * _pad4(len(raw))
    raise GdcError("cannot write a %s constant" % type(v).__name__)


class Gdc:
    """One compiled script, decoded far enough to read and re-point literals."""

    def __init__(self, data: bytes):
        if len(data) < 12 or data[:4] != b"GDSC":
            raise GdcError("not a compiled GDScript")
        self.version, size = struct.unpack_from("<II", data, 4)
        if size:
            import zstandard
            body = zstandard.ZstdDecompressor().decompress(
                data[12:], max_output_size=size)
        else:
            body = data[12:]
        self.compressed = bool(size)
        self.names = token_names(self.version)
        nhead = 5 if self.version <= 100 else 4
        counts = struct.unpack_from("<%dI" % nhead, body, 0)
        self._counts = list(counts)
        n_id, n_const = counts[0], counts[1]
        n_lines = n_cols = counts[2]  # 4.4's fourth word is unused
        n_tok = counts[-1]
        o = 4 * nhead
        self.identifiers = []
        for _ in range(n_id):
            ln = struct.unpack_from("<I", body, o)[0]
            raw = bytes(x ^ 0xB6 for x in body[o + 4:o + 4 + ln * 4])
            self.identifiers.append(raw.decode("utf-32-le"))
            o += 4 + ln * 4
        self._ids_end = o
        self.constants = []
        for _ in range(n_const):
            v, o = decode_variant(body, o)
            self.constants.append(v)
        self._consts_end = o
        o += 8 * (n_lines + n_cols)
        self._maps = body[self._consts_end:o]
        self.types, self.args, self._wide = [], [], []
        for _ in range(n_tok):
            if body[o] & TOKEN_BYTE_MASK:
                word = struct.unpack_from("<I", body, o)[0]
                self.types.append(word & TOKEN_MASK)
                self.args.append(word >> TOKEN_BITS)
                self._wide.append(True)
                o += 8
            else:
                self.types.append(body[o])
                self.args.append(0)
                self._wide.append(False)
                o += 5
        if o != len(body):
            raise GdcError("token buffer has %d stray bytes" % (len(body) - o))
        self._body = bytearray(body)
        self._tok_start = self._consts_end + len(self._maps)
        self._new_consts = []

    # -- reading -------------------------------------------------------
    def name(self, i: int) -> str:
        return self.names[self.types[i]] if self.types[i] < len(self.names) else "?"

    def is_(self, i: int, name: str) -> bool:
        return 0 <= i < len(self.types) and self.name(i) == name

    def ident(self, i: int):
        return self.identifiers[self.args[i]] if self.types[i] == IDENTIFIER else None

    def literal(self, i: int):
        if self.types[i] != LITERAL:
            raise GdcError("token %d is not a literal" % i)
        return self.constants[self.args[i]]

    # -- patching ------------------------------------------------------
    def set_literal(self, i: int, value) -> None:
        """Point literal token ``i`` at ``value`` (a new constant)."""
        if self.types[i] != LITERAL or not self._wide[i]:
            raise GdcError("token %d is not a wide literal" % i)
        idx = len(self.constants)
        self.constants.append(value)
        self._new_consts.append(encode_variant(value))
        self.args[i] = idx
        off = self._tok_start + sum(8 if w else 5 for w in self._wide[:i])
        struct.pack_into("<I", self._body, off,
                         LITERAL | idx << TOKEN_BITS | TOKEN_BYTE_MASK)

    def to_bytes(self) -> bytes:
        counts = list(self._counts)
        counts[1] = len(self.constants)
        head = struct.pack("<%dI" % len(counts), *counts)
        body = (head + bytes(self._body[4 * len(counts):self._consts_end])
                + b"".join(self._new_consts) + bytes(self._body[self._consts_end:]))
        if self.compressed:
            import zstandard
            comp = zstandard.ZstdCompressor().compress(body)
            return b"GDSC" + struct.pack("<II", self.version, len(body)) + comp
        return b"GDSC" + struct.pack("<II", self.version, 0) + body


# -- dict-literal assignments -------------------------------------------
def _value_at(g: Gdc, i: int):
    """(value, literal token index or None, next index) for one value."""
    neg = False
    j = i
    if g.types[j] == MINUS and g.types[j + 1] == LITERAL:
        neg, j = True, j + 1
    if g.types[j] == LITERAL:
        v = g.constants[g.args[j]]
        if neg and isinstance(v, (int, float)) and not isinstance(v, bool):
            v = -v
        return v, (j, neg), j + 1
    if g.is_(j, "BRACKET_OPEN"):
        out, k = [], j + 1
        while not g.is_(k, "BRACKET_CLOSE"):
            if g.types[k] == LITERAL:
                out.append(g.constants[g.args[k]])
            elif not g.is_(k, "COMMA") and g.name(k) not in ("NEWLINE", "INDENT", "DEDENT"):
                return None, None, _skip_expr(g, i)
            k += 1
        return out, None, k + 1
    return None, None, _skip_expr(g, i)


def _skip_expr(g: Gdc, i: int) -> int:
    depth, k = 0, i
    while k < len(g.types):
        n = g.name(k)
        if n in ("BRACKET_OPEN", "BRACE_OPEN", "PARENTHESIS_OPEN"):
            depth += 1
        elif n in ("BRACKET_CLOSE", "BRACE_CLOSE", "PARENTHESIS_CLOSE"):
            if depth == 0:
                return k
            depth -= 1
        elif n == "COMMA" and depth == 0:
            return k
        k += 1
    return k


def dict_assignments(g: Gdc):
    """Every ``table["key"] = {"field": literal, ...}`` in the script.

    Yields (table, key, fields, spots): ``fields`` maps field name to its
    value (None for something not a plain literal), ``spots`` maps field
    name to (literal token index, negated) for the fields that can be set.
    """
    t = g.types
    for i in range(len(t) - 5):
        if (t[i] == IDENTIFIER and g.is_(i + 1, "BRACKET_OPEN") and t[i + 2] == LITERAL
                and g.is_(i + 3, "BRACKET_CLOSE") and t[i + 4] == EQUAL
                and g.is_(i + 5, "BRACE_OPEN")):
            key = g.constants[g.args[i + 2]]
            if not isinstance(key, str):
                continue
            fields, spots, k = {}, {}, i + 6
            while k < len(t) and not g.is_(k, "BRACE_CLOSE"):
                if g.name(k) in ("COMMA", "NEWLINE", "INDENT", "DEDENT"):
                    k += 1
                    continue
                if t[k] == LITERAL and g.is_(k + 1, "COLON"):
                    fname = g.constants[g.args[k]]
                    v, spot, k = _value_at(g, k + 2)
                    fields[fname] = v
                    if spot is not None:
                        spots[fname] = spot
                    continue
                k = _skip_expr(g, k) + 1
            yield g.ident(i), key, fields, spots


def attr_assignments(g: Gdc):
    """Every ``table.key.field = literal``: yields (table, key, field, value, spot)."""
    t = g.types
    for i in range(len(t) - 6):
        if (t[i] == IDENTIFIER and g.is_(i + 1, "PERIOD") and t[i + 2] == IDENTIFIER
                and g.is_(i + 3, "PERIOD") and t[i + 4] == IDENTIFIER
                and t[i + 5] == EQUAL):
            if i and g.is_(i - 1, "PERIOD"):
                continue
            v, spot, _ = _value_at(g, i + 6)
            if spot is not None:
                yield g.ident(i), g.ident(i + 2), g.ident(i + 4), v, spot


def set_value(g: Gdc, spot, value) -> None:
    """Write ``value`` at a spot from dict_/attr_assignments."""
    j, neg = spot
    if neg:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise GdcError("cannot write %r after a minus sign" % (value,))
        value = -value
    g.set_literal(j, value)
