"""PAD-2780 Mix desk: parts of several sounds in a row, with others laid over them, as one sound.

A *recipe* is ``{"v": 1, "parts": [part, ...], "over": [part, ...]}``.  The parts of the row follow each other; those over it
each start at a time of their own::

    {"id", "source", "start", "end",            seconds of the source
     "gain": dB, "fade_in": seconds, "fade_out": seconds,
     "join": "cut" | "fade", "fade": seconds,   in the row: how this part follows the one before it
     "at": seconds of the mix, "duck": dB}      over it: where it starts, and how much lower the row is under it

A crossfade lies over the end of one part and the start of the next, so it makes the row shorter by its own length.  The sums
are the Cutting room's (:func:`cutting_room.lengths`, ``webui/static/js/core/mixdesk.js`` in the page), in samples here.

The mix is made here and not in the page, for the window's preview and for the slot alike: what is heard is what is saved.
Its loudness is left alone apart from one thing: a mix too loud for its file is turned down as a whole.  The build matches
the loudness of the sound it replaces, as for any other replacement.
"""

import math
import os
import re
import threading
import wave

from . import song_cut
from .checksums import MIX_DESK_DIR
from .cutting_room import _number, _stamp, lengths
from .recipe_store import RecipeStore

INDEX = ".mixes.json"
LANES = ("parts", "over")
MOST = 20                       # parts in a lane
SHORTEST = song_cut.SHORTEST    # seconds of a part
LONGEST = 3600.0                # seconds of a mix
GAINS = (-24.0, 12.0)           # dB
LONGEST_FADE = 10.0
JOINS = (0.1, 10.0)             # seconds of a crossfade
JOIN = 2.0
DUCKS = (0.0, 24.0)             # dB the row is turned down by
DUCK = 6.0
DUCK_RAMP = 0.25                # seconds the row takes to go down, before the part over it, and to come back after
RATES = (44100, 48000)
TOP = 0.98                      # the loudest sample of a mix, of full scale
BLOCK = 10.0                    # seconds mixed at a time

NO_FFMPEG = "The mix desk needs ffmpeg, and PAD cannot find it."
MixError = song_cut.CutError
_store = RecipeStore(MIX_DESK_DIR, INDEX, "mixes", LANES)
find, draft, save_draft, has_parts = _store.find, _store.draft, _store.save_draft, _store.has_parts


# ------------------------------------------------------------------ the sources
class Sounds:
    """The sounds a desk works with, each read once into the scratch folder *folder*."""

    def __init__(self, folder):
        self.folder = folder
        self._known, self._other, self._n = {}, {}, 0
        self._lock = threading.Lock()

    def _name(self):
        with self._lock:
            self._n += 1
            return os.path.join(self.folder, "sound-%d.wav" % self._n)

    def read(self, source, cancelled=lambda: False):
        """``{"seconds", "rate", "ver", "wav"}`` of the sound *source*, *wav* being it as it was read.  None when *cancelled*;
        a :class:`MixError` when there is no sound to read."""
        try:
            ver = _stamp(source)
        except OSError:
            raise MixError("%s is not there any more." % os.path.basename(source)) from None
        got = self._known.get(source)
        if got and got["ver"] == ver:
            return dict(got)
        wav = self._name()
        if not song_cut.decode(source, wav, cancelled, lacks=NO_FFMPEG):
            return None
        with wave.open(wav, "rb") as w:
            rate = w.getframerate()
        got = self._known[source] = {"seconds": song_cut.seconds(wav), "rate": rate, "ver": ver, "wav": wav}
        return dict(got)

    def wav(self, about, rate, cancelled=lambda: False):
        """The sound *about* (from :meth:`read`) at *rate* samples a second: a WAV's path, or None when *cancelled*."""
        if about["rate"] == rate:
            return about["wav"]
        key = (about["wav"], rate)
        if key not in self._other:
            path = self._name()
            if not song_cut.decode(about["wav"], path, cancelled, rate=rate, lacks=NO_FFMPEG):
                return None
            self._other[key] = path
        return self._other[key]


def mix_rate(recipe, facts):
    """Samples a second of the mix: as its best source, from 44100 to 48000."""
    got = [facts(p["source"]) for lane in LANES for p in recipe[lane]]
    return max(RATES[0], min(RATES[1], max([a["rate"] for a in got if a] + [0])))


# ------------------------------------------------------------------ the recipe
def _held(value, otherwise, limits, digits=3):
    return round(max(limits[0], min(limits[1], _number(value, otherwise))), digits)


def clean(recipe, facts):
    """*recipe*, as the page or the index has it, made whole: every key there and every value one that works.  *facts(source)*
    is what :meth:`Sounds.read` says of a source, or None for one that is not there now: such a part is left as it is."""
    out, used = {"v": 1}, set()
    given = {lane: [p for p in got if isinstance(p, dict) and isinstance(p.get("source"), str) and p["source"]]
             if isinstance(got, (list, tuple)) else []
             for lane in LANES for got in [recipe.get(lane) if isinstance(recipe, dict) else None]}
    top = max([0] + [p["id"] for lane in LANES for p in given[lane] if isinstance(p.get("id"), int)])
    for lane in LANES:
        out[lane] = []
        for part in given[lane][:MOST]:
            ident = part.get("id")
            if not isinstance(ident, int) or isinstance(ident, bool) or ident <= 0 or ident in used:
                top = ident = top + 1
            used.add(ident)
            about = facts(part["source"])
            most = about["seconds"] if about else math.inf
            start = max(0.0, min(_number(part.get("start"), 0.0), most - SHORTEST))
            end = min(most, LONGEST + start, max(_number(part.get("end"), most if about else 0.0), start + SHORTEST))
            fades = (0.0, min(LONGEST_FADE, end - start))
            one = {"id": ident, "source": part["source"], "start": round(start, 4), "end": round(end, 4),
                   "gain": _held(part.get("gain"), 0.0, GAINS, 1),
                   "fade_in": _held(part.get("fade_in"), 0.0, fades), "fade_out": _held(part.get("fade_out"), 0.0, fades)}
            if lane == "parts":
                one.update(join="fade" if part.get("join") == "fade" else "cut", fade=_held(part.get("fade"), JOIN, JOINS))
            else:
                one.update(at=_held(part.get("at"), 0.0, (0.0, LONGEST)), duck=_held(part.get("duck"), 0.0, DUCKS, 1))
            out[lane].append(one)
    return out


def _whole(seconds, rate):
    return int(math.floor(seconds * rate + 0.5))            # as the page's Math.floor(x + 0.5)


def total(recipe, rate):
    """The samples of the whole mix: to the end of the row, or of what lies over it where that goes on for longer."""
    return max([lengths(recipe["parts"], rate)[2]]
               + [_whole(p["at"], rate) + max(1, _whole(p["end"] - p["start"], rate)) for p in recipe["over"]])


def new_part(source, about, room, ident):
    """A part of *source* as it is when it is just added to the row: as much of it as the *room* (seconds, or None for no
    end) has left, and never so little that there is nothing to take hold of."""
    long = about["seconds"] if room is None else min(about["seconds"], max(room, 10.0))
    return {"id": ident, "source": source, "start": 0.0, "end": long}


def new_over(source, about, at, row, ident):
    """A part of *source* laid over a row that is *row* seconds long, from *at* on.  A long one ends with the row."""
    long = about["seconds"]
    if long > 30 and row - at > 1:
        long = min(long, row - at)
    return {"id": ident, "source": source, "start": 0.0, "end": long, "at": at, "duck": DUCK}


# ------------------------------------------------------------------ the mix
class _Part:
    """One part of the mix, read a stretch at a time.  *into* and *out_of*: samples of the crossfades on its two sides."""

    def __init__(self, part, wav, rate, at, long, into=0, out_of=0):
        self.at, self.long, self.into, self.out_of = at, long, into, out_of
        self.gain = 10 ** (part["gain"] / 20.0)
        self.wav = wave.open(wav, "rb")
        self.first, self.frames = _whole(part["start"], rate), self.wav.getnframes()
        click = int(song_cut._FADE * rate)                   # a sound cut through the middle does not click
        fade_in, fade_out = _whole(part["fade_in"], rate), _whole(part["fade_out"], rate)
        self.fade_in = min(long, max(fade_in, click if self.first and not into else 0))
        self.fade_out = min(long, max(fade_out, click if self.first + long < self.frames and not out_of else 0))

    def add_to(self, out, block):
        """Add what there is of this part to *out*, which starts at the sample *block* of the mix."""
        import numpy as np
        a, b = max(0, block - self.at), min(self.long, block + len(out) - self.at)
        if a >= b:
            return
        self.wav.setpos(min(self.frames, self.first + a))
        got = np.frombuffer(self.wav.readframes(b - a), "<i2").astype(np.float32).reshape(-1, self.wav.getnchannels()) / 32768.0
        level = np.full(len(got), self.gain, np.float32)
        here = np.arange(a, a + len(got), dtype=np.float64) + 0.5
        if a < self.into:
            level *= np.sin(np.pi / 2 * np.minimum(1, here / self.into))
        if b > self.long - self.out_of:
            level *= np.sin(np.pi / 2 * np.minimum(1, (self.long - here) / max(1, self.out_of)))
        if a < self.fade_in:
            level *= np.minimum(1, here / self.fade_in)
        if b > self.long - self.fade_out:
            level *= np.minimum(1, (self.long - here) / max(1, self.fade_out))
        start = self.at + a - block
        out[start:start + len(got)] += got * level[:, None]      # a mono sound goes to both sides


def _ducked(row, block, over, rate):
    """Turn *row*, which starts at the sample *block* of the mix, down under the parts *over* it.  Where two of them meet the
    larger step counts, not both."""
    import numpy as np
    ramp, down = DUCK_RAMP * rate, None
    for part in over:
        if not part["duck"]:
            continue
        a = _whole(part["at"], rate)
        b = a + _whole(part["end"] - part["start"], rate)
        if b + ramp <= block or a - ramp >= block + len(row):
            continue
        here = np.arange(block, block + len(row), dtype=np.float64)
        much = part["duck"] * np.clip(np.minimum((here - (a - ramp)) / ramp, (b + ramp - here) / ramp), 0, 1)
        down = much if down is None else np.maximum(down, much)
    if down is not None:
        row *= (10 ** (-down / 20.0)).astype(np.float32)[:, None]


def render(recipe, wavs, rate, dest, cancelled=lambda: False, progress=None, block=BLOCK):
    """Mix a :func:`clean` *recipe* into the WAV *dest*, 16-bit stereo at *rate*: True, or None when *cancelled* said to
    stop.  *wavs*: each source as a WAV at *rate*.  *progress* is told how far it is, 0 to 1."""
    import numpy as np
    parts, over = recipe["parts"], recipe["over"]
    if not has_parts(recipe):
        raise MixError("Add a sound first.")
    samples = total(recipe, rate)
    if samples > LONGEST * rate:
        raise MixError("A mix can be an hour long at the most.")
    long, fades, _all = lengths(parts, rate)
    row, top, at, tmp = [], [], 0, "%s.%d-%d.part" % (dest, os.getpid(), threading.get_ident())
    try:
        for i, part in enumerate(parts):
            at -= fades[i]
            row.append(_Part(part, wavs[part["source"]], rate, at, long[i], fades[i], fades[i + 1] if i + 1 < len(parts) else 0))
            at += long[i]
        for part in over:
            top.append(_Part(part, wavs[part["source"]], rate, _whole(part["at"], rate), max(1, _whole(part["end"] - part["start"], rate))))
        step, scale, peak = max(1, int(block * rate)), 1.0, 0.0
        for turn in (0, 1):                                  # once more, quieter, when it was too loud
            with wave.open(tmp, "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(rate)
                for block_at in range(0, samples, step):
                    if cancelled():
                        return None
                    mixed = np.zeros((min(step, samples - block_at), 2), np.float32)
                    for one in row:
                        one.add_to(mixed, block_at)
                    _ducked(mixed, block_at, over, rate)
                    for one in top:
                        one.add_to(mixed, block_at)
                    peak = max(peak, float(np.abs(mixed).max())) if not turn else peak
                    w.writeframes(np.clip(np.rint(mixed * scale * 32768.0), -32768, 32767).astype("<i2").tobytes())
                    if progress is not None:
                        progress(min(1.0, (block_at + step) / samples))
            if peak <= TOP:
                break
            scale = TOP / peak
        os.replace(tmp, dest)
        return True
    finally:
        for one in row + top:
            one.wav.close()
        try:
            os.remove(tmp)
        except OSError:
            pass


def make(recipe, facts, sounds, dest, cancelled=lambda: False, progress=None):
    """:func:`render` with the sources as *sounds* (:class:`Sounds`) has them.  *facts(source)*: :meth:`Sounds.read` of each."""
    rate, wavs = mix_rate(recipe, facts), {}
    for lane in LANES:
        for part in recipe[lane]:
            if part["source"] not in wavs:
                wavs[part["source"]] = sounds.wav(facts(part["source"]), rate, cancelled)
                if wavs[part["source"]] is None:
                    return None
    return render(recipe, wavs, rate, dest, cancelled, progress)


def file_name(slot):
    return (re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", slot)[:80].strip(" .") or "Sound") + " (mix)"


def save(recipe, facts, sounds, project, name, cancelled=lambda: False, progress=None):
    """Make the mix of *recipe* in *project*'s "Mix desk" folder for the slot called *name*: the new file's path, or None
    when *cancelled* said to stop.  No file that is there already is touched: a slot may be using it."""
    if not has_parts(recipe):
        raise MixError("Add a sound first.")
    path, done = _store.claim(project, file_name(name), ".wav"), False
    try:
        done = make(recipe, facts, sounds, path, cancelled, progress)
    finally:
        if not done:
            try:
                os.remove(path)
            except OSError:
                pass
    if not done:
        return None
    try:
        _store.remember(project, path, recipe)
    except OSError:                                         # the mix is saved; only going back to it is lost
        pass
    return path
