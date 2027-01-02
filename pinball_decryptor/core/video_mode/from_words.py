"""A video mode from a sentence (PAD-2783): "a speedboat chases smugglers through a stormy harbor for 40 seconds".

The language model of :mod:`..mode_writer` only says what things look like: short lines, one a role (``PLAYER a red
speedboat``). The rest is read here, from the sentence itself: which game kind it asks for, and what each number is for.
:func:`check` then holds the lines against the sentence. A word that ended up nowhere is in the plan's ``left``, and the
person sees it before anything is painted.

:func:`build` turns a plan into a document from the kind's own starter (:mod:`.kinds`), so it checks and plays as it is,
with drawn shapes; :mod:`.word_art` puts the painted pictures in their place.

Nothing here knows a maker: the document is the same for every machine."""
from __future__ import annotations

import re

from .. import mode_writer as MW
from ..mode_words import _SCALES, _SECS, _TENS, _UNITS, _tidy
from . import art_placeholder, kinds, kinds_buttons

SENTENCE_MAX = MW.SENTENCE_MAX
#: The kinds a sentence can ask for, in the order the prompt names them.
KINDS = ("chase", "aim", "boss", "mash", "tug", "rhythm", "dodge")
ROLES = ("PLAYER", "ENEMY", "DANGER", "PICKUP", "SHOT", "THING", "PLACE", "STYLE")
SOUNDS = ("fire", "hit", "music")
LABELS = {"PLAYER": "You", "ENEMY": "Enemy", "DANGER": "Danger", "PICKUP": "Pickup", "SHOT": "Shot", "THING": "Center",
          "PLACE": "Background"}
#: What each kind has a place for, and which of them it cannot do without.
TAKES = {"chase": ("PLAYER", "ENEMY", "DANGER", "PICKUP", "SHOT"), "aim": ("ENEMY", "PICKUP", "PLAYER"),
         "boss": ("ENEMY", "PLAYER", "DANGER"), "mash": ("THING", "PLAYER", "ENEMY"), "tug": ("THING", "PLAYER", "ENEMY"),
         "rhythm": ("PLAYER", "ENEMY"), "dodge": ("ENEMY", "PLAYER", "DANGER")}
NEEDS = {"chase": ("PLAYER",), "aim": ("ENEMY",), "boss": ("ENEMY", "PLAYER"), "mash": ("THING",), "tug": ("THING",),
         "rhythm": ("PLAYER",), "dodge": ("ENEMY",)}

_KIND_RE = [    # a sentence that says one of these means that kind; the first in the sentence counts
    ("mash", r"mash(?:es|ing)?|hammer(?:ing)? (?:the |a )?button|tap(?:ping)? (?:the |a )?button|button[- ]?mash\w*"
             r"|as fast as (?:you|they|he|she) can"),
    ("tug", r"tug[- ]?of[- ]?war|tug(?:ging)?"),
    ("rhythm", r"rhythm|(?:on|to|with) the beat|in time (?:to|with)|danc(?:e|es|ing)|to the music"),
    ("boss", r"boss(?: fight| battle)?|weak (?:point|spot)s?"),
    ("chase", r"chas(?:e|es|ed|ing)|rac(?:e|es|ing)|pursu\w+|outrun\w*|flee(?:s|ing)?"),
]
_KIND_SOFT = [  # and these only when none of the above is there
    ("aim", r"shoot(?:s|ing)?|aim(?:s|ing)?|blast(?:s|ing)?|snip(?:e|es|ing)|gun(?:s|ning)? down|target practice"
            r"|protect\w*|defend\w*"),
    ("dodge", r"dodg(?:e|es|ing)|duck(?:ing)? (?:and|under)"),
    ("chase", r"escap(?:e|es|ing)|collect\w*|gather\w*|catch\w*|driv(?:e|es|ing)|rid(?:e|es|ing)|sail(?:s|ing)?|steer(?:s|ing)?|fl(?:y|ies) through"),
]
#: Words a kind does by being that kind.
_DOES = {
    "chase": "chase race pursue outrun flee escape drive sail steer fly ride speed dodge avoid weave swerve lane through "
             "past across along",
    "aim": "shoot aim blast snipe gun down fire target sight crosshair land landing reach practice kill destroy "
           "protect defend",
    "boss": "boss fight battle beat defeat destroy kill shoot aim weak point spot hit dodge avoid attack phase stage spit throw "
            "launch breathe drop hurl",
    "mash": "mash hammer tap press button fast action fill meter",
    "tug": "tug war pull hold mash button against meter",
    "rhythm": "rhythm beat time music press button hit dance follow note",
    "dodge": "dodge duck avoid attack warning press button jump react",
}
_SHOOTS = "shoot fire blast gun destroy kill sink hit down"
_COLLECTS = "collect grab catch pick gather up"
#: Words that ask for nothing by themselves.
_FILLER = set("""
a an the this that these those it its it's they them their there here i i'm i'd me my we us our you your he him his she her
player players and or but so also plus then while when whenever if once with within for from of to in on at into onto off
by as over under above below behind between against among near beside around out up down back away toward towards
is are be being been was were will would should can could gets get got getting has have had having do does make makes
making made create creates creating want wants like please let lets let's need needs must where which who what just only
very really some any other each every per all both more than about around until till during before after
game games mode modes video play plays playing player's player-controlled try tries trying keep keeps one
win wins winning lose loses losing survive survives surviving last lasts lasting ends end ending finish goal score
seconds second secs sec minute minutes points point pts worth total long
""".split())
_NOT = {"no", "without", "never", "not", "don't", "dont"}
_FAST, _SLOW = {"fast", "faster", "quick", "quickly", "hard", "difficult", "frantic", "tough"}, \
               {"slow", "slower", "slowly", "easy", "gentle", "relaxed"}
_PACE = {"fast": 1.35, "slow": 0.72}

_IRREGULAR = {"men": "man", "women": "woman", "mice": "mouse", "geese": "goose", "feet": "foot", "teeth": "tooth",
              "children": "child", "wolves": "wolf", "knives": "knife", "thieves": "thief", "fallen": "fall", "shot": "shoot",
              "shots": "shoot", "flies": "fly", "flew": "fly", "sank": "sink"}


def _stem(word):
    w = word.lower().replace("\u2019", "'")
    w = re.sub(r"'s?$", "", w)
    w = _IRREGULAR.get(w, w)
    w = re.sub(r"our(?=$|s$|ed$|ing$|ful$|y$)", "or", w) if len(w) > 4 else w
    for end in ("ings", "ing", "ed", "ers", "er", "ies", "es", "ly", "s", "y", "e"):
        if w.endswith(end) and len(w) - len(end) >= 3:
            w = w[:-len(end)]
            break
    if len(w) > 3 and w[-1] == w[-2]:
        w = w[:-1]
    return w


def _same(a, b):
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def _stems(text):
    return [_stem(w) for w in re.findall(r"[A-Za-z][A-Za-z']*", text or "") if w.lower() not in _FILLER]


# ---- the sentence ----------------------------------------------------------------------------------------------------
class Word:
    __slots__ = ("text", "low", "at", "end", "stem", "value", "part")

    def __init__(self, text, at, end, part, value=None):
        self.text, self.at, self.end, self.part, self.value = text, at, end, part, value
        self.low = text.lower()
        self.stem = _stem(text) if value is None else ""


class Sentence:
    """The sentence's words and numbers ("twenty five", "5 million" and "40k" are one word each), and the kind it asks
    for, or ""."""

    def __init__(self, text):
        self.typed = str(text or "")
        self.text, self._from = _tidy(self.typed)
        self.low = self.text.lower()
        self.title = ""
        m = re.search(r'(?i)\b(?:called|named|titled)\s+(?:"([^"]+)"|([A-Z][\w\']*(?: [A-Z][\w\']*)*))', self.text)
        self.named = (m.start(), m.end()) if m else None
        if m:
            self.title = (m[1] or m[2]).strip()[:40]
        self.words = self._cut()
        self.kind = self._kind()

    def _cut(self):
        raw, part = [], 0
        for m in re.finditer(r"\d[\d,]*(?:\.\d+)?|[A-Za-z][A-Za-z']*|[,;.!?:]", self.text):
            if m[0] in ",;.!?:":
                part += 1
                continue
            if self.named and self.named[0] <= m.start() < self.named[1]:
                continue
            t = m[0].rstrip(",")
            raw.append((t, m.start(), m.start() + len(t), part))
        out, i = [], 0
        while i < len(raw):
            value, n = self._number(raw, i)
            if n:
                a, b = raw[i], raw[i + n - 1]
                out.append(Word(self.text[a[1]:b[2]], a[1], b[2], a[3], value))
                i += n
            else:
                out.append(Word(*raw[i]))
                i += 1
        return out

    @staticmethod
    def _number(raw, i):
        """``(value, how many words)`` of the number that starts at *i*."""
        total, now, n = 0, None, 0
        while i + n < len(raw) and raw[i + n][3] == raw[i][3]:
            w = raw[i + n][0].lower()
            if re.match(r"\d", w):
                if now is not None:
                    break
                now = float(w.replace(",", ""))
            elif w in _TENS and now is None:
                now = _TENS[w]
            elif w in _UNITS and (now is None or (now in _TENS.values() and 0 < _UNITS[w] < 10)):
                if w == "one" and now is None:
                    after = raw[i + n + 1][0].lower() if i + n + 1 < len(raw) else ""
                    if after not in _SECS and after not in _SCALES and after not in ("life", "lives", "miss", "hit"):
                        break
                now = (now or 0) + _UNITS[w]
            elif w == "dozen":
                now = (now or 1) * 12
            elif w in _SCALES and now is not None and (w not in ("m", "b", "k") or raw[i + n - 1][2] == raw[i + n][1]):
                now *= _SCALES[w]
                if _SCALES[w] >= 1000:
                    total, now = total + now, 0
            else:
                break
            n += 1
        if now is None:
            return None, 0
        v = total + now
        return (int(v) if v == int(v) else v), n

    def _kind(self):
        low = re.sub(r"(?<![\w'])(?:no|without|never|not|don't) (?:any )?[\w']+", lambda m: " " * len(m[0]), self.low)
        for table in (_KIND_RE, _KIND_SOFT):
            got = [(m.start(), kind) for kind, rx in table for m in [re.search(r"(?<![\w'])(?:%s)(?![\w'])" % rx, low)]
                   if m]
            if got:
                return min(got)[1]
        return ""

    def spans(self, words):
        """Runs of *words* as ``[from, to]`` in what was typed."""
        out, last = [], None
        for w in words:
            i = self.words.index(w)
            a, b = self._from[w.at], self._from[w.end - 1] + 1
            between = self.words[last + 1:i] if last is not None else ()
            if last is not None and i - last <= 3 and all(x.low in _FILLER and x.part == w.part for x in between) \
                    and self.words[last].part == w.part:
                out[-1][1] = b
            else:
                out.append([a, b])
            last = i
        return out


# ---- what the model is told -----------------------------------------------------------------------------------------------
_SYSTEM = """You plan a small arcade game for the screen of a pinball machine from one sentence. Reply with short lines only.
KIND one of: %(kinds)s
 chase: steer between lanes, things come at you
 aim: move a sight and shoot what falls from the sky
 boss: one big enemy with weak points
 mash: hit a button fast to fill a meter
 tug: pull something against the other side
 rhythm: press buttons to the beat
 dodge: one enemy attacks, press the button it warns of
NAME a short title, 2 to 4 words
GOAL what the player must do, under 50 letters
Then what each thing looks like, one thing a line, no numbers of seconds or points in them:
PLAYER who or what the player is
ENEMY who or what is against the player
DANGER what must be dodged
PICKUP what is collected
SHOT what the player fires
THING for mash and tug: the one thing in the middle
PLACE the scenery behind it, with its time of day and weather
STYLE only if the sentence names an art style
SOUND fire, SOUND hit: the sounds of firing (or pressing) and of a hit. SOUND music: the music
CANNOT words that none of the lines above can say
Rules: use the sentence's own words, all of them, with their colors and adjectives. A painter sees each line on its own, so say what kind of thing it is when a word can mean two (at sea a mine is \
a round black naval mine with spikes, a bat in a cave is a flying bat). Leave out a line the sentence says \
nothing about, except KIND, NAME, GOAL, PLACE and the three SOUND lines. Describe things, not actions."""

_EXAMPLES = [
    ("a red sports car chases bank robbers through a neon city at night for 50 seconds, dodging oil barrels", "chase",
     "KIND chase\nNAME NEON PURSUIT\nGOAL Chase down the bank robbers\nPLAYER a red sports car\n"
     "ENEMY bank robbers in a getaway car\nDANGER an oil barrel\nPLACE a neon city street at night\n"
     "SOUND fire a quick pistol shot\nSOUND hit a car crash\nSOUND music fast synth chase music"),
    ("shoot 15 zombies in a foggy graveyard with 30 bullets", "aim",
     "KIND aim\nNAME GRAVEYARD SHIFT\nGOAL Shoot the zombies\nENEMY a green zombie\nPLACE a foggy graveyard at night\n"
     "SOUND fire a shotgun blast\nSOUND hit a zombie groan\nSOUND music creepy organ music"),
    ("knight against a three headed dragon boss that spits green fire on top of a castle, 4 lives", "boss",
     "KIND boss\nNAME DRAGON KEEP\nGOAL Hit the dragon's weak spots\nENEMY a three headed dragon\nPLAYER a knight in armor\n"
     "DANGER a ball of green fire\nPLACE the top of a castle\nSOUND fire a sword swing\nSOUND hit a dragon roar\n"
     "SOUND music epic orchestra battle music"),
    ("hammer the button to blow up a red balloon at the fairground, worth 2 million, and text my friends", "mash",
     "KIND mash\nNAME BIG BALLOON\nGOAL Blow up the red balloon\nTHING a big red balloon\nPLACE a sunny fairground\n"
     "SOUND fire a short puff of air\nSOUND hit a balloon pop\nSOUND music cheerful fairground organ\n"
     "CANNOT text my friends"),
    ("tug of war between a farmer and an angry bull over a stuck truck in a muddy swamp", "tug",
     "KIND tug\nNAME MUD PULL\nGOAL Pull the truck out of the mud\nTHING a stuck truck covered in mud\n"
     "PLAYER a farmer pulling a rope\nENEMY an angry bull pulling a rope\nPLACE a muddy swamp\n"
     "SOUND fire an engine rev\nSOUND hit a wet splash\nSOUND music country rock with banjo"),
    ("a skeleton guitarist plays to the beat in a hell nightclub, pixel art", "rhythm",
     "KIND rhythm\nNAME BONE SOLO\nGOAL Hit every note\nPLAYER a skeleton guitarist\nPLACE a nightclub in hell\n"
     "STYLE pixel art\nSOUND fire a guitar pluck\nSOUND hit a power chord\nSOUND music heavy metal"),
    ("dodge 12 punches from an angry gorilla boxer", "dodge",
     "KIND dodge\nNAME GORILLA BOUT\nGOAL Dodge the punches\nENEMY an angry gorilla boxer throwing punches\n"
     "PLACE a boxing ring under bright lights\nSOUND fire a fast whoosh\nSOUND hit a punch landing\n"
     "SOUND music tense boxing crowd drums"),
]


def _asked(text, kind):
    return text + ("\n(KIND is %s)" % kind if kind else "")


def prompt():
    """The part that is the same for every sentence."""
    out = MW._turn("system", _SYSTEM % {"kinds": ", ".join(KINDS)})
    for said, kind, lines in _EXAMPLES:
        out += MW._turn("user", _asked(said, kind)) + MW._turn("assistant", lines)
    return out


def parse(said):
    """The model's lines: ``{"KIND", "NAME", "GOAL", "roles": {role: words}, "sounds": {...}, "cannot": [...]}``."""
    got = {"KIND": "", "NAME": "", "GOAL": "", "roles": {}, "sounds": {}, "cannot": []}
    for line in str(said or "").splitlines():
        line = line.strip().strip("`*-").strip()
        word, _, rest = line.partition(" ")
        word, rest = word.upper().rstrip(":"), " ".join(re.sub(r"[*`_]+", "", rest).split()).strip(" .\"'")
        if not rest or rest.lower() in ("none", "no", "nothing", "n/a", "not said"):
            continue
        if word == "SOUND":
            which, _, rest = rest.partition(" ")
            which, rest = which.lower().rstrip(":"), rest.strip(" :")
            if which in SOUNDS and rest:
                got["sounds"].setdefault(which, rest[:160])
        elif word == "KIND":
            got["KIND"] = next((k for k in KINDS if k in rest.lower()), "")
        elif word in ("NAME", "GOAL"):
            got[word] = rest
        elif word == "CANNOT":
            got["cannot"].append(rest)
        elif word in ROLES:
            got["roles"].setdefault(word, rest[:160])
    return got


# ---- the plan ----------------------------------------------------------------------------------------------------------
_VERBS = (("PICKUP", "collect gather grab catch"), ("DANGER", "dodge avoid"), ("ENEMY", "chase shoot blast snipe pursue"))
_JOINS = set("and or but while through over in on at with from to for before until as past across under into around behind"
             " between against within during after then deep high who that which near along down when is are".split())


def _by_verbs(s, kind):
    """The roles the sentence itself names: what stands after "collecting" or "dodging", and both sides of a
    "between ... and ...", as its own words."""
    out = {}

    def after(i):
        got = []
        for w in s.words[i:i + 7]:
            if w.part != s.words[i - 1].part or w.low in _JOINS or w.low in _NOT:
                break
            if w.value is None and w.low not in ("the", "some", "as", "many", "all"):
                got.append(w.text)
        return " ".join(got) if len(got) <= 5 and _stems(" ".join(got)) else ""

    for i, w in enumerate(s.words):
        if w.value is not None:
            continue
        for r, verbs in _VERBS:
            if any(_same(w.stem, _stem(v)) for v in verbs.split()) and (i == 0 or s.words[i - 1].low not in _NOT):
                k = i + 2 if i + 1 < len(s.words) and s.words[i + 1].low in ("down", "up") else i + 1
                text = after(k) if k < len(s.words) else ""
                if text:
                    out.setdefault(r, text)
        if w.low == "from" and kind in ("boss", "aim") and i + 1 < len(s.words) and s.words[i + 1].low in ("a", "an", "my"):
            text = after(i + 1)
            if text:
                out.setdefault("PLAYER", text)
        if w.low == "between" and i + 1 < len(s.words):
            a = after(i + 1)
            j = next((k for k in range(i + 1, min(i + 8, len(s.words))) if s.words[k].low == "and"), None)
            b = after(j + 1) if j and j + 1 < len(s.words) else ""
            if a and b:
                out.setdefault("PLAYER", a)
                out.setdefault("ENEMY", b)
    if kind == "dodge":                                         # what is dodged there are the attacks
        out.pop("DANGER", None)
    return out


def _clip(text, most):
    text = " ".join(str(text or "").split())
    return text if len(text) <= most else text[:most + 1].rsplit(" ", 1)[0][:most].rstrip(" ,.")


class Plan(dict):
    """``kind, name, goal, roles, sounds, seconds, lives, misses, count, each, prize, bpm, lanes, ammo, rate, stages, weak,
    accuracy, pace, fire, jump``; ``left``: the words that are nowhere, as typed; ``lost``: where they are;
    ``told``: words only its title or its goal says; ``made_up``: the roles the sentence said nothing about; ``notes``."""
    __getattr__ = dict.get


_LIMITS = {     # kind -> what its clock can be, seconds
    "chase": (10, 300), "aim": (10, 300), "boss": (10, 300), "mash": (4, 60), "tug": (10, 120), "rhythm": (10, 120),
    "dodge": (6, 180)}


def _put(plan, key, value, low, high, what):
    kept = max(low, min(high, value))
    if kept != value:
        plan["notes"].append("%s goes from %s to %s, so it is %s." % (what, format(low, ","), format(high, ","),
                                                                      format(kept, ",")))
    plan[key] = kept


def _read_number(s, i, plan, roles):
    """What the number at word *i* is for: sets it in *plan* and returns the words that say it, or None."""
    kind, words = plan["kind"], s.words
    w = words[i]
    near = [x for x in words[i + 1:i + 5] if x.part == w.part and x.value is None]
    low = [x.low for x in near] + ["", "", "", ""]
    before = words[i - 1].low if i else ""
    each = next((x for x in words if x.low in ("each", "every", "per", "apiece") and abs(words.index(x) - i) <= 5
                 and x.part == w.part), None)
    if low[0] in _SECS:
        t = w.value * _SECS[low[0]]
        if plan.get("seconds") is not None:                     # "the last 5 seconds": a second time has no place
            return None
        _put(plan, "seconds", t, *_LIMITS[kind], "The time")
        return [w, near[0]]
    if low[0] in ("bpm",) or (low[0] in ("beat", "beats") and low[1] in ("a", "per") and low[2] == "minute"):
        if kind != "rhythm":
            return None
        _put(plan, "bpm", w.value, 60, 200, "The tempo")
        return [w] + near[:1 if low[0] == "bpm" else 3]
    points = low[0] in ("point", "points", "pts")
    if points or (w.value >= 1000 and not _names(near, roles)):
        if each is not None and kind in ("chase", "aim"):
            _put(plan, "each", int(w.value), 0, 1000000, "What one pays")
        else:
            plan["prize"] = int(w.value)
        return [w] + near[:1 if points else 0] + ([each] if each else [])
    if low[0] in ("life", "lives", "heart", "hearts", "health"):
        if kind in ("mash", "tug"):
            return None
        _put(plan, "misses" if kind in ("aim", "dodge", "rhythm") else "lives", int(w.value), 1, 20, "The lives")
        return [w, near[0]]
    if low[0] in ("miss", "misses", "mistake", "mistakes") or before in ("miss", "misses") \
            or (low[0] in ("get", "gets", "slip", "slips", "getting") and low[1] in ("past", "through", "away", "by")):
        if kind not in ("aim", "dodge", "rhythm"):
            return None
        _put(plan, "misses", int(w.value), 1, 50, "The misses")
        return [w] + near[:2 if low[0].startswith(("get", "slip")) else 1]
    if low[0] in ("lane", "lanes") and kind == "chase":
        _put(plan, "lanes", int(w.value), 2, 5, "The lanes")
        return [w, near[0]]
    if low[0] in ("bullet", "bullets", "shot", "shots", "rounds", "ammo", "missiles", "arrows") and kind in ("chase", "aim"):
        if low[1] in ("a", "per") and low[2] in _SECS:
            _put(plan, "rate", w.value, 0.5, 30, "The shots a second")
            return [w] + near[:3]
        _put(plan, "ammo", int(w.value), 1, 999, "The shots")
        return [w, near[0]]
    if low[0] == "weak" and kind == "boss":
        _put(plan, "weak", int(w.value), 1, 5, "The weak points")
        return [w] + near[:2]
    if low[0] in ("stage", "stages", "phase", "phases") and kind == "boss":
        _put(plan, "stages", int(w.value), 1, 5, "The stages")
        return [w, near[0]]
    if low[0] in ("percent", "accuracy") and kind == "rhythm":
        _put(plan, "accuracy", w.value, 1, 100, "The accuracy")
        return [w, near[0]]
    if low[0] in ("time", "times", "press", "presses", "tap", "taps", "hit", "hits"):
        if kind in ("mash", "boss"):
            _put(plan, "count", int(w.value), 1, 300 if kind == "mash" else 60, "The hits" if kind == "boss" else "The presses")
            return [w, near[0]]
        return None
    if kind == "dodge" and near and any(x.stem == "dodg" or x.low == "avoid" for x in words[max(0, i - 2):i]):
        _put(plan, "count", int(w.value), 1, 99, "The attacks")
        return [w, near[0]]
    role = _names(near, roles)
    if not role:
        return None
    if re.search(r"(?i)\b%s\b" % re.escape(w.text), roles[role]) and role not in ("ENEMY", "PICKUP", "DANGER"):
        return [w]                                              # "two ogres" is in the picture
    if (role, kind) in (("ENEMY", "chase"), ("ENEMY", "aim")):
        _put(plan, "count", int(w.value), 1, 60, "How many there are to shoot")
    elif role == "PICKUP" and kind in ("chase", "aim"):
        _put(plan, "gather", int(w.value), 1, 40, "How many there are to collect")
    elif kind == "dodge" and not re.search(r"(?i)\b%s\b" % re.escape(w.text), roles["ENEMY"]):
        _put(plan, "count", int(w.value), 1, 99, "The attacks")
    elif re.search(r"(?i)\b%s\b" % re.escape(w.text), roles[role]):
        return [w]                                              # "a three headed dragon"
    else:
        return None
    roles[role] = " ".join(re.sub(r"(?i)^(?:the )?(?:\d+|%s|(?:%s)(?:[ -](?:%s))*)\s+" % (
        re.escape(w.text), "|".join(_TENS) + "|" + "|".join(x for x in _UNITS if x != "one"), "|".join(_UNITS)), "",
        roles[role]).split())
    return [w]


def _names(near, roles):
    """The role whose words have one of the first words of *near* in them."""
    for x in near[:3]:
        if x.low in _FILLER:
            continue
        for role in ("ENEMY", "PICKUP", "DANGER", "PLAYER", "THING", "PLACE"):
            if any(_same(x.stem, y) for y in _stems(roles.get(role, ""))):
                return role
    return ""


def check(s, said):
    """The :class:`Plan` of the model's lines *said* for the :class:`Sentence` *s*."""
    got = parse(said)
    kind = s.kind or got["KIND"] or "aim"
    plan = Plan(kind=kind, notes=[], sounds=dict(got["sounds"]), pace=1.0, fire=True, jump=False)
    asked = [w.stem for w in s.words if w.value is None and w.low not in _FILLER]

    def mine(text):
        return any(_same(x, y) for x in _stems(text) for y in asked)

    # ---- who is who: each thing goes where this kind has a place for it
    roles = {r: t for r, t in got["roles"].items() if r not in ("PLACE", "STYLE")}
    if "THING" in TAKES[kind]:
        if "THING" not in roles:
            first = next((r for r in ("ENEMY", "PLAYER", "DANGER", "PICKUP") if mine(roles.get(r, ""))), None)
            if first:
                roles["THING"] = roles.pop(first)
    elif "THING" in roles:
        free = next((r for r in NEEDS[kind] + ("ENEMY",) if r in TAKES[kind] and r not in roles), None)
        thing = roles.pop("THING")
        if free:
            roles[free] = thing
    if kind in ("aim", "dodge", "boss") and "ENEMY" not in roles and "DANGER" in roles:
        roles["ENEMY"] = roles.pop("DANGER")
    roles = {r: roles[r] for r in TAKES[kind] if r in roles}

    said = _by_verbs(s, kind)
    if kind == "chase" and "PICKUP" in said and "PICKUP" not in roles and "ENEMY" in roles \
            and any(_same(_stems(said["PICKUP"])[-1], y) for y in _stems(roles["ENEMY"])):
        roles["PICKUP"] = roles.pop("ENEMY")                    # what is caught is no enemy
    for r, text in said.items():                                # what it says outright and the model passed over
        if r in TAKES[kind] and not any(any(_same(_stems(text)[-1], y) for y in _stems(t)) for t in roles.values()):
            if r not in roles or not mine(roles[r]) or (r == "PLAYER" and " from " in s.low):
                roles[r] = text

    # ---- what it must not have
    done, off = set(), []
    for i, w in enumerate(s.words):
        if w.low not in _NOT:
            continue
        rest = [x for x in s.words[i + 1:i + 5] if x.part == w.part and x.low not in _FILLER][:2]
        if not rest or rest[0].value is not None:               # "don't let 4 get past" is a number's
            done.add(w)
            continue
        what = rest[0]
        gone = [r for r, t in roles.items() if any(_same(what.stem, y) for y in _stems(t))]
        for r in gone:
            if r not in NEEDS[kind]:
                del roles[r]
        if kind == "chase" and _same(what.stem, _stem("shooting")) or what.low in ("shooting", "firing", "guns", "weapons"):
            if kind == "chase":
                plan["fire"] = False
                done |= {w, what}
                continue
        if what.low in ("enemies", "enemy", "pickups") and kind == "chase":
            roles.pop("ENEMY" if what.low != "pickups" else "PICKUP", None)
            done |= {w, what}
            continue
        off += [w, what]
        done |= {w, what}

    # ---- a thing nobody asked for stays out, unless the game needs one
    for r in list(roles):
        if not mine(roles[r]) and r not in NEEDS[kind]:
            del roles[r]
    missing = [r for r in NEEDS[kind] if r not in roles]
    lives = any(w.low in ("life", "lives", "heart", "hearts", "health") for w in s.words)
    if kind == "chase" and not {"ENEMY", "DANGER"} & set(roles) and (lives or "PICKUP" not in roles) and not any(w.low in ("enemies", "enemy") for w in off):
        missing.append("ENEMY")
    place = got["roles"].get("PLACE", "")
    if place:
        roles["PLACE"] = place

    # ---- the numbers
    for i, w in enumerate(s.words):
        if w.value is not None and w not in done:
            said_by = _read_number(s, i, plan, roles)
            if said_by:
                done |= set(said_by)
            else:
                off.append(w)

    # ---- its pace, jumping and shooting
    pictures = [x for t in list(roles.values()) + [got["roles"].get("STYLE", "")] for x in _stems(t)]
    for w in s.words:
        if w in done or w.value is not None:
            continue
        if (w.low in _FAST or w.low in _SLOW) and not any(_same(w.stem, x) for x in pictures):
            if kind == "mash" and "as fast as" in s.low:
                continue
            plan["pace"] = _PACE["fast" if w.low in _FAST else "slow"]
            done.add(w)
        elif w.stem == "jump" and kind == "chase" and not any(_same(_stem(x), y.stem) for x in _SHOOTS.split()
                                                              for y in s.words if y.value is None and y is not w):
            plan["jump"], plan["fire"] = True, False
            done.add(w)
    if kind == "chase" and "ENEMY" not in roles and "ENEMY" not in missing:
        plan["fire"] = False

    # ---- every other word: in a picture, a sound, or what this kind does
    does = [_stem(x) for x in _DOES[kind].split()]
    if kind == "chase" and plan["fire"]:
        does += [_stem(x) for x in _SHOOTS.split()]
    if "PICKUP" in roles:
        does += [_stem(x) for x in _COLLECTS.split()]
    clock = plan.get("seconds") or kind in ("aim", "boss", "mash", "tug")
    does += [_stem(x) for x in "time timer clock limit run out before".split()] if clock else []
    sung = any(w.low in ("music", "song", "songs", "sound", "sounds", "tune", "soundtrack", "noise", "noises") for w in s.words)
    does += [_stem(x) for x in ("music", "song", "sound", "tune", "soundtrack", "noise")] if plan["sounds"] else []
    heard = [] if not sung else [x for k, t in plan["sounds"].items() for x in _stems(t) if not (kind == "rhythm" and k == "music")]
    style = got["roles"].get("STYLE", "")
    if style and mine(style):
        plan["style"] = style
    else:
        plan["style"] = style = ""
    shown = [x for t in list(roles.values()) + [style] for x in _stems(t)]
    name = s.title or _clip(got["NAME"], 40) or kinds.KINDS[kind]["label"]
    words_only = _stems(name) + _stems(got["GOAL"])
    told, left = [], []
    for w in s.words:
        if w in done or w in off or w.value is not None or w.low in _FILLER:
            continue
        if any(_same(w.stem, x) for x in shown + heard) or w.stem in does:
            continue
        (told if any(_same(w.stem, x) for x in words_only) else left).append(w)
    left = [w for w in s.words if w in left or w in off]

    plan.update(name=name, roles=roles, missing=missing, goal=_goal(s, got["GOAL"], plan),
                made_up=[r for r in roles if not mine(roles[r])],
                own_sounds=[k for k, t in plan["sounds"].items() if not mine(t)],
                lost=s.spans(left), told=[s.typed[a:b] for a, b in s.spans(told)])
    plan["left"] = [s.typed[a:b] for a, b in plan["lost"]]
    plan["sentence"] = s.typed
    build(plan, "plan")                                         # what does not fit is in the notes before anyone says yes
    return plan


def _goal(s, said, plan):
    """The line under the title: the model's own, unless a number in it is not one of the sentence's."""
    said = _clip(said, 60)
    if said.lower() in _SYSTEM.lower() or not any(_same(x, w.stem) for x in _stems(said) for w in s.words if w.stem):
        return ""                                               # the prompt's own words back
    have = {w.value for w in s.words if w.value is not None}
    if said and all(float(n.replace(",", "")) in have for n in re.findall(r"\d[\d,]*(?:\.\d+)?", said)):
        return said
    return ""


def write(text, on_text=None, cancel=None, run=None):
    """The :class:`Plan` for *text*. *on_text* gets the lines as they are written; *run* stands in for the model in
    tests. Raises :class:`..mode_writer.WriteError` with what to change when the sentence itself is the trouble."""
    from .. import picture_maker
    s = Sentence(text)
    if not s.words:
        raise MW.WriteError("Say what happens in the game, and where.")
    if len(s.typed) > SENTENCE_MAX:
        raise MW.WriteError("Say it in %d letters or fewer." % SENTENCE_MAX)
    why = picture_maker.refusal(text)
    if why:
        raise MW.WriteError(why)
    static, asked = prompt(), _asked(s.text, s.kind)
    with MW.held(run) as ask:
        said = ask(static, MW._turn("user", asked) + "<|im_start|>assistant\n", on_text, cancel)
        plan = check(s, said)
        wrong = _complaints(plan)
        if wrong:
            again = "%s Write all the lines again for: %s" % (" ".join(wrong), asked)
            said2 = ask(static, MW._turn("user", asked) + MW._turn("assistant", said) + MW._turn("user", again)
                        + "<|im_start|>assistant\n", on_text, cancel)
            second = check(s, said2)
            if (len(second["missing"]), len(second["left"])) < (len(plan["missing"]), len(plan["left"])):
                plan, said = second, said2
    plan["said"] = said
    return plan


def _complaints(plan):
    out = ["There is no %s line. It is needed." % r for r in plan["missing"] + ["PLACE"] * ("PLACE" not in plan["roles"])]
    if plan["left"]:
        out.append("These words are in no line: %s. Put them in the line of what they describe, or in CANNOT."
                   % ", ".join(plan["left"]))
    return out


# ---- the plan as it is shown -------------------------------------------------------------------------------------------
def facts(plan):
    """What the numbers became, a short line each."""
    k, out = plan["kind"], []
    t = length(plan)
    hits = plan.count or 0
    if k == "chase":
        out.append("Shoot %d in %d seconds" % (hits, t) if hits else "Collect %d in %d seconds" % (plan.gather, t) if plan.gather
                   else "Last %d seconds" % t)
        out.append("%d hits and it is lost" % (plan.lives or 5))
    elif k == "aim":
        out.append("Shoot %d in %d seconds" % (hits or 8, t) if not plan.gather or hits else "Shoot %d pickups in %d seconds"
                   % (plan.gather, t))
        out.append("%d may get past" % ((plan.misses or 3) - 1) if (plan.misses or 3) > 1 else "None may get past")
    elif k == "boss":
        out += ["Beat it in %d seconds" % t, "%d hits and it is lost" % (plan.lives or 5)]
        out.append("%d hits bring it down" % boss_hits(plan)[1])
    elif k == "mash":
        out.append("%d presses in %d seconds" % (hits, t) if hits else "Fill the meter in %d seconds" % t)
    elif k == "tug":
        out.append("Win the pull in %d seconds" % t)
    elif k == "rhythm":
        out += ["%d beats a minute, %d seconds" % (plan.bpm or tempo(plan), t), "%d %% right wins" % (plan.accuracy or 70)]
    else:
        out.append("Last %d seconds" % t if plan.seconds and not hits else "Dodge %d attacks" % (hits or 8)
                   + (" in %d seconds" % t if plan.seconds else ""))
        out.append("%d hits and it is lost" % (plan.misses or 3))
    for key, words in (("lanes", "%d lanes"), ("ammo", "%d shots in all"), ("rate", "%g shots a second")):
        if plan.get(key):
            out.append(words % plan[key])
    if plan.each:
        out.append("%s points for each" % format(plan.each, ","))
    if plan.prize:
        out.append("%s points for winning" % format(plan.prize, ","))
    if plan["pace"] != 1:
        out.append("Faster than usual" if plan["pace"] > 1 else "Slower than usual")
    if plan["jump"]:
        out.append("Action jumps")
    elif k == "chase":
        out.append("Action fires" if plan["fire"] else "No shooting")
    return out


# ---- the document ------------------------------------------------------------------------------------------------------
W, H = kinds.W, kinds.H
HORIZON = 360                       # where a chase's ground begins; its lanes are below (compiler: the band)
#: How large a painted picture may be on the stage, and the point that is put in place.
FRAME = {("chase", "PLAYER"): (190, 116), ("chase", "ENEMY"): (160, 110), ("chase", "DANGER"): (88, 80),
         ("chase", "PICKUP"): (68, 68), ("chase", "SHOT"): (30, 54),
         ("aim", "ENEMY"): (128, 96), ("aim", "PICKUP"): (72, 72), ("aim", "PLAYER"): (190, 170),
         ("boss", "ENEMY"): (560, 270), ("boss", "PLAYER"): (180, 130), ("boss", "DANGER"): (58, 58),
         ("mash", "THING"): (460, 370), ("tug", "THING"): (460, 340), ("dodge", "ENEMY"): (380, 230),
         ("dodge", "PLAYER"): (180, 180), ("dodge", "DANGER"): (100, 90)}
SIDE_FRAME = (280, 320)
BACKDROP = {"chase": (W, 400)}      # the rest are the whole stage


_WATER = "water sea ocean harbor river lake canal bay lagoon underwater wave swamp boat ship sail submarine port dock coast " \
         "beach island pirate"
_SPACE = "space star galaxy asteroid nebula planet orbit cosmic moon"


def _ground(plan):
    """What a chase runs on: the drawn layer that scrolls under it."""
    for shape, words in (("waves", _WATER), ("stars", _SPACE)):
        have = _stems(" ".join([plan["roles"].get("PLACE", ""), plan["roles"].get("PLAYER", "")]))
        if any(_same(_stem(x), y) for x in words.split() for y in have):
            return shape
    return "ground"


GROUND_COLOURS = {"waves": ("#0a2240", "#2f6fa8"), "stars": ("#ffffff", "#8f9bd8"), "ground": ("#3a2f2a", "#7a6150")}


def ground_colours(plan):
    return GROUND_COLOURS[_ground(plan)]


def tempo(plan):
    return {True: 150, False: 90}.get(plan["pace"] > 1) if plan["pace"] != 1 else kinds_buttons.RHYTHM_BPM


def length(plan):
    """How long the play is, seconds."""
    k, t = plan["kind"], plan.get("seconds")
    if t:
        return int(round(t))
    if k == "aim":
        return int(max(32, 8 + 1.6 * ((plan.count or plan.gather or 8) + 2)))
    if k == "chase":
        return int(max(30, 6 + 1.5 * (plan.count or 0), 6 + 3 * (plan.gather or 0)))
    if k == "mash":
        return int(max(10, round((plan.count or 0) / 5.0)))
    if k == "dodge":
        return int(round(1 + (plan.count or 8) * 2.6))
    return {"boss": 45, "tug": 40, "rhythm": 48}[k]


def boss_hits(plan):
    """``(hits of each weak point, hits in all)``."""
    n, stages = plan.weak or 3, plan.stages or (1 if plan.count else 2)
    if not plan.count:
        return [2] * n, 2 * n * stages
    a_stage = max(1, int(round(plan.count / float(stages))))
    n = min(n, a_stage)
    hits = [a_stage // n + (1 if i < a_stage % n else 0) for i in range(n)]
    return hits, a_stage * stages


def _every(at, until, n):
    """Seconds between *n* of them from *at* on, the last by *until*."""
    return round(max(0.15, (until - at) / max(1, n - 1)), 3) if n > 1 else 1.0


class _Build:
    def __init__(self, plan, slug, title):
        self.plan, self.kind = plan, plan["kind"]
        self.doc, self.art = kinds.new_doc(self.kind, slug, title)
        self.ph = self.doc["phases"][0]
        self.set = self.ph["settings"]
        self.pictures = []

    def thing(self, tid):
        return next(t for t in self.doc["things"] if t["id"] == tid)

    def want(self, role, pid, facing="", anchor=None, hitbox=1.0, frames="", size=None, text=""):
        """Picture *pid* is to be painted as *role*."""
        if role not in self.plan["roles"]:
            return
        self.pictures.append({"role": role, "id": pid, "text": text or self.plan["roles"][role], "facing": facing,
                              "box": size or FRAME.get((self.kind, role), SIDE_FRAME), "anchor": anchor, "hitbox": hitbox,
                              "frames": frames})

    def add(self, role, tid, x, y, shape, facing, team="scenery", depth=5, anchor=(0.5, 0.5), frames="", size=None):
        """A thing the starter does not have, placed on the stage; drawn as *shape* until it is painted."""
        w, h = size or FRAME.get((self.kind, role), SIDE_FRAME)
        pid = "pic_" + tid
        pic = {"id": pid, "file": "art/%s.png" % pid, "frame_w": w, "frame_h": h, "frames": 1, "anchor": list(anchor),
               "hitbox": kinds.box(-w // 4, -h // 4, w // 2, h // 2)}
        self.doc["assets"].setdefault("pictures", []).append(pic)
        self.art[pid] = {"shape": shape, "fill": kinds.TEAM_FILL.get({"ENEMY": "enemy", "PLAYER": "player"}.get(role), "#8aa0b8"),
                         "edge": kinds.INK}
        self.doc["things"].append({"id": tid, "picture": pid, "team": team, "depth": depth})
        self.ph.setdefault("place", []).append({"thing": tid, "x": x, "y": y})
        self.want(role, pid, facing, list(anchor), frames=frames, size=(w, h))
        return tid

    def drop(self, *tids):
        """Things out of the mode, with the pictures only they used."""
        gone = {t["picture"] for t in self.doc["things"] if t["id"] in tids}
        self.doc["things"] = [t for t in self.doc["things"] if t["id"] not in tids]
        for key in ("spawns", "place"):
            self.ph[key] = [x for x in self.ph.get(key) or [] if x["thing"] not in tids]
        gone -= {t["picture"] for t in self.doc["things"]}
        self.drop_pictures(gone)

    def drop_pictures(self, pids):
        self.doc["assets"]["pictures"] = [p for p in self.doc["assets"]["pictures"] if p["id"] not in pids]
        for p in pids:
            self.art.pop(p, None)

    def backdrop(self, drawn=("#26324a", "#0a0f1a")):
        """One picture behind everything."""
        old = {x["picture"] for x in self.ph.get("background") or []}
        self.ph["background"] = []
        self.drop_pictures(old)
        w, h = BACKDROP.get(self.kind, (W, H))
        self.doc["assets"]["pictures"].append({"id": "pic_place", "file": "art/pic_place.png", "frame_w": w, "frame_h": h,
                                               "frames": 1, "anchor": [0, 0]})
        self.art["pic_place"] = {"shape": "gradient", "fill": drawn[0], "edge": drawn[1]}
        self.ph["background"] = [{"picture": "pic_place", "speed": 0, "y": 0}]
        if "PLACE" in self.plan["roles"]:
            self.pictures.append({"role": "PLACE", "id": "pic_place", "text": self.plan["roles"]["PLACE"], "facing": "",
                                  "box": (w, h), "anchor": [0, 0], "hitbox": 1.0, "frames": ""})

    # ---- each kind
    def chase(self):
        p, roles, t = self.plan, self.plan["roles"], length(self.plan)
        self.backdrop()
        shape = _ground(p)
        fill, edge = GROUND_COLOURS[shape]
        self.doc["assets"]["pictures"].append({"id": "pic_ground", "file": "art/pic_ground.png", "frame_w": W,
                                               "frame_h": H - HORIZON, "frames": 1, "anchor": [0, 0]})
        self.art["pic_ground"] = {"shape": shape, "fill": fill, "edge": edge}
        speed = int(420 * p["pace"])
        self.ph["background"].append({"picture": "pic_ground", "speed": -speed, "y": HORIZON, "tile": True})
        lanes = p.lanes or 3
        self.set.update(lanes=lanes, scroll_speed=speed)
        self.thing("torpedo")["mover"]["speed"] = int(speed * 1.2)
        self.thing("plane")["mover"]["path"] = [[1460, 300], [960, 316], [480, 296], [-100, 314]]
        self.thing("boat")["mover"] = None
        del self.thing("boat")["mover"]
        end = t - 1.5
        spawns = []
        if "ENEMY" in roles or "ENEMY" in p["missing"]:
            n = p.count
            need = int(n * 1.6 + 1) if n else max(3, int((end - 1.5) / 2.4) + 1)
            spawns.append({"thing": "plane", "at_s": 1.5, "every_s": _every(1.5, max(4, end - 3), need), "count": need})
            if p.each is not None:
                self.thing("plane")["points"] = p.each
        elif p.each is not None and "PICKUP" in roles:
            self.thing("crate")["points"] = p.each
        ram = "torpedo" if "DANGER" in roles else "plane" if "ENEMY" in roles else "torpedo"
        for k, (at, every) in enumerate(((3, 3.1), (4.6, 3.7), (6.2, 4.3))):
            s = {"thing": ram, "at_s": at, "every_s": round(every / p["pace"], 2), "x": 1460, "lane": (1, 0, lanes - 1)[k] % lanes,
                 "count": max(1, int((end - at) * p["pace"] / every) + 1)}
            if ram == "plane":
                s["mover"] = {"type": "scroll", "speed": int(speed * 1.2)}
            if at < end:
                spawns.append(s)
        if "PICKUP" in roles:
            need = max(4, int((p.gather or 0) * 1.5 + 1))
            for k in range(2):
                n = (need + 1 - k) // 2
                spawns.append({"thing": "crate", "at_s": 2.4 + 1.5 * k, "every_s": max(1.0, _every(2.4 + 1.5 * k, end - 2, n)),
                               "count": n, "x": 1460, "lane": (lanes - 1, 0)[k]})
        self.ph["spawns"] = spawns
        used = {s["thing"] for s in spawns}
        self.drop(*[x for x in ("plane", "torpedo", "crate", "heart") if x not in used])
        if p["fire"]:
            if p.rate:
                self.set["fire_per_s"] = p.rate
            if p.ammo:
                self.set["ammo"] = p.ammo
        else:
            self.set.update(fire="none")
            self.set.pop("shot", None)
            self.drop("bolt")
        if p["jump"]:
            self.set["jump"] = "action"
        lives = p.lives or 5
        self.set["health"] = self.thing("boat")["health"] = lives
        if p.count:
            self.ph["win"] = [{"when": "kills", "value": p.count}]
        elif p.gather:
            self.ph["win"] = [{"when": "pickups", "value": p.gather}]
        else:
            self.ph["win"] = [{"when": "survive_s", "value": t}]
        self.ph["lose"] = [{"when": "health_gone"}] + ([{"when": "time_up"}] if p.count or p.gather else [])
        self.want("PLAYER", "pic_boat", "side view, facing right", [0.5, 0.7], 0.7)
        self.want("ENEMY", "pic_plane", "side view, facing left", hitbox=0.85)
        self.want("DANGER", "pic_torpedo", "side view", hitbox=0.75)
        self.want("PICKUP", "pic_crate")
        if p["fire"]:
            self.want("SHOT", "pic_bolt", "pointing straight up")

    def aim(self):
        p, t = self.plan, length(self.plan)
        self.backdrop(("#2a1b3d", "#0b0f1c"))
        xs = [300, 820, 560, 1080, 430, 950, 690, 1180, 360, 760]
        n, drops = p.count or (0 if p.gather else 8), p.misses or 3
        spawns = []
        if n:
            many = n + drops - 1
            speed = self.thing("saucer")["mover"]["speed"] = int(95 * p["pace"])
            # the last one comes in time to be shot, and a clock that is short brings them closer together
            every = min(1.6 / p["pace"], max(0.1, (t - 1 - min(5, t * 0.3)) / max(1, many - 1)))
            spawns = [{"thing": "saucer", "at_s": round(1 + every * k, 2), "x": xs[k % 10], "y": -50} for k in range(many)]
            if speed and p.each is not None:
                self.thing("saucer")["points"] = p.each
        else:
            self.drop("saucer")
            if p.each is not None:
                self.thing("pod")["points"] = p.each
        if "PICKUP" in p["roles"] or p.gather:
            many = int((p.gather or 1) * 1.5 + (1 if p.gather else 0))
            first = 2.0 if p.gather else min(8, t / 3)
            gap = _every(first, t - 5, many)
            spawns += [{"thing": "pod", "at_s": round(first + gap * k, 2), "x": xs[(3 * k + 2) % 10] - 40, "y": -50}
                       for k in range(many)]
        else:
            self.drop("pod")
        self.ph["spawns"] = sorted(spawns, key=lambda x: x["at_s"])
        self.ph["win"] = [{"when": "kills", "value": n}] if n else [{"when": "pickups", "value": p.gather}]
        self.ph["lose"] = [{"when": "misses", "value": drops}] * bool(n) + [{"when": "time_up"}]
        if p.rate:
            self.set["fire_per_s"] = p.rate
        if p.ammo:
            self.set["ammo"] = p.ammo
            self.set["fire"] = "press"
            self.ph["lose"].append({"when": "ammo_out"})
        self.want("ENEMY", "pic_saucer", "front view", hitbox=1.0)
        if "PICKUP" in p["roles"]:
            self.want("PICKUP", "pic_pod")
        if "PLAYER" in p["roles"]:
            self.add("PLAYER", "shooter", 680, 660, "figure", "seen from behind, looking up", depth=12)

    def boss(self):
        p = self.plan
        self.backdrop(("#1b2333", "#06090f"))
        hits, _all = boss_hits(p)
        n = len(hits)
        self.set["stages"] = p.stages or (1 if p.count else 2)
        self.set["weak_points"] = [
            {"x": int(-170 + 340 * (i + 0.5) / n) if n != 3 else (-170, 0, 170)[i], "y": -20 if i % 2 == 0 else -60, "r": 34,
             "hits": hits[i], "open_s": round(2.0 / p["pace"], 2), "closed_s": 1.4, "offset_s": round(0.7 * i, 2)}
            for i in range(n)]
        self.set["attacks"][0]["every_s"] = round(3.2 / p["pace"], 2)
        self.thing("gunboat")["health"] = p.lives or 5
        self.want("ENEMY", "pic_fortress", "front view, the whole body in view", hitbox=1.0)
        self.want("PLAYER", "pic_gunboat", "seen from behind", [0.5, 0.7], 0.7)
        self.want("DANGER", "pic_shell", hitbox=0.8)

    def _centre(self, y, anchor, frames):
        """Mash and tug: the one thing in the middle, and who is beside it."""
        self.backdrop()
        if "THING" in self.plan["roles"]:
            self.add("THING", "subject", 680, y, "orb", "front view", anchor=anchor, frames=frames)
        if "PLAYER" in self.plan["roles"]:
            self.add("PLAYER", "helper", 210, 600, "figure", "side view, facing right", anchor=(0.5, 1))
        if "ENEMY" in self.plan["roles"]:
            self.add("ENEMY", "rival", 1150, 600, "figure", "side view, facing left", anchor=(0.5, 1))

    def mash(self):
        p, t = self.plan, length(self.plan)
        self._centre(606, (0.5, 1.0), "grow" if grows(p) else "pulse")
        if p.count:                                             # so many presses, and none of it drains away
            self.set.update(per_press=max(0.5, round(100.0 / p.count, 2)), drain_per_s=0)
            self.set["goal"] = round(self.set["per_press"] * p.count, 2) if p.count <= 200 else 100
            if self.set["goal"] != 100:
                self.doc["values"][0]["max"] = max(100, self.set["goal"])
        else:
            one = max(1.0, min(12.0, 60.0 / t))
            self.set.update(per_press=round(one, 1), drain_per_s=round(2.5 * one * p["pace"], 1))

    def tug(self):
        p, t = self.plan, length(self.plan)
        self._centre(606, (0.5, 1.0), "")
        one = max(1.0, min(8.0, 80.0 / t))
        self.set.update(per_press=round(one, 1), pull_back_per_s=round(4 * one * p["pace"], 1))
        if "THING" in p["roles"]:                               # it goes the way the pull goes
            pull = self.set["meter"]
            self.ph["rules"] = [{"when": {"event": "value_crosses", "a": pull, "dir": d, "value": v},
                                 "then": [{"do": "move", "target": "subject", "on": "all", "x": x, "y": 0}]}
                                for v in range(10, 100, 10) for d, x in (("up", 24), ("down", -24))]

    def rhythm(self):
        p, t = self.plan, length(self.plan)
        self.backdrop()
        bpm = int(p.bpm or tempo(p))
        bars = max(3, min(120, int(round((t * bpm / 60.0 - 4) / 4))))
        sound = next(x for x in self.doc["assets"]["sounds"] if x["id"] == self.set["music"])
        sound["file"] = "sound/%s_%d.wav" % (sound["id"], bpm)
        self.art["_files"] = {sound["file"]: ["beat", {"bpm": bpm, "beats": 4 + bars * 4 + 8}]}
        self.set.update(tempo_bpm=bpm, chart=kinds_buttons.rhythm_chart(bars))
        self.ph["win"] = [{"when": "accuracy", "value": p.accuracy or 70}]
        self.ph["lose"] = [{"when": "misses", "value": p.misses or max(4, int(round(bars * 2 / 3.0)))}]
        self.add("PLAYER", "star", 230, 640, "figure", "front view", anchor=(0.5, 1), size=(380, 460))
        if "ENEMY" in p["roles"]:
            self.add("ENEMY", "rival", 1130, 640, "figure", "front view", anchor=(0.5, 1), size=(380, 460))

    def dodge(self):
        p = self.plan
        self.backdrop()
        tell, window = 0.8 / p["pace"], 0.6 / p["pace"]
        n, t = p.count, p.seconds
        if n and t:                                             # both said: each attack gets its share of the time
            share = (t - 1.0) / n
            k = min(1.0, max(0.35, (share - 0.95) / (tell + window)))
            tell, window = tell * k, window * k
            self.ph["length_s"] = t
            self.ph["lose"] = [{"when": "misses", "value": p.misses or 3}, {"when": "time_up"}]
            if 1.0 + n * (tell + window + 0.95) > t + 1:
                self.ph["length_s"] = int(2 + n * (tell + window + 0.95))
                note = "%d attacks do not fit in %d seconds, so the clock is %d seconds." % (n, t, self.ph["length_s"])
                if note not in p["notes"]:
                    p["notes"].append(note)
        elif t:
            n = 99
            self.ph["length_s"] = t
            self.ph["win"] = [{"when": "survive_s", "value": t}]
        self.set.update(count=n or 8, tell_s=round(tell, 2), window_s=round(window, 2))
        if not (p.count and t):
            self.ph["lose"] = [{"when": "misses", "value": p.misses or 3}]
        self.add("ENEMY", "attacker", 680, 200, "blob", "front view, facing the viewer")
        if "PLAYER" in p["roles"]:
            self.add("PLAYER", "hero", 680, 712, "figure", "seen from behind", anchor=(0.5, 1))
        if "DANGER" in p["roles"]:
            self.add("DANGER", "attack", 400, 250, "orb", "")
            self.ph["place"].append({"thing": "attack", "x": 960, "y": 250})


_GROWS = "pump inflate blow grow charge fill feed swell build raise"


def grows(plan):
    """Whether the thing in the middle gets larger as the meter fills (else it thumps with each press)."""
    have = _stems(plan.get("sentence", "") + " " + (plan.goal or ""))
    return any(_same(_stem(x), y) for x in _GROWS.split() for y in have)


#: The steps a growing thing has, and how large each is.
GROW = [0.5, 0.6, 0.7, 0.8, 0.9, 1.0]
PULSE = [0.93, 1.0]


def animate(doc, pid, entry):
    """The rule cards that go with a picture painted in several frames: its size follows the meter (``grow``), or it
    thumps with each press (``pulse``). *entry*: the picture's entry, whose animations are set here."""
    ph = doc["phases"][0]
    tid = next(t["id"] for t in doc["things"] if t["picture"] == pid)
    n = entry["frames"]
    play = lambda name: [{"do": "animate", "target": tid, "on": "all", "animation": name}]     # noqa: E731
    if n == len(GROW):
        entry["animations"] = [{"id": "size%d" % i, "frames": [i], "fps": 1, "loop": False} for i in range(n)]
        goal = ph["settings"].get("goal", 100)
        rules = []
        for i in range(1, n):
            level = round(goal * i / float(n), 1)
            rules += [{"when": {"event": "value_crosses", "a": ph["settings"]["meter"], "dir": "up", "value": level},
                       "then": play("size%d" % i)},
                      {"when": {"event": "value_crosses", "a": ph["settings"]["meter"], "dir": "down", "value": level},
                       "then": play("size%d" % (i - 1))}]
        next(t for t in doc["things"] if t["id"] == tid)["animation"] = "size0"
    else:
        entry["animations"] = [{"id": "still", "frames": [0], "fps": 1, "loop": False},
                               {"id": "thump", "frames": [1, 1, 1, 0], "fps": 30, "loop": False}]
        rules = [{"when": {"event": "pressed", "button": ph["settings"].get("button", "action")}, "then": play("thump")}]
        next(t for t in doc["things"] if t["id"] == tid)["animation"] = "still"
    ph["rules"] = (ph.get("rules") or []) + rules


def build(plan, slug, title=""):
    """``(doc, art, pictures)``: the document, playable with the drawn shapes of *art* (:func:`.kinds.write_files`), and
    what there is to paint: role, picture id, words, box (the largest it may be), anchor, facing."""
    b = _Build(plan, slug, title or plan["name"])
    ph, kind = b.ph, plan["kind"]
    ph["title"] = _clip(title or plan["name"], 40)
    t = length(plan)
    if kind != "dodge" and kind != "rhythm":
        ph["length_s"] = t
    getattr(b, kind)()
    goal, rule = (plan.goal or "").rstrip("."), facts(plan)[0]
    both = "%s. %s" % (goal, rule)                              # the title card says what wins it
    ph["objective"] = (goal if goal and re.search(r"\d", goal) else both if goal and len(both) <= 60 else rule)
    if plan.prize:
        b.doc["pays"] = {"awards": [{"when": "won", "award": "score", "amount": plan.prize}]}
    for key in ("spawns", "place", "rules"):
        if key in ph and not ph[key]:
            del ph[key]
    _call_by_name(b)
    return b.doc, b.art, b.pictures


_AFTER_NOUN = re.compile(r"\b(?:with|in|on|at|of|from|under|over|holding|carrying|riding|wearing|that|who|throwing|flying|made)\b")


def _noun(text):
    """The one word a thing goes by: "mine" of "a round black mine with spikes"."""
    have = re.findall(r"[a-z]+", _AFTER_NOUN.split(text.lower())[0])
    return have[-1][:24] if have and len(have[-1]) > 2 else ""


def _call_by_name(b):
    """The parts called what they are in the sentence, in the editor's lists: "mine", not the starter's "torpedo"."""
    doc, new = b.doc, {}
    taken = {x["id"] for x in doc["things"] + doc["assets"]["pictures"]}
    for pic in b.pictures:
        thing = next((t for t in doc["things"] if t["picture"] == pic["id"]), None)
        name = _noun(b.plan["roles"].get(pic["role"], ""))
        if thing is None or not name or name in taken or "pic_" + name in taken:
            continue
        taken |= {name, "pic_" + name}
        new[thing["id"]], new[pic["id"]] = name, "pic_" + name

    def walk(x, key=""):
        if isinstance(x, dict):
            return {k: walk(v, k) for k, v in x.items()}
        if isinstance(x, list):
            return [walk(v, key) for v in x]
        return new.get(x, x) if isinstance(x, str) and key not in ("title", "objective", "text", "shape", "team") else x

    for key in ("things", "phases", "assets"):
        doc[key] = walk(doc[key])
    for p in doc["assets"]["pictures"]:
        if p["id"] in new.values():
            p["file"] = "art/%s.png" % p["id"]
    b.art = {new.get(k, k): v for k, v in b.art.items()}
    for pic in b.pictures:
        pic["id"] = new.get(pic["id"], pic["id"])


#: kind -> which cue each made sound answers to
_CUES = {"chase": {"fire": "fire", "hit": "kill"}, "aim": {"fire": "fire", "hit": "kill"}, "boss": {"fire": "fire", "hit": "hit"},
         "mash": {"hit": "won"}, "tug": {"hit": "won"}, "rhythm": {"hit": "won"}, "dodge": {"fire": "prompt_good", "hit": "hurt"}}


def sounds_of(plan):
    """``{"fire" | "hit" | "music": (words, seconds)}`` this kind has a use for."""
    kind, out = plan["kind"], {}
    for which, text in plan["sounds"].items():
        if which == "music":
            if kind != "rhythm":                                # its notes sit on its own drum loop
                out[which] = (text, 24)
        elif which in _CUES[kind] or which == "fire" and kind in ("mash", "tug"):
            out[which] = (text, {"fire": 0.5, "hit": 1.0}[which])
    return out


def add_sound(doc, plan, which, rel):
    """The made sound *rel* (a file in the mode's folder) into the document, and what plays it."""
    ph, sid = doc["phases"][0], "made_" + which
    sounds = doc["assets"].setdefault("sounds", [])
    sounds[:] = [x for x in sounds if x["id"] != sid]
    if which == "music":
        sounds.append({"id": sid, "file": rel, "role": "music", "volume": 0.7, "loop": True, "fade_s": 0.5})
        ph["music"] = sid
        return
    sounds.append({"id": sid, "file": rel, "role": "effect", "volume": 0.6 if which == "fire" else 0.9})
    cue = _CUES[plan["kind"]].get(which)
    if cue:
        doc.setdefault("cues", []).append({"on": cue, "sound": sid})
    else:                                                       # mash and tug: each press
        ph.setdefault("rules", []).append({"when": {"event": "pressed", "button": ph["settings"].get("button", "action")},
                                           "then": [{"do": "sound", "target": sid}]})


def write_files(mode_dir, doc, art):
    """The drawn shapes (and a rhythm game's drum loop) into *mode_dir*."""
    return kinds.write_files(mode_dir, doc, art)


def redraw_ground(mode_dir, doc, plan, colours):
    """A chase's ground in the colours of the painting above it, ``(fill, edge)``."""
    pic = next((p for p in doc["assets"]["pictures"] if p["id"] == "pic_ground"), None)
    if pic is not None and _ground(plan) != "stars":            # stars are white over any painting
        art_placeholder.write_all(mode_dir, doc, {"pic_ground": {"shape": _ground(plan), "fill": colours[0],
                                                                 "edge": colours[1]}})
