"""PAD-2336 The translations a Stern game already carries.

A Spike 2 game's numbered lines are a table, five ``char*`` a line (English, German, French, Spanish, Italian) and a zero
(:func:`.text_modes.find_table`).  Most lines point all five at the English, but some hundreds a game are translated:
"SHOOT AGAIN" / "SCHIESS WEITER".  Extract keeps those beside the project's text, so a translation can use the words
Stern chose without the card at hand.  Every line of the table is kept, translated or not: it is what tells a line the
game shows from a word its program only works with.  The other eras' games are read by :mod:`.line_groups`.
"""

import csv
import os
import re
from collections import Counter

FILENAME = os.path.join("text", "stock_lines.tsv")
#: the pointers of a line after its English one
LANGS = ("de", "fr", "es", "it")
_LONGEST = 1024
#: words of the online play agreement, which sits in the table a screen's line to an entry: a contract is not
#: something to translate a line at a time
_LEGAL = re.compile(r"\b(?:AGREEMENT|LICENSED?|AUTHORIZED|STERN PINBALL (?:SOFTWARE|MACHINE)|COPYRIGHT)\b", re.I)


def _contract(lines):
    """The lines of the agreement among *lines* (in table order): a stretch full of its words."""
    hits = [i for i, s in enumerate(lines) if _LEGAL.search(s)]
    out, run = set(), []
    for i in hits + [len(lines) + 1000]:
        if run and i - run[-1] > 12:
            if len(run) >= 12:
                out.update(lines[run[0]:run[-1] + 1])
            run = []
        run.append(i)
    return out


def read(raw, table_va, count, shown=()):
    """``{language: {English: translated}}`` ("en": every line, as itself) of the line table at *table_va* in game program *raw*.  A pointer that is
    the English one again, or the same words, says nothing.  Two translations of one line: the commoner.  *shown*: other
    lines the program points at once a language; those in capitals are display lines too, the rest name its lamps, coils
    and settings.  Text is in the project's form (:func:`.progtext.encode_text`)."""
    from .progtext import encode_text
    from .stock_scan import Program
    from .text_modes import ENTRY_WORDS
    prog = Program(raw)
    said = {lang: {} for lang in LANGS}
    lines = said["en"] = {}

    def text(va):
        off = prog.va2off(va) if va else None
        if off is None:
            return ""
        end = raw.find(b"\0", off, off + _LONGEST)
        return raw[off:end].decode("latin1") if end > off else ""

    for i in range(count):
        entry = prog.word(table_va + 4 * i)
        if not entry:
            continue
        ptrs = [prog.word(entry + 4 * k) for k in range(ENTRY_WORDS - 1)]
        english = text(ptrs[0])
        if not english.strip():
            continue
        lines[english] = Counter((english,))
        for lang, va in zip(LANGS, ptrs[1:]):
            words = text(va) if va and va != ptrs[0] else ""
            if words.strip() and words != english:
                said[lang].setdefault(english, Counter())[words] += 1
    fine_print = _contract(list(lines))
    foreign = {w for lang in LANGS for got in said[lang].values() for w in got}
    for s in shown:
        if s not in foreign and any(c.isalpha() for c in s) and s == s.upper():
            lines.setdefault(s, Counter((s,)))
    out = {}
    for lang, lines in said.items():
        lines = {en: got.most_common(1)[0][0] for en, got in lines.items() if en not in fine_print}
        # a line with a tab in it lays itself out in columns; the project's text list has none of those
        out[lang] = {encode_text(en): encode_text(w) for en, w in lines.items() if not re.search(r"[\t\r]", en + w)}
    return out


def _cell(s):
    return s.replace("\t", " ").replace("\r", "").replace("\n", " ")


def save(assets_dir, said):
    """Keep :func:`read`'s answer in the project; an empty one too, so the card is not read again for it."""
    path = os.path.join(assets_dir, FILENAME)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    lines = sorted({en for got in said.values() for en in got})
    with open(path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
        f.write("\t".join(("en",) + LANGS) + "\n")
        for en in lines:
            f.write("\t".join(_cell(s) for s in [en] + [said.get(lang, {}).get(en, "") for lang in LANGS]) + "\n")
    os.replace(path + ".tmp", path)


def load(assets_dir):
    """What :func:`save` kept, or None when the project has none."""
    try:
        with open(os.path.join(assets_dir, FILENAME), encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f, delimiter="\t", quoting=csv.QUOTE_NONE))
    except (OSError, csv.Error, UnicodeDecodeError):
        return None
    said = {lang: {} for lang in LANGS + ("en",)}
    for row in rows[1:]:
        said["en"][row[0]] = row[0]
        for lang, words in zip(LANGS, row[1:]):
            if words:
                said[lang][row[0]] = words
    return said


def _by_groups(assets_dir, era):
    """:func:`from_card` for a game without a line table (:mod:`.line_groups`)."""
    from ...core.extract_source import read_extract_source
    from . import line_groups
    src = (read_extract_source(assets_dir) or {}).get("input_path")
    if not src or not os.path.isfile(src):
        return None
    # parity: dispatch, a SAM game is one ROM image, the others a program on a card
    if era == "sam":
        from .sam_audio import read_image
        raw = read_image(src)[0]
    else:
        from .title_reader import game_program
        raw = game_program(src)[2]
    said = line_groups.read(raw)
    save(assets_dir, said)
    return said


def from_card(assets_dir, era="spike2"):
    """Read them off the card this project was extracted from (one extracted before they were kept) and keep them.
    None when the card is not there any more."""
    # parity: dispatch, only a Spike 2 program numbers its lines in a table
    if era != "spike2":
        return _by_groups(assets_dir, era)
    from . import engine
    raw = engine.project_game_program(assets_dir)
    if raw is None:
        return None
    from . import progtext
    ctx = {}
    progtext.enumerate_program_strings(raw, modes=True, ctx=ctx)
    said = read(raw, *ctx.get("table", (0, 0)), shown=ctx.get("shown", ()))
    save(assets_dir, said)
    return said


def stock_lines(assets_dir, lang, era="spike2"):
    """``{English: translated}`` for this project's game ("en": every line the game shows), ``{}`` when nothing is known."""
    said = load(assets_dir)
    if said is None:
        try:
            said = from_card(assets_dir, era)
        except Exception:                               # noqa: BLE001 - a card half there: do without
            said = None
    return (said or {}).get(lang, {})
