"""The names of the players at the machine (PAD-2467): typed on the phone page or taken from League night's match, and
handed to the machine in the answer to its score feed's posts. The machine then shows and says each name at its turn.

This is the book of them: what a name may be, the number a set of names goes by, and the spoken names. It has no web
server and no window; core/phone_page.py serves it, webui/phone_host.py keeps it.

The answer to a post that asked for names (header :data:`HEADER`)::

    {"rev": 1804289383, "names": ["Ann", "", "Zoë"], "show": ["Ann", "", "Zoe"], "voice": "/names/voice/1804289383/"}

- ``names``: by player, at most four; "" for a player nobody named. This is what the game's record keeps.
- ``show``: the same with only letters the machine's font has. "" when it has none of them.
- ``rev``: one number for one set of names, the same after the app starts again.
- ``levels``: by player, the handicap each name has in the Players list (core/players.py), -3 to 3. Only for a machine that
  asked for them (header :data:`LEVELS_HEADER`), and only when one of them is not 0; ``rev`` then goes by them too.
- ``voice``: there once the names are spoken: player N's is at this address with N after it, a 16-bit mono WAV."""

import array
import collections
import io
import json
import os
import sys
import tempfile
import threading
import unicodedata
import wave
import zlib

from . import accessibility

HEADER = "X-PAD-Names"
#: PAD-2655: "1" from a machine that gives each player the handicap that comes with their name
LEVELS_HEADER = "X-PAD-Levels"
#: the header's value from a machine whose font has only the plain letters
PLAIN = "plain"
MOST_PLAYERS = 4
#: as League night's and Play statistics'
MOST_NAME = 24
PATH = "/names"
VOICE_PATH = "/names/voice/"
RATE, MOST_SECONDS = 22050, 3.0
#: sets of names a machine may still ask the voices of, and spoken names kept
MOST_SETS, MOST_VOICES = 16, 64

_LETTERS = str.maketrans({"ß": "ss", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D",
                          "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ł": "l", "Ł": "L", "ı": "i", "’": "'", "‘": "'",
                          "“": '"', "”": '"', "–": "-", "—": "-"})


def clean_name(text):
    if not isinstance(text, str):
        return ""
    text = unicodedata.normalize("NFC", text[:400])
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())[:MOST_NAME].strip()


def clean(names):
    """*names* by player: at most four, no empty ones after the last."""
    out = [clean_name(n) for n in list(names)[:MOST_PLAYERS]]
    while out and not out[-1]:
        out.pop()
    return out


def shown(name, plain=False):
    """*name* with the letters a machine's font has: Latin with its accents, or (*plain*) only the plain ones."""
    out = []
    for c in name:
        if " " <= c <= "~" or not plain and "\u00a1" <= c <= "\u017f" and c != "\u00ad":
            out.append(c)
            continue
        for d in unicodedata.normalize("NFKD", c.translate(_LETTERS)):
            if " " <= d <= "~":
                out.append(d)
    return " ".join("".join(out).split())[:MOST_NAME + 8]


def rev_of(names, levels=()):
    """*levels*: the names' handicaps; with none that is not 0 the number is the names' own."""
    what = [names, list(levels)] if any(levels) else names
    return (zlib.crc32(json.dumps(what).encode()) & 0x7fffffff) or 1


def as_voice(path):
    """The WAV at *path* as the machine gets it: 16-bit mono at :data:`RATE`, three seconds at most, as loud as it goes
    without distorting. b"" when nothing can be heard in it."""
    try:
        accessibility.trim_silence(path)
        with wave.open(path, "rb") as w:
            ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
            if sw != 2 or not ch or not rate:
                return b""
            data = array.array("h", w.readframes(n))
    except (OSError, EOFError, wave.Error):
        return b""
    if sys.byteorder != "little":
        data.byteswap()
    n = len(data) // ch
    mono = data[:n] if ch == 1 else [sum(data[i * ch:i * ch + ch]) / ch for i in range(n)]
    if rate != RATE and n > 1:
        out, step = [], rate / RATE
        for i in range(int((n - 1) / step)):
            at = i * step
            k = int(at)
            out.append(mono[k] + (mono[k + 1] - mono[k]) * (at - k))
        mono = out
    mono = mono[:int(RATE * MOST_SECONDS)]
    peak = max((abs(v) for v in mono), default=0)
    if peak < 300 or len(mono) < RATE // 20:
        return b""
    tail = min(len(mono), RATE // 50)                       # cut at three seconds: no click
    gain = 29000.0 / peak
    pcm = array.array("h", (int(v * gain * min(1.0, (len(mono) - i) / tail)) for i, v in enumerate(mono)))
    if sys.byteorder != "little":
        pcm.byteswap()
    f = io.BytesIO()
    with wave.open(f, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())
    return f.getvalue()


def speak(names):
    """``{name: WAV bytes}`` by the computer's own voice; b"" for one it cannot say. Takes a second or two."""
    if not accessibility.voice()[0]:
        return {n: b"" for n in names}
    out = {}
    with tempfile.TemporaryDirectory(prefix="pad_speak_") as tmp:
        paths = [(n, os.path.join(tmp, "name%d.wav" % i)) for i, n in enumerate(names)]
        try:
            accessibility.say_texts(paths, timeout=60)
        except Exception:                                   # noqa: BLE001 - one the voice choked on: keep the others
            pass
        for n, path in paths:
            out[n] = as_voice(path)
    return out


class Book:
    """The names typed on the phone, and the voices of every set of names handed out lately. Any thread may call it."""

    def __init__(self, typed=(), speak=speak):
        self._speak = speak
        self._lock = threading.Lock()
        self._typed = clean(typed)
        self._sets = collections.OrderedDict()              # rev -> names
        self._voices = collections.OrderedDict()            # name -> WAV, b"" = it cannot be said
        self._working = False
        if self._typed:
            self._want(self._typed)

    @property
    def typed(self):
        with self._lock:
            return list(self._typed)

    def type(self, names):
        """The phone's names; [] clears them."""
        names = clean(names)
        with self._lock:
            self._typed = names
            for n in [n for n, wav in self._voices.items() if not wav]:
                del self._voices[n]                         # said again: maybe there is a voice now
        self._want(names)
        return names

    def _want(self, names, levels=()):
        """Have *names* spoken, on a worker."""
        with self._lock:
            rev = rev_of(names, levels)
            self._sets[rev] = list(names)
            self._sets.move_to_end(rev)
            while len(self._sets) > MOST_SETS:
                self._sets.popitem(last=False)
            if self._working or not self._missing():
                return
            self._working = True
        threading.Thread(target=self._work, daemon=True, name="pad-player-names").start()

    def _missing(self):
        # the newest set first; what no kept set has any more is not made
        out = []
        for names in reversed(self._sets.values()):
            out += [n for n in names if n and n not in self._voices and n not in out]
        return out

    def _work(self):
        while True:
            with self._lock:
                todo = self._missing()[:MOST_PLAYERS]
                if not todo:
                    self._working = False
                    return
            try:
                got = self._speak(todo)
            except Exception:                               # noqa: BLE001 - no voice: the names are still shown
                got = {}
            with self._lock:
                for n in todo:
                    self._voices[n] = got.get(n) or b""
                used = {n for names in self._sets.values() for n in names}
                for n in [n for n in self._voices if n not in used][:max(0, len(self._voices) - MOST_VOICES)]:
                    del self._voices[n]

    def answer(self, names, plain=False, levels=()):
        """What a machine is told about *names* (cleaned, not empty). *levels*: their handicaps, for one that takes them."""
        self._want(names, levels)
        rev = rev_of(names, levels)
        out = {"rev": rev, "names": names, "show": [shown(n, plain) for n in names]}
        if any(levels):
            out["levels"] = list(levels)
        if self.said(names):
            out["voice"] = "%s%d/" % (VOICE_PATH, rev)
        return out

    def said(self, names):
        """True once *names* are spoken, None while the voice works on them, False when it can say none of them."""
        with self._lock:
            got = [self._voices.get(n) for n in names if n]
        return None if None in got else any(got)

    def wav(self, rev, player):
        with self._lock:
            names = self._sets.get(rev) or []
            return self._voices.get(names[player - 1]) or b"" if 1 <= player <= len(names) else b""
