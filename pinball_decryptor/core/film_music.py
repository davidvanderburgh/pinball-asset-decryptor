"""PAD-2779 the music of a "Draft from a movie": a stretch of the film's own music proposed for every music slot.

A small sound model (CED-mini, Apache-2.0) listens to the film once and says, every two seconds, how much music, talk and
noise there is.  It hears the film twice: as it is, and as left minus right, where the voices in the middle are gone, so
that music under talk is found too.  A slot is proposed a stretch of it as :mod:`core.song_draft` proposes one of a
song: where a loud, busy tune stands among the game's, its stretch stands among the film's music.  No two slots get the
same part of the film.  A film has less music than most games, so a long tune gets a shorter stretch, repeated until it
is as long as the tune.

The voices are taken out with "Split a song", and the model listens to what is left: a stretch that still has somebody
talking over its music is given up for another.

The model stays on the processor, in a process of its own: a two hour film takes it a few seconds.  Nothing leaves the computer, and
what was heard in a film is kept, so a second draft of it is quick.
"""

import json
import math
import os
import shutil
import sys
import threading
import wave
from concurrent.futures import ThreadPoolExecutor

from . import audio_balance, line_draft, model_card, pad_temp, payloads, song_cut, song_draft, stem_split, voice_groups, voice_tts
from .checksums import CUT_SONGS_DIR
from .film_draft import OTHERS, Cancelled, DraftError, _name, _stamp, _touch, cache_dir
from .transcribe_worker import WhisperWorkerError

FORMAT = 1                      # of what is kept of a film, and of a stretch
RATE = 16000                    # what the model listens at
CELL = 2                        # seconds between two looks of the model, and
WINDOW = 4                      # how many it hears each time
CHUNK = 32                      # looks asked for at a time
MUSIC = 137                     # the model's numbers of what it knows
TALK = (0, 1, 2, 3, 4, 5, 7, 8, 11)
NOISE = (14, 69, 72, 110, 286, 300, 335, 339, 343, 388, 396, 426, 427, 428, 430, 469, 470)
IS_MUSIC = 0.3                  # this sure (0 to 1) is music
BRIDGE = 2                      # looks without music that do not end it
SHORT = 8.0                     # seconds: no shorter stretch, unless the tune itself is shorter
FILL = 0.7                      # how much of the film's music the proposals take: the rest is for "Another"
LAP = 1.5                       # seconds a stretch and its repeat sound together
READERS = 6                     # parts of the film read at once
W_TALK, W_NOISE, W_GAP, W_START, W_CUE, W_SHORT = 0.5, 1.0, 1.5, 0.25, 0.35, 1.0
TALKS, QUIET = "talk", "quiet"
CUT_RATE = line_draft.CUT_RATE
MARGIN = 0.5                    # seconds of film each side of a stretch while its voices are taken out
FOLD = 6.0                      # dB the peaks of a stretch may be pressed down, so that it gets as loud as its tune
THIN = 8.0                      # dB: one that stays this much quieter all the same is given up for another
BATCH = 240.0                   # seconds of film that are split in one go


class MusicError(WhisperWorkerError):
    """The film's music cannot be found; the text is a sentence for the user."""


def offered(mfr):
    """Whether *mfr* has music slots to draft a film's music for."""
    return mfr is not None and bool(mfr.capabilities.replace_audio and mfr.capabilities.replace_video)


def why_not():
    """Why no film's music can be found on this computer, or ""."""
    if not voice_tts.why_not():
        return ""
    return ("Finding the movie's music needs the Python package onnxruntime, which is not installed here. "
            "Install it with: pip install onnxruntime")


def needed():
    rt = voice_tts.runtime_payload()
    return [payloads.HOST_PAYLOADS["SoundTags"]] + ([rt] if rt else [])


def download_size():
    """Bytes the first draft of music fetches, about."""
    try:
        return sum(p.size for p in voice_tts.not_there(needed())) + (0 if stem_split.problem() else stem_split.download_size())
    except Exception:                                           # noqa: BLE001 - only what the window says
        return 0


def ready(cancelled=lambda: False, tell=lambda text: None, log=lambda *a: None):
    """Fetch what is missing; whether voices can be taken out on this computer."""
    todo = voice_tts.not_there(needed())
    if todo:
        try:
            voice_tts.fetch(lambda a, b, *_: tell("Downloading the music finder: %d of %d MB" % (a // 1000000, b // 1000000)),
                            cancelled, None, todo=todo)
        except payloads.DownloadCancelled as e:
            raise Cancelled() from e
        except Exception as e:                                  # noqa: BLE001 - no network, no room, a damaged file
            raise DraftError("The music finder could not be downloaded: %s" % (str(e) or e.__class__.__name__)) from e
    if cancelled():
        raise Cancelled()
    if stem_split.problem():
        return False
    try:
        stem_split.ensure(lambda a, b: tell("Downloading the song splitter: %d of %d MB" % (a // 1000000, b // 1000000))
                          if b > 1 else None, cancelled, log)
    except stem_split.Cancelled as e:
        raise Cancelled() from e
    except stem_split.SplitError as e:
        raise DraftError(str(e)) from e
    return True


# ------------------------------------------------------------ the model
class _Worker(model_card.Worker):
    error_type = MusicError
    name = "music finder"


class Tagger:
    """The model, in its own process, started at the first sound."""

    def __init__(self):
        self._helper = model_card.Helper(None, self._start, "find the music", error=MusicError)
        self.close = self._helper.close

    @staticmethod
    def _start(_card):
        voice_tts.check(needed(), MusicError)
        cfg = {"model": payloads.cache_path(payloads.HOST_PAYLOADS["SoundTags"]), "runtime": voice_tts.unpacked_runtime()}
        return _Worker("pinball_decryptor.core.film_music", "--film-music-worker", json.dumps(cfg))

    def each(self, items):
        """``(index, [[music, talk, noise], ...])`` of each of *items*, ``[raw file, first look, how many]``."""
        return self._helper.each(items)


def _listen(raws, cancelled=lambda: False, progress=lambda done: None):
    """What the model hears in the files *raws* (16 kHz stereo samples): a row of music, talk and noise (0 to 1) for every
    :data:`CELL` seconds of each."""
    import numpy as np
    items, out = [], []
    for n, raw in enumerate(raws):
        cells = os.path.getsize(raw) // 4 // (RATE * CELL)
        out.append(np.zeros((cells, 3), "f4"))
        items += [(n, [raw, a, min(CHUNK, cells - a)]) for a in range(0, cells, CHUNK)]
    ear = Tagger()
    try:
        done = 0
        each = ear.each([i for _n, i in items])
        try:
            for at, rows in each:
                n, (_raw, a, count) = items[at]
                out[n][a:a + count] = rows
                done += 1
                progress(done / len(items))
                if cancelled():
                    raise Cancelled()
        finally:
            each.close()
    except MusicError as e:
        raise DraftError(str(e)) from e
    finally:
        ear.close()
    return out


def _bands():
    """The 64 bands the model hears in, 0 to 8 kHz."""
    import numpy as np

    def mel(f):
        return 1127 * np.log(1 + f / 700.0)
    edges, at = np.linspace(mel(0.0), mel(8000.0), 66), mel(np.arange(257) * RATE / 512.0)
    out = np.zeros((257, 64), "f4")
    for i in range(64):
        a, b, c = edges[i:i + 3]
        out[:, i] = np.maximum(0, np.minimum((at - a) / (b - a), (c - at) / (c - b)))
    return out


def features(x, bands):
    """What the model is given for the samples *x* (-1 to 1): the loudness of each band every 10 ms."""
    import numpy as np
    x = np.pad(x, (176, 336))
    n = (len(x) - 512) // 160 + 1
    window = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(512) / 511)).astype("f4")
    frames = np.lib.stride_tricks.sliding_window_view(x, 512)[::160][:n] * window
    db = 10 * np.log10(np.maximum((np.abs(np.fft.rfft(frames, 512)) ** 2).astype("f4") @ bands, 1e-10))
    return np.maximum(db, db.max() - 120).astype("f4").T


class _Ears:
    """The model on the processor, a look on each thread."""

    def __init__(self, cfg):
        if cfg.get("runtime"):
            sys.path.append(cfg["runtime"])
        import onnxruntime
        opts = onnxruntime.SessionOptions()
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 3
        self.session = onnxruntime.InferenceSession(cfg["model"], opts, providers=["CPUExecutionProvider"])
        self.input = self.session.get_inputs()[0].name
        self.bands = _bands()
        self.pool = voice_groups._pool()

    def _one(self, x):
        import numpy as np
        if float(np.abs(x).max()) < 1e-3:                       # silence, or the sides of a mono film
            return 0.0, 0.0, 0.0
        got = self.session.run(None, {self.input: features(x, self.bands)[None]})[0][0]
        return float(got[MUSIC]), float(max(got[i] for i in TALK)), float(max(got[i] for i in NOISE))

    def look(self, sound, k):
        import numpy as np
        a = int((k * CELL - (WINDOW - CELL) / 2) * RATE)
        x = np.zeros((WINDOW * RATE, 2), "f4")
        part = sound[max(0, a):a + WINDOW * RATE]
        x[max(0, -a):max(0, -a) + len(part)] = part / 32768.0
        mix, side = self._one(x.mean(1)), self._one((x[:, 0] - x[:, 1]) / 2)
        return [round(max(mix[0], side[0]), 3), round(mix[1], 3), round(max(mix[2], side[2]), 3)]

    def each(self, items):
        import numpy as np
        for i, (raw, first, count) in enumerate(items):
            sound = np.memmap(raw, "<i2", "r").reshape(-1, 2)
            yield i, list(self.pool.map(lambda k: self.look(sound, k), range(first, first + count)))


def worker_main(args):
    voice_groups._step_back()
    cfg = json.loads(args[0])
    return model_card.serve(None, "music finder", lambda: _Ears(cfg).each)


# ------------------------------------------------------------ hearing the film
class Heard:
    """What was heard in a film: ``seconds``, ``track``, ``cells`` (a row of music, talk and noise every :data:`CELL`
    seconds) and ``sound``, a :class:`song_draft.Sound` of it."""

    def __init__(self, path, seconds, track, cells, sound):
        self.path, self.seconds, self.track, self.cells, self.sound = path, seconds, track, cells, sound


def _heard_file(path):
    return os.path.join(cache_dir("music"), _name("music", FORMAT, payloads.HOST_PAYLOADS["SoundTags"].sha256[:12],
                                                  _stamp(path)) + ".npz")


def _load(path):
    import numpy as np
    kept = _heard_file(path)
    try:
        with np.load(kept, allow_pickle=False) as z:
            seconds, track = float(z["seconds"]), json.loads(str(z["track"]))
            out = Heard(path, seconds, track, z["cells"],
                        song_draft.Sound(path, seconds, z["power"].astype("f8"), z["busy"].astype("f8"), z["bright"].astype("f8")))
    except Exception:                                           # noqa: BLE001 - none, or a damaged one
        return None
    _touch(kept)
    return out


def _save(heard):
    import numpy as np
    path = _heard_file(heard.path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".%d.tmp" % os.getpid()
    with open(tmp, "wb") as f:
        np.savez(f, seconds=heard.seconds, track=json.dumps(heard.track), cells=heard.cells,
                 power=heard.sound.power.astype("f4"), busy=heard.sound.busy.astype("f4"), bright=heard.sound.bright.astype("f4"))
    os.replace(tmp, path)


def hear(path, seconds, cancelled=lambda: False, progress=lambda done: None):
    """Listen to the film *path*, *seconds* long: its :class:`Heard`."""
    import numpy as np
    from . import clip_cut
    kept = _load(path)
    if kept is not None:
        return kept
    try:
        track = line_draft.track_of(path)
    except DraftError:
        raise DraftError("This movie has no sound PAD can read, so it has no music for the game.") from None
    long = int(seconds) // CELL * CELL
    if long < SHORT:
        raise DraftError("This movie is too short to take music from.")
    n = max(1, min(READERS, (os.cpu_count() or 2) // 2, long // 60))
    step = long // n // CELL * CELL
    spans = [(k * step, step if k < n - 1 else long - step * (n - 1)) for k in range(n)]
    folder, read = pad_temp.mkdtemp(prefix="pad-music-"), [0.0] * n
    try:
        def part(k):
            start, many = spans[k]
            raw, small = os.path.join(folder, "%d.raw" % k), os.path.join(folder, "%d.small" % k)

            def at(t):
                read[k] = min(t, many)
                progress(0.75 * sum(read) / long)
            same = ["-map", "0:a:%d" % track["n"], "-vn", "-sn", "-af", "aresample=async=1:first_pts=0", "-t", str(many)]
            try:
                got = clip_cut._run(["-ss", str(start), "-t", str(many), "-i", os.path.abspath(path)]
                                    + same + ["-ac", "2", "-ar", str(RATE), "-f", "s16le", raw]
                                    + same + ["-ac", "1", "-ar", str(song_draft.RATE), "-f", "s16le", small], cancelled, at)
            except clip_cut.CutError as e:
                raise DraftError(str(e)) from e
            if got is None:
                raise Cancelled()
            if not got[0] and not (os.path.isfile(raw) and os.path.getsize(raw) and os.path.isfile(small)):
                open(raw, "wb").close()                         # a damaged place: silence here, the rest is good
                open(small, "wb").close()
            with open(raw, "r+b") as f:
                f.truncate(many * RATE * 4)
            rows = song_draft.rows_of(np.fromfile(small, "<i2"), int(round(many / song_draft.HOP)))
            os.remove(small)
            return raw, rows
        with ThreadPoolExecutor(n) as pool:
            got = list(pool.map(part, range(n)))
        power, busy, bright = (np.concatenate([rows[i] for _raw, rows in got]) for i in range(3))
        if not float(power.max()) > 1e-6:
            raise DraftError("This movie has no sound PAD can read, so it has no music for the game.")
        cells = np.concatenate(_listen([raw for raw, _rows in got], cancelled, lambda v: progress(0.75 + 0.25 * v)))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    out = Heard(path, float(long), track, cells, song_draft.Sound(path, long, power, busy, bright))
    _save(out)
    return out


def cues(heard, split=True):
    """``[(start, end)]`` in seconds: where the film has music.  Without *split* only where nobody talks over it."""
    ok = heard.cells[:, 0] >= IS_MUSIC
    bridge = BRIDGE
    if not split:
        ok, bridge = ok & (heard.cells[:, 1] < 0.5 * heard.cells[:, 0]), 0
    out, a, last = [], None, None
    for i in range(len(ok)):
        if not ok[i]:
            continue
        if a is None:
            a = i
        elif i - last - 1 > bridge:
            out.append((a, last + 1))
            a = i
        last = i
    if a is not None:
        out.append((a, last + 1))
    return [(float(a * CELL), min(float(b * CELL), heard.seconds)) for a, b in out]


# ------------------------------------------------------------ matching
def _cap(lengths, room):
    """The longest stretch for which the tunes of *lengths* take no more than *room* seconds together."""
    low, high = 0.0, max(lengths)
    if sum(lengths) <= room:
        return high
    for _ in range(40):
        mid = (low + high) / 2
        low, high = (mid, high) if sum(min(s, mid) for s in lengths) <= room else (low, mid)
    return low


def propose(slots, heard, split=True, whole=False, cancelled=lambda: False, progress=lambda done: None):
    """``{slot: {"song": the film, "film": True, "start", "end", "sure", "like", "others"}}`` for the *slots*
    (:class:`song_draft.Sound`), none of them the same part of the film.  A stretch shorter than its slot is to be repeated;
    with *whole* there is none, and a slot no stretch is long enough for is left out.  ``others`` are free parts."""
    import numpy as np
    if not slots:
        return {}
    film, where = heard.sound, []
    times, begins = song_draft._starts(film, 0.0)
    for a, b in cues(heard, split):                             # from where the music comes in
        near = np.flatnonzero((times >= a - 1.0) & (times < min(a + CELL + 1.0, b)))
        a = float(times[near[np.argmax(begins[near])]]) if len(near) else a
        if b - a >= 1.0 and (not where or a >= where[-1][1]):
            where.append((a, b))
    longest = max((b - a for a, b in where), default=0.0)
    if longest < min(SHORT, min(s.seconds for s in slots)):
        raise DraftError("PAD found no music in this movie that it can use." if split else
                         "PAD found no music in this movie without talk over it, and voices cannot be taken out on this computer.")
    begins = begins * 1.0
    cue = np.full(len(times), -1)
    for c, (a, b) in enumerate(where):
        inside = (times >= a) & (times < b)
        cue[inside] = c
        begins[inside & (times == a)] = 1.0 + W_CUE / W_START
    times, begins, cue = times[cue >= 0], begins[cue >= 0], cue[cue >= 0]
    ends = np.array([b for _a, b in where])[cue]

    # what the tunes are like among the game's, and the stretches among the film's music
    want = [song_draft._traits(s, [0.0], s.seconds)[0] for s in slots]
    middle, spread = np.mean(want, 0), np.maximum(np.std(want, 0), (2.0, 0.02, 0.15))
    parts = song_draft._traits(film, times[::10], 10.0)
    mine, wide = parts.mean(0), np.maximum(parts.std(0), (2.0, 0.02, 0.15))
    if len(slots) < 4:                                          # too few to say what this game's tunes are like
        middle, spread = mine, wide
    want = [np.clip((w - middle) / spread, -2, 2) for w in want]
    sums = np.concatenate([np.zeros((1, 3)), np.cumsum(heard.cells, 0, dtype="f8")])
    missing = np.concatenate([[0.0], np.cumsum(heard.cells[:, 0] < IS_MUSIC)])
    known = {}

    def looks(long):
        """Of the stretches *long* from every start: their traits, and what is wrong with them."""
        if long not in known:
            a = (times / CELL).astype(int)
            b = np.clip(np.ceil((times + long) / CELL).astype(int), a + 1, len(heard.cells))
            _music, talk, noise = ((sums[b] - sums[a]) / (b - a)[:, None]).T
            known[long] = ((song_draft._traits(film, times, long) - mine) / wide,
                           W_TALK * talk + W_NOISE * noise + W_GAP * (missing[b] - missing[a]) / (b - a) - W_START * begins)
        return known[long]

    def room(taken):
        """How long each start can go on without meeting one of *taken*."""
        if not taken:
            return ends - times
        some = sorted(taken)
        first, last = np.array([t[0] for t in some]), np.array([t[1] for t in some])
        n = np.searchsorted(first, times, "right")
        inside = (n > 0) & (times < last[np.maximum(n - 1, 0)])
        nxt = np.where(n < len(first), first[np.minimum(n, len(first) - 1)], np.inf)
        return np.where(inside, 0.0, np.minimum(ends, nxt) - times)

    def tries(k, long):
        traits, wrong = looks(long)
        far = np.sqrt(((traits - want[k]) ** 2 * (1.0, 1.0, 0.5)).sum(1) / 2.5)
        return far, far + wrong
    order = sorted(range(len(slots)), key=lambda k: -slots[k].seconds)
    total = sum(b - a for a, b in where)
    cap = max(s.seconds for s in slots) if whole else _cap([s.seconds for s in slots], FILL * total)
    while True:
        taken, picks = [], {}
        for n, k in enumerate(order):
            if cancelled():
                raise Cancelled()
            free, long = room(taken), round(min(slots[k].seconds, cap), 3)
            if whole and sum(e - t for t, e in taken) + long > FILL * total:
                continue
            if free.max() < long:
                if whole:
                    continue
                long = math.floor(1000 * free.max()) / 1000     # what is left is in smaller pieces
                if long < min(SHORT, slots[k].seconds) - 1e-3:
                    break
            far, cost = tries(k, long)
            j = int(np.argmin(np.where(free >= long, cost, np.inf)))
            picks[k] = (float(times[j]), long, float(far[j]))
            taken.append((float(times[j]), float(times[j]) + long))
            progress(0.7 * (n + 1) / len(order))
        if whole or len(picks) == len(slots) or cap <= SHORT:
            break
        cap = max(SHORT, 0.85 * cap)
    free, out = room(taken), {}
    for n, k in enumerate(order):
        if k not in picks:
            continue
        if cancelled():
            raise Cancelled()
        start, long, far_ = picks[k]
        least = long if whole else max(min(SHORT, long), long / 3)
        others, mine_ = [], [] if free.max() < least else tries(k, long)
        if mine_:
            far, cost = mine_
            fits = np.minimum(free, long)
            cost = np.where(fits >= least, cost + W_SHORT * (1 - fits / long), np.inf)
            for j in np.argsort(cost):
                if not np.isfinite(cost[j]) or len(others) >= OTHERS:
                    break
                t, e = float(times[j]), float(times[j] + fits[j])
                if all(e <= o[1] or t >= o[2] or abs(t - o[1]) >= max(5.0, long / 2) for o in others):
                    others.append([heard.path, round(t, 3), round(e, 3), round(-float(far[j]), 3)])
        out[slots[k].name] = {"song": heard.path, "film": True, "start": round(start, 3), "end": round(start + long, 3),
                              "sure": song_draft.sure(far_), "like": round(-far_, 3), "others": others}
        progress(0.7 + 0.3 * (n + 1) / len(order))
    return out


def part_from(where, seconds, tune, start):
    """``(start, end)`` of the part the user wants from *start* of a film *seconds* long, for a tune of *tune* seconds: to
    the end of the music that plays there (*where*, see :func:`cues`), else as long as the tune."""
    start = max(0.0, min(float(start), max(0.0, seconds - min(tune, SHORT))))
    end = next((b for a, b in where if a - CELL <= start < b and b - start >= min(SHORT, tune)), seconds)
    return round(start, 3), round(min(start + tune, end), 3)


# ------------------------------------------------------------ cutting
_LIMIT = ",alimiter=limit=%.4f:level=false:attack=5:release=80" % (10 ** (line_draft.PEAK / 20))


def _made(film, track, row):
    """Where the finished stretch of *row* is kept: ``{what is wrong with it: path}``, see :func:`make_batch`."""
    name = _name("film-music", FORMAT, _stamp(film), track["n"], "%.3f" % row["start"], "%.3f" % row["end"], "%.3f" % row["seconds"],
                 _stamp(row["stock"]))
    path = os.path.join(cache_dir("clips"), name[:2], name)
    return {"": path + ".wav", TALKS: path + "-talk.wav", QUIET: path + "-quiet.wav"}


def kept(film, track, row):
    """``(the finished stretch, what is wrong with it)``, or None when it is still to be made."""
    for wrong, path in _made(film, track, row).items():
        if os.path.isfile(path):
            _touch(path)
            return path, wrong
    return None


def filled(x, n):
    """*x* for *n* samples: cut off there, or repeated up to there, an end and the next start sounding together."""
    import numpy as np
    if len(x) >= n or not len(x):
        return x[:n]
    lap = min(int(LAP * CUT_RATE), len(x) // 4)
    ramp = np.sin(np.linspace(0, math.pi / 2, max(lap, 1), dtype="f4"))[:, None]
    out = np.zeros((n + len(x), x.shape[1]), "f4")
    for k, at in enumerate(range(0, n, len(x) - lap)):
        one = x.astype("f4")
        if lap:
            one[-lap:] *= ramp[::-1]
            if k:
                one[:lap] *= ramp
        out[at:at + len(x)] += one
    return np.clip(np.round(out[:n]), -32768, 32767).astype("<i2")


def _clean(cells, loud):
    """Whether nobody talks louder than the music in the looks *cells*, of which *loud* says which have sound."""
    import numpy as np
    return not bool(np.any((cells[:, 1] > cells[:, 0]) & loud))


def _level(stock, part):
    """``(dB that make *part* as loud as *stock*, dB it stays quieter)``, both files."""
    a, b = audio_balance.measure(stock) or {}, audio_balance.measure(part) or {}
    if b.get("peak") is None:
        return 0.0, 0.0
    if a.get("lufs") is None or b.get("lufs") is None:          # too short to have a loudness
        return line_draft._gain(stock, part), 0.0
    want, most = a["lufs"] - b["lufs"], line_draft.PEAK - b["peak"] + FOLD
    return min(want, most), max(0.0, want - most)


def make_batch(film, track, rows, split=True, cancelled=lambda: False, log=lambda *a: None, progress=lambda done: None):
    """The stretches of *rows* (``{key: {"start", "end", "seconds", "stock"}}``) without their voices, each as long and as
    loud as its tune: ``{key: (file, what is wrong)}``, "" when nothing is: :data:`TALKS` when somebody still
    talks louder than its music, :data:`QUIET` when it stays much quieter than its tune.  They are in the cache of previews."""
    import numpy as np
    out, todo = {}, {}
    for key, r in rows.items():
        there = kept(film, track, r)
        if there:
            out[key] = there
        else:
            todo[key] = r
    if not todo:
        return out
    track, folder = {**track, "centre": False}, pad_temp.mkdtemp(prefix="pad-music-")
    try:
        def cut(item):
            if cancelled():
                raise Cancelled()
            n, r = item
            dest = os.path.join(folder, "%d.wav" % n)
            if not line_draft._part(film, track, r["start"] - MARGIN, r["end"] + MARGIN, CUT_RATE, dest, cancelled):
                raise Cancelled()
            return dest
        with ThreadPoolExecutor(line_draft.CUTTERS) as pool:
            got = list(pool.map(cut, enumerate(todo.values())))
        joined, at, where = os.path.join(folder, "music.wav"), 0, []
        grid = CELL * CUT_RATE
        with wave.open(joined, "wb") as w:                      # one sound, a pause after each, each from a look of the model
            w.setnchannels(2)
            w.setsampwidth(2)
            w.setframerate(CUT_RATE)
            for r, path in zip(todo.values(), got):
                x = line_draft._samples(path)
                lead = int(min(MARGIN, r["start"]) * CUT_RATE)
                where.append((at + lead, at + min(len(x), lead + int(round((r["end"] - r["start"]) * CUT_RATE)))))
                size = -(-(len(x) + CUT_RATE // 2) // grid) * grid
                w.writeframes(x.tobytes())
                w.writeframes(b"\0" * (4 * (size - len(x))))
                at += size
                os.remove(path)
        progress(0.15)
        clean = line_draft._split(joined, folder, cancelled, lambda v, t="": progress(0.15 + 0.6 * v), log)["instrumental"] \
            if split else joined
        x = line_draft._samples(clean)
        if abs(len(x) - at) > CUT_RATE // 10:
            raise DraftError("The voices could not be taken out of the movie's music.")
        if x.shape[1] == 1:
            x = np.repeat(x, 2, 1)
        raw = os.path.join(folder, "music.raw")
        from . import clip_cut
        try:
            ran = clip_cut._run(["-i", clean, "-ac", "2", "-ar", str(RATE), "-f", "s16le", raw], cancelled)
        except clip_cut.CutError as e:
            raise DraftError(str(e)) from e
        if ran is None:
            raise Cancelled()
        cells = _listen([raw], cancelled)[0]
        progress(0.85)
        for n, ((a, b), (key, r)) in enumerate(zip(where, todo.items())):
            if cancelled():
                raise Cancelled()
            first, last = -(-a // grid), max(-(-a // grid) + 1, b // grid)
            mine, looked = x[a:b], range(first, min(last, len(cells)))
            loud = np.array([line_draft._power(x[i * grid:(i + 1) * grid]) for i in looked])
            ok = _clean(cells[first:last], loud > max(20.0, loud.max() - 40.0)) if len(loud) else True
            part = os.path.join(folder, "s.wav")
            line_draft._write(part, line_draft._faded(filled(mine, int(round(r["seconds"] * CUT_RATE)))), CUT_RATE, 2)
            gain, short = _level(r["stock"], part)
            wrong = TALKS if not ok else QUIET if short >= THIN else ""
            dest = _made(film, track, r)[wrong]
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            tmp = dest[:-4] + ".%d-%d.tmp.wav" % (os.getpid(), threading.get_ident())
            line_draft._finish(part, tmp, gain, 1.0, cancelled, _LIMIT)
            os.replace(tmp, dest)
            out[key] = dest, wrong
            progress(0.85 + 0.15 * (n + 1) / len(todo))
        return out
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def save(path, project, film):
    """The finished stretch *path* as a new file of *project*, named after the *film*."""
    dest = song_cut.claim(os.path.join(project, CUT_SONGS_DIR), film, ".wav", "Movie")
    try:
        shutil.copyfile(path, dest + ".part")
        os.replace(dest + ".part", dest)
    except BaseException:
        for p in (dest + ".part", dest):
            try:
                os.remove(p)
            except OSError:
                pass
        raise
    return dest


if __name__ == "__main__":
    # python -m pinball_decryptor.core.film_music --film-music-worker <settings>
    sys.exit(worker_main(sys.argv[2:]))
