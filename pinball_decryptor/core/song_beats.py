"""PAD-2728 Where the beats of a song are, for the handles of "Use part of a song" to land on.

``video_mode.sound.find_beat`` gives one tempo and where it starts, from the first minute.  That is right for a loop made
on a computer; over a whole song played by people it is off the beat after a while.  Here the tempo is followed along the
song and each beat is put on the hit nearest to it.

The song is read in pieces, so an hour of music needs no more memory than its onsets do.
"""

import wave

import numpy as np

FPS = 100                       # looks a second
SLOWEST, FASTEST = 60.0, 200.0  # beats a minute
SHORTEST = 4.0                  # seconds: less has no beat to speak of
SURE = 0.16                     # how alike the onsets one beat apart must be, 0 to 1
_BLOCK = 1 << 17                # frames read at a time
_WINDOW = 12.0                  # seconds of song a tempo is read from
_TIGHT = 120.0                  # how much a beat off the tempo costs


class _Stop(Exception):
    pass


def _check(cancelled):
    if cancelled():
        raise _Stop()


def _mono(data, channels):
    a = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
    return a.reshape(-1, channels).mean(axis=1) if channels > 1 else a


def _bands(w, cancelled):
    """The song's loudness in bands of pitch, FPS times a second: ``(frames x bands, frames a second)``."""
    rate, channels = w.getframerate(), w.getnchannels()
    q = max(1, rate // 16000)                       # the top octave says nothing more about the beat
    r = rate / float(q)
    hop = max(1, int(round(r / FPS)))
    win = 1 << int(np.ceil(np.log2(0.04 * r)))
    shape = np.hanning(win).astype(np.float32)
    edges = np.unique(np.round(np.geomspace(40, min(8000.0, r / 2.2), 29) * win / r).astype(int))
    edges = edges[edges >= 1]
    out, left = [], np.zeros(win // 2, np.float32)  # half a window of silence, so look i is centred on i * hop
    w.rewind()
    while True:
        _check(cancelled)
        data = w.readframes(_BLOCK * q)
        a = _mono(data, channels)
        if q > 1:
            a = a[:len(a) // q * q].reshape(-1, q).mean(axis=1)
        a = np.concatenate([left, a])
        n = (len(a) - win) // hop + 1
        if n > 0:
            looks = np.lib.stride_tricks.sliding_window_view(a, win)[:n * hop:hop]
            power = np.abs(np.fft.rfft(looks * shape, axis=1)) ** 2
            out.append(np.sqrt(np.add.reduceat(power[:, :edges[-1]], edges[:-1], axis=1)).astype(np.float32) / win)
            left = a[n * hop:]
        else:
            left = a
        if len(data) < _BLOCK * q * 2 * channels:
            break
    return (np.concatenate(out) if out else np.zeros((0, len(edges) - 1), np.float32)), r / hop


def _running(a, n):
    """The mean of *a* over the *n* values around each."""
    n = max(1, min(int(n), len(a))) | 1
    total = np.cumsum(np.concatenate([[0.0], a]))
    i = np.arange(len(a))
    lo, hi = np.maximum(0, i - n // 2), np.minimum(len(a), i + n // 2 + 1)
    return (total[hi] - total[lo]) / (hi - lo)


def _onsets(bands, fps):
    """How much starts to sound at each look, or None for a song that is silent or never changes."""
    ref = float(np.percentile(bands, 99)) if bands.size else 0.0
    if ref < 1e-5:
        return None
    level = np.log1p(100.0 * bands / ref)
    flux = np.maximum(0.0, np.diff(level, axis=0, prepend=level[:1])).mean(axis=1)
    on = np.maximum(0.0, flux - _running(flux, fps))
    if float(np.percentile(on, 98)) < 0.03:
        return None
    return on / np.sqrt(_running(on ** 2, 8 * fps) + (0.1 * on.std()) ** 2)


def _tempos(on, fps):
    """The tempo along the song: ``(window centres in looks, looks a beat, how sure)``."""
    size = min(len(on), int(_WINDOW * fps))
    step = max(1, size // 3)
    starts = list(range(0, len(on) - size + 1, step))
    bpm = np.geomspace(SLOWEST, FASTEST, 140)
    lags = 60.0 * fps / bpm
    liked = np.exp(-0.5 * (np.log2(bpm / 120.0) / 1.2) ** 2)    # a tempo and its double fit alike: the one nearer 120
    fits = []
    for s in starts:
        x = _running(on[s:s + size], 3)
        x = x - x.mean()
        f = np.fft.rfft(x, 2 * size)
        ac = np.fft.irfft(f * np.conj(f))[:size]
        ac = ac / max(ac[0], 1e-9) * size / np.maximum(size - np.arange(size), size // 4)
        ks = [k for k in (1, 2, 3, 4) if lags[0] * k < size - 1] or [1]
        fits.append(sum(np.interp(lags * k, np.arange(size), ac) for k in ks) / len(ks))
    fits = np.array(fits)
    # the way through the windows that fits best without jumping about
    far = np.abs(np.log2(bpm[:, None] / bpm[None, :]))
    cost = np.minimum(far * 1.2, 0.35)
    best, back = fits[0] * liked, []
    for row in fits[1:]:
        reach = best[None, :] - cost
        back.append(reach.argmax(axis=1))
        best = reach.max(axis=1) + row * liked
    path = [int(best.argmax())]
    for b in reversed(back):
        path.append(int(b[path[-1]]))
    path.reverse()
    return np.array(starts) + size / 2.0, lags[path], fits[np.arange(len(path)), path]


def _follow(on, period, cancelled):
    """The looks the beats fall on: a way through the onsets that keeps to *period* (looks a beat, at each look)."""
    on = np.convolve(on, np.hanning(7) / np.hanning(7).sum(), "same")
    n = len(on)
    score, prev = np.zeros(n), np.full(n, -1)
    costs = {}
    for i in range(n):
        if not i % 20000:
            _check(cancelled)
        p = int(period[i] * 4)
        if p not in costs:
            ago = np.arange(int(p / 4 * 1.8), int(p / 4 * 0.55), -1)
            costs[p] = ago, -_TIGHT * np.log(ago * 4.0 / p) ** 2
        ago, cost = costs[p]
        lo = i - ago[0]
        skip = max(0, -lo)
        if skip < len(ago):
            reach = score[lo + skip:i - ago[-1] + 1] + cost[skip:]
            k = int(reach.argmax())
            if reach[k] > 0:
                score[i], prev[i] = reach[k], i - ago[skip + k]
        score[i] += on[i]
    last = n - 1 - int(np.argmax(score[::-1][:max(1, int(period[-1]))]))
    got = []
    while last >= 0:
        got.append(last)
        last = prev[last]
    return np.array(got[::-1])


def _on_the_hit(w, t):
    """*t* (seconds) moved to where the sound next to it starts, when one does."""
    rate, cell = w.getframerate(), max(1, w.getframerate() // 500)
    first = max(0, int((t - 0.06) * rate))
    w.setpos(min(first, w.getnframes()))
    a = _mono(w.readframes(int(0.12 * rate)), w.getnchannels())
    a = np.abs(np.diff(a, prepend=a[:1]))
    n = len(a) // cell
    if n < 20:
        return t
    e = a[:n * cell].reshape(n, cell).mean(axis=1)
    e = np.convolve(np.pad(e, 1, "edge"), (0.25, 0.5, 0.25), "valid")
    rise = e[4:] - e[:-4]
    at = (first + (np.arange(len(rise)) + 2.5) * cell) / rate
    k = int((rise * np.exp(-0.5 * ((at - t) / 0.03) ** 2)).argmax())
    return float(at[k]) if rise[k] > 0.35 * e.max() else t


def beats(path, cancelled=lambda: False):
    """The beats of the 16-bit WAV *path*, in seconds from its start: a list, empty when it has no steady beat or when
    *cancelled* said to stop."""
    try:
        with wave.open(path, "rb") as w:
            if w.getsampwidth() != 2 or w.getnframes() < SHORTEST * w.getframerate():
                return []
            total = w.getnframes() / float(w.getframerate())
            bands, fps = _bands(w, cancelled)
            on = _onsets(bands, fps)
            if on is None:
                return []
            loud = bands.sum(axis=1)
            at, period, sure = _tempos(on, fps)
            if np.percentile(sure, 75) < SURE:
                return []
            looks = np.arange(len(on))
            got = _follow(on, np.interp(looks, at, period), cancelled)
            # no beats in a quiet start or end, nor in a stretch of the song that has none
            heard = np.flatnonzero(loud > 0.02 * np.percentile(loud, 95))
            steady = np.interp(got, at, sure) >= SURE / 2
            got = got[steady & (got >= heard[0] - 5) & (got <= heard[-1] + 5)]
            out = []
            for i, g in enumerate(got):
                if not i % 200:
                    _check(cancelled)
                t = round(min(total, max(0.0, _on_the_hit(w, g / fps))), 3)
                if not out or t > out[-1] + 0.1:
                    out.append(t)
            return out if len(out) >= 4 else []
    except _Stop:
        return []
