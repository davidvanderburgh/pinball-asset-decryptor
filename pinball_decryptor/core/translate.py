"""PAD-2336 The game in your language: what to propose for a game's words, and what the user made of it.

Three sources, the first that knows a line wins:

* the game's own translation of it, where the maker shipped one (``stock``, from the plugin);
* the phrasebook, ``core/phrases/<lang>.json``: pinball talk a general model gets wrong ("Lock is lit"), as whole lines
  and as patterns with an ``{x}`` in them;
* the translation model (:mod:`.translate_model`), which is good at sentences and poor at capitals and jargon.

Nothing here knows a maker, a window or a file format of a game.
"""

import json
import os
import re
import unicodedata
from collections import Counter

from .text_manifest import fill_in_codes

FILENAME = "translation.json"

#: language -> its name, and its name for itself
LANGS = {
    "de": ("German", "Deutsch"),
    "fr": ("French", "Français"),
    "es": ("Spanish", "Español"),
    "it": ("Italian", "Italiano"),
}

GAME, PHRASEBOOK, MODEL = "game", "phrasebook", "model"
#: why a proposal wants a look
UNSURE, CODES = "unsure", "codes"

#: under this mean log-probability a piece, the model is guessing
SURE = -0.75
#: the same for a lone word, which has nothing around it to go by; and where it is only making things up
SURE_WORD, NONSENSE = -0.3, -1.6

#: what the game fills in as it plays, or reads as a mark of its own: kept as it is, in order
_CODE = re.compile(r"%P\d+(?:/[^/%]*)*/%|%[-+ #0,']*\d*(?:\.\d+)?(?:hh|h|ll|l|z|j|t)?[diouxXeEfgGcsp]|%%"
                   r"|<[^<>\s]{1,24}>|\{[^{}\s]{0,24}\}|\[[^\[\]\s]{1,24}\]|&\w+;|\\t|\t")
_TOKEN = re.compile(r"<\s*(\d+)\s*>")
_END = re.compile(r"[\s!.?:]+$")
_WORD = re.compile(r"[^\W\d_]+(?:['’][^\W\d_]+)*")
_BREAK = re.compile(r"\\n|\n")


def _half(mfr, tab):
    caps = getattr(mfr, "capabilities", None)
    return bool(getattr(caps, "translate", False) and getattr(caps, tab, False))


def text_offered(mfr):
    """Whether the Text tab translates *mfr*'s on-screen lines."""
    return _half(mfr, "replace_text")


def audio_offered(mfr):
    """Whether the Audio tab translates *mfr*'s callouts."""
    return _half(mfr, "replace_audio")


def offered(mfr):
    """Whether *mfr*'s games can be translated, on either tab: the maker says so, and has the tab."""
    return text_offered(mfr) or audio_offered(mfr)


# -- spelling ---------------------------------------------------------------------
_SPELL = {"de": {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}}
_SIGNS = {"¿": "", "¡": "", "’": "'", "‘": "'", "“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "–": "-", "—": "-",
          "…": "...", "œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "\u00a0": " ", "\u202f": " "}


def plain(text, lang):
    """*text* in the letters a game's fonts have: no accents, as the makers spell their own translations."""
    spell = _SPELL.get(lang, {})
    out = []
    for i, c in enumerate(text):
        got = spell.get(c)
        if got is None:
            got = _SIGNS.get(c)
        elif c.isupper() and (text[i + 1:i + 2].isupper() or text[max(0, i - 1):i].isupper()):
            got = got.upper()
        if got is None:
            got = c if ord(c) < 128 else "".join(
                x for x in unicodedata.normalize("NFKD", c) if ord(x) < 128)
        out.append(got)
    return "".join(out)


def is_caps(text, codes=_CODE):
    letters = [c for c in codes.sub("", text.replace("\\n", " ")) if c.isalpha()]
    return bool(letters) and all(c.isupper() for c in letters)


# -- what the game fills in ---------------------------------------------------------
def shield(text, codes=_CODE):
    """``(text with <1> <2> … for what must stay, [what they stand for])``."""
    kept = []

    def keep(m):
        kept.append(m.group(0))
        return "<%d>" % len(kept)
    return codes.sub(keep, text), kept


def unshield(text, kept):
    """*text* with its marks put back, or None when one was lost, doubled or moved past another."""
    if [int(n) for n in _TOKEN.findall(text)] != list(range(1, len(kept) + 1)):
        return None
    return _TOKEN.sub(lambda m: kept[int(m.group(1)) - 1], text)


class GameWords:
    """What a maker knows of the lines in its own games' files (``Manufacturer.game_words``, PAD-2402)."""
    codes = None        #: the marks its lines hold for what the game fills in, where they are not the usual ones

    def leaves(self, row):
        """Is text line *row* one to leave alone: a word the program also compares, or a line in another language?"""
        return False

    def held(self, row, words):
        """*words* as the game's file will hold them in *row*'s place, or None when its Write would refuse them."""
        return words


# -- names ------------------------------------------------------------------------
def names_in(sentences, title=""):
    """Words that are names in this game: those of its *title*, and those the callouts write with a capital in the
    middle of a sentence, twice or more and more often than without one.  Upper case -> as written."""
    big, small = Counter(), Counter()
    for s in sentences:
        if is_caps(s):
            continue
        for part in re.split(r"[.!?:]\s*", s):
            for w in _WORD.findall(part)[1:]:
                (big if w[0].isupper() else small)[w] += 1
    low = Counter()
    for w, n in small.items():
        low[w.upper()] += n
    out = {w.upper(): w for w, n in big.items() if n >= 2 and n > low[w.upper()] and len(w) > 2}
    for w in _WORD.findall(title or ""):
        if len(w) > 3:
            out.setdefault(w.upper(), w.capitalize())
    return out


# -- the phrasebook -----------------------------------------------------------------
def _key(text):
    return _END.sub("", " ".join(text.upper().replace("’", "'").split()))


#: words that make an ``{x}`` more than the name of a thing: "SHOOT RAMPS TO POWER UP"
_CLAUSE = frozenset(("TO", "AND", "OR", "IS", "ARE", "IT", "YOU", "YOUR", "FOR", "BEFORE", "WHEN", "UNTIL", "AT", "IN", "ON",
                     "FROM", "WITH", "THIS", "THAT", "NOT", "NO", "THE", "A", "AN", "OF", "BY", "HAS", "HAVE", "WILL", "NOW",
                     "I", "WE", "THEY", "HE", "SHE", "ALL"))


def _thing(part):
    """Is *part* a thing's name, that can stand in a pattern without a sentence round it?"""
    words = part.split()
    return len(words) <= 4 and not re.search(r"[,;!?]", part) and not _CLAUSE.intersection(words)


class Phrasebook:
    """``{English: wording}`` with ``{x}`` patterns.  A wording is a string, or a list with shorter ones after it."""

    def __init__(self, entries):
        self.lines, pats = {}, []
        for en, said in entries.items():
            said = [said] if isinstance(said, str) else list(said)
            if "{x}" in en:
                a, b = _key(en.replace("{x}", "\0")).split("\0")
                pats.append((len(a) + len(b), re.compile("%s(.+?)%s$" % (re.escape(a), re.escape(b))), said))
            else:
                self.lines[_key(en)] = said
        self.patterns = [(p, said) for _n, p, said in sorted(pats, key=lambda e: -e[0])]

    @classmethod
    def load(cls, lang):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "phrases", lang + ".json")
        with open(path, encoding="utf-8") as f:
            return cls(json.load(f))

    def find(self, text, inner):
        """Every wording for *text*, longest first, or None.  *inner(part)* gives the wordings for an ``{x}``."""
        key = _key(text)
        if key in self.lines:
            return list(self.lines[key])
        for pat, said in self.patterns:
            m = pat.match(key)
            if m and _thing(m.group(1)):
                part = inner(m.group(1))
                if part:
                    return ([said[0].replace("{x}", part[0])]
                            + [s.replace("{x}", part[-1]) for s in (said[1:] or (said if len(part) > 1 else []))])
        return None


#: the gap between two columns of a line (or a blank line, or an indent), and the break between two of its lines
_GAP = re.compile(r"(?<=\S)((?:\\n|\n)(?:(?:\\n|\n)+ *| +)| {2,})(?=\S)")
_SEAM = re.compile(r"(\\n|\n)")


# -- proposing --------------------------------------------------------------------
def spread(words, lines):
    """*words* over *lines* lines, as even as they go."""
    words = words.split()
    lines = min(lines, len(words))
    if lines < 2:
        return [" ".join(words)]
    best = {(0, 0): (0, [])}
    for k in range(1, lines + 1):
        for j in range(k, len(words) + 1):
            for i in range(k - 1, j):
                if (k - 1, i) in best:
                    part = " ".join(words[i:j])
                    cost = max(best[k - 1, i][0], len(part))
                    if (k, j) not in best or cost < best[k, j][0]:
                        best[k, j] = (cost, best[k - 1, i][1] + [part])
    return best[lines, len(words)][1]


#: loan words and names of parts, which need no other article in the languages here
JARGON = ("FLIPPERS", "MULTIBALL", "SUPER JACKPOT", "JACKPOT", "JACKPOTS", "SKILL SHOT", "SPINNER", "SCOOP", "COMBO",
          "HURRY-UP", "HURRY UP", "BUMPERS", "POP BUMPERS", "EXTRA BALL", "ORBIT", "ORBITS", "TILT")

_DU = {"treffen": "triff", "nehmen": "nimm", "geben": "gib", "sehen": "sieh", "sprechen": "sprich", "werfen": "wirf",
       "lesen": "lies", "helfen": "hilf", "seien": "sei", "brechen": "brich", "vergessen": "vergiss", "essen": "iss",
       "halten": "halte", "tun": "tu", "zerbrechen": "zerbrich", "betreten": "betritt", "sterben": "stirb"}
_SIE = re.compile(r"(^\W*|[.!?:,]\s+|\b(?:und|oder|bitte)\s+)([^\W\d_]+(?:en|ern|eln|tun)) Sie\b", re.I)


def _du(verb):
    low = verb.lower()
    got = _DU.get(low)
    if got is None:
        if low.endswith("eln"):
            got = low[:-3] + "le"
        elif low.endswith("ern"):
            got = low[:-1] + "e"
        else:
            got = low[:-1]                      # "drücke", "rette", "zerstöre": the form that is right for every verb
    return got[0].upper() + got[1:] if verb[0].isupper() else got


def familiar(text):
    """German commands said to a friend, as a pinball machine talks: "Drücken Sie" -> "Drücke"."""
    return _SIE.sub(lambda m: m.group(1) + _du(m.group(2)), text)


#: a table's shorthand, in words the model knows ("draining" came back as waste water)
_CLEAR = [(re.compile(r"\b(?:%s)(?!\w)" % a, re.I), b) for a, b in (
    (r"(?:shoot|hit)(?= (?:flashing|lit|center|left|right|green|red|blue|yellow|orange|purple|white|big|main|upper|lower)"
     r"\b(?!.*\bor\b)(?!.*s\b))", "hit the"),
    ("shoot", "hit"), ("draining", "losing the ball"), ("drain", "lose the ball"), ("drained", "lost"),
    (r"locking(?= (?:\d+ )?balls?\b)", "catching"), (r"lock(?= (?:\d+ |the )?balls?\b)", "catch"),
    # "light" as a thing to do ("SHOOT RAMP TO LIGHT BATTLE" came back as an easy fight)
    (r"to light(?= \w)(?! up\b)", "to activate"), (r"(?:(?<=^)|(?<=and )|(?<=[+&] ))lights?(?= \w)(?! (?:is|are|up|show)\b)", "activate"),
    (r"cab\.", "cabinet"), ("lit", "lit up"), ("perk", "bonus"), ("mins", "minutes"), ("secs?", "seconds"), ("saucer", "flying saucer"),
    ("vs?[.]?", "against"), ("power-?ups?", "bonus"))]


def clear(text):
    for pat, said in _CLEAR:
        text = pat.sub(said, text)
    return text


_PLURAL = re.compile(r"%P(\d+)/([^/%]*)/([^/%]*)/%")


def _plural(one, many, number):
    """*one* and *many*, two wordings of a line, as one line with a plural marker where they differ; or None."""
    a, b = one.split(" "), many.split(" ")
    head = 0
    while head < min(len(a), len(b)) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < min(len(a), len(b)) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    x, y = " ".join(a[head:len(a) - tail]), " ".join(b[head:len(b) - tail])
    if not x and not y or max(x.count(" "), y.count(" ")) > 1:   # one wording for both: the marker still has to be there
        return many + "%%P%s///%%" % number
    n = 0
    while n < min(len(x), len(y)) and x[n] == y[n]:
        n += 1
    ends = (x[n:], y[n:])
    if any(c in e for e in ends for c in "%/"):
        return None
    return " ".join(b[:head] + ["%s%%P%s/%s/%s/%%" % (x[:n], number, *ends)] + b[len(b) - tail:])


class Proposer:
    """Proposals for one game in one language.  *model(text)* -> ``(words, how sure)``, or None to go without."""

    def __init__(self, lang, stock=None, book=None, model=None, names=None, codes=None):
        self.lang = lang
        self.codes = codes or _CODE
        self.stock = {_key(_BREAK.sub(" ", k)): v for k, v in (stock or {}).items()}
        self.book = book if book is not None else Phrasebook.load(lang)
        self.model = model
        self.names = names or {}
        self._done = {}
        # pinball words the model gets wrong inside a sentence ("flippers" -> "Flossen"): it is given a mark instead
        self._jargon = {w: self.book.lines[w][-1] for w in JARGON if w in self.book.lines}
        self._jargon_at = re.compile(r"\b(%s)\b" % "|".join(
            sorted(map(re.escape, self._jargon), key=len, reverse=True)), re.I) if self._jargon else None

    def propose(self, text):
        """``{"text", "short": [shorter wordings], "source", "look"}``, or None when *text* has nothing to translate.
        The words are spelled properly; see :func:`plain` for the screen."""
        if text not in self._done:
            self._done[text] = self._propose(text)
        return self._done[text]

    def _alone(self, text):
        """Nothing here is a word to translate: numbers, codes, names, a file's name."""
        bare = _TOKEN.sub(" ", self.codes.sub(" ", text))
        words = _WORD.findall(bare)
        if not any(len(w) > 1 for w in words):
            return True
        if re.fullmatch(r"\S*[_/\\]\S*|\S+\.\w{2,4}|[a-z]+\d+|\w*\d[a-z]{3,}", bare.strip()):
            return True
        return all(len(w) < 2 or w.upper() in self.names for w in words)

    def _plurals(self, text):
        """A line with a plural in it (``%d SHOT%P1//S/% LEFT``), said for one and for many; None = can't be."""
        found = list(_PLURAL.finditer(text))
        if not found or len({m.group(1) for m in found}) > 1:
            return None
        one, many = (self.propose(_PLURAL.sub(lambda m: m.group(k), text)) for k in (2, 3))
        one, many = one or many, many or one
        if not one or not one["text"] or not many["text"]:
            return None
        words = [_plural(a, b, found[0].group(1)) for a, b in
                 zip([one["text"]] + one["short"], [many["text"]] + many["short"])]
        words = [w for w in words if w and fill_in_codes(w) == fill_in_codes(text)]
        return words and {"text": words[0], "short": words[1:], "source": many["source"],
                          "look": one["look"] or many["look"]} or None

    def _pieces(self, text):
        """A line the game lays out itself (columns with a gap between them, a label and its number on each line), said
        piece by piece so that every gap and break stays where it is.  None = one line of words."""
        parts = _GAP.split(text)
        if len(parts) < 2:
            parts = _SEAM.split(text)
            lines = parts[::2]
            if len(lines) < 2 or not (all(":" in x for x in lines) or self._alone(lines[0]) or self._alone(lines[-1])):
                return None
        got = [None if i % 2 else self.propose(x) for i, x in enumerate(parts)]
        said = [g for g in got if g]
        if not said:
            return None
        look = next((k for k in (CODES, UNSURE) if any(g["look"] == k for g in said)), "")
        if look == CODES:
            return {"text": "", "short": [], "source": said[0]["source"], "look": CODES}
        words = "".join(g["text"] if g else x for g, x in zip(got, parts))
        short = "".join((g["short"] or [g["text"]])[-1] if g else x for g, x in zip(got, parts))
        return {"text": words, "short": [short] if short != words else [], "look": look,
                "source": max((g["source"] for g in said), key=(GAME, PHRASEBOOK, MODEL).index)}

    def _propose(self, text):
        joint = "\\n" if "\\n" in text else "\n"
        flat = " ".join(_BREAK.sub(" ", text).split())
        if self._alone(flat):
            return None
        caps = is_caps(flat, self.codes)
        marked, kept = shield(flat, self.codes)
        n_lines = len([x for x in _BREAK.split(text) if x.strip()])
        look = ""
        said = self.stock.get(_key(flat))
        if said is not None:
            source, wordings = GAME, [" ".join(_BREAK.sub(" ", said).split())]
            if fill_in_codes(wordings[0]) != fill_in_codes(flat):
                said = None
        if said is None:
            laid_out = kept and self._pieces(text)
            if laid_out:
                return laid_out
            if _PLURAL.search(text):                    # its English ending would be stuck on another word
                return self._plurals(text)
            wordings = self.book.find(marked, lambda part: self._inner(part, caps))
            source = PHRASEBOOK
            if wordings is None:
                if self.model is None:
                    return None
                source = MODEL
                got, score = self._ask(marked)
                wordings = [got]
                n_words = len(_WORD.findall(marked))
                if len(got) > 3 * len(marked) + 10 or score < NONSENSE and n_words < 3:
                    return None                         # a name it knows nothing of, and it made something up
                if score < SURE or n_words < 2 and score < SURE_WORD or (
                        self.lang == "de" and re.search(r"\b(?:Sie|Ihnen|Ihre?[mnrs]?)\b", got[1:])):
                    look = UNSURE
            end = _END.search(marked)
            end = end.group(0).strip() if end else ""
            if source == PHRASEBOOK:
                wordings = [w + end for w in wordings]
            wordings = [unshield(w, kept) for w in wordings]
            if wordings[0] is None:
                return {"text": "", "short": [], "source": source, "look": CODES}
        out = []
        before, after = text[:len(text) - len(text.lstrip(" "))], text[len(text.rstrip(" ")):]
        for w in wordings:
            if w is None:
                continue
            if caps:
                w = _upper(w, self.codes)
            if n_lines > 1:
                w = joint.join(spread(w, n_lines))
            out.append(before + w.strip(" ") + after)       # "%d MORE FOR " has a name put behind it
        if _key(_BREAK.sub(" ", out[0])) == _key(flat):
            return None
        return {"text": out[0], "short": out[1:], "source": source, "look": look}

    def _inner(self, part, ask=True):
        """The wordings for the ``{x}`` of a pattern.  Only a screen's shorthand asks the model for it: in a sentence
        the model does better with the whole of it ("Destroy the tanks!")."""
        if self._alone(part):
            return [self._named(part)]
        got = self.book.find(part, lambda p: [self._named(p)] if self._alone(p) else None)
        if got or self.model is None or not ask:
            return got
        return [_END.sub("", self._ask(part)[0])]

    def _named(self, text):
        return _WORD.sub(lambda m: self.names.get(m.group(0).upper(), m.group(0).capitalize()), text)

    def _ask(self, text):
        """The model's words for *text*, asked in sentence case: it takes capitals for names."""
        if is_caps(_TOKEN.sub("", text)):
            low = _WORD.sub(lambda m: self.names.get(m.group(0).upper(), m.group(0).lower()), text)
            low = re.sub(r"\bi\b", "I", low)
            text = re.sub(r"(^\W*|[.!?]\s+)([^\W\d_])", lambda m: m.group(1) + m.group(2).upper(), low)
        english, text = text, clear(text)
        said = None
        if self._jargon_at is not None and self._jargon_at.search(text):
            first, words = len(_TOKEN.findall(text)), []

            def mark(m):
                words.append(self._jargon[m.group(1).upper()])
                return "<%d>" % (first + len(words))
            got, score = self.model(self._jargon_at.sub(mark, text))
            marks = [int(n) for n in _TOKEN.findall(got)]
            if sorted(marks) == list(range(1, first + len(words) + 1)):
                said = _TOKEN.sub(lambda m: words[int(m.group(1)) - first - 1] if int(m.group(1)) > first else m.group(0), got)
        if said is None:
            said, score = self.model(text)
        if self.lang == "de":
            said = familiar(said)
            if re.search(r"\byour\b", english, re.I):
                said = re.sub(r"\bIhr(e[mnrs]?)?\b", lambda m: ("D" if m.start() == 0 else "d") + "ein" + (m.group(1) or ""),
                              said)
        return said, score


def _upper(text, codes=_CODE):
    """Capitals, but not in a code (``%d`` is not ``%D``)."""
    out, at = [], 0
    for m in codes.finditer(text):
        out += [text[at:m.start()].upper(), m.group(0)]
        at = m.end()
    return "".join(out) + text[at:].upper()


# -- what the user made of it ---------------------------------------------------------
class Translation:
    """``<project>/translation.json``: every line proposed or typed, so the dialog opens again as it was left.

    ``text`` is ``{English: entry}`` and ``callouts`` ``{sound: entry}``; an entry has ``to`` (the words), ``source``,
    ``look``, ``edited`` (the user's own words: never proposed over), ``on`` where the user set the tick, and a callout
    also ``en``, ``voice`` and ``take``."""

    def __init__(self, project):
        self.path = os.path.join(project, FILENAME)
        self.lang, self.voices = "", {}
        self.langs = {}
        try:
            with open(self.path, encoding="utf-8") as f:
                got = json.load(f)
            if isinstance(got, dict) and isinstance(got.get("languages"), dict):
                self.lang = got.get("language") if got.get("language") in LANGS else ""
                self.voices = {str(k): v for k, v in (got.get("voices") or {}).items()}
                self.langs = {k: {p: {a: e for a, e in (v.get(p) or {}).items() if isinstance(e, dict)}
                                  for p in ("text", "callouts")}
                              for k, v in got["languages"].items() if k in LANGS and isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            pass

    def _of(self, part):
        return self.langs.setdefault(self.lang, {"text": {}, "callouts": {}})[part]

    @property
    def text(self):
        return self._of("text")

    @property
    def callouts(self):
        return self._of("callouts")

    def save(self, half=""):
        """Write it.  *half* (``text`` or ``callouts``): only that half is ours, the other stays as the file has it now."""
        if half and os.path.isfile(self.path):
            other = "callouts" if half == "text" else "text"
            for lang, v in Translation(os.path.dirname(self.path)).langs.items():
                self.langs.setdefault(lang, {"text": {}, "callouts": {}})[other] = v[other]
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"language": self.lang, "voices": self.voices, "languages": self.langs}, f,
                      ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, self.path)

    @staticmethod
    def put(where, key, got, **more):
        """Keep proposal *got* for *key*, unless the user has written that one."""
        old = where.get(key) or {}
        if old.get("edited"):
            return old
        new = dict(old, to=got["text"], short=got["short"], source=got["source"], look=got["look"], **more)
        if old.get("to") != new["to"]:
            new.pop("take", None)
        where[key] = new
        return new

    @staticmethod
    def edit(where, key, words, **more):
        """The user typed *words* for *key*."""
        e = dict(where.get(key) or {}, to=words, short=[], source="you", look="", edited=True, on=True, **more)
        e.pop("take", None)
        where[key] = e
        return e
