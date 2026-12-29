"""Search sounds by what they are, and by what they sound like (PAD-2653).

``core.picture_search`` for the Audio tab: a small local model (LAION's CLAP)
turns up to six 10 second pieces of every sound into 512 numbers each, once
per extract, kept in the project (:data:`INDEX_NAME`).  A search turns the
typed words into 512 numbers the same way and compares; "Find sounds like this
one" compares two sounds.  Nothing leaves the PC.

Every maker with an Audio tab gets it: nothing here knows a game.
"""
import functools
import hashlib
import json
import math
import re
import sys

from . import payloads, stem_split
from . import picture_search as ps

#: The index file, at the top of the project folder.
INDEX_NAME = ".soundsearch.npz"
DIM = 512
MODELS = ("sound-model", "sound-words", "sound-tokenizer")
#: Pieces of sound handed to the helper at a time.
BATCH = 32

RATE = 48000
#: What the model hears at a time: ten seconds, as 1001 rows of 64 bands.
PIECE = 10 * RATE
MOST_PIECES = 6
#: Seconds of one sound that are read; a longer one is known by its start.
MOST_SECONDS = 600
HOP, FFT, BANDS = 480, 1024, 64
ROWS = PIECE // HOP + 1
#: A sound that never gets louder than this (-80 dB) has nothing to hear.
SILENT = 1e-4

#: How a word is put to the model; the average of these finds more than any
#: one of them.
PHRASES = ("This is a sound of %s.", "%s", "%s sound effect", "the sound of %s")
#: What a sound's score is held against: how well everyday words fit it.
EVERYDAY = (
    "speech|a man talking|a woman talking|music|drums|a guitar|a piano"
    "|a synthesizer|a click|a beep|wind|water|rain|a car|an engine"
    "|a dog barking|a bird|footsteps|a door|applause|laughter|a bell"
    "|an explosion|a gunshot|a whoosh|a siren|glass breaking|metal|noise"
    "|silence|thunder|a scream|a roar|an animal|a machine|electricity|a crowd"
    "|a coin|a whistle|a drum roll").split("|")
#: How much fitting a sound better than everyday words do counts, beside the
#: plain score.  Plain scores alone put general "effects" sounds first.
EDGE = 0.08
#: A sound is a hit when the words fit it this well, or this much better than
#: everyday words, and scores at least PART of what the clearest one does;
#: the clearest MOST_HITS of them are.
FLOOR = 0.25
LINE = 2.0
PART = 0.5
MOST_HITS = 200

Cancelled = ps.Cancelled
SearchError = ps.SearchError
problem = ps.problem
searchable = ps.searchable


def offered(mfr):
    """Whether *mfr* has sounds to search."""
    return bool(getattr(getattr(mfr, "capabilities", None), "replace_audio",
                        False))


def download_size():
    """Bytes the first use would download; 0 once everything is here."""
    return ps.download_size(MODELS)


def ensure(progress=None, cancel=None, log=None):
    """The files :class:`Helper` needs: ``(library, sound model, word model,
    tokenizer)``, downloading what is missing."""
    return ps.ensure(progress, cancel, log, MODELS, "sound search")


# -------------------------------------------------------- what the model hears
@functools.lru_cache(maxsize=1)
def _bank():
    """The 64 bands, 50 to 14000 Hz (Slaney's mel scale, equal areas), and
    the window."""
    import numpy as np
    step = math.log(6.4) / 27.0

    def _hz(mel):
        return np.where(mel >= 15, 1000.0 * np.exp(step * (mel - 15.0)),
                        200.0 * mel / 3.0)

    low, high = 3.0 * 50 / 200.0, 15.0 + math.log(14.0) / step
    at = _hz(np.linspace(low, high, BANDS + 2))
    wide = np.diff(at)
    away = at[None] - np.linspace(0, RATE // 2, FFT // 2 + 1)[:, None]
    bank = np.maximum(0, np.minimum(-away[:, :-2] / wide[:-1],
                                    away[:, 2:] / wide[1:]))
    bank *= 2.0 / (at[2:] - at[:-2])
    return (bank.astype(np.float32),
            np.hanning(FFT + 1)[:-1].astype(np.float32))


def pieces(x):
    """The ten second pieces of the samples *x* the model hears: a short
    sound again and again, a long one in up to six places."""
    import numpy as np
    if len(x) > PIECE:
        n = min(MOST_PIECES, math.ceil(len(x) / PIECE))
        return [x[int(at):int(at) + PIECE]
                for at in np.linspace(0, len(x) - PIECE, n)]
    if len(x) < HOP:
        x = np.pad(x, (0, HOP - len(x)))
    x = np.tile(x, PIECE // len(x))
    return [np.pad(x, (0, PIECE - len(x)))]


def prepare(x):
    """A piece as the model wants it: float32 (1001, 64), in dB."""
    import numpy as np
    bank, window = _bank()
    x = np.pad(np.asarray(x, np.float32), FFT // 2, mode="reflect")
    rows = np.lib.stride_tricks.sliding_window_view(x, FFT)[::HOP] * window
    power = np.abs(np.fft.rfft(rows, axis=1)).astype(np.float32) ** 2
    return 10 * np.log10(np.maximum(power @ bank, 1e-10)).astype(np.float32)


def look(path, _kind=None):
    """The prepared pieces of the sound file *path*; [] when it is silent or
    cannot be read: it is only found by name then."""
    import numpy as np
    from .audio_eq import decode_mono
    try:
        x = decode_mono(path, rate=RATE, max_s=MOST_SECONDS)
        if x is None or not len(x) or not np.isfinite(x).all() \
                or np.abs(x).max() < SILENT:
            return []
        return [prepare(p) for p in pieces(x)]
    except Exception:                                       # noqa: BLE001
        return []


# ------------------------------------------------------------------- the words
class Tokenizer:
    """CLAP's own word cutter (RoBERTa's byte pairs)."""

    _WORDS = re.compile(r"'s|'t|'re|'ve|'m|'ll|'d| ?[^\W\d_]+| ?\d+"
                        r"| ?(?:_|[^\s\w])+|\s+")
    MOST = 77

    def __init__(self, path):
        with open(path, encoding="utf-8") as f:
            model = json.load(f)["model"]
        self.vocab = model["vocab"]
        self.ranks = {tuple(m.split(" ") if isinstance(m, str) else m): i
                      for i, m in enumerate(model["merges"])}
        plain = [*range(33, 127), *range(161, 173), *range(174, 256)]
        self.letters = {b: chr(b) for b in plain}
        for i, b in enumerate(b for b in range(256) if b not in self.letters):
            self.letters[b] = chr(256 + i)

    def ids(self, text):
        out = [0]
        for word in self._WORDS.findall(text):
            parts = [self.letters[b] for b in word.encode("utf-8")]
            while len(parts) > 1:
                rank, i = min((self.ranks.get(pair, math.inf), i)
                              for i, pair in enumerate(zip(parts, parts[1:])))
                if rank == math.inf:
                    break
                parts[i:i + 2] = [parts[i] + parts[i + 1]]
            out += [self.vocab.get(p, 3) for p in parts]
        return out[:self.MOST - 1] + [2]


def phrase(query):
    return " ".join(query.lower().split())


def _mean_vectors(helper, words):
    """The numbers of each of *words*, averaged over :data:`PHRASES`."""
    import numpy as np
    got = helper.words([p % w for w in words for p in PHRASES])
    got = got.reshape(len(words), len(PHRASES), DIM).mean(1)
    return got / np.maximum(np.linalg.norm(got, axis=1, keepdims=True), 1e-9)


def word_vector(helper, key):
    """The numbers of a :func:`phrase`."""
    return _mean_vectors(helper, [key])[0]


def everyday_vectors(helper):
    """The table of :data:`EVERYDAY` vectors, made once on this PC."""
    stamp = hashlib.sha256("|".join(
        [payloads.HOST_PAYLOADS["sound-words"].sha256, *PHRASES]
        + EVERYDAY).encode()).hexdigest()[:12]
    return ps.kept_table("sound_search-" + stamp, (len(EVERYDAY), DIM),
                         lambda: _mean_vectors(helper, EVERYDAY))


# ------------------------------------------------------------------- the index
class Index(ps.Index):
    """The numbers of a project's sounds."""

    NAME = INDEX_NAME
    DIM = DIM
    MODEL = MODELS[0]
    WHAT = "sound"

    def search(self, words, everyday):
        """``{rel_path: how clearly}`` for the sounds that are *words* (its
        vector); *everyday* is the table of :data:`EVERYDAY` vectors."""
        import numpy as np
        rels, owner, vecs, mean, sd = self._table(everyday)
        if not rels:
            return {}
        plain = vecs @ words
        z = (plain - mean) / sd
        score = np.where((plain > FLOOR) | (z > LINE), plain + EDGE * z,
                         -np.inf)
        best = np.full(len(rels), -np.inf)
        np.maximum.at(best, owner, score)
        order = np.argsort(-best, kind="stable")[:MOST_HITS]
        least = max(best[order[0]] * PART, 0.0)
        return {rels[i]: float(best[i]) for i in order if best[i] >= least}

    def like(self, rel):
        """``{rel_path: how near}`` of every sound to *rel*, itself 2.0; {}
        when *rel* has not been listened to or has nothing to hear."""
        import numpy as np
        with self.lock:
            items = [(r, v) for r, (_s, _h, v) in self.files.items()
                     if len(v)]
        rels = [r for r, _v in items]
        if rel not in rels:
            return {}
        table = np.stack([v.astype(np.float32).mean(0) for _r, v in items])
        table /= np.maximum(np.linalg.norm(table, axis=1, keepdims=True), 1e-9)
        near = table @ table[rels.index(rel)]
        return {**{r: float(n) for r, n in zip(rels, near)}, rel: 2.0}

    def heard(self, rel):
        """Whether *rel* was listened to, with or without anything to hear."""
        return rel in self.files


def update(index, files, embed, progress=None, cancel=None, workers=None):
    """:func:`picture_search.update` for sounds."""
    return ps.update(index, files, embed, progress, cancel, workers, look,
                     BATCH)


# ------------------------------------------------------------------ the helper
def _worker_command():
    cmd, cwd = stem_split._worker_command()
    if cmd[-1] == "--stem-worker":
        return cmd[:-1] + ["--sound-worker"], cwd
    return cmd[:-1] + ["pinball_decryptor.core.sound_search"], cwd


class Helper(ps.Helper):
    """The process the model runs in."""

    DIM = DIM
    WHAT = "sound"

    @staticmethod
    def _command():
        return _worker_command()

    def look(self, sounds):
        """The numbers of :func:`prepare`'s pieces, (n, 1001, 64)."""
        return self._ask({"sounds": len(sounds)},
                         sounds.astype("<f4").tobytes())


def worker_main(argv):
    """The helper process: ``library sound-model word-model tokenizer``."""
    import numpy as np
    library, audio, text, tokenizer = argv
    get = ps.Once()

    def _numbers(ask, asks):
        if "sounds" in ask:
            n = ask["sounds"]
            want = n * ROWS * BANDS * 4
            raw = asks.read(want)
            if len(raw) != want:
                return None
            x = np.frombuffer(raw, "<f4").reshape(n, 1, 1, ROWS, BANDS)
            model = get("audio", lambda: stem_split._Ort(library, audio, 1))
            return ps.one_by_one(model, b"input_features", list(x),
                                 b"audio_embeds", DIM)
        tok = get("tokenizer", lambda: Tokenizer(tokenizer))
        model = get("text", lambda: stem_split._Ort(library, text, 1))
        # each at its own length: the model has no way to skip padding
        return ps.one_by_one(
            model, b"input_ids",
            [np.array([tok.ids(t)], np.int64) for t in ask["words"]],
            b"text_embeds", DIM)
    return ps.serve(_numbers)


if __name__ == "__main__":
    sys.exit(worker_main(sys.argv[1:]))
