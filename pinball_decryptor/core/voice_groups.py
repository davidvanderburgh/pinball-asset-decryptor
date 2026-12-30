"""PAD-2335 Voices: which of a game's callouts are said by the same voice.

Every callout is listened to by a small speaker model (ERes2Net from 3D-Speaker, Apache-2.0), which gives a print of the
voice in it: 192 numbers that lie close together when two sounds have the same speaker, whatever is said.  The prints
are put in groups here (:func:`group`), and the project keeps who says what in ``voices.json``, by each sound's own
number, so a rename or another run never loses a name the user gave.

The model runs through onnxruntime in a process of its own, as the Voice studio's voice does, on the graphics card where
there is one that can (:mod:`core.voice_card`, PAD-2707).  Nothing is sent anywhere: the only network use is fetching the
pinned files once.
"""

import base64
import contextlib
import json
import os
import sys
import time
import wave

from . import model_card, payloads, stem_split, voice_card, voice_tts
from .checksums import VOICE_PRINTS, VOICES_FILE
from .transcribe_worker import WhisperWorkerError

RATE = 16000                    # what the model listens at
SIZE = 192                      # numbers in a print
CUT = 0.45                      # groups further apart than this (cosine distance, average) are two voices
SMALLEST = 4                    # fewer lines than this are not a voice of their own
JOIN = 0.5                      # a line left over joins the voice it is at least this like
LONGEST = 60                    # seconds of a sound that are read
UNSORTED = 0                    # the voice id of a line that is like none of them
NAME_MAX = 40
_CARD_LEAST = 200               # with fewer sounds the processor is done before a graphics card is ready
_TOLD = 0.1                     # seconds between two moves of the progress


class VoicesError(WhisperWorkerError):
    """The voices cannot be found; the text is a sentence for the user."""


def offered(mfr):
    """Whether *mfr*'s callouts can be grouped: it has callouts the app knows as such, and an Audio tab to show them."""
    caps = getattr(mfr, "capabilities", None)
    return bool(getattr(caps, "transcribe", False) and getattr(caps, "replace_audio", False))


# -- what has to be here first ------------------------------------------------

def why_not():
    """Why no voices can be found on this computer whatever is downloaded, or ''."""
    if not voice_tts.why_not():
        return ""
    return ("Finding voices needs the Python package onnxruntime, which is not installed here. "
            "Install it with: pip install onnxruntime")


def needed():
    rt = voice_tts.runtime_payload()
    return [payloads.HOST_PAYLOADS["VoicePrints"]] + ([rt] if rt else [])


def missing():
    return voice_tts.not_there(needed())


def download_size():
    """Bytes :func:`fetch` downloads: what is missing, and what this PC's graphics card needs to help."""
    return sum(p.size for p in missing()) + voice_card.JOB.download_size()


def fetch(progress=None, cancelled=None, log=None, opener=None):
    """As :func:`voice_tts.fetch`, for what the voices need.  Without the graphics card's part the processor listens."""
    todo, extra = missing(), voice_card.JOB.download_size()
    size = sum(p.size for p in todo)

    def part(before):
        return progress and (lambda done, _size: progress(before + done, size + extra))
    voice_tts.fetch(part(0), cancelled, log, opener, todo=todo)
    if extra:
        try:
            voice_card.JOB.fetch(part(size), cancelled, log)
        except stem_split.Cancelled:
            raise payloads.DownloadCancelled() from None


# -- the prints ------------------------------------------------------------------

def key_of(rel):
    """What the sound *rel* is known by in the project's files: its folder and number, whatever it is called now."""
    from .transcribe import decode_key
    rel = rel.replace("\\", "/")
    key = decode_key(rel)
    return "/".join(key).lstrip("/") if key else rel.lower()


class _Worker(model_card.Worker):
    error_type = VoicesError
    name = "voice listener"


class Listener:
    """The model, in its own process, started at the first sound: on the graphics card when there is one that can and
    enough to listen to, else on the processor.  *log* is told which card, and when it could not do it."""

    def __init__(self, log=None):
        self._helper = model_card.Helper(voice_card.JOB, self._start, "listen to the voices", log, _CARD_LEAST,
                                         VoicesError)
        self.stop = self._helper.stop           # ends it now, from any thread
        self.close = self._helper.close

    @staticmethod
    def _start(use):
        voice_tts.check(needed(), VoicesError)
        cfg = {"model": payloads.cache_path(payloads.HOST_PAYLOADS["VoicePrints"])}
        if use:
            cfg.update(card=use[0][0], library=use[1])
        else:
            cfg["runtime"] = voice_tts.unpacked_runtime()
        return _Worker("pinball_decryptor.core.voice_groups", "--voice-groups-worker", json.dumps(cfg))

    def each(self, paths):
        """``(index, print)`` of each of *paths* as it is heard, in any order; None for the print where a file cannot be
        read or is silent."""
        import numpy as np
        for i, p in self._helper.each([os.path.abspath(p) for p in paths]):
            yield i, None if p is None else np.frombuffer(base64.b64decode(p), "<f4")


def _stamp(path):
    st = os.stat(path)
    return "%d:%d" % (st.st_size, st.st_mtime_ns)


def _load_prints(project):
    """``{key: (stamp, print)}`` the project keeps from an earlier run."""
    import numpy as np
    try:
        with np.load(os.path.join(project, VOICE_PRINTS), allow_pickle=False) as z:
            if str(z["model"]) != payloads.HOST_PAYLOADS["VoicePrints"].sha256:
                return {}
            keys, stamps, prints = z["keys"].tolist(), z["stamps"].tolist(), z["prints"]
            if prints.shape != (len(keys), SIZE) or len(stamps) != len(keys):
                return {}
            return {k: (s, p) for k, s, p in zip(keys, stamps, prints)}
    except Exception:                                           # noqa: BLE001 - none, or a damaged one: listen again
        return {}


def _save_prints(project, have):
    import numpy as np
    path = os.path.join(project, VOICE_PRINTS)
    keys = sorted(have)
    try:
        with open(path + ".part", "wb") as f:
            np.savez(f, model=payloads.HOST_PAYLOADS["VoicePrints"].sha256, keys=np.array(keys, "U"),
                     stamps=np.array([have[k][0] for k in keys], "U"),
                     prints=np.array([have[k][1] for k in keys], "<f4").reshape(len(keys), SIZE))
        os.replace(path + ".part", path)
    except OSError:                                             # only a cache
        pass


def listen(project, sounds, listener, progress=None, cancelled=None):
    """``{key: print}`` of *sounds* (``[(key, path)]``).  What an earlier run heard, and is unchanged since, is not
    listened to again; what this run heard is kept even when it is stopped.  *progress* ``(done, total)``."""
    have = _load_prints(project)
    out, todo = {}, []
    for key, path in sounds:
        try:
            stamp = _stamp(path)
        except OSError:
            continue
        old = have.get(key)
        if old and old[0] == stamp:
            out[key] = old[1]
        else:
            todo.append((key, path, stamp))
    done, total = len(sounds) - len(todo), len(sounds)
    told = time.monotonic()
    if progress:
        progress(done, total)
    try:
        if todo and not (cancelled and cancelled()):
            with contextlib.closing(listener.each([t[1] for t in todo])) as heard:
                for i, p in heard:
                    key, _path, stamp = todo[i]
                    if p is not None and p.shape == (SIZE,):
                        out[key] = p
                        have[key] = (stamp, p)
                    done += 1
                    if progress and time.monotonic() - told >= _TOLD:
                        told = time.monotonic()
                        progress(done, total)
                    if cancelled and cancelled():
                        break
    finally:
        if todo:
            _save_prints(project, have)
    return out


# -- the groups --------------------------------------------------------------------

def _linked(prints, cut):
    """The cluster of each of *prints* (unit length): average linkage on cosine distance, joined while the average
    distance between two clusters is at most *cut*.  A nearest neighbour chain over the clusters' sums, so it needs no
    table of every pair."""
    import numpy as np
    n = len(prints)
    sums = np.array(prints, "f8")
    size = np.ones(n)
    live = np.ones(n, bool)
    owner = list(range(n))

    def root(i):
        while owner[i] != i:
            owner[i] = owner[owner[i]]
            i = owner[i]
        return i

    chain = []
    for _ in range(n - 1):
        if not chain:
            chain.append(int(np.flatnonzero(live)[0]))
        while True:
            a = chain[-1]
            like = np.where(live, sums @ sums[a] / (size * size[a]), -np.inf)
            like[a] = -np.inf
            b = int(like.argmax())
            # a tie goes to the one it came from, or the chain could go round for ever
            if len(chain) > 1 and like[chain[-2]] >= like[b] - 1e-12:
                b = chain[-2]
                break
            chain.append(b)
        del chain[-2:]
        # Joins further apart than the cut are made too, only not kept: average linkage never joins closer after them.
        if 1 - like[b] <= cut:
            owner[root(b)] = root(a)
        sums[a] += sums[b]
        size[a] += size[b]
        live[b] = False
    return [root(i) for i in range(n)]


def group(prints, cut=None, join=None):
    """``[[index, ...], ...]``: the voices among *prints*, biggest first.  An index in none of them is unsorted.
    *cut* and *join*: other numbers than :data:`CUT` and :data:`JOIN`, for sounds less clean than callouts."""
    import numpy as np
    cut, join = CUT if cut is None else cut, JOIN if join is None else join
    if len(prints) < SMALLEST:
        return []
    e = np.array(prints, "f8")
    e /= np.maximum(np.linalg.norm(e, axis=1, keepdims=True), 1e-12)
    byroot = {}
    for i, r in enumerate(_linked(e, cut)):
        byroot.setdefault(r, []).append(i)
    voices = [m for m in byroot.values() if len(m) >= SMALLEST]
    if not voices:
        return []
    centres = np.array([e[m].mean(0) for m in voices])
    centres /= np.maximum(np.linalg.norm(centres, axis=1, keepdims=True), 1e-12)
    for m in byroot.values():
        if len(m) < SMALLEST:
            for i in m:
                like = centres @ e[i]
                if like.max() >= join:
                    voices[int(like.argmax())].append(i)
    return sorted((sorted(m) for m in voices), key=lambda m: (-len(m), m[0]))


# -- who says what, kept with the project ---------------------------------------------

class Voices:
    """A project's ``voices.json``."""

    def __init__(self, project):
        self.path = os.path.join(project, VOICES_FILE)
        self.names = {}         # voice id -> the user's name, or ""
        self.lines = {}         # sound key -> voice id, UNSORTED for one that is like none
        self.moved = set()      # sound keys the user put where they are
        self._damaged = False
        try:
            with open(self.path, encoding="utf-8") as f:
                got = json.load(f)
            self.names = {int(k): str(v or "") for k, v in got["voices"].items() if int(k) > 0}
            self.lines = {str(k): int(v) for k, v in got["lines"].items()
                          if int(v) == UNSORTED or int(v) in self.names}
            self.moved = {str(k) for k in got.get("moved") or () if str(k) in self.lines}
        except OSError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError):
            self.names, self.lines, self.moved = {}, {}, set()
            self._damaged = True

    def __bool__(self):
        return bool(self.lines)

    def save(self):
        if self._damaged:                                       # somebody's names may still be readable in it
            try:
                os.replace(self.path, self.path + ".bad")
            except OSError:
                pass
            self._damaged = False
        got = {"about": "Who says each callout, made by Find voices on the Audio tab.",
               "voices": {str(k): self.names[k] for k in sorted(self.names)},
               "lines": {k: self.lines[k] for k in sorted(self.lines)}, "moved": sorted(self.moved)}
        with open(self.path + ".part", "w", encoding="utf-8", newline="\n") as f:
            json.dump(got, f, ensure_ascii=False, indent=1)
        os.replace(self.path + ".part", self.path)

    def voice_of(self, rel):
        """The voice id of the sound *rel*; None when it was never listened to."""
        return self.lines.get(key_of(rel))

    def label(self, vid):
        return "Unsorted" if vid == UNSORTED else self.names.get(vid) or "Voice %d" % vid

    def _new_id(self):
        return max(self.names, default=0) + 1

    def _tidy(self):
        used = set(self.lines.values())
        self.names = {k: v for k, v in self.names.items() if k in used}

    def named(self, name):
        """The id of the voice called *name* (capitals don't matter), or None."""
        want = clean_name(name).casefold()
        return next((k for k in sorted(self.names) if want and self.label(k).casefold() == want), None)

    def rename(self, vid, name):
        """Call the voice *vid* *name*.  A name another voice has makes them one voice: its id is returned."""
        name = clean_name(name)
        other = self.named(name)
        if other is not None and other != vid:
            for k, v in self.lines.items():
                if v == vid:
                    self.lines[k] = other
            self._tidy()
            return other
        self.names[vid] = "" if name.casefold() == ("Voice %d" % vid).casefold() else name
        return vid

    def move(self, rels, vid=None, name=""):
        """Put the sounds *rels* in the voice *vid*, or in a new one called *name*.  They stay there whatever a later
        run hears."""
        if vid is None:
            vid = self._new_id()
            self.names[vid] = clean_name(name)
        elif vid != UNSORTED and vid not in self.names:
            raise KeyError(vid)
        for rel in rels:
            k = key_of(rel)
            self.lines[k] = vid
            self.moved.add(k)
        self._tidy()
        return vid

    def regroup(self, keys, groups):
        """Take in a run over *keys* (the sounds listened to): *groups* as :func:`group` gives them.  A group is the
        voice that more than half of its lines with a voice were in, so it keeps its name when new lines join it; two
        groups the user had made one voice stay one.  Lines moved by hand stay where they were put, and so do lines
        that were not listened to this time."""
        before = dict(self.lines)
        heard = {k: UNSORTED for k in keys}
        fresh = self._new_id()
        for members in groups:
            mine = [keys[i] for i in members if keys[i] not in self.moved]
            votes = {}
            for k in mine:
                if before.get(k):
                    votes[before[k]] = votes.get(before[k], 0) + 1
            old = max(votes, key=lambda v: (votes[v], -v), default=None)
            if old is not None and votes[old] * 2 > sum(votes.values()) and votes[old] * 4 > len(mine):
                vid = old
            elif mine:
                vid, fresh = fresh, fresh + 1
                self.names[vid] = ""
            else:
                continue
            for k in mine:
                heard[k] = vid
        for k, v in heard.items():
            if k not in self.moved:
                self.lines[k] = v
        self._tidy()


def carry(source, target, audio_map):
    """The voices of the project *source* on the same sounds of *target*, told by the originals' checksums (a new game
    version numbers its sounds anew) and by *audio_map*, ``{old rel: [new rel]}``.  How many lines went over; none when
    *target* has voices already."""
    from .checksums import read_baseline_any
    old, new = Voices(source), Voices(target)
    if not old or new:
        return 0
    there = {}
    for rel, md5 in read_baseline_any(target).items():
        if rel.lower().endswith((".wav", ".ogg")):
            there.setdefault(md5, []).append(rel)
    pairs = [(rel, there.get(md5, ())) for rel, md5 in read_baseline_any(source).items()] + list(audio_map.items())
    for rel, now in pairs:
        key = key_of(rel)
        if now and key in old.lines:
            for r in now:
                new.lines[key_of(r)] = old.lines[key]
                if key in old.moved:
                    new.moved.add(key_of(r))
    if new.lines:
        new.names = dict(old.names)
        new._tidy()
        new.save()
    return len(new.lines)


def clean_name(name):
    return " ".join(str(name or "").split())[:NAME_MAX].strip()


# -- the words of a line --------------------------------------------------------------

def code_words(label):
    """The words of a sound's code name, such as "SE GZ VO BRIDGE RP THE BRIDGE IS DOWN 2", without what every one of
    them starts with and the take number: ``["BRIDGE", "RP", "THE", ...]``.  None when it is not a code name."""
    import re
    m = re.match(r"SE (?:[A-Z0-9]+ )?VO (.+)$", label or "")
    if not m:
        return None
    return re.sub(r"\s+\d+$", "", m.group(1)).split()


def spoken_words(labels):
    """``[(words, sure)]`` for the sound names *labels* of one voice: what each one says.  A code name has the scene
    and often the speaker's initials before the words; the initials show themselves by being in most of the names.
    *sure* is False for a code name without them, where the words may still have the scene in front."""
    codes = [code_words(x) for x in labels]
    marks = {}
    for c in codes:
        for w in {w for w in (c or [])[1:4] if 2 <= len(w) <= 3}:
            marks[w] = marks.get(w, 0) + 1
    coded = sum(c is not None for c in codes)
    mark = max(marks, key=lambda w: (marks[w], w), default=None)
    if mark is None or marks[mark] < max(3, coded * 0.5):
        mark = None
    out = []
    for label, c in zip(labels, codes):
        if c is None:
            out.append((" ".join((label or "").split()), bool(label)))
            continue
        at = c.index(mark, 1) if mark in c[1:4] else -1
        words = c[at + 1:]
        out.append((" ".join(words).capitalize(), at > 0 and bool(words)))
    return out


# -- the worker's side ------------------------------------------------------------------

def read_sound(path):
    """The sound at *path* as mono float samples at :data:`RATE`; None when there is nothing in it."""
    import numpy as np
    try:
        with wave.open(path, "rb") as w:
            ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
            raw = w.readframes(min(w.getnframes(), LONGEST * rate))
    except (wave.Error, EOFError):                              # an .ogg or a compressed WAV (PAD-2360)
        from .audio_eq import decode_mono
        a = decode_mono(path, rate=RATE, max_s=LONGEST)
        if a is None or len(a) < RATE * 0.05 or not np.abs(a).max() > 0:
            return None
        return a.astype("f4")
    raw = raw[:len(raw) // (width * ch) * (width * ch)]
    if width == 1:
        a = np.frombuffer(raw, "u1").astype("f4") / 128 - 1
    elif width == 3:
        b = np.frombuffer(raw, "u1").reshape(-1, 3).astype("i4")
        a = ((b[:, 0] << 8 | b[:, 1] << 16 | b[:, 2] << 24) >> 8).astype("f4") / 2 ** 23
    else:
        a = np.frombuffer(raw, "<i%d" % width).astype("f4") / 2 ** (width * 8 - 1)
    a = a.reshape(-1, ch).mean(1)
    if len(a) < rate * 0.05 or not np.abs(a).max() > 0:
        return None
    return resample(a, rate)


def resample(a, rate, to=RATE):
    """*a* at *to* samples a second, through its spectrum (the end is padded, so it does not wrap into the start)."""
    import math
    import numpy as np
    if rate == to:
        return a
    g = math.gcd(rate, to)
    down, up = rate // g, to // g
    want = -(-len(a) * up // down)
    n = 1
    while n * down < len(a) + rate // 20:                       # whole periods of both rates, and quick to transform
        n *= 2
    n, m = n * down, n * up
    spec = np.fft.rfft(a, n)
    keep = min(n, m) // 2
    out = np.zeros(m // 2 + 1, spec.dtype)
    out[:keep] = spec[:keep]
    return (np.fft.irfft(out, m)[:want] * (m / n)).astype("f4")


def _bands():
    """The 80 mel bands of the model's own training (Kaldi's: 20 Hz to 8 kHz over a 512-point spectrum)."""
    import numpy as np

    def mel(f):
        return 1127 * np.log(1 + f / 700.0)
    edges = np.linspace(mel(20.0), mel(RATE / 2.0), 82)
    f = mel(np.arange(256) * RATE / 512.0)
    out = np.zeros((257, 80), "f4")
    for i in range(80):
        a, b, c = edges[i:i + 3]
        out[:256, i] = np.maximum(0, np.minimum((f - a) / (b - a), (c - f) / (c - b)))
    return out


def features(samples, bands):
    """What the model is given for *samples*: the loudness of each band every 10 ms, the quiet parts left out."""
    import numpy as np
    x = np.asarray(samples, "f8") * 32768
    if len(x) < 4000:
        x = np.pad(x, (0, 4000 - len(x)))
    n = 1 + (len(x) - 400) // 160
    fr = x[np.arange(400)[None] + 160 * np.arange(n)[:, None]]
    fr -= fr.mean(1, keepdims=True)
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)) ** 0.85
    fr = np.concatenate([fr[:, :1] * 0.03, fr[:, 1:] - 0.97 * fr[:, :-1]], 1) * window
    loud = 10 * np.log10((fr ** 2).mean(1) + 1e-3)
    fr = fr[loud > loud.max() - 35]
    f = np.log(np.maximum((np.abs(np.fft.rfft(fr, 512)) ** 2) @ bands, 1.19e-7)).astype("f4")
    if len(f) < 100:
        f = np.tile(f, (-(-100 // len(f)), 1))
    return (f - f.mean(0))[:1500]


def ready(path, bands):
    """:func:`features` of the sound at *path*; None when it cannot be read or is silent."""
    try:
        samples = read_sound(path)
    except (OSError, EOFError, wave.Error, ValueError, TypeError):
        return None
    return None if samples is None else features(samples, bands)


def _pool():
    from concurrent.futures import ThreadPoolExecutor
    return ThreadPoolExecutor(max(1, min(12, (os.cpu_count() or 2) - 1)))


class _Ears:
    """The model on the processor, a sound on each thread."""

    def __init__(self, cfg):
        if cfg.get("runtime"):
            sys.path.append(cfg["runtime"])
        import onnxruntime
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = 1                           # a sound a thread is quicker than a sound on them all
        opts.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(cfg["model"], opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.bands = _bands()
        self.pool = _pool()

    def hear(self, path):
        import numpy as np
        x = ready(path, self.bands)
        if x is None:
            return None
        got = self.session.run(None, {self.input: x[None]})[-1][0]
        size = float(np.linalg.norm(got))
        if not size > 0:                                        # also not a number
            return None
        return (got / size).astype("<f4")

    def each(self, paths):
        from concurrent.futures import as_completed
        at = {self.pool.submit(self.hear, p): i for i, p in enumerate(paths)}
        for f in as_completed(at):
            yield at.pop(f), f.result()


def _on_card(cfg):
    """As :meth:`_Ears.each`, on the graphics card.  Python's own onnxruntime is never loaded beside the card's."""
    prints, bands, pool = voice_card.open_model(cfg["library"], cfg["model"], cfg["card"]), _bands(), _pool()
    return lambda paths: voice_card.listen(prints, lambda path: ready(path, bands), pool, paths)


def _step_back():
    """Let the rest of the computer go first."""
    try:
        if sys.platform == "win32":
            import ctypes
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = ctypes.c_void_p
            k32.SetPriorityClass(ctypes.c_void_p(k32.GetCurrentProcess()), 0x4000)      # below normal
        else:
            os.nice(5)
    except (OSError, AttributeError):
        pass


def worker_main(args):
    _step_back()
    cfg = json.loads(args[0])
    card = "card" in cfg

    def opened():
        each = _on_card(cfg) if card else _Ears(cfg).each

        def do(paths):
            for got in each(paths):
                yield got and (got[0], None if got[1] is None else base64.b64encode(got[1].tobytes()).decode("ascii"))
        return do
    return model_card.serve(voice_card.JOB, "voice listener", opened, card)


if __name__ == "__main__":
    # python -m pinball_decryptor.core.voice_groups --voice-groups-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
