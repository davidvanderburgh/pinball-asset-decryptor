"""What a sentence about a game mode asks for, and whether a plan does it (PAD-2607).

:mod:`.mode_writer` has a small language model turn "a 30 second hurry-up on the left ramp worth 5 million" into a
few lines of rules. A small model is often right and sometimes confidently wrong: it turned "play my Spotify
playlist" into words on the screen, and an "upside down ramp" into the Left ramp. So nothing it writes is trusted.
This module reads the sentence by itself, without a model - the shots it names, its numbers and what each is for,
the things it asks to happen - and :func:`check` holds the plan against that. Every word of the sentence has to be
accounted for, every number has to be used for what it was said for, and the plan may hold nothing the sentence
did not ask for. What does not fit comes back as sentences for the person, and no mode is made.

Nothing here knows a maker: a card is a :class:`Shots` (its shot names) and a set of the things its modes can do.

THE PLAN (what the model's lines are parsed to, and what a maker's builder takes)::

    {"name": "LEFT RAMP HURRY-UP",
     "seconds": 30,                          0 = no clock
     "start": {"shots": ["Left ramp"], "hits": 1},
     "color": "#ffd000",
     "rules": [{"when": {"on": "shots", "shots": [...], "nth": 0, "after": 0, "before": 0},
                "do": [{"do": "score", "points": 5000000, "how": "falling", "to": 0}, {"do": "end"}]}]}

``when.on``: start, end, any (any shot), shots (any one of them), all (each made once), order (one after another),
left (``seconds`` are left). ``after`` / ``before``: only once that many seconds are left, or only until then.
"""
from __future__ import annotations

import re

SECONDS = 30                    # how long a mode lasts when nobody says
SECONDS_MAX = 600
TEXT_MAX = 60
POINTS_MAX = 10 ** 12
COLORS = {"red": "#ff0000", "green": "#00ff00", "blue": "#0040ff", "yellow": "#ffd000", "orange": "#ff7800",
          "purple": "#a000ff", "pink": "#ff40a0", "white": "#ffffff", "cyan": "#00ffff", "gold": "#ffb000"}
COLOR = COLORS["yellow"]

# ---- the card's shots ------------------------------------------------------------------------------------------
_SAME = {"centre": "center", "middle": "center", "mid": "center", "upper": "top", "lower": "bottom", "bot": "bottom",
         "sling": "slingshot", "vuk": "scoop", "spinners": "spinner", "tgt": "target", "lft": "left", "rgt": "right"}
_PLACE = {"left", "right", "top", "bottom", "center", "inner", "outer", "side", "back", "front", "far", "near"}
_PATHS = {"ramp", "orbit", "loop", "lane", "scoop", "halfpipe"}
_NOISE = ("opto", "switch", "sw")
_PASS = ("enter", "entered", "entry", "exit", "made", "late")
#: a word of a shot's name that says nothing by itself: "ball" is not the Newton ball
_WEAK = {"ball", "shot", "hit", "drop", "lock", "score", "time", "mini", "mode", "start", "super", "jackpot", "playfield",
         "the", "of", "a", "to", "for", "last", "first", "million", "complete", "completed", "bank", "post", "down", "up",
         "pt", "light", "lit", "second", "show", "end", "points", "multiball", "skill"}
#: what "every shot" leaves out when each has to be made once: nobody aims at these
_NOT_AIMED = {"slingshot", "outlane", "bumper", "skill", "return", "inlane", "rollover", "shooter"}


def _one(word):
    """*word* as a shot's name has it: one of them, and the usual word for it."""
    w = _SAME.get(word, word)
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
        w = w[:-1]
    return _SAME.get(w, w)


def _name_words(name):
    out = []
    for w in re.findall(r"[a-z]+|\d+", re.sub(r"\((\w)\)", r"\1", name.lower()).replace("'", "")):
        w = _one(w)
        out += ["return", "lane"] if w == "inlane" else ["pop", "bumper"] if w == "pop" else [w]
    return [w for i, w in enumerate(out) if not (w == "bumper" and out[i - 1:i] == ["bumper"])]


class Shots:
    """A card's playfield shots under names a person would say. Ports name switches ("Left ramp exit opto"); here
    that is "Left ramp", and the two switches of one ramp are one shot."""

    def __init__(self, names):
        best = {}
        for name in names:
            words = [w for w in _name_words(name) if w not in _NOISE]
            if re.search(r"\b0x|^x\d", name, re.I) or not any(len(w) > 2 and not w.isdigit() for w in words):
                continue                                    # a switch nobody named
            core = [w for w in words if w not in _PASS]
            passed = len(core) < len(words) and core and set(core) & _PATHS
            key = tuple(core if passed else words)
            rank = 0 if not passed else 1 if "made" in words else 2 if "exit" in words else 3
            if key not in best or rank < best[key][0]:
                label = name
                if passed or any(re.search(r"\b%s\b" % n, name, re.I) for n in _NOISE):
                    label = re.sub(r"(?i)[ ,]*\b(%s)\b" % "|".join(_NOISE + (_PASS if passed else ())), "", name).strip()
                best[key] = (rank, name, label or name)
        self.real, self.words = {}, {}                      # label -> the port's name, its words
        for key, (_rank, name, label) in best.items():
            if label in self.real:
                label = name
            self.real[label] = name
            self.words[label] = key
        self.labels = list(self.real)
        self.vocabulary = {w for ws in self.words.values() for w in ws}
        heads = {}
        for label in self.labels:
            heads.setdefault(self.head(label), []).append(label)
        self.groups = {h: ls for h, ls in heads.items() if h and len(ls) > 1 and h not in _WEAK}

    def head(self, label):
        """What kind of shot it is: ramp, spinner, target... ("" when its name does not say)."""
        ws = [w for w in self.words[label] if not w.isdigit() and len(w) > 2 and w not in _PLACE]
        return "target" if ws[:1] == ["target"] else ws[-1] if ws else ""

    def find(self, label):
        """The label *label* means, however it is written; None when it is no shot here."""
        low = " ".join(label.lower().split())
        for known in self.labels:
            if low in (known.lower(), self.real[known].lower()):
                return known
        want = sorted(_name_words(label))
        hits = [k for k in self.labels if sorted(self.words[k]) == want]
        return hits[0] if len(hits) == 1 else None

    def aimed(self):
        """The shots "make every shot once" means: not the slingshots and lanes a ball merely crosses."""
        out = [n for n in self.labels if not set(self.words[n]) & _NOT_AIMED]
        if len(out) > 16:
            main = [n for n in out if self.head(n) in _PATHS | {"spinner", "eject"}]
            out = main if len(main) >= 3 else out[:16]
        return out

    def matching(self, words):
        """The shots *words* fit, the closest fit only."""
        need = set(words)
        fits = [(len(ws) - len(need), n) for n, ws in self.words.items() if need <= set(ws)]
        least = min((k for k, _n in fits), default=0)
        return [n for k, n in fits if k == least], least


# ---- the sentence -------------------------------------------------------------------------------------------------
_UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}
_SCALES = {"hundred": 100, "thousand": 1000, "k": 1000, "grand": 1000, "million": 10 ** 6, "millions": 10 ** 6,
           "mil": 10 ** 6, "mill": 10 ** 6, "m": 10 ** 6, "billion": 10 ** 9, "b": 10 ** 9}
_NTH = {w: i for i, w in enumerate("first second third fourth fifth sixth seventh eighth ninth tenth".split(), 1)}
_SECS = {"second": 1, "seconds": 1, "sec": 1, "secs": 1, "s": 1, "minute": 60, "minutes": 60, "min": 60, "mins": 60}
_EVERY = {"every", "each", "any", "all", "both", "whichever", "either"}

#: words that ask for nothing by themselves
_FILLER = set("""
a an the this that these those it its it's they them their there here i i'm i'd me my we you your he she player
players and or but so also plus then while when whenever if once with within for from of to in on at into onto off by as
is are be being been was will would should can could gets get got getting give gives giving go goes going gone
have has having do does make makes making made create creates want wants like please let lets need needs needed
mode modes game rule rules shot shots hit hits hitting shoot shoots shooting score scores scoring scored point points pts
worth pay pays paying payout award awards awarded reward rewards value values valued jackpot jackpots super bonus big
huge quick simple short long basic little nice fun classic time times timed timer clock limit last lasts lasting run runs running
total overall main major lit light lights frenzy madness rush mania attack challenge round hurry up hurryup countdown one ones
which where what who same just only that's let's now even still again
becomes become became turns turn instead next another after before until during per major whole entire
earn earns win wins winning won collect collects complete completes completing completed finish finishes finishing
finished clear clears end ends ending ended over done start starts starting started begin begins beginning
trigger triggers triggered activate activates activated new worth. ok okay
""".split())
#: words too small to mean a shot by themselves
_SMALL = {"and", "at", "for", "from", "in", "of", "on", "the", "to", "with"}
#: words that say "not this", which no rule here can say
_NOT = {"not", "don't", "dont", "doesn't", "doesnt", "never", "except", "unless", "without", "no", "isn't", "can't", "cannot",
        "none", "nothing", "excluding", "but not"}

_CONCEPTS = {       # what a word in the sentence asks for -> how it is said
    "multiball": r"multi-?balls?|multi balls?|\d+[- ]balls?",
    "save": r"ball[- ]?sav\w*|sav(?:e|es|er) (?:the |my )?ball|ball protection|shoot again",
    "say": r"say|says|saying|show|shows|showing|display|displays|displaying|read|reads|flash up",
    "shake": r"shak(?:e|es|er|ing)|rumbl(?:e|es|ing)|vibrat(?:e|es|ing)",
    "show": r"light ?shows?",
    "add": r"add|adds|adding|extra|extend|extends|more time|plus",
    "falling": r"hurry[- ]?ups?|counts? down|counting down|countdown|falls|falling|drops|dropping|decreas\w+|goes down"
               r"|going down|ticks? down|shrink\w*",
    "growing": r"more than the (?:last|previous|one before)(?: one| time)?|(?:more|higher|bigger) (?:each|every) (?:time|hit|shot)"
               r"|grow(?:s|ing)?|increas(?:e|es|ing)|build(?:s|ing up| up)|climb(?:s|ing)?|goes up|go up|going up"
               r"|(?:each|every) time",
    "at_start": r"(?:at|from) the (?:start|beginning)|when (?:it|the mode) (?:starts|begins)|to (?:start|begin) with"
                r"|starts? with",
    "at_end": r"(?:at|in) the (?:very )?end|when (?:it|the mode|the time|time|the clock|the timer) (?:ends|is over|is up|finishes"
              r"|runs out|expires)|when time's up",
    "finish": r"ends? (?:the mode|it|the game mode)|(?:the )?mode (?:ends|is over)|to (?:finish|win|complete it|end)|wins|finish(?:es)? it",
    "no_clock": r"no (?:time limit|timer|clock|time)|untimed|without (?:a |any )?(?:time limit|timer|clock)|unlimited time"
                r"|until (?:the |my |i |you )?(?:ball )?drains?(?: the ball)?"
                r"|until (?:the |my |this )?ball (?:ends|is over|is lost|is gone)",
    "once": r"once(?: each)?|complet\w+|collect\w*|clear\w*",
    "called": r"(?:call(?:ed)?|named?|titled?)(?: it| the mode)?",
    "lamp": r"flash(?:es|ing)?|blink(?:s|ing)?|light(?:s|ed)? up|glow(?:s|ing)?|colou?r(?:ed|s)?",
}
_CONCEPT_RE = {k: re.compile(r"(?<![\w'])(?:%s)(?![\w'])" % v) for k, v in _CONCEPTS.items()}


class Token:
    __slots__ = ("text", "at", "end", "word", "used", "part")

    def __init__(self, text, at, end, part):
        self.text, self.at, self.end, self.part = text, at, end, part
        self.word, self.used = text.lower(), False


class Number:
    """One number of the sentence. ``role``: points, seconds, add, save, left, gone, hits, nth, times, balls, ""."""
    __slots__ = ("value", "role", "at", "end", "part")

    def __init__(self, value, role, at, end, part):
        self.value, self.role, self.at, self.end, self.part = value, role, at, end, part


class Mention:
    """Shots the sentence names. ``kind``: one, group, any, which (it could be several: ask)."""
    __slots__ = ("kind", "shots", "at", "end", "part", "text", "weak", "said")

    def __init__(self, kind, shots, at, end, part, text, weak=False):
        self.kind, self.shots, self.at, self.end, self.part = kind, shots, at, end, part
        self.text, self.weak = text, weak
        self.said = 0               # how many the sentence says there are


_PLAIN = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": ", ", "&": " and ", "\u00d7": "x"}
_SIDE = r"(left|right|top|bottom|cent(?:er|re)|middle|upper|lower)"
_SIDES = re.compile(r"(?i)\b%s (and|or) (?:the )?%s ([a-z]+?)(s?)\b" % (_SIDE, _SIDE))


def _tidy(text):
    """*text* in plain signs and single spaces, and for each of its letters the place in *text* it came from."""
    out = []
    for i, sign in enumerate(str(text or "")):
        for c in _PLAIN.get(sign, sign):
            if not c.isspace():
                out.append((c, i))
            elif out and out[-1][0] != " ":
                out.append((" ", i))
    if out and out[-1][0] == " ":
        out.pop()
    flat, done, last = "".join(c for c, _i in out), [], 0
    for m in _SIDES.finditer(flat):                         # "the left and right ramps": two shots, each with its own words
        done += out[last:m.start()]
        for k, group in enumerate((1, 4, 2, 3, 4)):
            done += [(" ", done[-1][1])] * bool(k) + out[m.start(group):m.end(group)]
        last = m.end()
    done += out[last:]
    return "".join(c for c, _i in done), [i for _c, i in done]


def _spot(x):
    """``(from, to, part)`` of a number, a shot or a token; a tuple is one already."""
    return x if isinstance(x, tuple) else (x.at, x.end, x.part)


class Sentence:
    """The sentence, read: its tokens, numbers, shots and what it asks for."""

    def __init__(self, text, shots):
        self.typed_text = str(text or "")
        self.text, self._from = _tidy(text)
        self.shots = shots
        self.tokens = []
        self.quotes = [(m.start(), m.end(), m[1].strip()) for m in re.finditer(r'"([^"]+)"', self.text)]
        self._cut()
        self.low = self.text.lower()
        self.asks = {}                                      # concept -> [(at, end, part)]
        self._concepts()
        self.numbers = self._numbers()
        self.mentions = self._mentions()
        self._roles()
        self.name = self._called()

    def _cut(self):
        """Tokens, and the part of the sentence each is in: parts end at , ; . and at "and", "but", "then"."""
        part = 0
        for m in re.finditer(r"\d[\d,]*\.?\d*|[A-Za-z][A-Za-z']*|[,;.!?:]", self.text):
            word = m[0].lower()
            if self._quoted(m.start()):
                self.tokens.append(Token(m[0], m.start(), m.end(), part))
                continue
            if m[0] in ",;.!?:" or word in ("and", "but", "then"):
                part += 1
            if m[0] not in ",;.!?:":
                text = m[0].rstrip(",.")
                self.tokens.append(Token(text, m.start(), m.start() + len(text), part))
                if m[0].endswith((",", ".")):
                    part += 1

    def _quoted(self, at):
        return any(a <= at < b for a, b, _t in self.quotes)

    def _part(self, at):
        return next((t.part for t in reversed(self.tokens) if t.at <= at), 0)

    def _concepts(self):
        for name, rx in _CONCEPT_RE.items():
            got = [(m.start(), m.end(), self._part(m.start())) for m in rx.finditer(self.low) if not self._quoted(m.start())]
            if got:
                self.asks[name] = got
        shows = self.asks.get("show", ())                   # "a light show" shows no words
        says = [s for s in self.asks.get("say", ()) if not any(a <= s[0] < b for a, b, _p in shows)]
        self.asks.pop("say", None)
        if says:
            self.asks["say"] = says
        if "growing" in self.asks:                          # "the ramp each time" alone asks for no growing
            got = [g for g in self.asks["growing"] if not re.fullmatch(r"(?:each|every) time", self.low[g[0]:g[1]])]
            self.asks["growing"] = got or self.asks.pop("growing") and []
            if not got:
                self.asks.pop("growing", None)

    # -- numbers
    def _numbers(self):
        out, i, ts = [], 0, self.tokens
        while i < len(ts):
            t = ts[i]
            if self._quoted(t.at):
                i += 1
                continue
            w, value, j = t.word, None, i + 1
            after = ts[j].word if j < len(ts) else ""
            if re.fullmatch(r"[\d,]*\.?\d+|\d[\d,]*", w):
                value = float(w.replace(",", ""))
            elif w in _UNITS or w in _TENS:
                value = _UNITS.get(w, _TENS.get(w))
                if w in _TENS and after in _UNITS and 0 < _UNITS[after] < 10:
                    value, j = value + _UNITS[after], j + 1
                follow = ts[j].word if j < len(ts) else ""
                if w == "one" and follow not in _SCALES and follow not in _SECS and follow not in ("ball", "time", "hit", "point"):
                    value = None
            elif w in ("a", "an") and after in ("hundred", "thousand", "million", "minute", "billion"):
                value = 1
            elif w == "half" and after in ("a", "million") and (after == "million" or ts[j + 1:j + 2] and ts[j + 1].word in (
                    "million", "minute")):
                value, j = 0.5, j + (after == "a")
            elif w == "twice":
                as_much = re.match(r"twice (?:as much|the|that|its)", self.low[t.at:])
                out.append(Number(2, "times" if as_much else "hits", t.at, t.end, t.part))
            elif re.fullmatch(r"doubl(?:e|es|ed|ing)", w):
                out.append(Number(2, "times", t.at, t.end, t.part))
            elif re.fullmatch(r"tripl(?:e|es|ed|ing)", w):
                out.append(Number(3, "times", t.at, t.end, t.part))
            elif w in _NTH:
                unit = w == "second" and i and re.fullmatch(r"[\d,.]+", ts[i - 1].word)
                order = w == "first" and (after == "" or self.text[t.end:t.end + 1] == "," or re.match(
                    r"first (?:the|shoot|hit|make|a)\b", self.low[t.at:]))
                secs = re.match(r"first [\w.]+(?:[ -]\w+)? (?:sec|min)", self.low[t.at:])
                if not unit and not order and not secs:
                    out.append(Number(_NTH[w], "nth", t.at, t.end, t.part))
                elif order:
                    t.used = True
            if value is None:
                i += 1
                continue
            scaled = False
            while j < len(ts) and ts[j].word in _SCALES and self.text[ts[j].at - 1] in " -0123456789" and ts[j].at - ts[j - 1].end < 2:
                value *= _SCALES[ts[j].word]
                scaled = scaled or _SCALES[ts[j].word] >= 1000
                j += 1
            value = int(round(value)) if abs(value - round(value)) < 1e-6 else value
            end, role = ts[j - 1].end, "points" if scaled or value >= 1000 else ""
            unit = ts[j].word if j < len(ts) and ts[j].at - end < 2 else ""
            if not role:
                if unit in _SECS:
                    value, role, end, j = value * _SECS[unit], "seconds", ts[j].end, j + 1
                elif unit in ("st", "nd", "rd", "th"):
                    role, end, j = "nth", ts[j].end, j + 1
                elif unit in ("ball", "balls"):
                    role, end, j = "balls", ts[j].end, j + 1
                elif unit in ("points", "pts", "point"):
                    role, end, j = "points", ts[j].end, j + 1
                elif unit == "x" or unit == "times" and re.match(r"times (?:the|that|as|its)\b", self.low[ts[j].at:]):
                    role, end, j = "times", ts[j].end, j + 1
                elif unit in ("times", "hits", "hit", "shots", "time"):
                    role, end, j = "hits", ts[j].end, j + 1
                elif re.search(r"\b(?:worth|scores?|pays?)(?: only| just)?$", self.low[:t.at].rstrip()):
                    role = "points"
            if w.isdigit() and not scaled and self._in_a_name(i, not role):
                i += 1
                continue
            if isinstance(value, float) and value == int(value):
                value = int(value)
            for k in range(i, min(j, len(ts))):
                ts[k].used = True
            out.append(Number(value, role, t.at, end, t.part))
            i = j
        return out

    def _in_a_name(self, i, plain):
        """Whether the number at token *i* is part of a shot's own name ("top lane 2"): with the words around it, it is the
        whole name of one shot. A name that starts with the number, or a number that reads as something else (not
        *plain*: "standup 2 x"), needs "the" before the name: "scores 10 points" is no shot."""
        ts = self.tokens
        for a in range(max(0, i - 5), i + 1):
            the = a > 0 and ts[a - 1].word == "the"
            if not the and (a == i or not plain):
                continue
            for b in range(i + 1, min(len(ts), a + 6) + 1):
                run = ts[a:b]
                if any(t.part != ts[i].part or t.used or self._quoted(t.at) for t in run):
                    break
                words = [w for t in run for w in _name_words(t.word)]
                fits, extra = self.shots.matching(words)
                if len(fits) == 1 and extra == 0 and len(words) == len(self.shots.words[fits[0]]) \
                        and ts[i].word in words and any(len(w) > 2 and w not in ("point", "points", "ball", "balls")
                                                        for w in words if not w.isdigit()):
                    return True
        return False

    # -- shots
    def _mentions(self):
        out, ts, n = [], self.tokens, len(self.tokens)
        i = 0
        while i < n:
            if self._quoted(ts[i].at) or ts[i].used:
                i += 1
                continue
            got = self._shot_at(i)
            if got is None:
                i += 1
                continue
            mention, j = got
            if mention.kind == "any" and ts[i].word in ("hit", "hits") and out:
                i = j                                       # "the spinner goes up by 50k each hit": the spinner's
                continue
            out.append(mention)
            i = j
        return out

    def _shot_at(self, i):
        ts, words, j = self.tokens, [], i
        best = None
        while j < len(ts) and j - i < 6 and ts[j].part == ts[i].part and not self._quoted(ts[j].at) and not ts[j].used:
            more = _name_words(ts[j].word)
            if not more or not all(w in self.shots.vocabulary for w in more):
                break
            words += more
            fits, extra = self.shots.matching(words)
            if fits:
                best = (list(words), fits, extra, j + 1)
            j += 1
        start = i
        lead = [t.word for t in ts[max(0, i - 3):i]]
        every = bool(set(lead) & _EVERY)
        if best and (set(best[0]) <= _SMALL or best[0] == ["save"] and lead[-1:] == ["ball"]):
            best = None                                         # not a game's "With cheese" or "Left save"
        if best and any(w not in _PLACE and w not in _WEAK and not w.isdigit() and len(w) > 2 for w in best[0]) \
                or best and best[2] == 0 and len(best[0]) > 1:
            words, fits, extra, j = best
            text = self.text[ts[start].at:ts[j - 1].end]
            kinds = [n for n in fits if self.shots.head(n) in words]
            head = next((w for w in reversed(words) if w in self.shots.groups), None)
            plural = ts[j - 1].word != _one(ts[j - 1].word) and ts[j - 1].word.endswith("s")
            any_one = plural or every or lead[-1:] in (["a"], ["an"])
            if extra == 0 and len(fits) == 1:
                kind, shots = "one", fits
            elif head and any_one:
                kind = "group"
                shots = [n for n in self.shots.groups[head] if set(words) <= set(self.shots.words[n])] or fits
            elif len(fits) == 1:
                kind, shots = "one", fits
            else:
                kind, shots = "which", kinds or fits
                if head and set(words) == {head}:
                    shots = self.shots.groups[head]
            weak = kind == "one" and self.shots.head(shots[0]) not in words and len(words) == 1
            return Mention(kind, shots, ts[start].at, ts[j - 1].end, ts[start].part, text, weak), j
        w = ts[i].word
        if w in ("shot", "shots", "everything", "anything", "hit", "hits"):
            if w in ("everything", "anything") or every or w == "shots" and not re.search(r"\d", " ".join(lead)):
                if w in ("hit", "hits") and not (lead[-1:] and lead[-1] in _EVERY):
                    return None
                return Mention("any", list(self.shots.labels), ts[i].at, ts[i].end, ts[i].part, "every shot"), i + 1
        return None

    # -- what each number is for
    def _roles(self):
        low = self.low
        for num in self.numbers:
            before, after = low[:num.at].rstrip(" -"), low[num.end:].lstrip(" -")
            if num.role in ("", "hits") and re.search(r"\b(?:all|every|each|the)(?: of)?(?: the)?$", before):
                many = next((m for m in self.mentions if m.kind == "group" and 0 <= m.at - num.end < 12), None)
                if many and (len(many.shots) == num.value or re.search(r"\ball\b[\w ]*$", before)):
                    num.role = "of"                         # "all three ramps"
                    many.said = num.value
            if num.role == "seconds":
                if re.match(r"(?:left|remaining|to go|on the clock)\b", after) or re.search(r"\b(?:last|final)$", before):
                    num.role = "left"
                elif re.match(r"(?:of )?(?:ball[- ]?sav|ball protection)", after) or re.search(
                        r"(?:ball[- ]?sav\w*|ball protection)(?: (?:for|of|lasting|that lasts))?(?: the)?(?: first)?$", before):
                    num.role = "save"
                elif re.search(r"\b(?:adds?|adding|extra|extends?(?: \w+){0,3} by|plus|another|gives?)(?: an)?(?: extra)?$", before) \
                        or re.match(r"(?:more|extra|to the clock|to the timer|are added|back)\b", after):
                    num.role = "add"
                elif re.search(r"\b(?:after|first)(?: the first)?$", before):
                    num.role = "gone"
                elif re.search(r"\b(?:every|each|per)$", before):
                    num.role = "every"
            elif num.role == "":
                shot = next((m for m in self.mentions if 0 <= m.at - num.end < 12 and m.part == num.part), None)
                if shot or re.match(r"(?:more )?(?:shots?|hits?)\b", after) or re.search(r"\bhits?$", before):
                    num.role = "hits"

    def _called(self):
        for _a, b, _p in self.asks.get("called", ()):
            for qa, qb, text in self.quotes:
                if 0 <= qa - b <= 2:
                    self._use(qa, qb)
                    return text
            m = re.match(r"\s*([^,;.]+)", self.text[b:])
            words = []
            for w in (m[1].split() if m else ()):
                if words and w.lower() in ("where", "that", "with", "when", "which", "and", "lasting", "for", "starting", "in"):
                    break
                words.append(w)
            if words:
                end = b + self.text[b:].index(words[0]) + len(" ".join(words))
                self._use(b, end)
                self.mentions = [x for x in self.mentions if not b <= x.at < end]
                return " ".join(words)
        return ""

    def _use(self, at, end):
        for t in self.tokens:
            if at <= t.at < end:
                t.used = True

    # -- questions the check asks
    def said(self, *roles):
        return [n for n in self.numbers if n.role in roles]

    def has(self, concept):
        return concept in self.asks

    def spots(self, *concepts):
        """Where the sentence asks for any of *concepts*."""
        return [x for c in concepts for x in self.asks.get(c, ())]

    def typed(self, spans):
        """*spans* (or numbers, shots, tokens) as ``[from, to]`` in the text as it was typed: whole words, in order,
        those side by side as one."""
        at, text = set(), self.typed_text
        for x in spans:
            a, b = _spot(x)[:2]
            at.update(i for i, c in zip(self._from[a:b], self.text[a:b]) if c != " ")
        out = []
        for i in sorted(at):
            if out and not text[out[-1][1]:i].strip(" -"):
                out[-1][1] = i + 1
            elif not out or i >= out[-1][1]:
                out.append([i, i + 1])
            while out[-1][1] < len(text) and text[out[-1][1]].isalnum():
                out[-1][1] += 1
        return out

    def part_text(self, part):
        ts = [t for t in self.tokens if t.part == part]
        words = self.text[ts[0].at:ts[-1].end] if ts else ""
        return re.sub(r"(?i)^(?:and|but|then)\s+", "", words)


# ---- the check -----------------------------------------------------------------------------------------------------
def number(n):
    return "{:,}".format(n)


def listed(names, word="or"):
    names = list(names)
    return names[0] if len(names) == 1 else "%s %s %s" % (", ".join(names[:-1]), word, names[-1]) if names else ""


class Result:
    """``plan``: the plan with its small slips put right. ``missing``: why no mode can be made of it, for the person
    ([] = it does what the sentence says). ``notes``: what was filled in because nobody said."""

    def __init__(self, plan):
        self.plan, self.missing, self.notes = plan, [], []
        self.where = {}                                     # a missing part -> the places in the sentence it is about
        self.lost = []                                      # :meth:`mark`: the words behind what is missing

    def miss(self, text, spans=()):
        if text not in self.missing:
            self.missing.append(text)
        self.where.setdefault(text, []).extend(spans)

    def mark(self, sentence):
        """Put the words behind what is missing in ``lost``, as ``[from, to]`` in the text as it was typed."""
        self.lost = sentence.typed([x for text in self.missing for x in self.where.get(text, ())])


def _actions(plan, *kinds):
    return [(r, a) for r in plan["rules"] for a in r["do"] if a["do"] in kinds]


def _covers(when, mention):
    if when["on"] == "any":
        return mention.kind == "any"
    if mention.kind == "any":
        return when["on"] == "all"
    return bool(set(when.get("shots") or ()) & set(mention.shots))


def check(sentence, plan, default_start, cannot=(), can=None, names=None):
    """Hold *plan* against *sentence* (a :class:`Sentence`). *default_start*: the shot that starts a mode when the
    sentence names none. *cannot*: what the model said it could not do, to quote. *can*: the actions this card's
    modes have (None = all of them). Returns a :class:`Result`."""
    s, out = sentence, Result(plan)
    miss, notes = out.miss, out.notes
    shot_uses = [m for m in s.mentions if m.kind != "any"]

    for m in s.mentions:
        if m.kind == "which":
            before = []                                     # "the center spinner" where there is a left and a right one
            for t in reversed([t for t in s.tokens if t.part == m.part and t.end <= m.at]):
                if t.used or t.word in _FILLER or t.word in _EVERY:
                    break
                before.insert(0, t)
                t.used = True
            text = s.text[before[0].at if before else m.at:m.end].lower()
            miss("%sSay which %s: %s." % ('There is no "%s" on this game. ' % text if before else "", m.text.lower(),
                                          listed(m.shots[:8])), [(before[0].at if before else m.at, m.end)])
        if m.said and m.said != len(m.shots):
            miss("This game has %d %s: %s." % (len(m.shots), m.text.lower(), listed(m.shots[:8], "and")), [m])
    if not s.tokens:
        miss("Say what the mode should do.")
        return out
    _put_right(s, plan)
    _check_start(s, plan, default_start, out)
    _check_clock(s, plan, out)
    _check_points(s, plan, out)
    _check_counts(s, plan, out)
    _check_shots(s, plan, shot_uses, out)
    _check_asks(s, plan, out, can)
    _check_words(s, plan, cannot, out)
    if not plan["rules"] or not any(a["do"] != "end" for r in plan["rules"] for a in r["do"]):
        if not out.missing:
            miss("Say what the mode should do once it runs, such as which shot scores and how much.")
    if s.name:
        plan["name"] = s.name
    plan["name"] = _title(plan.get("name")) or "NEW MODE"
    return out


def _title(name):
    return re.sub(r"[^A-Za-z0-9 !?'&+-]", "", str(name or "")).strip()[:30].strip().upper()


#: "make every ramp once", "hit all the targets to win": each of them has to be made
_GOAL = re.compile(r"\b(?:make|hit|shoot|collect|complete|clear|finish|making|hitting|shooting|completing|collecting)\b[^,;.]*"
                   r"\b(?:all|every|each|both)\b[^,;.]*\b(?:once|to (?:win|finish|score|get|earn))\b|\bonce each|\beach once\b")


def _put_right(s, plan):
    """The slips a small model makes over and over, each with one right answer."""
    rules = plan["rules"]
    if not (s.has("finish") or s.has("falling")):
        for r in rules:                                     # nobody asked for the end, except of a goal reached
            if r["when"]["on"] in ("any", "shots", "start") and not r["when"].get("nth"):
                r["do"] = [a for a in r["do"] if a["do"] != "end"]
    lefts = [n.value for n in s.said("left")]
    points, times = {n.value for n in s.said("points")}, {n.value for n in s.said("times")}
    pays = [r for r in rules if any(x["do"] == "score" for x in r["do"])]
    where = {(r["when"]["on"], tuple(r["when"].get("shots") or ())) for r in pays}
    if len(points) == len(times) == len(set(lefts)) == len(where) == 1 and pays[0]["when"]["on"] in ("any", "shots"):
        p, t, left = points.pop(), times.pop(), lefts[0]    # "3 million, triple in the final 10 seconds"
        if p * t not in {x["points"] for _r, x in _actions(plan, "score")}:
            for r in pays:
                r["do"] = [x for x in r["do"] if x["do"] != "score"]
            when = {k: v for k, v in pays[0]["when"].items() if k in ("on", "shots")}
            rules += [{"when": dict(when, before=left), "do": [{"do": "score", "points": p}]},
                      {"when": dict(when, after=left), "do": [{"do": "score", "points": p * t}]}]
            rules[:] = [r for r in rules if r["do"]]
    for r in list(rules):
        w = r["when"]
        if w["on"] in ("shots", "any") and w.get("after") in lefts and w.get("after"):
            for other in rules:                             # "becomes double": the new value, not both
                o = other["when"]
                if other is not r and o["on"] == w["on"] and o.get("shots") == w.get("shots") and not o.get("after") \
                        and not o.get("before") and not o.get("nth") and any(a["do"] == "score" for a in other["do"]) \
                        and any(a["do"] == "score" for a in r["do"]) and not re.search(r"\b(?:extra|bonus|on top)\b", s.low):
                    if len(other["do"]) > sum(a["do"] == "score" for a in other["do"]):
                        rules.append({"when": dict(o), "do": [a for a in other["do"] if a["do"] != "score"]})
                        other["do"] = [a for a in other["do"] if a["do"] == "score"]
                    o["before"] = w["after"]
            says = [a for a in r["do"] if a["do"] == "say"]  # "with 10 seconds left it shows HURRY": then, not at a hit
            if says and not any(m.part == p for _a, _b, p in s.asks.get("say", ()) for m in s.mentions):
                r["do"] = [a for a in r["do"] if a["do"] != "say"]
                rules.append({"when": {"on": "left", "seconds": w["after"]}, "do": says})
    for r in rules:                                         # a shot of its own is not one of the group's too
        w = r["when"]
        if w["on"] == "shots" and len(w["shots"]) > 1 and any(a["do"] == "score" for a in r["do"]):
            own = {x for o in rules if o is not r and o["when"]["on"] == "shots" and len(o["when"]["shots"]) == 1
                   and any(a["do"] == "score" for a in o["do"]) and not o["when"].get("nth") for x in o["when"]["shots"]}
            w["shots"] = [x for x in w["shots"] if x not in own] or w["shots"]
    for r in rules:                                         # a hurry-up is collected once
        w = r["when"]
        if any(a.get("how") == "falling" for a in r["do"]) and w["on"] == "shots" \
                and not re.search(r"\b(?:each time|every time|each hit|every hit|again)\b", s.low):
            if not any(a["do"] == "end" for a in r["do"]):
                r["do"].append({"do": "end"})
    if _GOAL.search(s.low) and not any(r["when"]["on"] == "all" for r in rules):
        for r in rules:                                     # "make all the ramps once" written as "each ramp scores"
            w, many = r["when"], [m for m in s.mentions if m.kind in ("any", "group")]
            if len(many) == 1 and _covers(w, many[0]) and w["on"] in ("any", "shots") and not w.get("nth") \
                    and any(a["do"] == "score" and not a.get("how") for a in r["do"]):
                w.update(on="all", shots=list(many[0].shots))
                break
    goals = [r for r in rules if r["when"]["on"] in ("all", "order")]
    if goals and not any(a["do"] == "score" for r in rules if r not in goals and r["when"]["on"] != "end" for a in r["do"]):
        for r in goals[-1:]:                                # the goal reached, nothing is left to shoot for
            if not any(a["do"] == "end" for a in r["do"]):
                r["do"].append({"do": "end"})
    plan["rules"] = [r for r in rules if r["do"]]


_START = re.compile(r"\b(?:starts?|started|starting|begins?|trigger(?:s|ed)?|activate[sd]?)\b")


def _start_parts(s):
    """The parts of the sentence that say what starts the mode."""
    skip = [(a, b) for k in ("at_start",) for a, b, _p in s.asks.get(k, ())]
    parts = {s._part(m.start()) for m in _START.finditer(s.low)
             if not any(a <= m.start() < b for a, b in skip) and not s._quoted(m.start())
             and not re.match(r"\w+ (?:at|from|out at|worth) (?:\d|a |one|two|three|four|five|six|seven|eight|nine|ten)", s.low[m.start():])}
    return parts


def _check_start(s, plan, default_start, out):
    start = plan["start"]
    said = [m for m in s.mentions if m.part in _start_parts(s) and m.kind in ("one", "group")]
    if said:
        shots = [x for m in said[:1] for x in m.shots]
        hits = [n for n in s.said("hits") if n.part in _start_parts(s)]
        want = hits[0].value if hits else 1
        if len({x for m in said for x in m.shots}) > len(shots) and not set(start["shots"]) <= set(shots):
            out.miss("Say one thing that starts the mode.", said)
        start.update(shots=shots, hits=want)
        start["said"] = True
        return
    named = [m for m in s.mentions if m.kind in ("one", "group")]
    ok = [x for m in named for x in m.shots]
    counts = [n.value for n in s.said("hits")]
    # "a multiball when I hit the building 3 times": the start, though nobody wrote the word
    paid = {r["when"].get("nth") for r in plan["rules"]}    # "hit it 4 times, the fourth one pays": the mode's own hits
    own = set(start["shots"]) <= set(ok) and start["hits"] in counts and start["hits"] not in paid and start["hits"] > 1 and any(
        n.value == start["hits"] and any(m.part == n.part and set(start["shots"]) <= set(m.shots) for m in named)
        for n in s.said("hits"))
    begins = _actions(plan, "multiball") and any(r["when"]["on"] == "start" for r, _a in _actions(plan, "multiball"))
    if own:
        start["said"] = True
        return
    start["said"] = False
    start["hits"] = 1
    if begins and len(start["shots"]) == 1 and set(start["shots"]) <= set(ok):
        start["said"] = True                                # "2-ball multiball when I hit the left ramp"
        return
    singles = [m for m in named if m.kind == "one"]
    if singles:
        start["shots"] = [singles[0].shots[0]]
    elif not set(start["shots"]) <= set(ok) or len(start["shots"]) != 1:
        start["shots"] = [named[0].shots[0]] if named else [default_start]
    out.notes.append("You did not say what starts it, so one hit on the %s does." % start["shots"][0])


def _check_clock(s, plan, out):
    plain = sorted({n.value for n in s.said("seconds")})
    lefts = [n.value for n in s.said("left")]
    gone = [n.value for n in s.said("gone")]
    multi = bool(_actions(plan, "multiball"))
    if len(plain) > 1:
        out.miss("It has more than one length: %s seconds. Say one." % listed([number(v) for v in plain]),
                 s.said("seconds"))
    if plain:
        plan["seconds"] = plain[0]
        if s.has("no_clock"):
            out.miss("It asks for %s seconds and for no clock. Say one." % number(plain[0]),
                     s.said("seconds") + s.spots("no_clock"))
    elif s.has("no_clock"):
        plan["seconds"] = 0
        out.notes.append("It has no clock: it runs until %s." % (
            "the multiball is over" if multi else "the ball drains" if not _actions(plan, "end")
            else "it is finished or the ball drains"))
    elif multi and not lefts and not gone and not _actions(plan, "add") and not any(
            a.get("how") == "falling" for _r, a in _actions(plan, "score")):
        plan["seconds"] = 0
        out.notes.append("You did not say how long it lasts, so it runs until the multiball is over.")
    else:
        plan["seconds"] = max(SECONDS, *[2 * v for v in lefts + gone]) if lefts or gone else SECONDS
        out.notes.append("You did not say how long it lasts, so it lasts %d seconds." % plan["seconds"])
    secs = plan["seconds"]
    if secs != int(secs) or not 0 <= secs <= SECONDS_MAX or plain and secs < 1:
        out.miss("A mode lasts 1 to %d seconds." % SECONDS_MAX, s.said("seconds"))
        plan["seconds"] = secs = SECONDS
    needs = [a for _r, a in _actions(plan, "add")] or [a for _r, a in _actions(plan, "score") if a.get("how") == "falling"]
    if not secs and (lefts or gone or needs):
        out.miss("It has no clock, so nothing can count down or happen near its end. Say how long it lasts.",
                 s.said("left", "gone", "add") + s.spots("falling", "no_clock"))
    marks = {r["when"].get(k) for r in plan["rules"] for k in ("after", "before", "seconds") if r["when"].get(k)}
    ok = set(lefts) | {secs - g for g in gone}
    for g in gone:
        if g in marks and secs - g not in marks:            # "after 10 seconds" written as "10 seconds left"
            for r in plan["rules"]:
                for k in ("after", "before", "seconds"):
                    if r["when"].get(k) == g:
                        r["when"][k] = secs - g
            marks = (marks - {g}) | {secs - g}
    for v in sorted(ok - marks):
        out.miss("It could not work out what happens with %s seconds left." % number(v),
                 [n for n in s.said("left", "gone") if v in (n.value, secs - n.value)])
    if marks - ok:
        out.miss("It could not work out when each thing should happen.", s.said("left", "gone"))
    if secs and any(not 0 < v < secs for v in marks):
        out.miss("The mode lasts %d seconds, so nothing can wait for %s seconds left." % (secs, number(max(marks))),
                 s.said("left", "gone"))


def _check_points(s, plan, out):
    said = {n.value for n in s.said("points")}
    times = {n.value for n in s.said("times")}
    acts = _actions(plan, "score")
    used = {v for _r, a in acts for v in (a["points"], a.get("to"), a.get("step")) if v}
    for v in sorted(said - used):
        out.miss("It could not work out what scores %s." % number(v), [n for n in s.said("points") if n.value == v])
    for v in sorted(used - said):
        if not any(v == p * t for p in said for t in times):
            if said or not re.search(r"\b(?:scores?|worth|pays?|points|jackpots?|values?|hurry)\b", s.low):
                out.miss("It could not work out how much each shot scores.", s.said("points"))
            else:
                out.miss("Say how many points it is worth.")
            break
    for t in sorted(times):
        if any(p * t in used for p in said):
            continue
        what = {2: "double", 3: "triple"}.get(t, "pay %s times as much" % t)
        if said:
            out.miss("It could not work out what should %s." % what, [n for n in s.said("times") if n.value == t])
        else:
            out.miss("Say how many points there are to %s." % what, [n for n in s.said("times") if n.value == t])
    if not said and not used and re.search(r"\b(?:scores?|worth|pays?|points|jackpots?|hurry)\b", s.low):
        out.miss("Say how many points it is worth.")
    if used and max(used) > POINTS_MAX or any(v != int(v) for v in used):
        out.miss("Points are whole numbers up to %s." % number(POINTS_MAX), s.said("points"))
    # each value on its own shot: "1 million on the left ramp and 3 million on the right"
    for part in {n.part for n in s.said("points")}:
        values = [n.value for n in s.said("points") if n.part == part]
        here = [m for m in s.mentions if m.part == part and m.kind != "which"]
        if part in _start_parts(s) or not here:
            continue
        for m in here:
            if not any(_covers(r["when"], m) and {a["points"], a.get("to"), a.get("step")} & (
                    set(values) | {v * t for v in values for t in times}) for r, a in acts):
                out.miss("It could not work out what the %s scores." % m.text.lower() if m.kind != "any"
                         else "It could not work out what every shot scores.", [m])


def _check_counts(s, plan, out):
    counts = {n.value for n in s.said("hits", "nth") if n.value > 1}
    nths = {n.value for n in s.said("nth")}
    used = {r["when"]["nth"] for r in plan["rules"] if r["when"].get("nth")}
    start = plan["start"]["hits"] if plan["start"].get("said") else 1
    have = used | {start}
    for r in plan["rules"]:
        if r["when"]["on"] == "order":
            have |= {r["when"]["shots"].count(x) for x in r["when"]["shots"]}
    for v in sorted(counts - have):
        out.miss("It could not work out what happens after %s hits." % number(v),
                 [n for n in s.said("hits", "nth") if n.value == v])
    for v in sorted((used - counts - nths) | ({start} - counts - {1})):
        out.miss("It could not work out how many hits it takes.", s.said("hits", "nth"))
    balls = {n.value for n in s.said("balls") if n.value > 1}
    asked = {a["balls"] for _r, a in _actions(plan, "multiball")}
    if balls and asked != balls:
        out.miss("It could not work out how many balls the multiball has.", s.said("balls"))
    elif asked - balls - {2}:
        for _r, a in _actions(plan, "multiball"):
            a["balls"] = 2
    if any(not 2 <= b <= 6 for b in balls):
        out.miss("A multiball has 2 to 6 balls.", s.said("balls"))
    for role, kind, key, words in (("add", "add", "seconds", "adds %s seconds"), ("save", "save", "seconds", "saves the ball for %s seconds")):
        want, got = {n.value for n in s.said(role)}, {a[key] for _r, a in _actions(plan, kind)}
        for v in sorted(want - got):
            out.miss("It could not work out what %s." % (words % number(v)),
                     [n for n in s.said(role) if n.value == v])
        for v in sorted(got - want):
            if kind == "save" and not want:                 # "a ball saver", no length said
                for _r, a in _actions(plan, "save"):
                    a["seconds"] = 10
                out.notes.append("You did not say how long the ball saver lasts, so it lasts 10 seconds.")
            else:
                out.miss("Say how many seconds are added.", s.spots("add"))


def _check_shots(s, plan, uses, out):
    named = [m for m in uses if m.kind in ("one", "group")]
    allowed = {x for m in named for x in m.shots}
    anys = [m for m in s.mentions if m.kind == "any"]
    used = set(plan["start"]["shots"]) if plan["start"].get("said") else set()
    for r in plan["rules"]:
        w = r["when"]
        used |= set(w.get("shots") or ())
        if w["on"] == "any" and not anys:
            out.miss("It could not work out which shots count.")
        elif w["on"] == "all":
            if anys and not set(w["shots"]) <= allowed:
                w["shots"] = s.shots.aimed()
                out.notes.append("Every shot means these %d: %s." % (len(w["shots"]), listed(w["shots"], "and")))
            elif not set(w["shots"]) <= allowed:
                out.miss("It could not work out which shots have to be made.", named)
        elif w.get("shots") and not set(w["shots"]) <= allowed:
            out.miss("It could not work out which shots count.", named)
    for m in named:
        if not set(m.shots) & used and not m.weak or m.kind == "group" and not m.weak and not set(m.shots) <= used:
            out.miss("It could not work out what the %s should do." % m.text.lower(), [m])
    if anys and not any(r["when"]["on"] in ("any", "all") for r in plan["rules"]):
        out.miss("It could not work out what every shot should do.", anys)
    if anys and re.search(r"\bothers?\b", s.low):
        for t in s.tokens:
            t.used = t.used or t.word in ("other", "others")
    # one after another, in the order they were said
    pairs = [(a, b) for a, b in zip(named, named[1:]) if re.search(r"\b(?:then|followed by|after that)\b", s.low[a.end:b.at])
             and not re.search(r"\d", s.low[a.end:b.at])]
    orders = [r["when"] for r in plan["rules"] if r["when"]["on"] == "order"]
    ordered = pairs or re.search(r"\bin (?:that |this )?order\b", s.low)
    if ordered and not orders:
        out.miss("It could not work out the order the shots go in.", named)
    for w in orders:
        want = [m.shots[0] for m in named if m.kind == "one" and not (plan["start"].get("said") and m.part in _start_parts(s))]
        if not ordered:
            out.miss("It could not work out whether the shots go in an order.", named)
        elif [x for x in w["shots"] if x not in (plan["start"].get("shots") or ())] == want:
            w["shots"] = want                               # it put the shot that starts the mode first
        elif w["shots"] != want:
            out.miss("It could not work out the order the shots go in.", named)
    alls = any(r["when"]["on"] == "all" for r in plan["rules"])
    if alls and not re.search(r"\b(?:all|every|each|both|once|complete\w*|collect\w*|clear\w*)\b", s.low):
        out.miss("It could not work out whether every shot has to be made.", named)
    each = [m for m in s.mentions if m.kind in ("group", "any")] or len(named) > 1
    if each and not alls and _GOAL.search(s.low):
        out.miss("It could not work out which shots have to be made.", [m for m in s.mentions if m.kind in ("group", "any")])


#: what a concept needs in the plan: (the actions that do it, what to say when it is not there)
_NEEDS = (("multiball", "multiball", "It could not work out when the multiball starts."),
          ("save", "save", "It could not work out when the ball is saved."),
          ("shake", "shake", "It could not work out when the cabinet shakes."),
          ("show", "show", "It could not work out when the light show plays."),
          ("say", "say", "It could not work out what words to show."))


#: what a mode can't do on a game without it
_CAN = {"multiball": "start a multiball", "save": "save the ball", "shake": "shake the cabinet",
        "show": "play a light show", "say": "show words on the screen", "light": "light a shot"}


def _check_asks(s, plan, out, can):
    for concept, kind, text in _NEEDS:
        have = _actions(plan, kind)
        if s.has(concept) and not have:
            if concept == "say" and re.search(r"\bshows?\b", s.low) and not s.quotes:
                continue                                    # "the ramp shows ..." is left to the words check
            out.miss(text if can is None or kind in can else "A mode on this game can't %s." % _CAN[kind],
                     s.spots(concept) + (s.quotes if concept == "say" else []))
        elif have and not s.has(concept):
            for r in plan["rules"]:
                r["do"] = [a for a in r["do"] if a["do"] != kind]
            plan["rules"] = [r for r in plan["rules"] if r["do"]]
        for _a, _b, part in s.asks.get(concept, ()):        # on the event its own words name
            events = [m for m in s.mentions if m.part == part and m.kind != "which"]
            if have and events and part not in _start_parts(s) and concept != "multiball" and not any(
                    _covers(r["when"], m) for r, _x in have for m in events):
                out.miss(text, [(_a, _b)])
    falling = any(a.get("how") == "falling" for _r, a in _actions(plan, "score"))
    growing = any(a.get("how") == "growing" for _r, a in _actions(plan, "score"))
    if s.has("falling") != falling:
        if not (falling is False and s.low.count("countdown") and not _actions(plan, "score")):
            out.miss("It could not work out what counts down.", s.spots("falling"))
    if s.has("growing") != growing:
        out.miss("It could not work out what grows.", s.spots("growing"))
    if s.has("add") and s.said("add") and not _actions(plan, "add"):
        out.miss("It could not work out what adds time.", s.said("add"))
    ends = [r["when"]["on"] for r in plan["rules"]]
    if s.has("at_end") and "end" not in ends:
        out.miss("It could not work out what happens at the end.", s.spots("at_end"))
    if "end" in ends and not s.has("at_end"):
        out.miss("It could not work out what happens at the end.", s.spots("at_end"))
    if s.has("at_start") and "start" not in ends:
        out.miss("It could not work out what happens at the start.", s.spots("at_start"))
    if s.has("finish") and not _actions(plan, "end") and not s.has("at_end"):
        out.miss("It could not work out what ends the mode.", s.spots("finish"))
    for r, a in _actions(plan, *_CAN):
        if can is not None and a["do"] not in can:
            out.miss("A mode on this game can't %s." % _CAN[a["do"]], s.spots(a["do"]))


def _check_conditions(s, out):
    """An "if" or a "when" has to be about a shot, the clock, or the mode's start or end: nothing else can be asked."""
    for m in re.finditer(r"\b(?:(only|but not) )?(if|when|whenever|while|once|after|until)\b([^,;.]*)", s.low):
        if s._quoted(m.start()) or m[2] == "once" and not m[1]:
            continue
        a, b = m.start(2), m.end()
        about = [x for x in s.mentions + [n for n in s.numbers if n.role not in ("points", "times")] if a <= x.at < b]
        about += [x for spans in s.asks.values() for x in spans if a <= x[0] < b]
        about += re.findall(r"\b(?:it|that|one|shot) (?:is|gets|was) (?:hit|made)\b|\bdrains?\b|\b(?:mode|it) (?:starts|begins)\b", m[3])
        if m[1] or not about:
            out.miss('It does not know how to do this: "%s".' % s.text[m.start():b].strip(), [(m.start(), b)])


def _shown(s, text):
    """The words of the sentence that are the words *text* on the screen."""
    words, ts, out = re.findall(r"[a-z0-9']+", text.lower()), s.tokens, []
    for i in range(len(ts) - len(words) + 1):
        if words and [t.word for t in ts[i:i + len(words)]] == words:
            out += ts[i:i + len(words)]
    return out


def _check_words(s, plan, cannot, out):
    """Every word has to be one that was used, or one that asks for nothing."""
    for m in s.mentions:
        used = not m.weak or m.kind == "any" or set(m.shots) & (
            set(plan["start"]["shots"]) | {x for r in plan["rules"] for x in r["when"].get("shots") or ()})
        if used:
            s._use(m.at, m.end)
    for n in s.numbers:
        s._use(n.at, n.end)
    for spans in s.asks.values():
        for a, b, _p in spans:
            s._use(a, b)
    texts = [a["text"] for _r, a in _actions(plan, "say")]
    for r, a in _actions(plan, "say"):
        found = _shown(s, a["text"])
        for t in found:
            t.used = True
        if not found:
            out.miss("It could not work out what words to show.", s.spots("say"))
        elif len(a["text"]) > TEXT_MAX:
            out.miss("Words on the screen are up to %d letters." % TEXT_MAX, found)
    for a, b, text in s.quotes:
        if text.lower() not in [t.lower() for t in texts] and text != s.name:
            out.miss('It could not work out what "%s" is for.' % text, [(a, b)])
        s._use(a, b)
    color = [t for t in s.tokens if not t.used and t.word in COLORS]
    if color and re.search(r"\b(?:lit|light\w*|flash\w*|blink\w*|glow\w*)\b", s.low) and len({t.word for t in color}) == 1:
        plan["color"] = COLORS[color[0].word]
        for t in color:
            t.used = True
    screen = {"screen", "display", "words", "word", "message", "text"} if texts else set()
    machine = {"machine", "cabinet"} if _actions(plan, "shake") or s.has("shake") else set()
    clock = {"left", "remaining", "final", "few"} if s.said("left") else set()
    add = {"more", "extra", "clock", "additional"} if s.said("add") or s.has("growing") else set()
    order = {"order", "followed", "sequence", "row"} if any(r["when"]["on"] == "order" for r in plan["rules"]) else set()
    fall = {"down", "zero", "slowly", "quickly"} if s.has("falling") else set()
    balls = {"ball", "balls", "drains", "drain"}
    fine = _FILLER | _EVERY | screen | machine | clock | add | order | fall | balls | {"st", "nd", "rd", "th", "x"}
    bad = [t for t in s.tokens if not t.used and t.word not in fine]
    parts = []
    for t in bad:
        if t.part not in parts:
            parts.append(t.part)
    _check_conditions(s, out)
    for n in s.said("every"):
        if n.part not in parts:
            out.miss("It can't do something every %s seconds." % number(n.value), [n])
    for n in s.said(""):
        if n.part not in parts:
            out.miss("It does not know what the %s is for." % number(n.value), [n])
    for part in parts:
        words = [t for t in bad if t.part == part]
        said = next((c for c in cannot if any(re.search(r"\b%s\b" % re.escape(t.word), c.lower()) for t in words)
                     and c.lower() in s.low), "")
        phrase = said or s.part_text(part)
        if any(t.word in _NOT for t in words) and len(words) == 1:
            out.miss('It can\'t do "%s": leave the part with "%s" out.' % (phrase, words[0].word),
                     [t for t in s.tokens if t.part == part])
        else:
            runs = []                                       # the words it does not know, those side by side together
            for t in words:
                if runs and not s.text[runs[-1][1]:t.at].strip(" -"):
                    runs[-1][1] = t.end
                else:
                    runs.append([t.at, t.end])
            spans = [tuple(r) for r in runs]
            runs = [s.text[a:b] for a, b in runs]
            if phrase in runs:
                out.miss('It does not know how to do this: "%s".' % phrase, spans)
            else:
                out.miss('It does not know what to do with %s in "%s".' % (listed(['"%s"' % r for r in runs], "and"), phrase), spans)


# ---- which words asked for what ------------------------------------------------------------------------------------
#: small words that belong to the shot or the number behind them: "worth 5 million", "the left ramp"
_LEAD = set("worth score scores scoring pay pays paying for give gives award awards add adds a an the every each all any "
            "both by".split())


def joined(lists):
    """Lists of ``[from, to]`` as one, in order, each once."""
    return [list(x) for x in sorted({tuple(x) for spans in lists for x in spans or ()})]


def trace(s, plan):
    """Put behind each part of *plan*, one that does what the sentence *s* says, the words that asked for it: ``words``
    on the start, on every rule and on every action, and ``{"clock", "color"}`` on the plan itself. They are
    ``[from, to]`` places in the text as it was typed; [] = nobody said it, it was filled in."""
    starts, secs = _start_parts(s), plan["seconds"]

    def words(spans):
        out = []
        for a, b, _p in map(_spot, spans):
            for t in reversed([t for t in s.tokens if t.end <= a]):
                if t.word not in _LEAD or s.text[t.end:a].strip(" -"):
                    break
                a = t.at
            out.append((a, b))
        return s.typed(out)

    def said(values, *roles):
        return [_spot(n) for n in s.said(*roles) if n.value in values]

    def near(found, parts):
        return [x for x in found if _spot(x)[2] in parts] or list(found)

    def clock_at(v):
        return said({v, secs - v}, "left", "gone") if v else []

    def shots(w, parts):
        """The mentions of the shots of *w*; of two of the same shot, the one beside the rule's own numbers."""
        want = set(w["shots"]) if w.get("shots") else set()
        ms = [m for m in s.mentions if m.kind != "which" and _covers(w, m)]
        exact = [m for m in ms if set(m.shots) == want]
        inside = [m for m in ms if set(m.shots) <= want]
        if exact:
            ms = exact
        elif want and {x for m in inside for x in m.shots} == want:
            ms = inside
        if w["on"] == "order":
            return [m for m in ms if m.part not in starts] or ms
        by = {}
        for m in ms:
            by.setdefault(tuple(m.shots), []).append(m)
        return [max(same, key=lambda m: (m.part in parts, m.part not in starts)) for same in by.values()]

    start = plan["start"]
    start["words"] = []
    if start.get("said"):
        ms = [m for m in s.mentions if m.kind in ("one", "group") and set(m.shots) & set(start["shots"])]
        hits = said({start["hits"]}, "hits") if start["hits"] > 1 else []
        ms = near(near(ms, {p for _a, _b, p in hits}), starts)[:1]
        parts = {m.part for m in ms}
        verbs = [(m.start(), m.end(), s._part(m.start())) for m in _START.finditer(s.low) if s._part(m.start()) in parts & starts]
        start["words"] = words(ms + near(hits, parts)[:1] + verbs)
    color = [t for t in s.tokens if COLORS.get(t.word) == plan.get("color") and not s._quoted(t.at)]
    plan["words"] = {"clock": words(said({secs}, "seconds") or s.spots("no_clock") if secs else s.spots("no_clock")),
                     "color": words(color + near(s.spots("lamp"), {t.part for t in color})) if color else []}
    for r in plan["rules"]:
        w = r["when"]
        own = {a.get(k) for a in r["do"] for k in ("points", "to", "step", "seconds", "balls")} | {w.get("nth")}
        beside = {n.part for n in s.numbers if n.value in own}
        if w["on"] == "start":
            mine = s.spots("at_start")
        elif w["on"] == "end":
            mine = s.spots("at_end")
        elif w["on"] == "left":
            mine = clock_at(w["seconds"])
        else:
            mine = shots(w, beside)
        parts = {_spot(x)[2] for x in mine}
        for v in (w.get("after"), w.get("before")):
            mine = mine + clock_at(v)
        if w.get("nth"):
            mine = mine + near(said({w["nth"]}, "nth", "hits"), parts)[:1]
        r["words"] = words(mine) or (start["words"] if w["on"] == "start" else [])
        parts |= {_spot(x)[2] for x in mine}
        for a in r["do"]:
            kind, got = a["do"], []
            if kind == "score":
                values = {a["points"], a.get("to"), a.get("step")} - {None, 0}
                got = near(said(values, "points"), parts)
                if not got:                                 # "double in the last 10 seconds"
                    for t in s.said("times"):
                        got += [_spot(n) for n in s.said("points") if n.value * t.value in values] + [_spot(t)]
                if a.get("how"):
                    got += near(s.spots(a["how"]), parts)
            elif kind == "add":
                got = near(said({a["seconds"]}, "add"), parts)
            elif kind == "say":
                says = near(s.spots("say"), parts)
                got = says + near(_shown(s, a["text"]), {p for _a, _b, p in says})
            elif kind == "save":
                got = near(s.spots("save"), parts) + said({a["seconds"]}, "save")
            elif kind == "multiball":
                got = near(s.spots("multiball"), parts) + said({a["balls"]}, "balls")
            elif kind == "end":
                got = near(s.spots("finish"), parts)
            else:
                got = near(s.spots(kind), parts)
            a["words"] = words(got)
        r["words"] = r["words"] or joined(a["words"] for a in r["do"])
