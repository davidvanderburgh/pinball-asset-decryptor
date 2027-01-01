"""EQ and mastering for one replacement sound (PAD-1774).

A sound's settings are a small dict (:data:`DEFAULTS` names every key) kept
per sound in the project's ``.staged_changes.json`` under ``"audio_eq"``
(``{rel path -> settings}``, only the keys that differ from the defaults).

:func:`filter_chain` turns the settings into one ffmpeg ``-af`` chain. The
same chain converts the sound for the card (:mod:`core.audio_slots`), makes
the preview copy the Replace Audio tab plays and draws, so what you hear is
what the card gets.

The chain, in order: high-pass, low shelf, two bell bands, high shelf,
low-pass, de-esser, compressor, output gain, and a peak limiter that keeps
any boost from clipping.

:func:`match_stock` measures the stock sound and the replacement (their
tone over the whole clip, how much their level moves, how loud they are)
and returns the settings that bring the replacement close to the stock
sound. It uses numpy, and ffmpeg to decode.
"""

import math
import os
import subprocess

#: Every setting and its "does nothing" value.  Frequencies are in Hz,
#: gains in dB.  ``hp`` / ``lp`` 0 = filter off.  ``comp`` 0-3 = Off /
#: Light / Medium / Heavy.  ``deess`` 0/1.
DEFAULTS = {
    "hp": 0,
    "ls_f": 150, "ls_g": 0.0,
    "b1_f": 400, "b1_g": 0.0, "b1_q": 1.0,
    "b2_f": 2500, "b2_g": 0.0, "b2_q": 1.0,
    "hs_f": 7000, "hs_g": 0.0,
    "lp": 0,
    "deess": 0,
    "comp": 0,
    "gain": 0.0,
}

#: (low, high) each setting is clamped to; ``hp`` / ``lp`` also take 0.
LIMITS = {
    "hp": (20, 1000), "lp": (1000, 20000),
    "ls_f": (30, 600), "ls_g": (-12, 12),
    "b1_f": (40, 16000), "b1_g": (-12, 12), "b1_q": (0.3, 8.0),
    "b2_f": (40, 16000), "b2_g": (-12, 12), "b2_q": (0.3, 8.0),
    "hs_f": (1500, 16000), "hs_g": (-12, 12),
    "deess": (0, 1), "comp": (0, 3), "gain": (-18, 18),
}

_INTS = ("hp", "lp", "ls_f", "b1_f", "b2_f", "hs_f", "deess", "comp")

#: Compressor strengths: (threshold dB, ratio, attack ms, release ms,
#: make-up dB).
_COMP = {
    1: (-18.0, 2.0, 20, 250, 3.0),
    2: (-24.0, 3.0, 10, 200, 6.0),
    3: (-30.0, 6.0, 5, 150, 9.0),
}

#: The de-esser: everything above ``f`` Hz is turned down while it is loud
#: (threshold dB, ratio, attack ms, release ms), and the rest is left alone.
#: ``cut`` is about how much a plain S sound loses, dB (the EQ window draws
#: it).  ffmpeg's own ``deesser`` is no use here: it does nothing at its
#: default settings, and what it does at the others reaches down to 1 kHz.
_DEESS = {"f": 4500, "thr": -30.0, "ratio": 3.0, "att": 2, "rel": 60,
          "cut": 8.0}

#: The limiter's ceiling, dBFS.
CEILING_DB = -0.5

#: Ready-made settings the EQ window offers, in its order.
PRESETS = [
    ("Small cabinet speakers",
     {"hp": 100, "ls_g": -3, "b2_f": 2500, "b2_g": 2, "comp": 1}),
    ("Clear callouts",
     {"hp": 120, "b1_f": 300, "b1_g": -2, "b2_f": 3000, "b2_g": 3,
      "deess": 1, "comp": 2}),
    ("Less boom",
     {"hp": 60, "ls_f": 200, "ls_g": -6}),
    ("Less harsh",
     {"b2_f": 3500, "b2_g": -4, "hs_g": -3, "deess": 1}),
    ("Radio or phone voice",
     {"hp": 300, "lp": 3400, "b1_f": 1500, "b1_g": 4, "comp": 3}),
    ("Music under callouts",
     {"hp": 40, "b2_f": 2500, "b2_g": -3, "comp": 1}),
]


def normalize(eq):
    """*eq* with every key of :data:`DEFAULTS`, each a number clamped to
    :data:`LIMITS` (unknown keys dropped, bad values back to the default)."""
    out = dict(DEFAULTS)
    for k, v in (eq or {}).items():
        if k not in DEFAULTS:
            continue
        try:
            v = float(v)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(v):
            continue
        lo, hi = LIMITS[k]
        if k in ("hp", "lp") and v <= 0:
            v = 0
        else:
            v = min(hi, max(lo, v))
        if k in _INTS:
            v = int(round(v))
        else:
            v = round(v, 2)
        out[k] = v
    return out


def compact(eq):
    """Only the settings of *eq* that differ from :data:`DEFAULTS` (what the
    project file keeps); ``{}`` when the EQ does nothing."""
    n = normalize(eq)
    if not is_active(n):
        return {}
    return {k: v for k, v in n.items() if v != DEFAULTS[k]}


def is_active(eq):
    """Whether *eq* changes the sound at all."""
    n = normalize(eq) if eq else DEFAULTS
    return bool(n["hp"] or n["lp"] or n["ls_g"] or n["b1_g"] or n["b2_g"]
                or n["hs_g"] or n["deess"] or n["comp"] or n["gain"])


def filter_chain(eq):
    """The ffmpeg ``-af`` chain for *eq*, or ``""`` when it does nothing."""
    if not eq or not is_active(eq):
        return ""
    n = normalize(eq)
    parts = []
    if n["hp"]:
        parts.append("highpass=f=%d:poles=2" % n["hp"])
    if n["ls_g"]:
        parts.append("lowshelf=f=%d:t=q:w=0.707:g=%g" % (n["ls_f"], n["ls_g"]))
    for b in ("b1", "b2"):
        if n[b + "_g"]:
            parts.append("equalizer=f=%d:t=q:w=%g:g=%g"
                         % (n[b + "_f"], n[b + "_q"], n[b + "_g"]))
    if n["hs_g"]:
        parts.append("highshelf=f=%d:t=q:w=0.707:g=%g"
                     % (n["hs_f"], n["hs_g"]))
    if n["lp"]:
        parts.append("lowpass=f=%d:poles=2" % n["lp"])
    if n["deess"]:
        parts.append(_deess_chain())
    if n["comp"]:
        thr, ratio, att, rel, mk = _COMP[n["comp"]]
        parts.append("acompressor=threshold=%.6f:ratio=%g:attack=%d:"
                     "release=%d:makeup=%.4f"
                     % (10 ** (thr / 20), ratio, att, rel, 10 ** (mk / 20)))
    if n["gain"]:
        parts.append("volume=%gdB" % n["gain"])
    # the limiter: no boost above ever clips (level=0: it must not
    # normalise the sound up to the ceiling on its own)
    parts.append("alimiter=limit=%.4f:level=0:latency=1:attack=5:release=50"
                 % (10 ** (CEILING_DB / 20)))
    return ",".join(parts)


def _deess_chain():
    d = _DEESS
    # the crossover turns to noise when a file's own rate is under twice its
    # frequency, so every file goes through at 44.1 kHz.  amix halves what it
    # adds up (its "normalize=0" is newer than some ffmpegs the app meets).
    return ("aresample=%d,"
            "acrossover=split=%d:order=4th[deslo][deshi];"
            "[deshi]acompressor=threshold=%.6f:ratio=%g:attack=%d:release=%d"
            "[dessoft];[deslo][dessoft]amix=inputs=2,volume=2"
            % (_RATE, d["f"], 10 ** (d["thr"] / 20), d["ratio"], d["att"],
               d["rel"]))


def drawing():
    """What the EQ window's curve (``webui/static/js/core/eqcurve.js``) needs
    besides the settings, so the page keeps no copy of these numbers."""
    return {"limits": {k: list(v) for k, v in LIMITS.items()},
            "ints": list(_INTS),
            "comp": {str(k): {"thr": v[0], "ratio": v[1], "makeup": v[4]}
                     for k, v in _COMP.items()},
            "deess": {"f": _DEESS["f"], "cut": _DEESS["cut"]},
            "rate": _RATE, "centres": list(_CENTRES)}


def describe(eq):
    """*eq* in a few words for the list and the build log, e.g.
    ``"high-pass 100 Hz, low shelf -3 dB, light compressor"``; ``""`` when
    it does nothing."""
    if not eq or not is_active(eq):
        return ""
    n = normalize(eq)
    out = []
    if n["hp"]:
        out.append("high-pass %d Hz" % n["hp"])
    if n["ls_g"]:
        out.append("low shelf %+g dB" % n["ls_g"])
    for b in ("b1", "b2"):
        if n[b + "_g"]:
            out.append("%+g dB at %s" % (n[b + "_g"], _hz(n[b + "_f"])))
    if n["hs_g"]:
        out.append("high shelf %+g dB" % n["hs_g"])
    if n["lp"]:
        out.append("low-pass %s" % _hz(n["lp"]))
    if n["deess"]:
        out.append("de-esser")
    if n["comp"]:
        out.append("%s compressor" % ("light", "medium", "heavy")[n["comp"] - 1])
    if n["gain"]:
        out.append("gain %+g dB" % n["gain"])
    return ", ".join(out)


def _hz(f):
    return ("%g kHz" % round(f / 1000.0, 1)) if f >= 1000 else ("%d Hz" % f)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def render_wav(src, dst, eq, timeout=300):
    """Write *src* through *eq*'s chain to the 16-bit WAV *dst* (same
    channels, and the same rate unless the de-esser is on).  Returns True on
    success.  Needs ffmpeg."""
    from .audio import find_ffmpeg, _CREATE_FLAGS
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False
    cmd = [ffmpeg, "-v", "error", "-y", "-i", src, "-vn"]
    chain = filter_chain(eq)
    if chain:
        cmd += ["-af", chain]
    cmd += ["-acodec", "pcm_s16le", dst]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=timeout,
                           creationflags=_CREATE_FLAGS)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and os.path.isfile(dst)


# ---------------------------------------------------------------------------
# Matching a replacement to the stock sound
# ---------------------------------------------------------------------------

#: The rate both sounds are measured at.
_RATE = 44100
#: Longest stretch of either sound that is measured, seconds.
_MAX_S = 180
#: Third-octave band centres measured, 31.5 Hz to 16 kHz.
_CENTRES = [1000.0 * 2 ** (k / 3.0) for k in range(-15, 13)]

#: Frequencies the two bell bands may settle on when matching.
_B1_FS = (100, 150, 200, 300, 400, 600, 800, 1000, 1250)
_HP_FS = (50, 80, 120, 180)
_B2_FS = (1600, 2000, 2500, 3150, 4000, 5000, 6300)


def decode_mono(path, eq=None, rate=_RATE, max_s=_MAX_S):
    """*path* as mono float samples at *rate* (numpy array), through *eq*'s
    chain when given; ``None`` when ffmpeg is missing or cannot read it."""
    import numpy as np
    from .audio import find_ffmpeg, _CREATE_FLAGS
    ffmpeg = find_ffmpeg()
    if not ffmpeg or not path or not os.path.isfile(path):
        return None
    cmd = [ffmpeg, "-v", "error", "-i", path, "-t", str(max_s), "-vn"]
    chain = filter_chain(eq) if eq else ""
    if chain:
        cmd += ["-af", chain]
    cmd += ["-ac", "1", "-ar", str(rate), "-f", "f32le", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=300,
                           creationflags=_CREATE_FLAGS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return np.frombuffer(r.stdout, dtype="<f4").astype(np.float64)


def _frames(x, n=8192, hop=4096):
    import numpy as np
    if len(x) < n:
        x = np.concatenate([x, np.zeros(n - len(x))])
    count = 1 + (len(x) - n) // hop
    idx = np.arange(n)[None, :] + hop * np.arange(count)[:, None]
    return x[idx]


def _active_mask(frames):
    """Frames that are part of the sound rather than silence: within 40 dB
    of the loudest frame and above -70 dBFS."""
    import numpy as np
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-20)
    db = 20 * np.log10(rms)
    return (db > db.max() - 40) & (db > -70), db


def measure(x, rate=_RATE):
    """What :func:`match_stock` compares, for the mono samples *x*: a dict of
    ``bands`` (dB per :data:`_CENTRES` band, over the active part),
    ``level`` (active RMS, dBFS) and ``spread`` (how far the level moves:
    the 90th minus the 10th percentile of the frame levels, dB).  ``None``
    for silence."""
    import numpy as np
    if x is None or len(x) < 256 or not np.any(np.abs(x) > 1e-5):
        return None
    fr = _frames(x)
    mask, db = _active_mask(fr)
    if not mask.any():
        return None
    act = fr[mask]
    win = np.hanning(fr.shape[1])
    spec = np.mean(np.abs(np.fft.rfft(act * win, axis=1)) ** 2, axis=0)
    freqs = np.fft.rfftfreq(fr.shape[1], 1.0 / rate)
    bands = []
    for c in _CENTRES:
        lo, hi = c / 2 ** (1 / 6.0), c * 2 ** (1 / 6.0)
        sel = (freqs >= lo) & (freqs < hi)
        p = spec[sel].mean() if sel.any() else 0.0
        bands.append(10 * np.log10(p + 1e-20))
    level = 10 * np.log10(np.mean(act ** 2) + 1e-20)
    adb = db[mask]
    spread = float(np.percentile(adb, 90) - np.percentile(adb, 10))
    return {"bands": np.array(bands), "level": float(level),
            "spread": spread}


def tone(path):
    """*path*'s tone: dB per :data:`_CENTRES` band as plain floats, or
    ``None`` when it is silent or cannot be read."""
    m = measure(decode_mono(path))
    return None if m is None else [round(float(b), 2) for b in m["bands"]]


def _biquad(kind, f, g, q, fs=_RATE):
    """RBJ cookbook coefficients (the formulas ffmpeg's biquad filters use)
    as ``(b, a)``."""
    w0 = 2 * math.pi * min(f, fs * 0.49) / fs
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2 * q)
    A = 10 ** (g / 40.0)
    if kind == "peak":
        b = (1 + alpha * A, -2 * cw, 1 - alpha * A)
        a = (1 + alpha / A, -2 * cw, 1 - alpha / A)
    elif kind == "lowshelf":
        sa = 2 * math.sqrt(A) * alpha
        b = (A * ((A + 1) - (A - 1) * cw + sa), 2 * A * ((A - 1) - (A + 1) * cw),
             A * ((A + 1) - (A - 1) * cw - sa))
        a = ((A + 1) + (A - 1) * cw + sa, -2 * ((A - 1) + (A + 1) * cw),
             (A + 1) + (A - 1) * cw - sa)
    elif kind == "highshelf":
        sa = 2 * math.sqrt(A) * alpha
        b = (A * ((A + 1) + (A - 1) * cw + sa), -2 * A * ((A - 1) + (A + 1) * cw),
             A * ((A + 1) + (A - 1) * cw - sa))
        a = ((A + 1) - (A - 1) * cw + sa, 2 * ((A - 1) - (A + 1) * cw),
             (A + 1) - (A - 1) * cw - sa)
    elif kind == "highpass":
        b = ((1 + cw) / 2, -(1 + cw), (1 + cw) / 2)
        a = (1 + alpha, -2 * cw, 1 - alpha)
    else:                                               # lowpass
        b = ((1 - cw) / 2, 1 - cw, (1 - cw) / 2)
        a = (1 + alpha, -2 * cw, 1 - alpha)
    return b, a


def _resp_db(kind, f, g, q, freqs, fs=_RATE):
    import numpy as np
    b, a = _biquad(kind, f, g, q, fs)
    z = np.exp(-1j * 2 * np.pi * np.asarray(freqs) / fs)
    h = ((b[0] + b[1] * z + b[2] * z * z) / (a[0] + a[1] * z + a[2] * z * z))
    return 20 * np.log10(np.abs(h) + 1e-20)


def response_db(eq, freqs=None):
    """The tone change *eq*'s filters make at *freqs* (default the
    :data:`_CENTRES` bands), dB; compressor, gain and limiter left out."""
    import numpy as np
    freqs = np.asarray(_CENTRES if freqs is None else freqs, dtype=float)
    n = normalize(eq)
    r = np.zeros(len(freqs))
    if n["hp"]:
        r += _resp_db("highpass", n["hp"], 0, 0.707, freqs)
    if n["ls_g"]:
        r += _resp_db("lowshelf", n["ls_f"], n["ls_g"], 0.707, freqs)
    for bnd in ("b1", "b2"):
        if n[bnd + "_g"]:
            r += _resp_db("peak", n[bnd + "_f"], n[bnd + "_g"],
                          n[bnd + "_q"], freqs)
    if n["hs_g"]:
        r += _resp_db("highshelf", n["hs_f"], n["hs_g"], 0.707, freqs)
    if n["lp"]:
        r += _resp_db("lowpass", n["lp"], 0, 0.707, freqs)
    return r


def _round_half(v):
    return round(v * 2) / 2.0


def match_settings(stock, rep):
    """The settings that bring a replacement measured as *rep* close to a
    stock sound measured as *stock* (both from :func:`measure`), leaving
    ``gain`` at 0 (:func:`match_stock` sets it from the processed sound)."""
    import numpy as np
    c = np.array(_CENTRES)
    S, R = stock["bands"], rep["bands"]
    ref = (c >= 200) & (c <= 4000)
    R = R + (S[ref].mean() - R[ref].mean())
    smax = S[(c >= 100) & (c <= 8000)].max()
    eq = dict(DEFAULTS)

    # the stock sound's own bandwidth: where it is 6 dB down from its
    # middle and the replacement still has plenty, a high-pass / low-pass
    # takes the rest away
    mid = float(np.median(S[ref]))
    live = np.where(S >= mid - 6)[0]
    if live.size:
        lo_i, hi_i = int(live[0]), int(live[-1])
        if c[lo_i] >= 40 and lo_i and (R[:lo_i] - S[:lo_i]).mean() > 6:
            eq["hp"] = int(round(c[lo_i] / 10.0) * 10)
        if c[hi_i] <= 14000 and hi_i < len(c) - 1 and                 (R[hi_i + 1:] - S[hi_i + 1:]).mean() > 6:
            eq["lp"] = int(round(c[hi_i] / 100.0) * 100)
    eq = normalize(eq)

    # the tone in between: a least-squares fit of the shelves and bells,
    # each bell at whichever of its frequencies fits best
    # A high-pass is also tried wherever the replacement has more low end
    # than the stock sound: one filter taking a boom away beats a shelf and
    # a bell pulling against each other.
    top = eq["lp"] or 16000
    use = (c >= 30) & (c <= min(top, 14000)) & (S > smax - 50)
    if use.sum() < 4:
        return eq
    # no band moves more than 12 dB, so a spike past that (a pure tone in
    # one file) must not pull every filter towards it
    want = np.clip(S - R, -12.0, 12.0)
    # low end far past what a shelf can take (a boom the stock sound does
    # not have) gets a high-pass a little above it
    loud = np.where((c < 200) & (R - S > 12))[0]
    if not eq["hp"] and loud.size:
        f = c[loud[-1]] * 1.6
        eq["hp"] = next((h for h in _HP_FS if h >= f), _HP_FS[-1])
    hps = [eq["hp"]]
    if not eq["hp"]:
        hps += [f for f in _HP_FS if (R[c < f] - S[c < f]).mean() > 3]
    best = None
    for hp in hps:
        # a bell stays an octave clear of the high-pass, for the same reason
        for f1 in [f for f in _B1_FS if f >= 2 * hp] or _B1_FS[-1:]:
            for f2 in _B2_FS:
                trial = _fit_tone(dict(eq, hp=hp, b1_f=f1, b2_f=f2), want,
                                  use)
                score = trial[1] + (0.3 if hp != eq["hp"] else 0.0)
                if best is None or score < best[1]:
                    best = (trial[0], score)
    eq = best[0]

    # dynamics: a replacement whose level swings much more than the stock
    # sound's gets compressed
    more = rep["spread"] - stock["spread"]
    eq["comp"] = 3 if more >= 9 else 2 if more >= 5 else 1 if more >= 2.5 else 0
    return normalize(eq)


def _fit_tone(eq, target, use):
    """Shelf and bell gains on top of *eq* that best make *target* (dB per
    band) over the bands *use*: ``(settings, rms error dB)``."""
    import numpy as np
    keys = ("ls_g", "b1_g", "b2_g", "hs_g")
    g = np.zeros(len(keys))
    ones = np.ones(len(target))
    for _ in range(5):
        cur = dict(eq, **{k: float(v) for k, v in zip(keys, g)})
        base = response_db(cur)
        cols = []
        for i, k in enumerate(keys):
            step = dict(cur)
            step[k] = float(g[i]) + 1.0
            cols.append(response_db(step) - base)
        J = np.column_stack(cols + [ones])[use]
        resid = (target - base)[use]
        # a little ridge keeps bands with nothing to say near 0
        A = J.T @ J + np.diag([0.5] * len(keys) + [0.0])
        delta = np.linalg.solve(A, J.T @ resid)[:len(keys)]
        g = np.clip(g + delta, -12, 12)
        if eq.get("hp"):
            # boosting the bass under a high-pass brings back what it cut
            g[0] = min(g[0], 0.0)
    out = dict(eq)
    for k, v in zip(keys, g):
        v = _round_half(float(v))
        out[k] = 0.0 if abs(v) < 1.0 else v
    out = normalize(out)
    err = (target - response_db(out))[use]
    err = err - err.mean()
    return out, float(np.sqrt(np.mean(err ** 2)))


def match_stock(stock_path, rep_path):
    """Settings that make *rep_path* sound like *stock_path*: its tone, how
    even its level is, and its loudness.  ``(settings, None)``, or
    ``(None, why)`` when it cannot (no ffmpeg, a file it cannot read, or a
    silent sound)."""
    from .audio import find_ffmpeg
    if not find_ffmpeg():
        return None, "needs ffmpeg"
    s = measure(decode_mono(stock_path))
    if s is None:
        return None, "the stock sound is silent or could not be read"
    r = measure(decode_mono(rep_path))
    if r is None:
        return None, "the replacement is silent or could not be read"
    eq = match_settings(s, r)
    done = measure(decode_mono(rep_path, eq))
    if done is not None:
        eq["gain"] = _round_half(s["level"] - done["level"])
    eq = normalize(eq)
    # the limiter can hold peaks down a little; one more pass trims the gain
    after = measure(decode_mono(rep_path, eq))
    if after is not None and eq["gain"]:
        eq["gain"] = _round_half(eq["gain"] + (s["level"] - after["level"]))
        eq = normalize(eq)
    return eq, None
