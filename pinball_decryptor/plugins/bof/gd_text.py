"""PAD-2140: the settings dictionaries of a GDScript *source* file.

Godot games that ship their scripts as plain ``.gd`` text (Spooky's Looney
Tunes, Godot 4.1) fill their settings and default high scores exactly as the
compiled Barrels of Fun scripts do (:mod:`gdc_tokens`)::

    feature["toon_select_time"] = {
        "type": "INT", "min_value": 0, "max_value": 30, "increments": 1,
        "current": 5, "display_string": "TOON SELECTING TIMER", "default": 5}

This module gives the same three calls as :mod:`gdc_tokens` -
:func:`dict_assignments`, :func:`attr_assignments` and :func:`set_value` -
over a :class:`GdText`, so the settings code serves both.  A *spot* here is
the ``(start, end)`` character span of a literal (a leading minus included);
:meth:`GdText.to_bytes` writes every :func:`set_value` into the text.
"""
from __future__ import annotations

import json
import re


class GdTextError(ValueError):
    pass


class GdText:
    def __init__(self, data):
        if isinstance(data, (bytes, bytearray)):
            data = bytes(data).decode("utf-8")
        self.text = data
        self._edits = {}                    # (start, end) -> new literal text

    def to_bytes(self):
        out = self.text
        for (a, b), new in sorted(self._edits.items(), reverse=True):
            out = out[:a] + new + out[b:]
        return out.encode("utf-8")


# -- a small tokenizer: what a literal dictionary needs -----------------------
_TOKEN = re.compile(r"""
    (?P<ws>[ \t\r\n]+|\\\r?\n)
  | (?P<comment>\#[^\n]*)
  | (?P<str>"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*')
  | (?P<num>(?:0x[0-9A-Fa-f_]+|0b[01_]+|(?:\d[\d_]*)?\.?\d[\d_]*(?:[eE][-+]?\d+)?))
  | (?P<name>[A-Za-z_]\w*)
  | (?P<op>[{}\[\](),:=\-+.&])
  | (?P<other>.)
""", re.X)


def _tokens(text, pos):
    """``(kind, value, start, end)`` from *pos* on, whitespace and comments
    left out."""
    for m in _TOKEN.finditer(text, pos):
        kind = m.lastgroup
        if kind in ("ws", "comment"):
            continue
        yield kind, m.group(), m.start(), m.end()


_UNKNOWN = object()


def _string(tok):
    body = tok[1:-1]
    if tok[0] == "'":
        body = body.replace('\\\'', "'").replace('"', '\\"')
    try:
        return json.loads('"%s"' % body)
    except ValueError:
        return body


def _number(tok):
    t = tok.replace("_", "")
    if t.lower().startswith(("0x", "0b")):
        return int(t, 0)
    if any(c in t for c in ".eE"):
        return float(t)
    return int(t)


class _Parser:
    def __init__(self, text, pos):
        self.toks = _tokens(text, pos)
        self.peeked = None

    def next(self):
        if self.peeked is not None:
            t, self.peeked = self.peeked, None
            return t
        return next(self.toks, (None, None, None, None))

    def peek(self):
        if self.peeked is None:
            self.peeked = next(self.toks, (None, None, None, None))
        return self.peeked

    def value(self):
        """``(value, (start, end) or None)``: the span only for a plain
        literal (a number, a string, true / false), which is what a bake may
        rewrite."""
        kind, tok, a, b = self.next()
        if tok == "-":
            k2, t2, _a2, b2 = self.next()
            if k2 == "num":
                return -_number(t2), (a, b2)
            return _UNKNOWN, None
        if kind == "num":
            return _number(tok), (a, b)
        if kind == "str":
            return _string(tok), (a, b)
        if kind == "name":
            if tok in ("true", "false"):
                return tok == "true", (a, b)
            if tok == "null":
                return None, (a, b)
            self._skip_call()
            return _UNKNOWN, None
        if tok == "[":
            items = []
            while True:
                if self.peek()[1] == "]":
                    self.next()
                    return items, None
                v, _s = self.value()
                items.append(v)
                sep = self.next()[1]
                if sep == "]":
                    return items, None
                if sep != ",":
                    raise GdTextError("bad list")
        if tok == "{":
            d, _spots = self.dict_body()
            return d, None
        if tok == "&":                       # &"StringName"
            v, _s = self.value()
            return v, None
        raise GdTextError("unexpected %r" % tok)

    def _skip_call(self):
        """An expression such as ``Vector2(1, 2)`` or ``a.b``: skip it."""
        while True:
            t = self.peek()[1]
            if t == ".":
                self.next()
                self.next()
                continue
            if t in ("(", "["):
                close = ")" if t == "(" else "]"
                depth = 0
                while True:
                    tt = self.next()[1]
                    if tt is None:
                        return
                    if tt in ("(", "["):
                        depth += 1
                    elif tt in (")", "]"):
                        depth -= 1
                        if depth == 0:
                            break
                continue
            return

    def dict_body(self):
        """After the ``{``: ``(fields, spots)``."""
        fields, spots = {}, {}
        while True:
            kind, tok, _a, _b = self.next()
            if tok == "}":
                return fields, spots
            if tok == ",":
                continue
            if kind == "str":
                key = _string(tok)
            elif kind == "name":
                key = tok
            else:
                raise GdTextError("bad dictionary key %r" % tok)
            sep = self.next()[1]
            if sep not in (":", "="):
                raise GdTextError("bad dictionary entry")
            v, span = self.value()
            if v is not _UNKNOWN:
                fields[key] = v
                if span is not None:
                    spots[key] = span


_DICT_START = re.compile(r'^[ \t]*(\w+)\[\s*"([^"\n]+)"\s*\]\s*=\s*\{', re.M)
_ATTR = re.compile(r'^[ \t]*(\w+)(?:\.(\w+)|\[\s*"([^"\n]+)"\s*\])'
                   r'(?:\.(\w+)|\[\s*"([^"\n]+)"\s*\])\s*=(?!=)', re.M)


def dict_assignments(g):
    """``(table, key, fields, spots)`` for every ``table["key"] = {...}``."""
    for m in _DICT_START.finditer(g.text):
        p = _Parser(g.text, m.end())
        try:
            fields, spots = p.dict_body()
        except GdTextError:
            continue
        yield m.group(1), m.group(2), fields, spots


def attr_assignments(g):
    """``(table, key, field, value, spot)`` for every ``table.key.field = v``
    (or the ``["key"]["field"]`` spelling) set to a plain literal."""
    for m in _ATTR.finditer(g.text):
        p = _Parser(g.text, m.end())
        try:
            v, span = p.value()
        except GdTextError:
            continue
        if v is _UNKNOWN or span is None:
            continue
        yield (m.group(1), m.group(2) or m.group(3), m.group(4) or m.group(5),
               v, span)


def literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        r = repr(value)
        return r if any(c in r for c in ".eEn") else r + ".0"
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    raise GdTextError("can't write %r" % (value,))


def set_value(g, spot, value):
    g._edits[tuple(spot)] = literal(value)
