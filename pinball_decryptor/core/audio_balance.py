"""Audio balancing for the Replace Audio tab (PAD-1916): how loud each replacement will play,
what is wrong with it, and the loudness offsets that make a set of files play equally loud.

How loud a replacement plays is the build's rule, not the file's own level: a Stern build
matches each replacement's loudness (ITU-R BS.1770, LUFS) to the stock sound it stands in for
(a music mode's file or a file in turn: the stock sound of the slot it plays for), then adds
the user's offset (the project-wide "Replacement loudness" dB plus the clip's own, together
clamped to +/-12). So the in-game loudness is "stock loudness + offset", and two files play
equally loud when those two sums are equal. See ``plugins/stern/engine.py`` ``_fit_level``.

What this module adds on top of that rule: the files' measurements (ffmpeg's ``ebur128`` and
``astats``: the same BS.1770 meter, fast on long songs and any format ffmpeg reads), the
estimate per file, the notes the report prints, the automatic pick of the file to balance to,
and the offsets the balancing sets. Everything but :func:`measure` is pure.
"""

import math
import os
import re
import statistics
import subprocess
import threading

#: the build's numbers (plugins/stern/engine.py): its offsets' clamp, the automatic match's
#: largest raise (_MATCH_MAX_GAIN 20x), the peak ceiling (_MATCH_CEILING 0.97), the quietest
#: stock peak it still matches to (_MATCH_MIN_ORIG_PEAK 2%) and how far its limiter's make-up
#: goes (_MATCH_LIMIT_MAKEUP_DB)
OFFSET_MAX = 12
AUTO_MAX_DB = 20.0 * math.log10(20.0)
CEILING_DB = 20.0 * math.log10(0.97)
MIN_STOCK_PEAK_DB = 20.0 * math.log10(0.02)
MAKEUP_DB = 6.0

#: how the build levels a replacement (the Advanced "Replacement loudness" row): match the stock
#: sound, normalize to full scale, or keep the file's own level (every maker but Spike 2 and Spike 3,
#: whose encoder has no such mode)
MATCH, FULL, OWN = "match", "full", "own"
#: PAD-2486: saved with the setting since "full" normalizes on every maker (:func:`level_how`)
HOW_VERSION = 2
#: the app's mirror of OWN for its builds, beside PAD_STERN_MATCH_LOUDNESS=0 (FULL and OWN alike).
#: Not a PAD_STERN_ name: a Stern card's build caches are keyed on those, and it never reads this
OWN_ENV = "PAD_AUDIO_OWN_LEVEL"

#: a file quieter than this (LUFS) is called very quiet; peaks pushed more than SQUASH_DB past the
#: ceiling are called squashed; a file this far (dB) from the others is called out of balance
QUIET_LUFS = -35.0
SQUASH_DB = 2.0
APART_DB = 3.0
#: files this close (dB) to the game's level count as equally close when picking the ideal one
TIE_DB = 0.5

_cache = {}
_cache_lock = threading.Lock()
_I_RE = re.compile(r"^\s*I:\s*(-?[\d.]+|-?inf)\s*LUFS", re.M)
_PEAK_RE = re.compile(r"^\s*Peak:\s*(-?[\d.]+|-?inf)\s*dBFS", re.M)
_ASTATS_PEAK_RE = re.compile(r"Peak level dB:\s*(-?[\d.]+|-?inf)")
_ASTATS_LAST_RE = re.compile(r"Parsed_astats_(\d+) @[^\]]*\]\s*Peak level dB:\s*(-?[\d.]+|-?inf)")
_ASTATS_COUNT_RE = re.compile(r"Peak count:\s*([\d.]+)")
_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")
_STREAM_RE = re.compile(r"Audio:[^,]*,\s*(\d+)\s*Hz,\s*([^,]+),")
#: ebur128's blocks are 400 ms: a shorter sound is padded to one, its loudness put back after
_BLOCK_S = 0.4


def normalize_offered(mfr):
    """Whether *mfr*'s Replacement loudness has "Normalize each replacement to full scale": every
    maker PAD levels replacements for."""
    return bool(getattr(mfr.capabilities, "audio_level_offset", False))


def level_how(adv, own=True):
    """PAD-2486: how the saved Advanced Audio Options *adv* level a replacement: MATCH, FULL or OWN.
    *own* False for Spike 2 and Spike 3, which cannot keep a file's own level and normalize instead.
    A "full" saved before HOW_VERSION meant "keep each replacement's own level" on the makers that
    now normalize too, so it still does until the setting is saved again."""
    adv = adv or {}
    how = adv.get("loudness")
    if how not in (FULL, OWN):
        return MATCH
    if how == FULL:
        try:
            legacy = int(adv.get("loudness_v") or 0) < HOW_VERSION
        except (TypeError, ValueError):
            legacy = True
        if legacy:
            how = OWN
    return how if own else FULL


def how_from_env():
    """The same rule as the app mirrors it into the environment for its builds."""
    if os.environ.get("PAD_STERN_MATCH_LOUDNESS") != "0":
        return MATCH
    return OWN if os.environ.get(OWN_ENV) == "1" else FULL


def _num(s):
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def parse_ffmpeg(text):
    """A measurement from ffmpeg's stderr (:func:`measure`'s command): ``{"lufs", "peak",
    "clips", "dur", "rate", "ch"}`` (``lufs`` / ``peak`` None for silence)."""
    out = {"lufs": None, "peak": None, "clips": 0, "dur": 0.0, "rate": 0, "ch": 0}
    m = _DUR_RE.search(text)
    if m:
        out["dur"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = _STREAM_RE.search(text)
    if m:
        out["rate"] = int(m.group(1))
        lay = m.group(2).strip()
        n = re.match(r"(\d+)\.(\d+)", lay)          # "5.1(side)"
        out["ch"] = 1 if lay == "mono" else 2 if lay == "stereo" else (
            int(n.group(1)) + int(n.group(2)) if n else
            int(lay.split()[0]) if lay.split()[0].isdigit() else 2)
    m = _I_RE.findall(text)
    lufs = _num(m[-1]) if m else None
    out["lufs"] = lufs if lufs is not None and lufs > -69.9 else None
    ap = _ASTATS_PEAK_RE.findall(text)
    by = {int(n): v for n, v in _ASTATS_LAST_RE.findall(text)}
    if len(by) > 1:         # measured through filters: the peak after them, not the file's own
        ap = [by[max(by)]]
    out["peak"] = _num(ap[-1]) if ap else None
    if out["peak"] is None:
        m = _PEAK_RE.findall(text)
        out["peak"] = _num(m[-1]) if m else None
    cnt = _ASTATS_COUNT_RE.findall(text)
    # a peak at full scale reached over and over is a clipped file (a clean master touches its
    # peak a handful of times at most)
    if out["peak"] is not None and out["peak"] >= -0.1 and cnt:
        n = int(float(cnt[-1]))
        out["clips"] = n if n >= 8 else 0
    return out


def measure(path, chain="", ffmpeg=None):
    """How loud *path* is, through the EQ filter chain *chain* (what the card gets): a
    :func:`parse_ffmpeg` dict, or None when the file is missing or ffmpeg cannot read it.
    Mono is measured as both speakers playing it (``dualmono``), so mono and stereo slots
    compare as the machine plays them. Cached by path, size, time and chain."""
    if not path or not os.path.isfile(path):
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    key = (os.path.normcase(os.path.abspath(path)), st.st_size, st.st_mtime_ns, chain or "")
    with _cache_lock:
        if key in _cache:
            return dict(_cache[key])
    from .audio import find_ffmpeg, _CREATE_FLAGS
    ffmpeg = ffmpeg or find_ffmpeg()
    if not ffmpeg:
        return None

    def _run(pad):
        af = "astats=measure_perchannel=none:measure_overall=Peak_level+Peak_count"
        if chain:
            af += "," + chain + ",astats=measure_perchannel=none:measure_overall=Peak_level"
        if pad:
            af += ",apad=whole_dur=%.3f" % _BLOCK_S
        af += ",ebur128=peak=sample:dualmono=true:framelog=verbose"
        cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", path, "-vn", "-af", af, "-f", "null", "-"]
        try:
            r = subprocess.run(cmd, capture_output=True, timeout=600, creationflags=_CREATE_FLAGS)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if r.returncode != 0:
            return None
        return parse_ffmpeg(r.stderr.decode("utf-8", "replace"))

    got = _run(False)
    if got is None:
        return None
    if got["lufs"] is None and 0 < got["dur"] < _BLOCK_S and got["peak"] is not None:
        # a short callout: one padded block, its loudness over its own length (the build
        # measures a sound shorter than a block as one block of itself)
        short = _run(True)
        if short and short["lufs"] is not None:
            got["lufs"] = short["lufs"] + 10.0 * math.log10(_BLOCK_S / got["dur"])
    with _cache_lock:
        _cache[key] = dict(got)
    return got


def clamp_offset(clip, project=0):
    """The clip's own offset kept so the build's total (project-wide + clip) stays in
    +/-:data:`OFFSET_MAX`, and the clip's own in the same range: an int."""
    lo = max(-OFFSET_MAX, -OFFSET_MAX - project)
    hi = min(OFFSET_MAX, OFFSET_MAX - project)
    return int(max(lo, min(hi, int(round(clip)))))


def estimate(stock, rep, clip=0, project=0, how=MATCH):
    """How *rep* (a measurement) will play in the game, from its slot's *stock* measurement,
    its own offset *clip* and the project-wide offset *project*: ``{"est", "gain", "peak_after",
    "over", "capped", "matched"}`` - est the loudness it plays at (LUFS, None when it cannot be
    said), gain the dB the build puts on it, peak_after where its peak lands, over how far past
    the ceiling that is (0: none, the limiter folds it), capped the dB the automatic match could
    not raise it by, matched False when the stock sound is too quiet to match to (the build then
    levels it by its peak)."""
    out = {"est": None, "gain": None, "peak_after": None, "over": 0.0, "capped": 0.0, "matched": True}
    if not rep or rep.get("peak") is None or (rep.get("lufs") is None and how == MATCH):
        return out
    total = max(-OFFSET_MAX, min(OFFSET_MAX, (project or 0) + (clip or 0)))
    if how == MATCH:
        if not stock or stock.get("lufs") is None or stock.get("peak") is None \
                or stock["peak"] < MIN_STOCK_PEAK_DB:
            out["matched"] = False
            auto = CEILING_DB - rep["peak"]
        else:
            want = stock["lufs"] - rep["lufs"]
            auto = min(want, AUTO_MAX_DB)
            out["capped"] = max(0.0, want - AUTO_MAX_DB)
    elif how == FULL:
        auto = CEILING_DB - rep["peak"]
    else:
        auto = 0.0
    gain = auto + total
    out["gain"] = gain
    out["est"] = rep["lufs"] + gain if rep.get("lufs") is not None else None
    out["peak_after"] = rep["peak"] + gain
    out["over"] = max(0.0, out["peak_after"] - CEILING_DB)
    return out


#: where the build's limiter starts folding peaks, as a share of the ceiling (plugins/stern/engine.py
#: _MATCH_KNEE), and how close (LU) a staged sound must land to the loudness it was leveled to
KNEE = 0.70
TOLERANCE_LU = 0.2


def gain_filter(gain, peak):
    """PAD-2124: the ffmpeg filter that puts *gain* dB on a sound whose peak is *peak* dBFS, as the
    Stern build does it: a plain scaling, and only when that pushes the peak past the ceiling, the
    same soft limiter (identity under :data:`KNEE` of the ceiling, ``tanh``-shaped above it), so no
    sample reaches the ceiling and the body of the sound passes untouched. ``""`` for no gain."""
    if gain is None or abs(gain) < 0.05:
        return ""
    out = "volume=%.4fdB:precision=double" % gain
    if peak is not None and peak + gain > CEILING_DB:
        c = 10.0 ** (CEILING_DB / 20.0)
        t = KNEE * c
        r = c - t
        x = "abs(val(ch))"
        # aresample: a mono recording (every spoken take) going to a stereo slot crashes ffmpeg 8.1
        # inside aeval unless something after it does the channel change (PAD-2402)
        out += (",aeval='if(gt(%s,%.6f),sgn(val(ch))*(%.6f+%.6f*tanh((%s-%.6f)/%.6f)),val(ch))'"
                ":c=same,aresample" % (x, t, t, r, x, t, r))
    return out


def format_filter(rep, channels, rate):
    """PAD-2486: the ffmpeg filters that put a file measured *rep* in its slot's *channels* and
    *rate*, or ``""`` when it has them. A fold to mono and a resample both move the peak, so a
    sound normalized to full scale goes through them before it is measured and gained."""
    out = []
    lay = {1: "mono", 2: "stereo"}.get(channels or 0)
    if lay and rep.get("ch") and rep["ch"] != channels:
        out.append("aformat=channel_layouts=" + lay)
    if rate and rep.get("rate") and rep["rate"] != rate:
        out.append("aresample=%d" % rate)
    return ",".join(out)


def level_to(stock, rep, clip=0, project=0, how=MATCH):
    """PAD-2124: ``(gain dB, the loudness it should land at, how far makeup may raise it)`` for a
    replacement measured *rep* standing in for the stock sound *stock*, by the rule
    :func:`estimate` says (the build's), or ``(None, None, 0)`` when nothing can be said (a silent
    file: it is staged as it is). Makeup is :data:`MAKEUP_DB` when the limiter has to fold its
    peaks, as the Stern build's limiter raises its drive to make up what folding took off."""
    est = estimate(stock, rep, clip, project, how)
    if est["gain"] is None or est["est"] is None:
        return None, None, 0.0
    return est["gain"], est["est"], (MAKEUP_DB if est["over"] > 0 else 0.0)


def notes(item, median=None, project=0):
    """The report's warnings and advice for *item* (``{"rep", "est", "clip", "kind"}``, est an
    :func:`estimate`), each a short sentence. *median*: the in-game loudness of the item's
    group (its music mode and type) to say whether it sits apart from them."""
    rep, est, clip = item.get("rep"), item.get("est") or {}, item.get("clip") or 0
    if item.get("missing"):
        return ["The file is not there any more."]
    if not rep:
        return ["PAD could not read this file."]
    if rep.get("lufs") is None:
        return ["The file is silent."]
    out = []
    if rep.get("clips"):
        out.append("Clipped in the file: it hits full scale %d times. Fix it in your mix, as PAD "
                   "cannot undo clipping." % rep["clips"])
    if not est.get("matched", True):
        out.append("The stock sound is too quiet to match to, so PAD levels this file by its peak.")
    if est.get("capped", 0) >= 1:
        out.append("Very quiet file: PAD can raise it only %.0f dB, so it plays about %.0f dB under "
                   "the stock sound. Export it louder." % (AUTO_MAX_DB, est["capped"]))
    elif rep["lufs"] < QUIET_LUFS:
        out.append("Very quiet file (%.0f LUFS). Turning it up turns up its noise too." % rep["lufs"])
    over = est.get("over") or 0.0
    if over > MAKEUP_DB:
        out.append("Too hot: its peaks would go %.0f dB past full scale, more than the limiter can "
                   "make up, so it plays quieter than set. Try %+d dB."
                   % (over, clamp_offset(clip - (over - MAKEUP_DB), project)))
    elif over > SQUASH_DB:
        out.append("Hot: the limiter squashes its peaks by about %.0f dB. A lower boost keeps it "
                   "cleaner." % over)
    total = (project or 0) + clip
    if clip and abs(total) >= OFFSET_MAX:
        out.append("Its boost is at the %+d dB limit." % (OFFSET_MAX if total > 0 else -OFFSET_MAX))
    if median is not None and est.get("est") is not None:
        d = est["est"] - median
        if abs(d) >= APART_DB:
            out.append("About %.0f dB %s than the others like it in this mode. Try %+d dB to sit "
                       "with them." % (abs(d), "louder" if d > 0 else "quieter",
                                       clamp_offset(clip - d, project)))
    return out or ["Fine."]


def medians(items, group=lambda it: (it["mode"], it.get("type"))):
    """``{group: median in-game loudness}`` over the items whose loudness can be said."""
    by = {}
    for it in items:
        e = (it.get("est") or {}).get("est")
        if e is not None:
            by.setdefault(group(it), []).append(e)
    return {g: statistics.median(v) for g, v in by.items()}


def plan(items, ref, project=0):
    """The offsets that make every item play as loud as *ref* (one of *items*): ``{key: new
    clip offset}`` for the items whose offset changes, and the keys that cannot get there
    within the limits ``(changes, short)``. Items whose loudness cannot be said are left out."""
    target = (ref.get("est") or {}).get("est")
    changes, short = {}, []
    if target is None:
        return changes, short
    for it in items:
        e = (it.get("est") or {}).get("est")
        if e is None or it["key"] == ref["key"] or (it.get("est") or {}).get("matched") is False:
            continue
        want = (it.get("clip") or 0) + (target - e)
        new = clamp_offset(want, project)
        if abs(new - want) > 0.5 + 1e-9:
            short.append(it["key"])
        if new != (it.get("clip") or 0):
            changes[it["key"]] = new
    return changes, short


def bars(items, changes=None, short=(), project=0, how=MATCH):
    """PAD-2759: each item's bar in the balancing window, before or after a :func:`plan`:
    ``{key: {"est", "state"}}``. est is how loud it plays (LUFS) at its offset in *changes*, its own
    without one. state: "ok", "short" (its boost is at the limit before it gets there), "kept" (the
    stock sound is too quiet to match to, so balancing leaves it alone) or "none" (not measurable)."""
    out = {}
    for it in items:
        key = it["key"]
        est = it.get("est") or {}
        if changes and key in changes:
            est = estimate(it.get("stock"), it.get("rep"), changes[key], project, how)
        e = est.get("est")
        state = ("none" if e is None else "kept" if est.get("matched") is False
                 else "short" if key in short else "ok")
        out[key] = {"est": None if e is None else round(e, 1), "state": state}
    return out


def _cost(items, ref, project):
    """What balancing to *ref* would leave wrong: how many files could not reach it, and how
    many would be pushed so hot the limiter cannot make it up."""
    changes, short = plan(items, ref, project)
    hot = 0
    for it in items:
        e = it.get("est") or {}
        if e.get("est") is None:
            continue
        d = changes.get(it["key"], it.get("clip") or 0) - (it.get("clip") or 0)
        if d > 0 and e.get("peak_after") is not None \
                and e["peak_after"] + d - CEILING_DB > MAKEUP_DB:
            hot += 1
    return len(short) + hot


def pick_ideal(items, project=0):
    """The file to balance the others to, or None: of the files that read cleanly (not clipped,
    matched to their stock sound), the one balancing to which leaves the fewest files out of
    reach or pushed too hot, then the one closest to how loud the game's own sounds for these
    slots play (the median of their stock loudness: the game's mix, which the new files have to
    blend with). Files within :data:`TIE_DB` of the closest count as equally close (offsets are
    whole dB, so they balance the rest the same way): of those, the one whose own offset is
    smallest, then the first by file name. The name, not the slot, settles it so the same
    replacement files get the same pick on every model of a game (PAD-1957: the Pro and Premium
    number their sounds differently). Returns ``(item, reason)``."""
    cands = [it for it in items if (it.get("est") or {}).get("est") is not None
             and (it.get("est") or {}).get("matched") is not False
             and not (it.get("rep") or {}).get("clips")]
    if not cands:
        return None, ""
    stock = [it["stock"]["lufs"] for it in items
             if it.get("stock") and it["stock"].get("lufs") is not None]
    game = statistics.median(stock) if stock else statistics.median(
        it["est"]["est"] for it in cands)
    cost = {id(it): _cost(items, it, project) for it in cands}
    least = min(cost.values())
    cands = [it for it in cands if cost[id(it)] == least]
    near = min(abs(it["est"]["est"] - game) for it in cands)
    ties = [it for it in cands if abs(it["est"]["est"] - game) <= near + TIE_DB + 1e-9]
    best = min(ties, key=lambda it: (abs(it.get("clip") or 0),
                                     os.path.basename(it.get("file") or "").lower(), it["key"]))
    why = ("Picked because it plays at the level of the game's own sounds for these slots "
           "(%.0f LUFS against their %.0f), so the rest blend with the game around it"
           % (best["est"]["est"], game))
    why += (", and every file can reach it." if not least else
            ". %d file(s) cannot reach it, whichever file is picked." % least)
    if len(ties) > 1:
        why += (" %d other file(s) play within half a dB of it and would balance the rest the "
                "same way, so PAD takes the first by name." % (len(ties) - 1))
    return best, why
