"""PAD-2336 Translate, the on-screen half: which lines of a project are words a player reads, and how a translation
lands on every place the game shows one.  Plain functions over the Text tab's rows; no window here."""

from ..core.translate import plain
from . import text_rules as R

#: how a line lands, best first (the first five are ``plugins/stern/text_fit``'s answers)
FITS, SHRINK, MAYBE, LETTERS, LONG = "", "shrink", "maybe", "letters", "long"
CODES, SLOT = "codes", "slot"
_ORDER = (FITS, SHRINK, MAYBE, LETTERS, LONG, SLOT, CODES)
#: what may be ticked for the user
GOOD = (FITS, SHRINK)
#: a longer wording is kept while it is drawn at least this big, percent
_BIG = 85


class Line:
    """One English line and every row of the Text tab that holds it."""

    def __init__(self, en):
        self.en, self.rows, self.stand_ins = en, [], []


def lines(rows, shown=None, fitter=None, locked=lambda r: False):
    """The :class:`Line` s of *rows* there is something to translate in, in list order.

    Left out: a scene's names that it never draws, boxes the game writes over, lines it does not use, and, where
    *shown* (the lines the game program is known to show) says something, every other word of the program: its log
    messages and the names it finds things by must stay as they are.  So must a word of the program that is also the
    name of a text box (``fitter.names``): the game would look for a box that is not there, and crash."""
    names = getattr(fitter, "names", None) or ()
    drawn = getattr(fitter, "drawn", None) or (lambda path, original: True)
    out, boxes, scenes = {}, {}, []
    for r in rows:
        if R.row_is_scene(r) and drawn(r["path"], r["original"]):
            scenes.append(r)
            loose = R.stand_in_words(r["original"], True)
            boxes.setdefault(loose, []).append((r["path"], r["original"]))
            boxes.setdefault("\0" + loose.upper(), []).append((r["path"], r["original"]))
    keep = {id(r) for r in scenes}
    for r in rows:
        en = r.get("original") or ""
        scene = R.row_is_scene(r)
        if (r.get("unused") or R.row_part(r) or R.is_placeholder(en) or not any(c.isalpha() for c in en)
                or (scene and id(r) not in keep) or (not scene and shown and en not in shown) or (not scene and en in names) or locked(r)):
            continue
        line = out.get(en)
        if line is None:
            line = out[en] = Line(en)
            line.stand_ins = (boxes.get(R.stand_in_words(en, True))
                              or boxes.get("\0" + (R.format_words(en).upper() or "\0")) or [])
        line.rows.append(r)
    return list(out.values())


def _place(row, words, line, fitter, game=None):
    """``(state, words, percent)`` of *words* on one *row*."""
    if R.fill_in_message(row, words):
        return CODES, words, 100
    got = (fitter.check(row["path"], row["original"], words, line.stand_ins) if fitter is not None
           else {"words": words, "state": FITS if len(words) <= len(row["original"]) * 1.1 + 1 else MAYBE, "size": 100})
    if R.row_len(row, got["words"]) > R.row_budget(row):
        return SLOT, got["words"], 100
    held = game.held(row, got["words"]) if game else got["words"]
    if held is None:
        return CODES, words, 100
    return got["state"], held, got["size"]


def land(line, wordings, lang, fitter=None, game=None):
    """How the first of *wordings* that suits lands: ``{"to", "state", "size", "places": [(row, words, percent,
    state)]}``, state and size being the worst of its places.  *to* is as the game's letters spell it."""
    best = None
    for w in wordings:
        words = plain(w, lang)
        places = []
        for r in line.rows:
            state, said, size = _place(r, words, line, fitter, game)
            places.append((r, said, size, state))
        state = max((p[3] for p in places), key=_ORDER.index)
        size = min(p[2] for p in places)
        got = {"to": words, "state": state, "size": size, "places": places}
        rank = (_ORDER.index(state) if state not in GOOD else 0 if size >= _BIG else 1, 0 if size >= _BIG else -size)
        if best is None or rank < best[0]:
            best = (rank, got)
    return best[1] if best else None


def taken(line, landed=()):
    """Has the user already put words of their own on one of *line*'s rows?  *landed*: what Translate put there."""
    return any(R.is_edited(r) and r["replacement"] not in landed for r in line.rows)
