"""The share reel: one short video of a retheme, ready to post (PAD-2342).

:func:`plan` picks what to show from a project and :func:`render` draws it: a title, the replaced clips beside the
game's own, a few new callouts over the new music, and a last card with the counts.

**Nothing the user did not replace is shown as theirs.**  Every clip and sound comes from
:func:`.retheme_map.gather`'s replaced assets, and the game's own clip is only ever the left half of a pair.  A clip
whose original is not known to be the game's own plays alone.  The game's music is never used: with no new music the
new clips' own sound plays.

Every maker with Replace Video: this module knows none of them.  A maker that can read its own clips off a card image
says so through ``Manufacturer.stock_clips`` / ``find_stock_card``.
"""
from __future__ import annotations

import hashlib
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from . import asset_origin, pad_temp, retheme_map as RM, staged_changes, staged_originals
from .checksums import md5_file

log = logging.getLogger(__name__)

WIDTH, HEIGHT, FPS, RATE = 1280, 720, 30, 48000
#: seconds: the whole reel, its two cards, one clip, the shortest clip worth showing
TOTAL, CARD, CLIP, SHORT = 60.0, 4.0, 5.0, 2.0
CALLOUTS, SONGS = 5, 3
#: the words over the two halves of a pair.  BEFORE is used when the project cannot tell whether its card was untouched
ORIGINAL, BEFORE, NEW = "Original", "Before", "Retheme"

_LOOK_W, _LOOK_H, _LOOK_FPS, _LOOK_SECONDS = 32, 18, 2, 30
_DARK, _WHITE, _SAME = 20.0, 215.0, 4.0     # mean luma of a dark and of a washed-out frame; mean difference of two clips that look the same
#: a folder whose sounds are spoken
_VOICES = re.compile(r"voice|callout|speech|dialog|(?:^|/)vox?(?:/|$)", re.IGNORECASE)
_NOISE = 0.25                               # how alike samples two apart are: real sounds 0.4 up, white noise under 0.1
_BG, _PANEL, _INK, _MUTED, _ACCENT = (13, 14, 20), (24, 26, 36), (245, 245, 248), (160, 164, 178), (255, 138, 38)


class Cancelled(Exception):
    pass


class ReelError(Exception):
    """Why there is no reel, in words for the user."""


@dataclass
class Clip:
    rel: str
    name: str
    new: str
    start: float
    seconds: float
    info: object
    old: str = ""
    old_label: str = ""
    old_start: float = 0.0
    old_info: object = None


@dataclass
class Callout:
    rel: str
    path: str
    words: str
    seconds: float


@dataclass
class Song:
    rel: str
    path: str
    start: float
    seconds: float


@dataclass
class Reel:
    title: str
    clips: list
    callouts: list
    songs: list
    counts: list                            # ["159 clips", ...] for the last card
    no_original: int = 0                    # clips shown alone
    scratch: str = ""                       # the folder the card's own clips were read into
    pieces: list = field(default_factory=list)

    @property
    def seconds(self):
        return 2 * CARD + sum(c.seconds for c in self.clips) + sum(_callout_seconds(c) for c in self.callouts)

    def close(self):
        if self.scratch:
            shutil.rmtree(self.scratch, ignore_errors=True)
            self.scratch = ""


def offered(mfr):
    """Whether *mfr*'s projects can make a reel."""
    return bool(mfr is not None and mfr.capabilities.replace_video)


def _callout_seconds(c):
    return min(6.0, max(1.8, c.seconds + 0.7))


# ----------------------------------------------------------------------------------------------- reading the project
class _Project:
    """What the project says about its files, read once."""

    def __init__(self, folder, mfr, assets, check):
        from .checksums import read_baseline_any
        self.folder, self.mfr, self.check = folder, mfr, check
        self.staged = staged_changes.load(folder) or {}
        self.origin = asset_origin.origins(folder)
        self.baseline = {k.replace("\\", "/"): v for k, v in (RM._hook(read_baseline_any, folder) or {}).items()}
        at = RM._hook(mfr.game_paths, folder) or {}
        self.assets = [dict(a, at=at.get(a["rel"], a["rel"])) for a in assets if a["replaced"] and not a["unused"]]
        self.clips = [a for a in assets if a["kind"] == RM.CLIPS]
        against = self.origin.get("against") or ""
        self.ref = against if os.path.isdir(against) else ""
        self.ref_baseline = {k.replace("\\", "/"): v for k, v in (
            RM._hook(read_baseline_any, self.ref) or {}).items()} if self.ref else {}

    def path(self, rel):
        return os.path.join(self.folder, *rel.split("/"))

    def picked(self, kind, rel):
        p = (self.staged.get(kind) or {}).get(rel)
        return p if isinstance(p, str) and os.path.isfile(p) else ""

    def custom(self, rel):
        return asset_origin.origin_of(self.origin, rel) == asset_origin.CUSTOM

    def edited(self, rel):
        """The slot's own file is not what the extract wrote."""
        md5 = self.baseline.get(rel)
        got = md5 and _md5(self.path(rel))
        return bool(got and got != md5)

    def new_file(self, kind, rel):
        """The user's own file for *rel*, or ``""``: the pick, else the slot's file when it is changed or custom."""
        p = self.picked(kind, rel)
        if p:
            return p
        here = self.path(rel)
        return here if os.path.isfile(here) and (self.custom(rel) or self.edited(rel)) else ""

    def takes(self, rel):
        """The random clips picked for the clip *rel*."""
        files = (self.staged.get("video_variants") or {}).get(rel) or []
        return [f for f in files if isinstance(f, str) and os.path.isfile(f)] if isinstance(files, list) else []

    def original(self, rel):
        """``(path, label)`` of the game's own clip for *rel* on this PC, ``("", "")`` when there is none."""
        if not self.custom(rel):
            p = staged_originals.pristine_path(self.folder, self.path(rel))
            md5 = self.baseline.get(rel)
            if md5 and _md5(p) == md5:
                known = asset_origin.origin_of(self.origin, rel) == asset_origin.ORIGINAL
                return p, ORIGINAL if known else BEFORE
        if self.ref:
            p = staged_originals.pristine_path(self.ref, os.path.join(self.ref, *rel.split("/")))
            md5 = self.ref_baseline.get(rel)
            if md5 and _md5(p) == md5:
                return p, ORIGINAL
        return "", ""


def _md5(path):
    try:
        return md5_file(path)
    except OSError:
        return ""


def _spread(assets):
    """*assets* in the order to try them: one from each mode (or name) in turn, the same order every time."""
    def key(text):
        return hashlib.md5(text.encode("utf-8", "replace")).hexdigest()

    groups = {}
    for a in assets:
        stem = os.path.splitext(a["rel"].rsplit("/", 1)[-1])[0]
        group = a["modes"][0] if a["modes"] else (re.match(r"[^\W\d_]*", stem).group(0) or stem).lower()
        groups.setdefault(group, []).append(a)
    lanes = [sorted(groups[g], key=lambda a: key(a["rel"])) for g in sorted(groups, key=key)]
    return [lane[i] for i in range(max(map(len, lanes), default=0)) for lane in lanes if i < len(lane)]


def _nice_name(rel):
    stem = os.path.splitext(rel.rsplit("/", 1)[-1])[0]
    stem = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z]{3})(?=\d)", " ", stem)
    words = re.sub(r"[\s_]+", " ", stem).strip()
    return words[:1].upper() + words[1:]


# ----------------------------------------------------------------------------------------------- what a file looks like
def _look(path, info):
    """Small frames of the clip's first half minute, ``(n, h, w, 3)`` uint8, two a second."""
    import numpy as np
    from .video import open_raw_stream
    size = _LOOK_W * _LOOK_H * 3
    out = []
    proc = open_raw_stream(path, _LOOK_W, _LOOK_H, _LOOK_FPS)
    try:
        while proc is not None and len(out) < _LOOK_FPS * _LOOK_SECONDS:
            raw = _read_exact(proc, size)
            if raw is None:
                break
            out.append(np.frombuffer(raw, np.uint8).reshape(_LOOK_H, _LOOK_W, 3))
    finally:
        _stop(proc)
    return np.stack(out) if out else np.zeros((0, _LOOK_H, _LOOK_W, 3), np.uint8)


def _best_start(look, duration, seconds):
    """``(start, dark)``: where the brightest, busiest *seconds* of the clip begin."""
    import numpy as np
    if not len(look):
        return 0.0, True
    f = look.astype(np.float32)
    luma = f.mean(axis=(1, 2, 3))
    lit = ((luma >= _DARK) & (luma <= _WHITE)).astype(np.float32)
    moves = np.concatenate([[0.0], np.abs(np.diff(f, axis=0)).mean(axis=(1, 2, 3))])
    moves = np.minimum(moves, 30.0) / 30.0
    n = max(1, int(round(seconds * _LOOK_FPS)))
    last = max(0, min(len(look) - n, int((duration - seconds) * _LOOK_FPS)))
    scores = [float(lit[i:i + n].mean() + 0.5 * moves[i:i + n].mean()) for i in range(last + 1)]
    i = max(range(len(scores)), key=lambda k: (round(scores[k], 3), -k))
    return i / _LOOK_FPS, bool(lit[i:i + n].mean() < 0.5)


def _looks_same(a, b):
    import numpy as np
    n = min(len(a), len(b))
    return bool(n) and float(np.abs(a[:n].astype(np.int16) - b[:n].astype(np.int16)).mean()) < _SAME


def _read_exact(proc, size):
    """*size* bytes of a frame stream, or None at its end."""
    parts, left = [], size
    while left:
        got = proc.stdout.read(left)
        if not got:
            return None
        parts.append(got)
        left -= len(got)
    return b"".join(parts)


def _stop(proc):
    if proc is None:
        return
    try:
        proc.kill()
    except Exception:                                   # noqa: BLE001 - a backend's stream only has terminate
        try:
            proc.terminate()
        except Exception:                               # noqa: BLE001
            pass
    for call in (lambda: proc.stdout.close(), lambda: proc.wait(timeout=5)):
        try:
            call()
        except Exception:                               # noqa: BLE001
            pass


# --------------------------------------------------------------------------------------------------------- the choice
def _choose_clips(pro, card, budget, scratch, progress):
    """The clips to show, for *budget* seconds.  Pairs first, then clips alone, then what is short, dark or looks like
    the clip it replaced."""
    from .video import detect_video_info
    order = _spread([a for a in pro.assets if a["kind"] == RM.CLIPS])
    good, alone, last = [], [], []
    seen = set()

    def new_side(item):
        i, a = item
        rel = a["rel"]
        new, takes = pro.new_file("video", rel), pro.takes(rel)
        if takes and (not new or i % 2):
            new = takes[(i // 2) % len(takes)]
        info = detect_video_info(new) if new else None
        if info is None or not info.width or not info.height or (info.duration or 0) < 0.5:
            return None
        look = _look(new, info)
        if not len(look):
            return None
        seconds = min(CLIP, max(SHORT, info.duration))
        start, dark = _best_start(look, info.duration, seconds)
        return a, new, info, look, start, seconds, dark

    def old_side(got):
        a, new, _info, look = got[:4]
        path, label = pro.original(a["rel"])
        return got, path, label

    def full():
        return sum(c.seconds for c in good) >= budget

    most = max(48, len(order) // 3)
    with ThreadPoolExecutor(max_workers=min(8, (os.cpu_count() or 4)), thread_name_prefix="reel") as pool:
        for at in range(0, len(order), 12):
            if full() or (at >= most and (good or alone)):
                break
            pro.check()
            progress(min(1.0, at / max(1, most)), "Choosing clips...")
            batch = [g for g in pool.map(new_side, enumerate(order[at:at + 12], at)) if g]
            pro.check()
            sides = list(pool.map(old_side, batch))
            want = [got[0]["rel"] for got, path, _l in sides if not path]
            pulled = {}
            if card and want:
                pulled = RM._hook(pro.mfr.stock_clips, pro.folder, card, want, scratch, pro.check_quiet) or {}
                pro.check()
            for (a, new, info, look, start, seconds, dark), old, label in sides:
                rel = a["rel"]
                mark = hashlib.md5(look.tobytes()).hexdigest()
                if mark in seen:                        # one file used for several clips is shown once
                    continue
                if not old and pulled.get(rel):
                    old, label = pulled[rel], ORIGINAL
                clip = Clip(rel, _nice_name(rel), new, start, seconds, info)
                same = False
                if old:
                    if _md5(old) == _md5(new):
                        continue
                    old_info = detect_video_info(old)
                    if old_info is not None and old_info.width and old_info.height:
                        same = _looks_same(look, _look(old, old_info))
                        clip.old, clip.old_label, clip.old_info = old, label, old_info
                        if (old_info.duration or 0) >= start + seconds - 0.25:
                            clip.old_start = start
                seen.add(mark)
                if dark or same or info.duration < SHORT:
                    last.append(clip)
                else:
                    (good if clip.old else alone).append(clip)
    out, spent = [], 0.0
    for clip in good + alone + (last if len(good) + len(alone) < 3 else []):
        if spent >= budget - 1.0:
            break
        clip.seconds = max(SHORT, min(clip.seconds, budget - spent))
        out.append(clip)
        spent += clip.seconds
    return out


def decode(path, start=0.0, seconds=None):
    """*path*'s sound as float32 stereo at :data:`RATE`, empty when it has none."""
    import numpy as np
    from .audio import _CREATE_FLAGS, find_ffmpeg
    cmd = [find_ffmpeg(), "-v", "error"]
    if start:
        cmd += ["-ss", "%.3f" % start]
    cmd += ["-i", path] + (["-t", "%.3f" % seconds] if seconds else [])
    cmd += ["-vn", "-ac", "2", "-ar", str(RATE), "-f", "f32le", "-"]
    try:
        got = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             creationflags=_CREATE_FLAGS, timeout=180).stdout
    except (OSError, subprocess.SubprocessError):
        got = b""
    return np.frombuffer(got[:len(got) // 8 * 8], np.float32).reshape(-1, 2)


def _rms(x):
    import numpy as np
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))) if len(x) else 0.0


def is_noise(x):
    """White noise: what a sound the app could not decode comes out as.

    Two samples apart, not one: a 22 kHz file brought up to 48 kHz has neighbours that are alike."""
    import numpy as np
    m = x.mean(axis=1, dtype=np.float64) if len(x) else np.zeros(0)
    m = m - m.mean() if len(m) else m
    power = float(np.dot(m, m))
    return power > 0 and float(np.dot(m[:-2], m[2:])) / power < _NOISE


def _usable(x, sure):
    return _rms(x) > 0.003 and (sure or not is_noise(x))


def _said(folder):
    """``{sound rel, lower case: its words}`` from the project's callouts.csv."""
    from .transcribe import CALLOUTS_CSV, CalloutsFile
    path = os.path.join(folder, CALLOUTS_CSV)
    if not os.path.isfile(path):
        return {}
    try:
        got = CalloutsFile(path)
        return {(got.get(r, "folder").replace("\\", "/").strip("/") + "/" + got.get(r, "file")).lower().lstrip("/"):
                " ".join(got.get(r, "text").split()) for r in got.rows}
    except Exception:                                   # noqa: BLE001 - only the words are lost
        log.exception("callouts.csv of %s", folder)
        return {}


def _kind(a):
    """The kind of the asset *a* as the reel shows it.  Only Stern's sounds are typed as callouts by their names; the
    other makers' are by length alone, so a sound in a folder of voices (``assets/sound/voice/...``,
    ``dialog_04_010 .../``) is a callout here, however long.  The folder is the game's own (``at``)."""
    if a["kind"] in (RM.SOUNDS, RM.MUSIC) and _VOICES.search(a.get("at", a["rel"]).rpartition("/")[0]):
        return RM.CALLOUTS
    return a["kind"]


def _choose_callouts(pro):
    from .name_memory import split_decode_name
    said, out = _said(pro.folder), []
    for a in _spread([a for a in pro.assets if _kind(a) == RM.CALLOUTS]):
        if len(out) >= CALLOUTS:
            break
        pro.check()
        rel = a["rel"]
        path = pro.new_file("audio", rel)
        if not path:
            continue
        x = decode(path, seconds=12)
        seconds = len(x) / RATE
        own = not pro.picked("audio", rel) and not pro.edited(rel)      # the card's own custom sound, as it was named
        if not 0.4 <= seconds <= 8 or not _usable(x, sure=not own):
            continue
        parts = split_decode_name(rel.rsplit("/", 1)[-1])
        words = said.get(rel.lower()) or (re.sub(r"[\s_]+", " ", parts[1]) if parts else _nice_name(a["at"]))
        if words and not own:
            words = "In place of: " + words         # these are the words of the callout it replaced
        out.append(Callout(rel, path, words, seconds))
    return out


def _choose_songs(pro):
    """Up to :data:`SONGS` new songs, from different music modes where there are any."""
    from .audio import detect_audio_info
    modes = (staged_changes.sound_modes_of(pro.staged) or {}).get("slots") or {}
    lanes = {}
    # a sound beside a clip of the same name is that clip's own soundtrack, not a song
    def stem(a):                                        # Dutch Pinball: clip.cdmd, clip.wav and clip.family.wav
        return re.sub(r"\.family$", "", os.path.splitext(a["rel"])[0].lower())

    clips = set(map(stem, pro.clips))
    for a in _spread([a for a in pro.assets if a["kind"] in (RM.MUSIC, RM.SOUNDS, RM.CALLOUTS)
                      and stem(a) not in clips]):
        rel = a["rel"]
        if _kind(a) == RM.MUSIC:
            p = pro.new_file("audio", rel)
            if p:
                lanes.setdefault("", []).append((rel, p, bool(pro.picked("audio", rel))))
        if _kind(a) in (RM.MUSIC, RM.SOUNDS):
            for key, p in sorted((modes.get(rel) or {}).items()):
                if os.path.isfile(p):
                    lanes.setdefault(re.match(r"\D*\d*", key).group(0), []).append((rel, p, True))
    queue = [lanes[k][i] for i in range(max(map(len, lanes.values()), default=0))
             for k in sorted(lanes) if i < len(lanes[k])]
    out, seen = [], set()
    for rel, path, sure in queue:
        key = os.path.normcase(os.path.abspath(path))
        if len(out) >= SONGS:
            break
        if key in seen:
            continue
        seen.add(key)
        pro.check()
        info = RM._hook(detect_audio_info, path)
        if info is not None and 0 < (getattr(info, "duration", 0) or 0) < 15:
            continue
        x = decode(path, seconds=300)
        if len(x) >= 15 * RATE and _usable(x, sure):
            start, seconds = _best_music(x, TOTAL / SONGS + 2)
            out.append(Song(rel, path, start, seconds))
    return out


def _best_music(x, seconds):
    """``(start, seconds)`` of the song's fullest stretch, to a tenth of its loudness."""
    import numpy as np
    n = len(x) // RATE
    if n <= seconds:
        return 0.0, len(x) / RATE
    each = np.array([_rms(x[i * RATE:(i + 1) * RATE]) for i in range(n)])
    w = int(math.ceil(seconds))
    if n <= w:
        return 0.0, len(x) / RATE
    level = np.convolve(each, np.ones(w) / w, "valid")
    return float(np.argmax(level >= 0.9 * level.max())), len(x) / RATE


_COUNT_WORDS = {RM.CLIPS: ("clip", "clips"), RM.CALLOUTS: ("callout", "callouts"), RM.MUSIC: ("music track", "music tracks"),
                RM.SOUNDS: ("other sound", "other sounds"), RM.PICTURES: ("picture", "pictures"),
                RM.TEXT: ("line of text", "lines of text")}


def _counts(assets):
    n = Counter(map(_kind, assets))
    return ["%s %s" % (format(n[k], ","), _COUNT_WORDS[k][n[k] != 1])
            for k in (RM.CLIPS, RM.MUSIC, RM.CALLOUTS, RM.SOUNDS, RM.PICTURES, RM.TEXT) if n[k]]


def plan(project, mfr, title="", card="", assets=None, cancel=None, progress=None):
    """What the reel of *project* shows, as a :class:`Reel` (``close()`` it when done).  *card* is a card image to read
    the game's own clips from, *assets* :func:`.retheme_map.gather`'s when the caller has them.  Raises
    :class:`ReelError` when nothing can be shown and :class:`Cancelled`."""
    from .audio import find_ffmpeg

    def quiet():
        return bool(cancel is not None and cancel())

    def check():
        if quiet():
            raise Cancelled()

    say = progress or (lambda frac, text: None)
    if not find_ffmpeg():
        raise ReelError("ffmpeg is needed to make a video, and it was not found on this PC.")
    say(0.0, "Reading the project...")
    if assets is None:
        try:
            assets = RM.gather(project, mfr, cancel=cancel)["assets"]
        except RM.Cancelled:
            raise Cancelled() from None
    pro = _Project(project, mfr, assets, check)
    pro.check_quiet = quiet
    if not pro.clips:
        raise ReelError("This project has no clips that can be replaced, so there is no video to make.")
    if not any(a["kind"] == RM.CLIPS for a in pro.assets):
        raise ReelError("No clip of this project is replaced yet, so there is nothing to show.")
    scratch = pad_temp.mkdtemp(prefix="pad_reel_")
    try:
        say(0.05, "Choosing music and callouts...")
        songs = _choose_songs(pro)
        say(0.25, "Choosing music and callouts...")
        callouts = _choose_callouts(pro)
        budget = TOTAL - 2 * CARD - sum(_callout_seconds(c) for c in callouts)
        clips = _choose_clips(pro, card, budget, scratch, lambda f, t: say(0.35 + 0.65 * f, t))
        if not clips:
            raise ReelError("None of the replaced clips could be read as a video.")
    except BaseException:
        shutil.rmtree(scratch, ignore_errors=True)
        raise
    name = os.path.basename(os.path.normpath(project))
    return Reel((title or "").strip() or name, clips, callouts, songs, _counts(pro.assets),
                sum(1 for c in clips if not c.old), scratch)


# --------------------------------------------------------------------------------------------------------- the sound
def _fade(x, into, out):
    import numpy as np
    x = x.copy()
    a, b = min(len(x), int(into * RATE)), min(len(x), int(out * RATE))
    if a:
        x[:a] *= np.sin(np.linspace(0, np.pi / 2, a, dtype=np.float32))[:, None]
    if b:
        x[-b:] *= np.cos(np.linspace(0, np.pi / 2, b, dtype=np.float32))[:, None]
    return x


def _level(x, rms):
    """*x* at the loudness *rms*, its peaks held under full scale."""
    import numpy as np
    now = _rms(x)
    if now < 1e-5:
        return x
    peak = float(np.abs(x).max())
    return x * min(rms / now, 0.95 / peak, 12.0)


def _mix(reel, check):
    """The whole reel's sound."""
    import numpy as np
    total = int(round(reel.seconds * RATE))
    out = np.zeros((total, 2), np.float32)

    def add(x, at):
        i = int(round(at * RATE))
        x = x[:max(0, total - i)]
        out[i:i + len(x)] += x

    if reel.songs:
        cross, at = 1.5, 0.0
        left = list(reel.songs)
        while at < reel.seconds - 0.05:                 # songs too short for their share go round again
            check()
            song = left.pop(0)
            left.append(song)
            # what is left, shared by the songs not heard yet
            unheard = max(1, sum(1 for s in left[:-1] if not getattr(s, "_heard", False)) + 1)
            song._heard = True
            want = (reel.seconds - at) / unheard + (cross if unheard > 1 else 0)
            x = decode(song.path, song.start, want)
            if len(x) < 4 * cross * RATE and len(x) < want * RATE - RATE:
                break
            length = len(x) / RATE
            end = at + length >= reel.seconds - 0.05
            add(_fade(_level(x, 0.11), 0.4 if not at else cross, 2.0 if end else cross), at)
            if end:
                break
            at += length - cross
        for s in reel.songs:
            s.__dict__.pop("_heard", None)
    else:
        from .video import audio_source_for, detect_video_info
        at = CARD
        for c in reel.clips:
            check()
            if c.info.has_audio or audio_source_for(c.new) != c.new:
                src = audio_source_for(c.new)
                if src and (src == c.new or detect_video_info(c.new) is not None):
                    x = decode(src, c.start, c.seconds)
                    if len(x):
                        add(_fade(_level(x, 0.10), 0.15, 0.3), at)
            at += c.seconds
    at = CARD + sum(c.seconds for c in reel.clips)
    if reel.callouts:                                   # the music steps back while they speak
        gain = np.ones(total, np.float32)
        a, b = int(at * RATE), int((at + sum(map(_callout_seconds, reel.callouts))) * RATE)
        ramp = int(0.3 * RATE)
        gain[a:b] = 0.28
        gain[max(0, a - ramp):a] = np.linspace(1, 0.28, a - max(0, a - ramp), dtype=np.float32)
        tail = gain[b:b + ramp]
        tail[:] = np.linspace(0.28, 1, len(tail), dtype=np.float32)
        out *= gain[:, None]
        for c in reel.callouts:
            add(_level(decode(c.path, seconds=_callout_seconds(c) - 0.3), 0.16), at + 0.3)
            at += _callout_seconds(c)
    peak = float(np.abs(out).max()) if total else 0.0
    return out * (0.95 / peak) if peak > 0.95 else out


def _write_wav(path, x):
    import wave
    import numpy as np
    with wave.open(path, "wb") as w:
        w.setnchannels(2), w.setsampwidth(2), w.setframerate(RATE)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


# ------------------------------------------------------------------------------------------------------- the pictures
def _system_faces():
    """Fonts of the system with the letters the app's own face lacks."""
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return [os.path.join(win, n) for n in ("segoeuib.ttf", "YuGothB.ttc", "meiryob.ttc", "msgothic.ttc", "msyhbd.ttc",
                                           "malgunbd.ttf")] + [
        "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def _missing(font, text):
    """How many letters of *text* the *font* draws as its empty box."""
    def shape(ch):
        m = font.getmask(ch)
        return m.size, bytes(m)
    box = shape("\uffff")
    return sum(1 for ch in set(text) if not ch.isspace() and shape(ch) == box)


def _font(size, text=""):
    from PIL import ImageFont
    from .video_mode.fonts import STAND_IN_FACE
    best = None
    for face in [STAND_IN_FACE] + _system_faces():
        try:
            font = ImageFont.truetype(face, size)
            lost = _missing(font, text)
        except (OSError, ValueError):
            continue
        if not lost:
            return font
        if best is None or lost < best[0]:
            best = (lost, font)
    return best[1] if best else ImageFont.load_default(size)


def _wrap(draw, text, font, width):
    lines, line = [], ""
    for word in text.split():
        while draw.textlength(word, font=font) > width and len(word) > 1:       # one word wider than the picture
            cut = len(word)
            while cut > 1 and draw.textlength(word[:cut], font=font) > width:
                cut -= 1
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = (line + " " + word).strip()
        if line and draw.textlength(trial, font=font) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + ([line] if line else [])


def _text(draw, text, size, cy, fill, width=WIDTH - 160, lines=2, least=24):
    """*text* centred on *cy*, made smaller until it takes *lines* lines at most, then cut."""
    while True:
        font = _font(size, text)
        got = _wrap(draw, text, font, width)
        if len(got) <= lines or size <= least:
            break
        size = max(least, int(size * 0.88))
    if len(got) > lines:
        got = got[:lines]
        got[-1] = got[-1][:-1].rstrip() + "…"
    asc, desc = font.getmetrics()
    step = int((asc + desc) * 1.02)
    y = cy - step * len(got) / 2
    for line in got:
        draw.text((WIDTH / 2, y), line, font=font, fill=fill, anchor="ma")
        y += step


def _canvas():
    from PIL import Image
    return Image.new("RGB", (WIDTH, HEIGHT), _BG)


class _Player:
    """A clip's frames at a size, from *start*, going round when it ends."""

    def __init__(self, path, info, box, start=0.0, cover=False):
        w, h = box
        scale = (max if cover else min)(w / info.width, h / info.height)
        self.w, self.h = max(16, int(info.width * scale) // 2 * 2), max(16, int(info.height * scale) // 2 * 2)
        if cover:
            self.w, self.h = max(self.w, w + w % 2), max(self.h, h + h % 2)
        self.path, self.start, self.proc, self.last = path, start, None, None
        self.open()

    def open(self):
        from .video import open_raw_stream
        _stop(self.proc)
        self.fresh = True
        self.proc = open_raw_stream(self.path, self.w, self.h, FPS, self.start)

    def frame(self):
        import numpy as np
        raw = _read_exact(self.proc, self.w * self.h * 3) if self.proc else None
        if raw is None and self.proc and not self.fresh:
            self.start = 0.0
            self.open()
            raw = _read_exact(self.proc, self.w * self.h * 3) if self.proc else None
        if raw is not None:
            self.fresh = False
            self.last = np.frombuffer(raw, np.uint8).reshape(self.h, self.w, 3)
        elif self.last is None:
            self.last = np.zeros((self.h, self.w, 3), np.uint8)
        return self.last

    def close(self):
        _stop(self.proc)
        self.proc = None


def _ease(t):
    return 1 - (1 - max(0.0, min(1.0, t))) ** 3


def _put(canvas, img, x, y):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = max(0, x), max(0, y), min(WIDTH, x + w), min(HEIGHT, y + h)
    if x1 > x0 and y1 > y0:
        canvas[y0:y1, x0:x1] = img[y0 - y:y1 - y, x0 - x:x1 - x]


def _card_frames(seconds, clip, draw_words, last=False):
    """A title or last card: words over a dimmed clip of the user's."""
    import numpy as np
    from PIL import Image, ImageDraw
    words = Image.new("RGBA", (WIDTH, HEIGHT), (0, 0, 0, 0))
    draw_words(ImageDraw.Draw(words))
    w = np.asarray(words).astype(np.float32)
    alpha, ink = w[:, :, 3:] / 255.0, w[:, :, :3]
    n = int(round(seconds * FPS))
    player = _Player(clip.new, clip.info, (WIDTH, HEIGHT), clip.start, cover=True)
    try:
        ox, oy = (player.w - WIDTH) // 2, (player.h - HEIGHT) // 2
        for i in range(n):
            back = player.frame()[oy:oy + HEIGHT, ox:ox + WIDTH].astype(np.float32) * 0.32
            show = _ease((i - 6) / 16)
            a = alpha * show
            frame = back * (1 - a) + ink * a
            edge = min(1.0, (i + 1) / 10, (n - i) / (20 if last else 8))
            yield (frame * edge).astype(np.uint8)
    finally:
        player.close()


def _clip_frames(clip):
    """A pair side by side, or the new clip alone, under its name."""
    import numpy as np
    from PIL import ImageDraw
    pair = bool(clip.old)
    img = _canvas()
    d = ImageDraw.Draw(img)
    gap = 24
    if pair:
        bw = (WIDTH - 3 * gap) // 2
        bh = bw * 9 // 16
        top = 168
        boxes = [(gap, top, bw, bh), (2 * gap + bw, top, bw, bh)]
        for (x, y, w, _h), label, colour in zip(boxes, (clip.old_label, NEW), (_MUTED, _ACCENT)):
            d.text((x + w / 2, y - 14), label, font=_font(38, label), fill=colour, anchor="md")
        name_y = (top + bh + HEIGHT) // 2 + 6
    else:
        bw, bh = 1024, 576
        boxes = [((WIDTH - bw) // 2, 36, bw, bh)]
        name_y = (36 + bh + HEIGHT) // 2
    floor = boxes[0][1] + bh
    for x, y, w, h in boxes:
        d.rectangle((x, y, x + w - 1, y + h - 1), fill=_PANEL)
    _text(d, clip.name, 40, name_y, _INK, lines=1)
    base = np.asarray(img)
    bg = np.empty_like(base)
    bg[:] = _BG
    players = []
    try:
        if pair:
            players.append(_Player(clip.old, clip.old_info, boxes[0][2:], clip.old_start))
        players.append(_Player(clip.new, clip.info, boxes[-1][2:], clip.start))
        n = int(round(clip.seconds * FPS))
        for i in range(n):
            canvas = base.copy()
            for p, (x, y, w, h) in zip(players, boxes):
                _put(canvas, p.frame(), x + (w - p.w) // 2, y + (h - p.h) // 2)
            slide = int(round(46 * (1 - _ease(i / 12))))
            if slide:                                   # the halves come in from their own sides
                moved = bg.copy()
                mid = WIDTH // 2 if pair else 0
                if pair:
                    moved[:, :mid - slide] = canvas[:, slide:mid]
                moved[:, mid + slide:] = canvas[:, mid:WIDTH - slide]
                moved[floor:] = canvas[floor:]          # the name stays put
                canvas = moved
            a = min(1.0, (i + 1) / 8, (n - i) / 6)
            if a < 1:
                canvas = (bg + (canvas.astype(np.float32) - bg) * a).astype(np.uint8)
            yield canvas
    finally:
        for p in players:
            p.close()


def _callout_frames(c, k, n_of):
    """A new callout: its words and its sound drawn as bars that light up as it plays."""
    import numpy as np
    from PIL import ImageDraw
    img = _canvas()
    d = ImageDraw.Draw(img)
    _text(d, "New callout" + (" %d of %d" % (k, n_of) if n_of > 1 else ""), 34, 120, _ACCENT, lines=1)
    _text(d, c.words, 62, 270, _INK, lines=3)
    base = np.asarray(img)
    bg = np.empty_like(base)
    bg[:] = _BG
    x = np.abs(decode(c.path, seconds=_callout_seconds(c) - 0.3)).max(axis=1)
    bars = 72
    heights = np.array([p.max() if len(p) else 0 for p in np.array_split(x, bars)])
    heights = heights / (heights.max() or 1)
    long = len(x) / RATE
    n = int(round(_callout_seconds(c) * FPS))
    left, step, cy = 160, (WIDTH - 320) / bars, 500
    for i in range(n):
        canvas = base.copy()
        done = (i / FPS - 0.3) / max(0.1, long) * bars
        for b in range(bars):
            h = max(3, int(heights[b] * 92))
            x0 = int(left + b * step)
            canvas[cy - h:cy + h, x0:x0 + int(step) - 4] = _ACCENT if b < done else (62, 66, 84)
        a = min(1.0, (i + 1) / 6, (n - i) / 5)
        if a < 1:
            canvas = (bg + (canvas.astype(np.float32) - bg) * a).astype(np.uint8)
        yield canvas


def frames(reel):
    """Every frame of the reel, ``(720, 1280, 3)`` uint8, in order."""
    def title(d):
        _text(d, reel.title, 104, HEIGHT // 2, _INK + (255,), lines=2, least=40)

    def end(d):
        _text(d, reel.title, 64, 190, _INK + (255,), lines=2, least=32)
        _text(d, "Replaced", 34, 312, _ACCENT + (255,), lines=1)
        size = 50 if len(reel.counts) <= 4 else 40
        for i, line in enumerate(reel.counts):
            _text(d, line, size, 376 + int(i * size * 1.25), _INK + (255,), lines=1)

    yield from _card_frames(CARD, reel.clips[0], title)
    for c in reel.clips:
        yield from _clip_frames(c)
    for k, c in enumerate(reel.callouts, 1):
        yield from _callout_frames(c, k, len(reel.callouts))
    yield from _card_frames(CARD, reel.clips[-1], end, last=True)


def render(reel, out, cancel=None, progress=None):
    """Draw *reel* into the .mp4 *out*: H.264 and AAC a browser plays while it loads.  *out* is only replaced by a
    finished video; a cancel or a fault leaves it as it was."""
    from .audio import _CREATE_FLAGS, find_ffmpeg

    def check():
        if cancel is not None and cancel():
            raise Cancelled()

    say = progress or (lambda frac, text: None)
    say(0.0, "Mixing the sound...")
    folder = os.path.dirname(os.path.abspath(out))
    fd, tmp = tempfile.mkstemp(prefix=".share-reel-", suffix=".mp4", dir=folder)
    os.close(fd)
    work = pad_temp.mkdtemp(prefix="pad_reel_")
    proc = None
    tail = bytearray()
    try:
        wav = os.path.join(work, "sound.wav")
        _write_wav(wav, _mix(reel, check))
        cmd = [find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (WIDTH, HEIGHT), "-r", str(FPS), "-i", "-",
               "-i", wav, "-map", "0:v", "-map", "1:a",
               "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p",
               "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
               "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-f", "mp4", tmp]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=_CREATE_FLAGS)
        drain = threading.Thread(target=lambda: tail.extend(proc.stderr.read()), daemon=True)
        drain.start()
        total = max(1, int(reel.seconds * FPS))
        it = frames(reel)
        try:
            for i, frame in enumerate(it):
                check()
                proc.stdin.write(frame.tobytes())
                if i % 10 == 0:
                    say(min(1.0, i / total), "Drawing the video...")
            proc.stdin.close()
        except OSError:                                 # ffmpeg went away: its own words say why
            pass
        finally:
            it.close()
        code = proc.wait(timeout=120)
        drain.join(5)
        if code:
            raise ReelError("ffmpeg could not write the video:\n%s"
                            % (tail.decode("utf-8", "replace").strip()[-600:] or "error %d" % code))
        check()
        os.replace(tmp, out)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        shutil.rmtree(work, ignore_errors=True)
        try:
            os.remove(tmp)
        except OSError:
            pass
    say(1.0, "Drawing the video...")
    return out


def make(project, mfr, out, title="", card="", assets=None, cancel=None, progress=None):
    """:func:`plan` and :func:`render` in one; the :class:`Reel` that was drawn."""
    say = progress or (lambda frac, text: None)
    reel = plan(project, mfr, title, card, assets, cancel, lambda f, t: say(0.35 * f, t))
    try:
        render(reel, out, cancel, lambda f, t: say(0.35 + 0.65 * f, t))
    finally:
        reel.close()
    return reel
