"""What a typed callout sounds like: text to the phonemes the built-in voice reads (PAD-2284).

Pure Python and no downloads: the dictionaries are handed in (:class:`Lexicon`), so the rules can be tested without
them. Words the dictionary does not have are built from ones it does ("autoplunge"), and the rest are read by a small
set of letter rules; those come back as *guessed*, so the dialog can tell the user which words to listen to.
"""

import re
import unicodedata

#: The most phonemes one pass of the voice takes is 510; a longer line is spoken in pieces, split between sentences.
CHUNK = 300

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
         "seventeen eighteen nineteen").split()
_TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
_SCALES = ((10 ** 12, "trillion"), (10 ** 9, "billion"), (10 ** 6, "million"), (1000, "thousand"))
_ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth", "nine": "ninth",
             "twelve": "twelfth"}
_SYMBOLS = {"&": " and ", "+": " plus ", "@": " at ", "%": " percent ", "=": " equals ", "#": " number ",
            "/": " ", "\\": " ", "_": " ", "*": " ", "~": " ", "|": " ", "<": " ", ">": " ", "[": " ", "]": " ",
            "{": " ", "}": " ", "^": " ", "\u2013": "\u2014"}

#: Pinball words and names the dictionaries do not have, as (US, UK).
PINBALL = {
    "multiball": ("mˈʌltibˌɔl", "mˈʌltibˌɔːl"),
    "multiballs": ("mˈʌltibˌɔlz", "mˈʌltibˌɔːlz"),
    "multi": ("mˈʌlti", "mˈʌlti"),
    "kaiju": ("kˈIʤu", "kˈIʤuː"),
    "mechagodzilla": ("mˌɛkəɡɑdzˈɪlə", "mˌɛkəɡɒdzˈɪlə"),
    "ghidorah": ("ɡˈidəɹə", "ɡˈiːdəɹə"),
    "gigan": ("ɡˈIɡən", "ɡˈIɡən"),
    "mothra": ("mˈɔθɹə", "mˈɒθɹə"),
    "rodan": ("ɹˈOdæn", "ɹˈQdan"),
    "ebirah": ("ˈɛbɪɹə", "ˈɛbɪɹə"),
    "hedorah": ("hˈɛdəɹə", "hˈɛdəɹə"),
    "megalon": ("mˈɛɡəlˌɑn", "mˈɛɡəlˌɒn"),
    "xilien": ("zˈɪliən", "zˈɪliən"),
    "spinout": ("spˈɪnˌWt", "spˈɪnˌWt"),
    "mandalorian": ("mˌændəlˈɔɹiən", "mˌandəlˈɔːɹiən"),
    "grogu": ("ɡɹˈOɡu", "ɡɹˈQɡuː"),
    "demogorgon": ("dˌɛməɡˈɔɹɡən", "dˌɛməɡˈɔːɡən"),
    "wonka": ("wˈɑŋkə", "wˈɒŋkə"),
    "oompa": ("ˈumpə", "ˈuːmpə"),
    "loompa": ("lˈumpə", "lˈuːmpə"),
    "tmnt": ("tˌiˌɛmˌɛntˈi", "tˌiːˌɛmˌɛntˈiː"),
}

_VOWELS = "AIOQWYaeiouæɑɐɒɔəɚɛɜɪʊʌᵊᵻ"
_WORD = re.compile(r"[A-Za-z]+(?:['\-][A-Za-z]+)*'?|[^A-Za-z]")
_ROMAN = {"ii": "two", "iii": "three", "iv": "four", "vi": "six", "vii": "seven", "viii": "eight", "ix": "nine"}


# ---- numbers ---------------------------------------------------------------------------------------------------------
def number_words(n, gb=False):
    """1250000 -> "one million two hundred fifty thousand" ("two hundred and fifty" for a UK voice)."""
    n = int(n)
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")
    if n < 1000:
        rest = n % 100
        return _ONES[n // 100] + " hundred" + ((" and " if gb else " ") + number_words(rest, gb) if rest else "")
    if n >= 10 ** 15:
        return " ".join(_ONES[int(d)] for d in str(n))
    out = []
    for size, name in _SCALES:
        if n >= size:
            out.append(number_words(n // size, gb) + " " + name)
            n %= size
    if n:
        out.append(("and " if gb and n < 100 else "") + number_words(n, gb))
    return " ".join(out)


def ordinal_words(n, gb=False):
    words = number_words(n, gb).split()
    last = words[-1]
    words[-1] = _ORDINALS.get(last) or (last[:-1] + "ieth" if last.endswith("y") else
                                        last + ("h" if last.endswith("t") else "th"))
    return " ".join(words)


def _digits(m, gb):
    raw = m.group(0)
    plain = raw.replace(",", "")
    if "." in plain:
        whole, frac = plain.split(".", 1)
        return "%s point %s" % (number_words(whole or 0, gb), " ".join(_ONES[int(d)] for d in frac))
    if len(plain) > 1 and plain[0] == "0":                      # 007
        return " ".join("oh" if d == "0" else _ONES[int(d)] for d in plain)
    n = int(plain)
    if "," not in raw and 1100 <= n <= 2099 and n % 100 and not 2000 <= n <= 2009:      # a year: 1954, 2026
        low = n % 100
        return "%s %s" % (number_words(n // 100), "oh " + _ONES[low] if low < 10 else number_words(low))
    return number_words(n, gb)


_NUM = r"(?:\d{1,3}(?:,\d{3})+|\d+)"


def spell_out(text, gb=False):
    """*text* with numbers and signs as words, and its punctuation down to what the voice knows."""
    text = unicodedata.normalize("NFKC", str(text or "").replace("\u2026", "...").replace("\u2018", "'")
                                 .replace("\u2019", "'").replace("\u201c", '"').replace("\u201d", '"'))
    text = re.sub(r"\s*\n+\s*", lambda m: "\n", text.strip())
    text = re.sub(r"([^\s.!?,;:])\n", r"\1. ", text).replace("\n", " ")

    def money(m):
        n = m.group(1)
        return "%s dollar%s" % (re.sub(_NUM + r"(?:\.\d+)?", lambda x: _digits(x, gb), n), "" if n == "1" else "s")
    text = re.sub(r"\$(%s(?:\.\d+)?)" % _NUM, money, text)
    text = re.sub(r"\b(%s)(?:st|nd|rd|th)\b" % _NUM,
                  lambda m: ordinal_words(m.group(1).replace(",", ""), gb), text, flags=re.I)
    text = re.sub(r"\b(%s(?:\.\d+)?)[xX]\b" % _NUM, r"\1 X ", text)          # 2X scoring
    text = re.sub(r"\b[xX](\d)", r"X \1", text)
    text = re.sub(r"(\d)([A-Za-z])", r"\1 \2", text)
    text = re.sub(r"([A-Za-z])(\d)", r"\1 \2", text)
    text = re.sub(r"%s(?:\.\d+)?" % _NUM, lambda m: _digits(m, gb), text)
    for k, v in _SYMBOLS.items():
        text = text.replace(k, v)
    text = re.sub(r"\.{2,}", "\u2026", text)
    text = re.sub(r"\s+-+\s+|--+", " \u2014 ", text)
    text = "".join(c for c in unicodedata.normalize("NFD", text) if not unicodedata.combining(c))
    text = re.sub(r"\s+", " ", text)
    return re.sub(r"\s+([,.!?;:\u2026])", r"\1", text).strip()


# ---- words -----------------------------------------------------------------------------------------------------------
class Lexicon:
    """A pronouncing dictionary: *gold* (checked by hand) is asked before *silver*."""

    def __init__(self, gold, silver, gb=False):
        self.gold, self.silver, self.gb = gold, silver, bool(gb)

    def raw(self, word, gold_only=False):
        for d in ((self.gold,) if gold_only else (self.gold, self.silver)):
            v = d.get(word)
            if isinstance(v, dict):
                v = v.get("DEFAULT")
            if v:
                return v
        return None

    def find(self, word, gold_only=False):
        for w in dict.fromkeys((word, word.lower(), word.capitalize())):
            v = self.raw(w, gold_only)
            if v:
                return v
        return None


def _plural(ph, gb):
    last = ph[-1]
    if last in "szʃʒʧʤ":
        return ph + ("ɪz" if gb else "ᵻz")
    return ph + ("s" if last in "ptkfθ" else "z")


def _past(ph, gb):
    last = ph[-1]
    if last in "td":
        return ph + ("ɪd" if gb else "ᵻd")
    return ph + ("t" if last in "pkfθsʃʧ" else "d")


def _stems(word, end):
    """What *word* may be without its ending: "plunging" -> plung, plunge; "tapped" -> tapp, tap."""
    base = word[:-len(end)]
    out = [base, base + "e"]
    if len(base) > 2 and base[-1] == base[-2]:
        out.append(base[:-1])
    if base.endswith("i"):
        out.append(base[:-1] + "y")
    return out


def _with_ending(word, look, gb):
    low = word.lower()
    if low.endswith("'s"):
        ph = look(word[:-2])
        return ph and _plural(ph, gb)
    if low.endswith("'"):
        ph = look(word[:-1] + ("g" if low.endswith("in'") else ""))
        return ph[:-1] + "n" if ph and low.endswith("in'") and ph.endswith("ŋ") else ph
    rules = (("ing", lambda p: p + "ɪŋ"), ("ed", lambda p: _past(p, gb)), ("es", lambda p: _plural(p, gb)),
             ("s", lambda p: _plural(p, gb)), ("er", lambda p: p + ("ə" if gb else "əɹ")))
    for end, make in rules:
        if low.endswith(end) and len(low) > len(end) + 2 and not low.endswith("ss"):
            for stem in ([low[:-1]] if end == "s" else _stems(low, end)):
                ph = look(stem)
                if ph:
                    return make(ph)
    return None


def _compound(low, lex):
    """"autoplunge" = auto + plunge, the second half with the lighter stress; None when it is no such word."""
    best = None
    for i in range(3, len(low) - 2):
        a, b = low[:i], low[i:]
        pa, pb = lex.raw(a, True), lex.raw(b, True) or _with_ending(b, lambda w: lex.raw(w, True), lex.gb)
        if pa and pb:
            score = min(i, len(low) - i)
            if best is None or score > best[0]:
                best = (score, pa + pb.replace("ˈ", "ˌ"))
    return best and best[1]


#: Letters to sounds, longest first, for a word nothing else knows. (pattern, sound): a pattern matches at the current
#: letter; "^" is the word's start, "$" its end, and what is in (?=...) or (?<=...) is only looked at.
_RULES = [(re.compile(p), s) for p, s in (
    (r"^kn", "n"), (r"^gn", "n"), (r"^wr", "ɹ"), (r"^ps", "s"), (r"^x", "z"), (r"^mc(?=[^aeiouy])", "mək"), (r"^mc", "mək"),
    (r"tion$", "ʃən"), (r"sion$", "ʒən"), (r"tions$", "ʃənz"), (r"ture$", "ʧəɹ"), (r"ous$", "əs"), (r"age$", "ɪʤ"),
    (r"le$", "ᵊl"), (r"les$", "ᵊlz"), (r"eigh", "A"), (r"augh", "ɔ"), (r"ough", "O"), (r"igh", "I"),
    (r"tch", "ʧ"), (r"sch", "ʃ"), (r"dge", "ʤ"), (r"ch", "ʧ"), (r"sh", "ʃ"), (r"ph", "f"), (r"th", "θ"),
    (r"wh", "w"), (r"gh", "ɡ"), (r"kh", "k"), (r"zh", "ʒ"), (r"ck", "k"), (r"qu", "kw"), (r"q", "k"),
    (r"ng$", "ŋ"), (r"ng(?=[^aeiouy])", "ŋ"), (r"n(?=[kx])", "ŋ"), (r"mb$", "m"),
    (r"air", "ɛɹ"), (r"are$", "ɛɹ"), (r"eer", "ɪɹ"), (r"ear", "ɪɹ"), (r"oor", "ɔɹ"), (r"our", "ɔɹ"), (r"ore", "ɔɹ"),
    (r"(?<=[^aeiouy])[eiou]r$", "əɹ"), (r"ar(?=[^aeiouy]|$)", "ɑɹ"), (r"or(?=[^aeiouy]|$)", "ɔɹ"),
    (r"[eiuy]r(?=[^aeiouy]|$)", "ɜɹ"),
    (r"ee", "i"), (r"ea", "i"), (r"ie$", "i"), (r"ie", "i"), (r"ei", "A"), (r"ey$", "i"), (r"ey", "A"),
    (r"ai", "A"), (r"ay", "A"), (r"au", "ɔ"), (r"aw", "ɔ"), (r"oo", "u"), (r"oa", "O"), (r"oe$", "O"),
    (r"oi", "Y"), (r"oy", "Y"), (r"ou", "W"), (r"ow$", "O"), (r"ow", "W"), (r"eu", "ju"), (r"ew", "u"), (r"ue$", "u"),
    (r"ah$", "ə"), (r"a(?=[^aeiouywx]e$)", "A"), (r"e(?=[^aeiouywx]e$)", "i"), (r"i(?=[^aeiouywx]e$)", "I"),
    (r"o(?=[^aeiouywx]e$)", "O"), (r"u(?=[^aeiouywx]e$)", "u"), (r"y(?=[^aeiouywx]e$)", "I"),
    (r"a$", "ə"), (r"(?<=[aeiouy].)e$", ""), (r"(?<=[aeiouy]..)e$", ""), (r"e$", "i"), (r"i$", "i"), (r"o$", "O"),
    (r"u$", "u"), (r"o(?=[^aeiouy][aeiouy])", "O"), (r"^y", "j"), (r"(?<=[aeiou])y(?=[aeiou])", "j"),
    (r"y$", "i"), (r"y", "ɪ"),
    (r"a", "æ"), (r"e", "ɛ"), (r"i", "ɪ"), (r"o", "ɑ"), (r"u", "ʌ"),
    (r"c(?=[eiy])", "s"), (r"c", "k"), (r"g(?=[ey]$)", "ʤ"), (r"g", "ɡ"), (r"j", "ʤ"), (r"x", "ks"), (r"r", "ɹ"),
    (r"s$", "z"), (r"h(?=[^aeiouy]|$)", ""),
)]


def by_letters(word, gb=False):
    """*word* read by the letter rules, stressed on its first full vowel (the one before the last two in a long one)."""
    low = re.sub(r"[^a-z]", "", word.lower())
    low = re.sub(r"([bcdfghjklmnpqrstvwxz])\1", r"\1", low)
    parts, i = [], 0
    while i < len(low):
        for rx, sound in _RULES:
            m = rx.match(low, i) if not rx.pattern.startswith("^") or i == 0 else None
            if m and m.end() > i:
                parts.append(sound)
                i = m.end()
                break
        else:
            parts.append(low[i])
            i += 1
    full = [k for k, p in enumerate(parts) if p and p[0] in "AIOWYiuæɑɔɛɜɪʌ" or p == "ju"]
    vowels = [k for k, p in enumerate(parts) if any(c in _VOWELS for c in p)]
    if full:
        at = vowels[-3] if len(vowels) > 3 and vowels[-3] in full else full[0]
        parts[at] = "ˈ" + parts[at]
    return to_gb("".join(parts)) if gb else "".join(parts)


def to_gb(ph):
    ph = ph.replace("ɜɹ", "ɜː").replace("O", "Q").replace("æ", "a")
    ph = re.sub("ɑ(?!ɹ)", "ɒ", ph)
    ph = re.sub("ɔ(?!ː)", "ɔː", ph).replace("ɑɹ", "ɑːɹ").replace("ɪɹ", "ɪəɹ").replace("ɛɹ", "ɛːɹ")
    ph = re.sub("([iu])(?!ː)(?!$)", r"\1ː", ph)
    return re.sub("ɹ(?![%sˈˌ])" % _VOWELS, "", ph)


def _spelled(word, lex):
    """A set of initials, letter by letter, the last one stressed: "DMD"."""
    out = [(lex.find(c.upper()) or c).replace("ˈ", "ˌ") for c in word if c.isalpha()]
    if out:
        out[-1] = out[-1].replace("ˌ", "ˈ")
    return "".join(out)


def word_sounds(word, lex, shouting=False):
    """``(phonemes, guessed)`` for one word. *shouting*: the whole line is in capitals, so capitals say nothing."""
    low = word.lower()
    if low.strip("'-") in PINBALL:
        return PINBALL[low.strip("'-")][1 if lex.gb else 0], False

    def look(w):
        hit = PINBALL.get(w.lower())
        return hit[1 if lex.gb else 0] if hit else lex.find(w)

    ph = look(word)
    if ph:
        return ph, False
    caps = word.isupper() and len(word) > 1
    if caps and not shouting and low in _ROMAN:
        return lex.find(_ROMAN[low]) or "", False
    ph = _with_ending(word, look, lex.gb)
    if ph:
        return ph, False
    if "-" in word:
        got = [word_sounds(p, lex, shouting) for p in word.split("-") if p]
        return " ".join(p for p, _g in got), any(g for _p, g in got)
    if low.isalpha() and (not re.search("[aeiouy]", low) or caps and not shouting and len(low) <= 3):
        return _spelled(word, lex), False
    ph = _compound(low, lex)
    if ph:
        return ph, False
    for i in range(2, len(low) - 4):                    # "megajackpot": a guess and a word it knows
        tail = lex.raw(low[i:], True)
        if tail:
            return by_letters(low[:i], lex.gb).replace("ˈ", "ˌ") + tail, True
    if low.endswith("'s"):
        return _plural(by_letters(low[:-2], lex.gb), lex.gb), True
    return by_letters(low, lex.gb), True


def sentence_sounds(text, lex):
    """``(phonemes, guessed words)`` of *text* (already :func:`spell_out`)."""
    tokens = _WORD.findall(text)
    letters = [c for c in text if c.isalpha()]
    shouting = bool(letters) and sum(c.isupper() for c in letters) > 0.8 * len(letters)
    out, guessed = [], []
    words = [i for i, t in enumerate(tokens) if t[0].isalpha()]
    sounds = {}
    for i in words:
        ph, guess = word_sounds(tokens[i], lex, shouting)
        sounds[i] = ph
        if guess and tokens[i] not in guessed:
            guessed.append(tokens[i])
    after = dict(zip(words, words[1:]))
    for i, t in enumerate(tokens):
        if i not in sounds:
            out.append(t if t in ' ,.!?;:\u2014\u2026"()' else "")
            continue
        low, ph = t.lower(), sounds[i]
        nxt = after.get(i)
        joined = nxt is not None and "".join(tokens[i + 1:nxt]).strip() == ""
        vowel = joined and sounds[nxt].lstrip("ˈˌ")[:1] in tuple(_VOWELS)
        if low == "the":
            ph = "ði" if vowel else "ðə"
        elif low == "a" and joined:
            ph = "ɐ"
        elif low == "to" and joined:
            ph = "tʊ" if vowel else "tə"
        out.append(ph)
    ph = re.sub(r"\s+", " ", "".join(out)).strip()
    return ph, guessed


def to_phonemes(text, lex):
    """``(pieces, guessed)``: what the voice reads, in pieces of at most :data:`CHUNK` signs or so, and the words that
    were guessed. No pieces when there is nothing to say."""
    plain = spell_out(text, lex.gb)
    pieces, guessed = [], []
    for part in re.split(r"(?<=[.!?\u2026])\s+", plain):
        ph, unknown = sentence_sounds(part, lex)
        guessed += [w for w in unknown if w not in guessed]
        if not re.search("[%s]" % _VOWELS, ph):
            continue
        while len(ph) > CHUNK:                          # one very long sentence: at a comma, else at a space
            cut = max(ph.rfind(", ", 0, CHUNK) + 1, 0) or ph.rfind(" ", 0, CHUNK)
            cut = cut if cut > 0 else CHUNK
            pieces.append(ph[:cut].strip())
            ph = ph[cut:].strip()
        if pieces and len(pieces[-1]) + len(ph) < CHUNK:
            pieces[-1] += " " + ph
        elif ph:
            pieces.append(ph)
    return pieces, guessed
