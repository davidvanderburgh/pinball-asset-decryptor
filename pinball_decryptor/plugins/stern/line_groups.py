"""PAD-2402 The translations a Spike 1, Spike 3 or SAM game carries, read without its line table.

Every Stern program since 2006 points at a line it shows with a group: five ``char*`` (English, German, French, Spanish,
Italian) and a zero word.  A Spike 2 game numbers its groups in a table (:mod:`.stock_lines`); the others are found here
by the groups' own shape: words of the file in a 32-bit program and a SAM image, relocations in a 64-bit program, whose
file does not hold its pointers.

Other lists of five names have that shape too (a high score table's names, error messages, "CHUCK E. / HELEN / MUNCH").
They stand alone, where the real ones follow each other in memory; a real one that stands alone still uses words the
others use in the same language, and a list of names does not.
"""

import re
from collections import Counter

import numpy as np

from .stock_lines import LANGS, _LONGEST, _contract

_N = 1 + len(LANGS)
_WORD = re.compile(r"[A-Za-z']{2,}")
_TEXT = re.compile(r"[\x20-\x7e\n]+")
#: "GrandChampion", "high_score_one": what the program calls something, not what it shows
_NAME = re.compile(r"\S*(?:_|[a-z][A-Z][a-z])\S*")


def _printable(raw, off):
    """Which of the file offsets *off* (-1: none) hold the first letter of a text."""
    ok = np.zeros(256, bool)
    ok[0x20:0x7f] = True
    ok[0x0a] = True
    out = off > 0
    out[out] = ok[np.frombuffer(raw, np.uint8)[off[out]]]
    return out


def _runs(is_text, zero):
    """Where five texts and a zero start, and nothing says the list began earlier."""
    n = len(is_text)
    if n <= _N:
        return []
    hit = zero[_N:].copy()
    for k in range(_N):
        hit &= is_text[k:n - _N + k]
    hit[1:] &= ~is_text[:n - _N - 1]
    return np.flatnonzero(hit).tolist()


def _words32(raw, loads):
    """``[(address, [file offset of each text])]`` of a program whose file holds its pointers."""
    out = []
    for off, va, size in loads:
        start = off + (-va) % 4
        n = (min(off + size, len(raw)) - start) // 4
        if n <= _N:
            continue
        a = np.frombuffer(raw, "<u4", n, start).astype(np.int64)
        to = np.full(n, -1, np.int64)
        for o, v, s in loads:
            here = (a >= v) & (a < v + min(s, len(raw) - o))
            to[here] = a[here] - v + o
        for i in _runs(_printable(raw, to), a == 0):
            out.append((va + start - off + 4 * i, to[i:i + _N].tolist()))
    return out


def _relocs64(raw):
    """The same of a 64-bit program, from its relocations."""
    from .stock_scan64 import Program64
    prog = Program64(raw)
    order = np.argsort(prog.rel_at, kind="stable")
    at, va = prog.rel_at[order].astype(np.int64), prog.rel_to[order].astype(np.int64)
    if not len(at):
        return []
    to = np.full(len(va), -1, np.int64)
    for o, v, size in ((s[0], s[1], s[2]) for s in prog.loads):
        here = (va >= v) & (va < v + size)
        to[here] = va[here] - v + o
    is_text = _printable(raw, to)
    n = len(at)
    if n < _N:
        return []
    hit = np.ones(n - _N + 1, bool)
    for k in range(_N):
        hit &= is_text[k:n - _N + 1 + k] & (at[k:n - _N + 1 + k] == at[:n - _N + 1] + 8 * k)
    out = []
    for i in np.flatnonzero(hit).tolist():
        first = int(at[i])
        if i and at[i - 1] == first - 8 and is_text[i - 1]:
            continue
        if prog.ptr(first + 8 * _N) is None and prog.u64(first + 8 * _N) == 0:
            out.append((first, to[i:i + _N].tolist()))
    return out


def keep(raw, assets_dir, log=None):
    """Extract's step: the translations of *raw* into the project.  Never raises."""
    from . import stock_lines
    try:
        stock_lines.save(assets_dir, read(raw))
    except Exception as e:                                      # noqa: BLE001 - Translate does without
        if log:
            log("Couldn't read the game's own translations (%s)." % e, "info")


def _spoken(text):
    return {w.upper() for w in _WORD.findall(text)}


def groups(raw):
    """Every group of game program *raw* (a Spike ELF or a SAM image), as its five texts, in memory order."""
    from . import sam_text
    from .progtext import _has_letter
    raw = bytes(raw)
    size = 4
    if raw[:4] != b"\x7fELF":
        found = _words32(raw, [(0, sam_text.BASE, sam_text._code_end(raw))])
    elif raw[4] == 2:
        found, size = _relocs64(raw), 8
    else:
        from .stock_scan import Program
        found = _words32(raw, [s[:3] for s in Program(raw).loads])

    def text(off):
        end = raw.find(b"\0", off, off + _LONGEST)
        s = raw[off:end].decode("latin1") if end > off else ""
        return s if _TEXT.fullmatch(s) else ""

    five = {}
    for va, offs in sorted(found):
        said = [text(o) for o in offs]
        if all(said) and _has_letter(said[0]) and not any(_NAME.fullmatch(s) or "_" in s for s in said):
            five[va] = said
    step = size * (_N + 1)
    near = {va for va in five if va - step in five or va + step in five}
    voc = [Counter() for _ in range(_N)]
    for va in near:
        said = five[va]
        for k in range(_N):
            if not k or said[k] != said[0]:
                voc[k].update(_spoken(said[k]))

    def vouched(said):
        return sum(any(voc[k][w] > voc[0][w] for w in _spoken(said[k])) for k in range(1, _N)) >= 2
    return [said for va, said in five.items() if len(set(said)) == 1 or va in near or vouched(said)]


def read(raw):
    """:func:`.stock_lines.read`'s answer for a program without a line table: ``{language: {English: translated}}``,
    "en" being the lines the game shows.  A line that says the same in all five languages counts as shown when it is in
    capitals (its ``%`` codes aside); the rest of those name lamps, coils and settings."""
    from .progtext import encode_text
    from .sam_text import _bare
    shown, said = {}, {lang: {} for lang in LANGS}
    for five in groups(raw):
        en = five[0]
        bare = _bare(en)
        if len(set(five)) > 1 or bare == bare.upper():
            shown.setdefault(en, True)
        for lang, words in zip(LANGS, five[1:]):
            if words != en and words.strip():
                said[lang].setdefault(en, Counter())[words] += 1
    fine_print = _contract(list(shown))
    out = {"en": {encode_text(en): encode_text(en) for en in shown if en not in fine_print}}
    for lang, lines in said.items():
        out[lang] = {encode_text(en): encode_text(got.most_common(1)[0][0]) for en, got in lines.items()
                     if en not in fine_print}
    return out
