"""PAD-2468 the songs of a "Draft from a movie": a stretch of the user's own songs proposed for every music slot.

A song and a slot's own tune are listened to the same way: how loud they are, how busy and how bright, 20 times a
second.  A slot is proposed the stretch, as long as its tune, that stands among the user's songs where the tune stands
among the game's: the loud and busy one gets a loud and busy part.  The songs are given out evenly, and a stretch starts
where something starts in the song.
"""

import os
import subprocess
import threading

from . import song_cut, video
from .film_draft import OTHERS, Cancelled, DraftError, FAIR, GOOD, WEAK, _name, _stamp, _touch, cache_dir

RATE = 11025
HOP = 0.05                      # seconds
GRID = 0.5                      # seconds between starts worth trying
W_USED, W_TURN, W_START = 1.5, 0.5, 0.25
FILETYPES = (("Songs", "*.mp3 *.wav *.flac *.ogg *.m4a *.aac *.opus *.wma *.aif *.aiff"), ("All files", "*.*"))
FORMAT = 1


def offered(mfr):
    """Whether *mfr* has music slots to draft songs for."""
    return mfr is not None and bool(mfr.capabilities.replace_audio)


def sure(far):
    """How sure a proposal is whose stretch is *far* from what the slot's tune is like."""
    return GOOD if far < 0.8 else FAIR if far < 1.6 else WEAK


class Sound:
    """A song or a slot's tune: ``name`` (its path, or the slot), ``seconds`` and three rows of numbers, ``power``,
    ``busy`` and ``bright``, one number every :data:`HOP`."""

    def __init__(self, name, seconds, power, busy, bright):
        self.name, self.seconds = name, float(seconds)
        self.power, self.busy, self.bright = power, busy, bright


def _samples(path, cancelled=lambda: False):
    import numpy as np
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        raise DraftError("Reading songs needs ffmpeg, and PAD cannot find it.")
    proc = subprocess.Popen([ffmpeg, "-v", "error", "-nostdin", "-i", os.path.abspath(path), "-map", "0:a:0", "-vn",
                             "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"], stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=video._CREATE_FLAGS)
    out = []
    try:
        while True:
            if cancelled():
                raise Cancelled()
            data = proc.stdout.read(1 << 18)
            if not data:
                break
            out.append(data)
    finally:
        if proc.poll() is None and cancelled():
            proc.kill()
        proc.stdout.close()
        proc.wait()
    data = b"".join(out)
    return np.frombuffer(data[:len(data) // 2 * 2], "<i2").astype(np.float32) / 32768.0


def listen(path, name=None, cancelled=lambda: False):
    """The :class:`Sound` of the file *path*, or None when it has none or is silent."""
    import numpy as np
    x = _samples(path, cancelled)
    n = int(len(x) / (RATE * HOP))
    if n < 2 or float(np.abs(x).max()) < 1e-3:
        return None
    return Sound(name or path, len(x) / RATE, *rows_of(x, n))


def rows_of(x, n):
    """The rows ``(power, busy, bright)`` of a :class:`Sound`, *n* numbers each, of the samples *x* (-1 to 1, or int16).
    Past the end of *x* is silence."""
    import numpy as np
    hop, size = int(RATE * HOP), 1024
    window, freq = np.hanning(hop).astype(np.float32), np.fft.rfftfreq(size, 1.0 / RATE)
    edges = np.unique(np.geomspace(2, size // 2 + 1, 17).astype(int))
    scale = 32768.0 if x.dtype == np.int16 else 1.0
    out, last = [], None
    for first in range(0, n, 4000):                             # a whole film at once would need gigabytes
        at = np.round(np.arange(first, min(n, first + 4000)) * RATE * HOP).astype(int)      # a hop is not a whole number
        part = x[at[0]:at[-1] + hop].astype(np.float32) / scale
        part = np.pad(part, (0, at[-1] + hop - at[0] - len(part)))
        frames = part[(at - at[0])[:, None] + np.arange(hop)[None]]
        spec = np.abs(np.fft.rfft(frames * window, size, axis=1))
        bands = np.log1p(100 * np.stack([spec[:, a:b].mean(1) for a, b in zip(edges, edges[1:])], 1))
        before = np.concatenate([bands[:1] if last is None else last, bands[:-1]])
        last = bands[-1:]
        out.append(((frames ** 2).mean(1), np.maximum(bands - before, 0).mean(1),
                    (spec * freq).sum(1) / np.maximum(spec.sum(1), 1e-6)))
    return tuple(np.concatenate(rows) for rows in zip(*out))


def _means(row, a, b):
    import numpy as np
    total = np.concatenate([[0.0], np.cumsum(row, dtype=np.float64)])
    return (total[b] - total[a]) / np.maximum(b - a, 1)


def _traits(sound, starts, long):
    """Loudness (dB), busyness and brightness (log) of the stretch *long* from each of *starts*: rows of three."""
    import numpy as np
    n = len(sound.power)
    a = np.clip(np.round(np.asarray(starts) / HOP).astype(int), 0, n - 1)
    b = np.clip(np.round((np.asarray(starts) + long) / HOP).astype(int), a + 1, n)
    return np.stack([10 * np.log10(np.maximum(_means(sound.power, a, b), 1e-9)), _means(sound.busy, a, b),
                     np.log(np.maximum(_means(sound.bright, a, b), 1.0))], 1)


def _starts(sound, long):
    """``(starts, how clearly something starts there)``: the song's own start, and the best moment in each half
    second."""
    import numpy as np
    last = sound.seconds - long
    if last <= HOP:
        return np.zeros(1), np.ones(1)
    k = int(round(0.3 / HOP))
    db = 10 * np.log10(np.maximum(sound.power, 1e-7))
    total = np.concatenate([np.zeros(1), np.cumsum(db)])
    n = len(db)
    i = np.arange(n)
    after = (total[np.minimum(i + k, n)] - total[i]) / np.maximum(np.minimum(i + k, n) - i, 1)
    before = (total[i] - total[np.maximum(i - k, 0)]) / np.maximum(i - np.maximum(i - k, 0), 1)
    rise = np.clip((after - before) / 12.0, 0, 1) + np.clip(sound.busy / (4 * sound.busy.mean() + 1e-6), 0, 1)
    rise[0] = 2.0
    end = min(n, int(last / HOP) + 1)
    step = int(round(GRID / HOP))
    best = np.array([a + int(np.argmax(rise[a:min(a + step, end)])) for a in range(0, end, step)])
    return best * HOP, rise[best] / 2.0


def propose(slots, songs, cancelled=lambda: False, progress=lambda done: None):
    """``{slot: {"song", "start", "end", "sure", "like", "others"}}`` for the *slots* from the *songs* (both
    :class:`Sound`).  ``others``: more stretches as ``[song, start, end, likeness]``, other songs first."""
    import numpy as np
    if not slots or not songs:
        return {}
    whole = [_traits(s, [0.0], s.seconds)[0] for s in slots]
    middle, spread = np.mean(whole, 0), np.maximum(np.std(whole, 0), (2.0, 0.02, 0.15))
    parts = np.concatenate([_traits(s, np.arange(0, max(s.seconds - 10, 0.1), 5.0), 10.0) for s in songs])
    mine, wide = parts.mean(0), np.maximum(parts.std(0), (2.0, 0.02, 0.15))
    if len(slots) < 4:                                          # too few to say what this game's tunes are like
        middle, spread = mine, wide
    used = [np.zeros(int(s.seconds / HOP) + 2) for s in songs]
    turns = np.zeros(len(songs))
    kept, out = {}, {}

    def tries(i, want, long):
        s = songs[i]
        fit = min(long, s.seconds)
        if i not in kept or kept[i][0] != fit:
            starts, begins = _starts(s, fit)
            kept[i] = (fit, starts, begins, (_traits(s, starts, fit) - mine) / wide)
        _fit, starts, begins, traits = kept[i]
        far = np.sqrt(((traits - want) ** 2 * (1.0, 1.0, 0.5)).sum(1) / 2.5)
        total = np.concatenate([[0.0], np.cumsum(np.minimum(used[i], 3))])
        a = np.minimum((starts / HOP).astype(int), len(used[i]) - 1)
        b = np.clip(((starts + fit) / HOP).astype(int), a + 1, len(used[i]))
        cost = far + W_USED * (total[b] - total[a]) / (b - a) - W_START * begins
        return fit, starts, far, cost + W_TURN * (turns[i] - turns.min()) + (0.5 if s.seconds < long - 1 else 0.0)
    order = sorted(range(len(slots)), key=lambda k: -slots[k].seconds)      # a long tune fits in few songs
    for n, k in enumerate(order):
        if cancelled():
            raise Cancelled()
        slot = slots[k]
        want = np.clip((whole[k] - middle) / spread, -2, 2)
        found = []
        for i in range(len(songs)):
            fit, starts, far, cost = tries(i, want, slot.seconds)
            took = []
            for j in np.argsort(cost):
                if all(abs(starts[j] - t) >= max(5.0, fit / 2) for t in took):
                    took.append(starts[j])
                    found.append((float(cost[j]) + 2.0 * (len(took) - 1), i, float(starts[j]), fit, float(far[j])))
                    if len(took) >= 3:
                        break
        found.sort()
        _cost, i, start, fit, far = found[0]
        used[i][int(start / HOP):int((start + fit) / HOP) + 1] += 1
        turns[i] += 1
        out[slot.name] = {"song": songs[i].name, "start": round(start, 3), "end": round(start + fit, 3),
                          "sure": sure(far), "like": round(-far, 3),
                          "others": [[songs[o[1]].name, round(o[2], 3), round(o[2] + o[3], 3), round(-o[4], 3)]
                                     for o in found[1:OTHERS + 1]]}
        progress((n + 1) / len(order))
    return out


def preview(song, start, end, cancelled=lambda: False):
    """The stretch of *song* as a small WAV to play: its path, or None when *cancelled*."""
    from . import clip_cut
    name = _name("song", FORMAT, _stamp(song), "%.3f" % start, "%.3f" % end)
    path = os.path.join(cache_dir("clips"), name[:2], name + ".wav")
    if os.path.isfile(path):
        _touch(path)
        return path
    os.makedirs(os.path.dirname(path), exist_ok=True)
    part = path[:-4] + ".%d-%d.tmp.wav" % (os.getpid(), threading.get_ident())
    try:
        got = clip_cut._run(["-ss", "%.3f" % start, "-t", "%.3f" % (end - start), "-i", os.path.abspath(song),
                             "-map", "0:a:0", "-vn", "-ac", "2", "-ar", "32000", "-c:a", "pcm_s16le", part], cancelled)
        if got is None:
            return None
        if not got[0]:
            raise DraftError("This song could not be read.")
        os.replace(part, path)
    except clip_cut.CutError as e:
        raise DraftError(str(e)) from e
    finally:
        try:
            os.remove(part)
        except OSError:
            pass
    return path


def make(rows, project, cancelled=lambda: False, progress=lambda done: None):
    """Cut the kept *rows* (``{slot: {"song", "start", "end"}}``) into *project*: ``{slot: new file}``, or None when
    *cancelled*, with what was made removed again.  A song is decoded once for all its parts."""
    import tempfile
    by_song, made, n = {}, {}, 0
    for slot, row in rows.items():
        by_song.setdefault(row["song"], []).append((slot, row))
    try:
        for song, wanted in by_song.items():
            fd, wav = tempfile.mkstemp(prefix="pad-draft-", suffix=".wav")
            os.close(fd)
            try:
                if cancelled() or not song_cut.decode(song, wav, cancelled):
                    raise Cancelled()
                for slot, row in wanted:
                    if cancelled():
                        raise Cancelled()
                    made[slot] = song_cut.save(wav, row["start"], row["end"], project, song)
                    n += 1
                    progress(n / len(rows))
            finally:
                try:
                    os.remove(wav)
                except OSError:
                    pass
    except BaseException as e:
        for path in made.values():
            try:
                os.remove(path)
            except OSError:
                pass
        if isinstance(e, Cancelled):
            return None
        raise
    return made
