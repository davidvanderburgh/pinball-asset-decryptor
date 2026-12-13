"""PAD-2080: share a pack without the movie in it; each owner rebuilds the media from their own copy.

A modder who cuts clips, sounds and stills out of a movie or an album and packs them shares
copies of someone else's work.  A tester asked for the other way (HighVoltage, Pinside): "save a
mod script that someone else could replay in PAD with their own assets ... then only the script
needs to be distributed, and everyone can run it on their own PAD to recreate the content."

So a pack can leave that media out.  On export the modder names the folder of the movies, music
and pictures their replacements came from (their *sources*).  Every video, sound and picture in
the pack is looked for in them, whole or as a stretch of a longer file (a 5 s clip at 1:02:03 of a
two hour film).  Each one found is taken out of the pack and replaced by a recipe entry
(:data:`RECIPE`): which source it came from (name, size, length), where in it and how long, the
format it was in, and a FINGERPRINT of it.  Files not found in the sources (the modder's own
artwork, a sound they made) stay in the pack, as before.

PAD-2086: a file found in the sources may still not be a plain cut.  The fingerprints shrug off a
caption, a colour grade, a new speed or music mixed under a line, so such a file is found, but a
recipe can only cut again, never redo the edit: the owner would get the plain cut and the edit
would be lost.  So export rebuilds every found file from the modder's own source, exactly as
import will (:func:`rebuilds_alike`), and compares it with the pack's file.  One that does not
come back alike stays in the pack as the modder made it (:attr:`StripResult.changed`).

On import the owner names the folder of THEIR copies.  Their copy is another rip of the same film:
another size, codec, frame rate, maybe with or without the black bars, maybe starting a few
seconds earlier.  So nothing is found by name or by bytes alone: each entry's fingerprint is
searched for in every file of the owner's folder, the stretch found is cut out and converted to
the format the pack's file had, and the pack is rebuilt with it.  The normal import then runs on
the rebuilt pack, so everything a pack can carry (a game file's nested packs included) works.

Fingerprints say what a file looks or sounds like and nothing more; none can be played or shown:

* **Video**: ten times a second, the picture inside any black bars is shrunk to 9 x 9 grey
  pixels and reduced to 128 bits, whether each pixel is brighter than its right neighbour and
  than the one below (a "difference hash").  Bars are found per file (:func:`content_rect`), so
  a rip that kept them and one that cropped them give the same bits.  A brightness, contrast,
  size or codec change leaves most bits alone; another picture flips half of them.
* **Sound**: fifty times a second, 19 bits saying whether the loudness difference between
  neighbouring frequency bands grew or shrank since the last frame (Haitsma and Kalker's
  fingerprint, on :mod:`.original_match`'s 20 bands).  A gain, a resample or a lossy codec
  leaves most of them alone.
* **Pictures**: the same 128 bits as one video frame, of the picture inside its bars.

A stretch is found by votes (:func:`find_span`): pieces of the bits are looked up in an index
of the source's, each hit votes for where the clip would start, and the few starts with most
votes are scored by the share of bits that differ over the whole clip (:data:`VIDEO_BER`,
:data:`SOUND_BER`; two unrelated stretches differ in half).  That is a sort and a lookup, not a
slide over every position, so a two hour film is searched for hundreds of clips in seconds once
its bits are made (which costs one decode of it, kept in :func:`cache_dir`).
"""

import base64
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import zipfile
import zlib
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence

import numpy as np

from . import original_match as om
from . import pad_temp
from .audio import _CREATE_FLAGS, find_ffmpeg, parse_banner_duration

RECIPE = ".own_media.json"
KIND = "pad-own-media"
VERSION = 1

VIDEO = "video"
SOUND = "sound"
PICTURE = "picture"

VIDEO_EXTS = frozenset((".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv", ".mpg",
                        ".mpeg", ".ts", ".m2ts", ".vob", ".ogv", ".flv"))
SOUND_EXTS = frozenset((".wav", ".flac", ".aif", ".aiff", ".mp3", ".ogg", ".opus", ".m4a",
                        ".aac", ".wma"))
PICTURE_EXTS = frozenset((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tga", ".webp", ".tif",
                          ".tiff"))
MEDIA_EXTS = VIDEO_EXTS | SOUND_EXTS | PICTURE_EXTS

#: video fingerprint frames a second
V_FPS = 10.0
#: sound fingerprint frames a second (original_match's 20 ms hop)
S_FPS = float(om.FRAMES_PER_S)
#: the most a found stretch's bits may differ from the clip's (0.5 = unrelated)
VIDEO_BER = 0.20
SOUND_BER = 0.30
#: a picture's 128 bits: the most that may differ from a picture file / a video frame
PICTURE_BITS = 14
FRAME_BITS = 12
#: the least of a clip that must be fingerprintable (not black, not silence) to be looked for
MIN_VIDEO_FRAMES = 8
MIN_SOUND_FRAMES = 25
#: seconds of a clip's start fingerprinted at its own frame rate, to place the cut on a frame
HEAD_S = 1.0
#: a pixel this dark (of 255) is a bar
_BAR = 24
#: a frame with less contrast than this (grey levels, 9 x 9) has no picture to fingerprint
_FLAT = 2.0
#: a frame quieter than this (sum of the band energies) is silence
_QUIET = 0.01

_SOUND_BITS = om.N_BANDS - 1


class Cancelled(Exception):
    pass


def kind_of(name: str) -> Optional[str]:
    ext = os.path.splitext(name)[1].lower()
    if ext in VIDEO_EXTS:
        return VIDEO
    if ext in SOUND_EXTS:
        return SOUND
    if ext in PICTURE_EXTS:
        return PICTURE
    return None


# --------------------------------------------------------------------------
# bits
# --------------------------------------------------------------------------

def _popcount(x: np.ndarray) -> np.ndarray:
    if hasattr(np, "bitwise_count"):
        return np.bitwise_count(x)
    b = np.ascontiguousarray(x).view(np.uint8)
    return np.unpackbits(b).reshape(x.shape + (-1,)).sum(-1)


def _thumb_bits(t: np.ndarray):
    """``(h, v, active)`` of ``(n, 9, 9)`` grey thumbnails: 64 bits each of whether a pixel is
    brighter than the one right of it (h) and below it (v), and whether the frame has a picture."""
    t = t.astype(np.int16)
    hb = (t[:, :8, :8] > t[:, :8, 1:9]).reshape(len(t), 64)
    vb = (t[:, :8, :8] > t[:, 1:9, :8]).reshape(len(t), 64)
    w = (np.uint64(1) << np.arange(64, dtype=np.uint64))
    h = (hb.astype(np.uint64) * w).sum(1, dtype=np.uint64)
    v = (vb.astype(np.uint64) * w).sum(1, dtype=np.uint64)
    active = t.reshape(len(t), -1).std(1) >= _FLAT
    return h, v, active


def _sound_bits(e: np.ndarray, prev: Optional[np.ndarray] = None):
    """``(bits, active)`` of ``(n, N_BANDS)`` band energies; *prev* the frame before them."""
    loud = e.sum(1) > _QUIET
    le = np.log10(e + 1e-10)
    d = le[:, :-1] - le[:, 1:]
    before = np.vstack([d[:1] if prev is None else prev[None, :], d[:-1]])
    b = (d - before) > 0
    w = (np.uint32(1) << np.arange(_SOUND_BITS, dtype=np.uint32))
    bits = (b.astype(np.uint32) * w).sum(1, dtype=np.uint32)
    return bits, loud, d[-1] if len(d) else prev


def _pack(a: np.ndarray) -> str:
    return base64.b64encode(zlib.compress(np.ascontiguousarray(a).tobytes(), 9)).decode("ascii")


def _unpack(s: str, dtype) -> np.ndarray:
    return np.frombuffer(zlib.decompress(base64.b64decode(s)), dtype=dtype).copy()


@dataclass
class Prints:
    """A file's fingerprint: *h*/*v* (video, pictures: uint64 per frame) or *bits* (sound:
    uint32 per frame), *active* per frame, *fps*; *head* the first :data:`HEAD_S` of a clip's
    h-bits at its own *head_fps*."""
    kind: str
    fps: float = 0.0
    h: Optional[np.ndarray] = None
    v: Optional[np.ndarray] = None
    bits: Optional[np.ndarray] = None
    active: Optional[np.ndarray] = None
    head: Optional[np.ndarray] = None
    head_fps: float = 0.0

    def __len__(self):
        a = self.bits if self.kind == SOUND else self.h
        return 0 if a is None else len(a)

    def to_json(self):
        d = {"kind": self.kind, "fps": self.fps, "active": _pack(np.packbits(self.active))}
        if self.kind == SOUND:
            d["bits"] = _pack(self.bits.astype("<u4"))
        else:
            d["h"] = _pack(self.h.astype("<u8"))
            d["v"] = _pack(self.v.astype("<u8"))
        if self.head is not None and len(self.head):
            d["head"] = _pack(self.head.astype("<u8"))
            d["head_fps"] = self.head_fps
        return d

    @classmethod
    def from_json(cls, d):
        p = cls(kind=d["kind"], fps=float(d.get("fps") or 0.0))
        if p.kind == SOUND:
            p.bits = _unpack(d["bits"], "<u4").astype(np.uint32)
            n = len(p.bits)
        else:
            p.h = _unpack(d["h"], "<u8").astype(np.uint64)
            p.v = _unpack(d["v"], "<u8").astype(np.uint64)
            n = len(p.h)
        p.active = np.unpackbits(_unpack(d["active"], np.uint8))[:n].astype(bool)
        if d.get("head"):
            p.head = _unpack(d["head"], "<u8").astype(np.uint64)
            p.head_fps = float(d.get("head_fps") or 0.0)
        return p

    def save(self, path):
        arrs = {"active": self.active}
        for k in ("h", "v", "bits", "head"):
            a = getattr(self, k)
            if a is not None:
                arrs[k] = a
        tmp = path + ".tmp.npz"
        np.savez(tmp, kind=np.array(self.kind), fps=np.array(self.fps),
                 head_fps=np.array(self.head_fps), **arrs)
        os.replace(tmp, path)

    @classmethod
    def load(cls, path):
        with np.load(path, allow_pickle=False) as z:
            p = cls(kind=str(z["kind"]), fps=float(z["fps"]), head_fps=float(z["head_fps"]))
            for k in ("h", "v", "bits", "head", "active"):
                if k in z.files:
                    setattr(p, k, z[k])
        return p


# --------------------------------------------------------------------------
# reading files
# --------------------------------------------------------------------------

def _ffmpeg():
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("need ffmpeg to read video and sound")
    return ff


_STREAM_V = re.compile(r"Video: (\w+)[^\n]*?, (\d{2,5})x(\d{2,5})")
_FPS_RE = re.compile(r"([\d.]+) (?:fps|tbr)")
_STREAM_A = re.compile(r"Audio: (\w+)[^\n]*?(\d+) Hz, ([^,\n]+)(?:, (\w+))?")


@dataclass
class Info:
    """What ffmpeg's banner says of a file."""
    duration: float = 0.0
    vcodec: str = ""
    width: int = 0
    height: int = 0
    fps: float = 0.0
    acodec: str = ""
    rate: int = 0
    channels: int = 0
    sample_fmt: str = ""

    @property
    def has_video(self):
        return bool(self.vcodec) and self.width > 0

    @property
    def has_audio(self):
        return bool(self.acodec)


def probe(path: str) -> Info:
    r = subprocess.run([_ffmpeg(), "-hide_banner", "-nostdin", "-i", path], capture_output=True,
                       timeout=60, creationflags=_CREATE_FLAGS)
    text = (r.stderr or b"").decode("utf-8", "replace")
    info = Info(duration=parse_banner_duration(text) or 0.0)
    for line in text.splitlines():
        if "Video:" in line and not info.vcodec and "attached pic" not in line:
            m = _STREAM_V.search(line)
            if m:
                info.vcodec, info.width, info.height = m.group(1), int(m.group(2)), int(m.group(3))
                f = _FPS_RE.search(line)
                info.fps = float(f.group(1)) if f else 0.0
        elif "Audio:" in line and not info.acodec:
            m = _STREAM_A.search(line)
            if m:
                info.acodec, info.rate = m.group(1), int(m.group(2))
                info.channels = om._channels(m.group(3))
                info.sample_fmt = m.group(4) or ""
    return info


def _run_pipe(cmd, frame_bytes, on_chunk, cancel=None):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            stdin=subprocess.DEVNULL, creationflags=_CREATE_FLAGS)
    left = b""
    try:
        while True:
            if cancel and cancel():
                proc.kill()
                raise Cancelled()
            buf = proc.stdout.read(frame_bytes * 512)
            if not buf:
                break
            buf = left + buf
            n = len(buf) // frame_bytes * frame_bytes
            left = buf[n:]
            if n:
                on_chunk(buf[:n])
    finally:
        proc.stdout.close()
        proc.wait()


def content_rect(path: str, info: Info, cancel=None):
    """``(w, h, x, y)`` of the picture inside *path*'s black bars, from frames across it."""
    w, h = info.width, info.height
    if w <= 0 or h <= 0:
        return None
    sw = 160
    sh = max(2, int(round(sw * h / w)))
    dur = info.duration or 0.0
    if dur > 20:
        times = [dur * (i + 0.5) / 24 for i in range(24)]
    else:
        times = [None]
    acc = None
    for t in times:
        if cancel and cancel():
            raise Cancelled()
        cmd = [_ffmpeg(), "-v", "error", "-nostdin"]
        if t is not None:
            cmd += ["-ss", "%.3f" % t]
        cmd += ["-i", path, "-an", "-sn", "-dn"]
        cmd += ["-frames:v", "8"] if t is not None else ["-t", "60"]
        vf = "fps=4,scale=%d:%d:flags=area" % (sw, sh)
        cmd += ["-vf", vf, "-f", "rawvideo", "-pix_fmt", "gray", "-"]
        r = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=_CREATE_FLAGS)
        data = r.stdout or b""
        n = len(data) // (sw * sh)
        if not n:
            continue
        m = np.frombuffer(data[:n * sw * sh], np.uint8).reshape(n, sh, sw).max(0)
        acc = m if acc is None else np.maximum(acc, m)
    if acc is None:
        return (w, h, 0, 0)
    return _rect_of(acc, w, h)


def _rect_of(img: np.ndarray, w: int, h: int):
    """Scale the lit rows / columns of a small grey max-image back to the file's pixels."""
    sh, sw = img.shape
    rows = np.where(img.max(1) > _BAR)[0]
    cols = np.where(img.max(0) > _BAR)[0]
    if not len(rows) or not len(cols):
        return (w, h, 0, 0)
    y0, y1 = rows[0] / sh, (rows[-1] + 1) / sh
    x0, x1 = cols[0] / sw, (cols[-1] + 1) / sw
    # a bar must be more than a sliver to count: a dark first row of pixels is picture
    if y0 < 0.02:
        y0 = 0.0
    if y1 > 0.98:
        y1 = 1.0
    if x0 < 0.02:
        x0 = 0.0
    if x1 > 0.98:
        x1 = 1.0
    x, y = int(round(x0 * w)) // 2 * 2, int(round(y0 * h)) // 2 * 2
    cw = max(2, int(round((x1 - x0) * w)) // 2 * 2)
    ch = max(2, int(round((y1 - y0) * h)) // 2 * 2)
    return (min(cw, w - x), min(ch, h - y), x, y)


def _thumbs(path, rect, fps=None, start=None, dur=None, cancel=None):
    """``(n, 9, 9)`` grey thumbnails of the picture inside *rect*; *fps* None = every frame."""
    vf = []
    if fps:
        vf.append("fps=%g" % fps)
    if rect:
        vf.append("crop=%d:%d:%d:%d" % rect)
    vf.append("scale=9:9:flags=area")
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-skip_loop_filter", "all"]
    if start:
        cmd += ["-ss", "%.3f" % max(0.0, start)]
    cmd += ["-i", path]
    if dur:
        cmd += ["-t", "%.3f" % dur]
    cmd += ["-an", "-sn", "-dn", "-vf", ",".join(["setpts=PTS-STARTPTS"] + vf),
            "-f", "rawvideo", "-pix_fmt", "gray", "-"]
    out = []
    _run_pipe(cmd, 81, out.append, cancel)
    data = b"".join(out)
    return np.frombuffer(data, np.uint8).reshape(-1, 9, 9)


def video_prints(path, info=None, rect=None, head=False, cancel=None) -> Optional[Prints]:
    info = info or probe(path)
    if not info.has_video:
        return None
    rect = rect or content_rect(path, info, cancel)
    t = _thumbs(path, rect, fps=V_FPS, cancel=cancel)
    if not len(t):
        return None
    h, v, act = _thumb_bits(t)
    p = Prints(VIDEO, fps=V_FPS, h=h, v=v, active=act)
    if head and info.fps > 0:
        ht = _thumbs(path, rect, dur=HEAD_S, cancel=cancel)
        if len(ht):
            p.head, p.head_fps = _thumb_bits(ht)[0], info.fps
    return p


def sound_prints(path, start=None, dur=None, cancel=None) -> Optional[Prints]:
    hop, win = om._HOP, om._WIN
    cmd = [_ffmpeg(), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", "%.3f" % start]
    cmd += ["-i", path]
    if dur:
        cmd += ["-t", "%.3f" % dur]
    cmd += ["-vn", "-sn", "-dn", "-ac", "1", "-ar", str(om.SOUND_RATE), "-f", "s16le", "-"]
    bits, act = [], []
    state = {"tail": np.zeros(0, np.float32), "prev": None}

    def chunk(buf):
        x = np.frombuffer(buf, "<i2").astype(np.float32) / 32768.0
        x = np.concatenate([state["tail"], x])
        n = (len(x) - win) // hop + 1 if len(x) >= win else 0
        if n <= 0:
            state["tail"] = x
            return
        fr = np.lib.stride_tricks.sliding_window_view(x, win)[::hop][:n]
        e = (np.abs(np.fft.rfft(fr * om._HANN, axis=1)) ** 2).astype(np.float32) @ om._BANDS
        b, a, state["prev"] = _sound_bits(e, state["prev"])
        bits.append(b)
        act.append(a)
        state["tail"] = x[n * hop:]

    _run_pipe(cmd, 2, chunk, cancel)
    if not bits:
        return None
    return Prints(SOUND, fps=S_FPS, bits=np.concatenate(bits), active=np.concatenate(act))


def _picture_grey(img):
    """``(9x9 grey of the picture inside its bars, rect, opaque)`` of a PIL image."""
    from PIL import Image
    opaque = True
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        a = np.asarray(img.convert("RGBA"))[..., 3]
        opaque = bool(a.min() >= 250)
    g = img.convert("L")
    w, h = g.size
    small = np.asarray(g.resize((160, max(2, int(round(160 * h / w)))), Image.BOX))
    rect = _rect_of(small, w, h)
    cw, ch, x, y = rect
    t = np.asarray(g.crop((x, y, x + cw, y + ch)).resize((9, 9), Image.BOX))
    return t, rect, opaque


def picture_prints(path) -> Optional[Prints]:
    from PIL import Image
    try:
        with Image.open(path) as im:
            im.load()
            t, _rect, _opaque = _picture_grey(im)
    except Exception:                                            # noqa: BLE001
        return None
    h, v, act = _thumb_bits(t[None])
    return Prints(PICTURE, h=h, v=v, active=act)


def picture_opaque(path) -> bool:
    from PIL import Image
    try:
        with Image.open(path) as im:
            im.load()
            return _picture_grey(im)[2]
    except Exception:                                            # noqa: BLE001
        return False


# --------------------------------------------------------------------------
# searching
# --------------------------------------------------------------------------

@dataclass
class Hit:
    """Where a clip was found: *index* of the file in the library, *start* seconds into it,
    *ber* the share of bits that differ (or, for a picture, how many)."""
    index: int
    start: float
    ber: float
    whole: bool = False


def _chunks(nbits):
    if nbits == 64:
        return [(0, 16), (16, 16), (32, 16), (48, 16)]
    return [(0, 10), (10, nbits - 10)]


def find_span(q: np.ndarray, qa: np.ndarray, s: np.ndarray, sa: np.ndarray, nbits: int,
              qv=None, sv=None, keep=6):
    """``[(offset, ber)]``, best first: where in *s* the frames *q* start, by votes of bit
    pieces then the share of differing bits over every frame both have a picture / sound in.
    *qv*/*sv*, when given, are second words scored with the first (video's v-bits)."""
    m, n = len(q), len(s)
    if m == 0 or n < m // 2 or not qa.any():
        return []
    qi = np.where(qa)[0]
    if len(qi) > 400:
        qi = qi[np.linspace(0, len(qi) - 1, 400).astype(int)]
    votes = np.zeros(n + m, np.int32)
    s_ok = sa
    for lo, width in _chunks(nbits):
        mask = (1 << width) - 1
        sv_ = ((s >> type(s[0])(lo)) & type(s[0])(mask)).astype(np.int64)
        sv_[~s_ok] = -1
        order = np.argsort(sv_, kind="stable")
        ss = sv_[order]
        qv_ = ((q[qi] >> type(q[0])(lo)) & type(q[0])(mask)).astype(np.int64)
        a = np.searchsorted(ss, qv_, "left")
        b = np.searchsorted(ss, qv_, "right")
        cnt = b - a
        cap = max(64, 8 * n >> width)
        use = (cnt > 0) & (cnt <= cap)
        if not use.any():
            continue
        a, cnt, qq = a[use], cnt[use], qi[use]
        tot = int(cnt.sum())
        if tot > 30_000_000:
            continue
        starts = np.repeat(a - np.concatenate([[0], np.cumsum(cnt)[:-1]]), cnt) + np.arange(tot)
        pos = order[starts]
        off = pos - np.repeat(qq, cnt) + m
        votes += np.bincount(off, minlength=n + m).astype(np.int32)[:n + m]
    if not votes.any():
        return []
    top = np.argsort(votes)[::-1][:keep]
    out = []
    seen = set()
    for t in top:
        if votes[t] <= 0:
            break
        for off in (t - m - 1, t - m, t - m + 1):
            if off in seen:
                continue
            seen.add(off)
            ber = _ber_at(q, qa, s, sa, nbits, off, qv, sv)
            if ber is not None:
                out.append((int(off), ber))
    out.sort(key=lambda x: x[1])
    return out


def _ber_at(q, qa, s, sa, nbits, off, qv=None, sv=None):
    m, n = len(q), len(s)
    lo, hi = max(0, -off), min(m, n - off)
    if hi - lo < max(1, int(m * 0.9)):
        return None
    both = qa[lo:hi] & sa[off + lo:off + hi]
    if both.sum() < max(1, int(qa.sum() * 0.6)):
        return None
    d = _popcount(q[lo:hi][both] ^ s[off + lo:off + hi][both]).astype(np.int64).sum()
    bits = int(both.sum()) * nbits
    if qv is not None:
        d += _popcount(qv[lo:hi][both] ^ sv[off + lo:off + hi][both]).astype(np.int64).sum()
        bits += int(both.sum()) * 64
    return float(d) / bits


@dataclass
class Entry:
    """A file of a library: its path, what it holds and its fingerprints."""
    path: str
    size: int
    info: Info
    video: Optional[Prints] = None
    sound: Optional[Prints] = None
    picture: Optional[Prints] = None
    rect: Optional[tuple] = None


def cache_dir():
    base = os.environ.get("PAD_OWN_MEDIA_CACHE")
    if base:
        return base
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "pinball_decryptor", "own_media")


def _cache_key(path, st, what):
    return hashlib.sha1(("%d|%s|%d|%d|%s" % (VERSION, os.path.normcase(os.path.abspath(path)),
                                              st.st_size, st.st_mtime_ns, what)).encode("utf-8")
                        ).hexdigest()


def _cached(path, what, make):
    try:
        st = os.stat(path)
    except OSError:
        return None
    folder = cache_dir()
    p = os.path.join(folder, _cache_key(path, st, what) + ".npz")
    if os.path.isfile(p):
        try:
            return Prints.load(p)
        except Exception:                                        # noqa: BLE001
            pass
    pr = make()
    if pr is not None:
        try:
            os.makedirs(folder, exist_ok=True)
            pr.save(p)
        except OSError:
            pass
    return pr


def list_media(roots: Sequence[str], cancel=None) -> List[str]:
    paths, _skipped = om.list_files(roots, MEDIA_EXTS, cancel=cancel)
    return paths


class Library:
    """Fingerprints of every media file under some folders, made once and searched often."""

    def __init__(self, roots: Sequence[str], log_cb=None, progress_cb=None, cancel=None,
                 want=(VIDEO, SOUND, PICTURE)):
        self.roots = list(roots)
        self.entries: List[Entry] = []
        self._cat: Dict[str, tuple] = {}
        paths = list_media(self.roots, cancel)
        for i, p in enumerate(paths):
            if progress_cb:
                progress_cb(i, len(paths), "Reading %d of %d: %s" % (i + 1, len(paths),
                                                                      os.path.basename(p)))
            if cancel and cancel():
                raise Cancelled()
            try:
                e = self._read(p, want, cancel)
            except Cancelled:
                raise
            except Exception as err:                             # noqa: BLE001
                if log_cb:
                    log_cb("Could not read %s: %s" % (p, err), "warning")
                continue
            if e is not None:
                self.entries.append(e)
        if progress_cb:
            progress_cb(len(paths), len(paths), "Read %d file(s)" % len(paths))

    def _read(self, p, want, cancel):
        k = kind_of(p)
        size = os.path.getsize(p)
        if k == PICTURE:
            if PICTURE not in want:
                return None
            pr = _cached(p, "picture", lambda: picture_prints(p))
            return Entry(p, size, Info(), picture=pr) if pr is not None else None
        info = probe(p)
        e = Entry(p, size, info)
        if info.has_video and k == VIDEO and (VIDEO in want or PICTURE in want):
            e.rect = content_rect(p, info, cancel)
            e.video = _cached(p, "video|%s" % (e.rect,),
                              lambda: video_prints(p, info, e.rect, cancel=cancel))
        if info.has_audio and SOUND in want:
            e.sound = _cached(p, "sound", lambda: sound_prints(p, cancel=cancel))
        return e if (e.video is not None or e.sound is not None) else None

    def _concat(self, what):
        """All the library's fingerprints of one kind end to end, with each file's first frame."""
        if what in self._cat:
            return self._cat[what]
        parts, starts, idx = [], [], []
        n = 0
        for i, e in enumerate(self.entries):
            pr = e.video if what == VIDEO else e.sound
            if pr is None or not len(pr):
                continue
            parts.append(pr)
            starts.append(n)
            idx.append(i)
            n += len(pr) + 1          # one frame of nothing between files
        if not parts:
            res = None
        elif what == VIDEO:
            h = np.concatenate([np.append(p.h, np.uint64(0)) for p in parts])
            v = np.concatenate([np.append(p.v, np.uint64(0)) for p in parts])
            a = np.concatenate([np.append(p.active, False) for p in parts])
            res = (h, v, a, np.array(starts), idx, parts)
        else:
            b = np.concatenate([np.append(p.bits, np.uint32(0)) for p in parts])
            a = np.concatenate([np.append(p.active, False) for p in parts])
            res = (b, None, a, np.array(starts), idx, parts)
        self._cat[what] = res
        return res

    def find(self, pr: Prints) -> Optional[Hit]:
        """Where *pr* (a clip's, a sound's or a picture's fingerprint) is in this library."""
        if pr.kind == PICTURE:
            return self._find_picture(pr)
        cat = self._concat(pr.kind)
        if cat is None:
            return None
        s, sv, sa, starts, idx, parts = cat
        nbits = 64 if pr.kind == VIDEO else _SOUND_BITS
        q = pr.h if pr.kind == VIDEO else pr.bits
        qv = pr.v if pr.kind == VIDEO else None
        need = MIN_VIDEO_FRAMES if pr.kind == VIDEO else MIN_SOUND_FRAMES
        if int(pr.active.sum()) < need:
            return None
        limit = VIDEO_BER if pr.kind == VIDEO else SOUND_BER
        for off, ber in find_span(q, pr.active, s, sa, nbits, qv, sv):
            if ber > limit:
                break
            j = int(np.searchsorted(starts, off, "right")) - 1
            if j < 0:
                continue
            k = off - starts[j]
            ln = len(parts[j])
            if k < -2 or k + len(q) > ln + 2:
                continue              # runs across two files
            fps = parts[j].fps
            whole = abs(k) <= 1 and abs(ln - len(q)) <= max(2, 0.02 * ln)
            return Hit(idx[j], max(0.0, k / fps), ber, whole)
        return None

    def _find_picture(self, pr: Prints):
        if not pr.active.any():
            return None
        best = None
        for i, e in enumerate(self.entries):
            if e.picture is None:
                continue
            d = int(_popcount(e.picture.h ^ pr.h)[0]) + int(_popcount(e.picture.v ^ pr.v)[0])
            if d <= PICTURE_BITS and (best is None or d < best.ber):
                best = Hit(i, 0.0, d, True)
        if best is not None:
            return best
        cat = self._concat(VIDEO)
        if cat is None:
            return None
        s, sv, sa, starts, idx, parts = cat
        d = _popcount(s ^ pr.h[0]).astype(np.int32) + _popcount(sv ^ pr.v[0]).astype(np.int32)
        d[~sa] = 999
        k = int(np.argmin(d))
        if d[k] > FRAME_BITS:
            return None
        j = int(np.searchsorted(starts, k, "right")) - 1
        return Hit(idx[j], (k - starts[j]) / parts[j].fps, int(d[k]), False)

    def refine(self, hit: Hit, pr: Prints, cancel=None) -> float:
        """*hit*'s start placed on the frame the clip's first second matches best."""
        e = self.entries[hit.index]
        if pr.kind != VIDEO or pr.head is None or not len(pr.head) or e.info.fps <= 0:
            return hit.start
        w0 = max(0.0, hit.start - 0.3)
        t = _thumbs(e.path, e.rect, start=w0, dur=0.6 + HEAD_S, cancel=cancel)
        if not len(t):
            return hit.start
        sh = _thumb_bits(t)[0]
        fs, fm = e.info.fps, pr.head_fps
        ks = np.arange(len(pr.head))
        best, best_d = hit.start, None
        for i0 in range(len(sh)):
            j = i0 + np.round(ks / fm * fs).astype(int)
            ok = j < len(sh)
            if ok.sum() < len(ks) * 0.8:
                break
            d = float(_popcount(sh[j[ok]] ^ pr.head[ks[ok]]).mean())
            if best_d is None or d < best_d:
                best, best_d = w0 + i0 / fs, d
        return best


# --------------------------------------------------------------------------
# a file's fingerprint and format, for the recipe
# --------------------------------------------------------------------------

def _sha1(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _rms_db(path, start=None, dur=None):
    cmd = [_ffmpeg(), "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", "%.3f" % start]
    cmd += ["-i", path]
    if dur:
        cmd += ["-t", "%.3f" % dur]
    cmd += ["-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"]
    r = subprocess.run(cmd, capture_output=True, timeout=300, creationflags=_CREATE_FLAGS)
    x = np.frombuffer((r.stdout or b"")[: len(r.stdout or b"") // 2 * 2], "<i2").astype(np.float64)
    if not len(x):
        return None
    ms = float((x * x).mean()) / (32768.0 ** 2)
    return 10 * np.log10(ms) if ms > 1e-12 else None


def member_prints(path, kind, cancel=None):
    """``(prints, info, extra)`` of a pack's file, or None when it has nothing to look for."""
    if kind == PICTURE:
        if not picture_opaque(path):
            return None        # see-through: the modder cut it out, it is their own work
        pr = picture_prints(path)
        if pr is None or not pr.active.any():
            return None
        from PIL import Image
        with Image.open(path) as im:
            im.load()
            size, mode = im.size, im.mode
            rect = list(_picture_grey(im)[1])
        return pr, Info(width=size[0], height=size[1]), {"mode": mode, "rect": rect}
    info = probe(path)
    if kind == VIDEO:
        if not info.has_video:
            return None
        pr = video_prints(path, info, head=True, cancel=cancel)
        if pr is None or int(pr.active.sum()) < MIN_VIDEO_FRAMES:
            return None
        return pr, info, {}
    if not info.has_audio:
        return None
    pr = sound_prints(path, cancel=cancel)
    if pr is None or int(pr.active.sum()) < MIN_SOUND_FRAMES:
        return None
    return pr, info, {"rms_db": _rms_db(path)}


def _info_json(info: Info):
    return {k: getattr(info, k) for k in ("duration", "vcodec", "width", "height", "fps",
                                           "acodec", "rate", "channels", "sample_fmt")}


# --------------------------------------------------------------------------
# export: take the media found in the sources out of a pack
# --------------------------------------------------------------------------

def _say(log_cb):
    return log_cb or (lambda *a, **k: None)


@dataclass
class StripResult:
    left_out: List[str] = field(default_factory=list)
    kept: List[str] = field(default_factory=list)
    #: found in the sources, but changed after the cut (kept in the pack too)
    changed: List[str] = field(default_factory=list)
    sources: List[dict] = field(default_factory=list)


def strip_zip(zip_path, sources: Sequence[str], log_cb=None, progress_cb=None, cancel=None,
              library: Optional[Library] = None) -> StripResult:
    """Rewrite the pack *zip_path* in place without the media found in *sources* (folders),
    with a recipe for each (and the same inside every zip it holds: a game file's packs)."""
    say = _say(log_cb)
    lib = library or Library(sources, log_cb, progress_cb, cancel)
    if not lib.entries:
        raise ValueError("No video, sound or picture files found in %s."
                         % ", ".join(sources))
    res = StripResult()
    src_ix: Dict[int, int] = {}
    _strip_one(zip_path, lib, res, src_ix, "", say, progress_cb, cancel)
    return res


# --------------------------------------------------------------------------
# export: does the recipe give the pack's file back? (PAD-2086)
# --------------------------------------------------------------------------
# The fingerprints are made to shrug off a re-encode, a resize and a grade, so a clip the modder
# changed (a caption, a logo, black and white, slow motion, music under a line) is still found in
# the film.  Its recipe would then rebuild the plain cut, and the change would be lost on import.
# So each found file is rebuilt from the modder's own source exactly as an import would rebuild it,
# and left out only when that comes back alike; otherwise it stays in the pack.

#: grey frames compared at this size and rate
_CHECK_W, _CHECK_H, _CHECK_FPS = 192, 108, 10
#: a pixel differs when its grey level moved by more than this (of 255)
_CHECK_LEVEL = 40
#: a frame differs when, in one block of _CHECK_BLOCK pixels, more than this share of them did
#: (measured on a real film: a plain re-cut tops out near 0.47, a caption, black and white or a
#: new speed pass it on more than half the frames)
_CHECK_PIXELS = 0.5
_CHECK_BLOCK = (9, 8)
#: the rebuild is alike when no more than this share of the frames differ
_CHECK_FRAMES = 0.10
#: a band moved when, gain matched, it is this many dB from the file's
_CHECK_SOUND_DB = 6.0
#: a sound frame differs when more than this share of its bands moved _CHECK_SOUND_DB or more
#: (measured on a real film: a plain line in wav, ogg or mp3 1% of frames, music under it 79%,
#: an echo 41%)
_CHECK_BANDS = 0.05
#: the rebuild's length may differ from the file's by this much (s) before it is not alike
_CHECK_LENGTH_S = 0.25


def _check_frames(path, cancel=None) -> np.ndarray:
    """The picture inside *path*'s black bars, _CHECK_FPS a second, as _CHECK_W x _CHECK_H colour
    pixels (a pack's clip may keep bars its rebuild fills, or squeeze the picture another way)."""
    n = _CHECK_W * _CHECK_H * 3
    info = probe(path)
    rect = content_rect(path, info, cancel)
    vf = ["fps=%d" % _CHECK_FPS]
    if rect:
        vf.append("crop=%d:%d:%d:%d" % rect)
    vf.append("scale=%d:%d:flags=area,format=rgb24" % (_CHECK_W, _CHECK_H))
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-i", path, "-an", "-sn", "-dn",
           "-vf", ",".join(vf), "-f", "rawvideo", "-"]
    out = []
    _run_pipe(cmd, n, lambda buf: out.append(np.frombuffer(buf, np.uint8)), cancel)
    if not out:
        return np.zeros((0, _CHECK_H, _CHECK_W, 3), np.uint8)
    a = np.concatenate(out)
    return a[:len(a) // n * n].reshape(-1, _CHECK_H, _CHECK_W, 3)


def _check_picture(path) -> np.ndarray:
    from PIL import Image
    img = Image.open(path)
    img.load()
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        back = Image.new("RGBA", img.size, (0, 0, 0, 255))
        img = Image.alpha_composite(back, img)
    return np.asarray(img.convert("RGB").resize((_CHECK_W, _CHECK_H), Image.BILINEAR),
                      np.uint8)[None]


def _worst_block(d: np.ndarray) -> np.ndarray:
    """For each frame of *d* (moved pixels, True/False), the share of the most moved block."""
    bh, bw = _CHECK_BLOCK
    n, h, w = d.shape
    d = d[:, :h // bh * bh, :w // bw * bw].reshape(n, h // bh, bh, w // bw, bw)
    return d.mean(axis=(2, 4)).max(axis=(1, 2))


def frame_misses(a: np.ndarray, b: np.ndarray, slack: int = 2) -> np.ndarray:
    """For each of *a*'s frames, against the best of *b*'s frames within *slack* frames of it, the
    share of pixels in its most moved block that are more than _CHECK_LEVEL (in any colour) outside
    the range of the pixel's neighbours there (1.0 where there are none).  A re-encode or a rescale
    shifts fine detail by a fraction of a pixel, which the neighbours cover; a caption, a logo or
    a grade moves a patch of the picture wholesale."""
    out = np.ones(len(a), np.float32)
    near = [_near_range(f) for f in b]
    for i in range(len(a)):
        lo, hi = max(0, i - slack), min(len(b), i + slack + 1)
        if lo >= hi:
            continue
        x = a[i].astype(np.int16)
        d = np.stack([(np.maximum(x - hi_, lo_ - x) > _CHECK_LEVEL).any(axis=-1)
                      for lo_, hi_ in near[lo:hi]])
        out[i] = float(_worst_block(d).min())
    return out


def _near_range(f: np.ndarray):
    """The least and most of each pixel's 3 x 3 neighbourhood in frame *f* (per colour)."""
    f = f.astype(np.int16)
    p = np.pad(f, ((1, 1), (1, 1), (0, 0)), mode="edge")
    h, w = f.shape[:2]
    st = np.stack([p[dy:dy + h, dx:dx + w] for dy in range(3) for dx in range(3)])
    return st.min(axis=0), st.max(axis=0)


def frames_differ(a: np.ndarray, b: np.ndarray, slack: int = 2) -> float:
    """The share of *a*'s frames with no frame of *b* within *slack* frames that looks the same."""
    if not len(a) or not len(b):
        return 1.0
    return float((frame_misses(a, b, slack) > _CHECK_PIXELS).mean())


def _band_db(path, cancel=None) -> np.ndarray:
    """*path*'s sound as band levels (dB) 50 times a second, on original_match's bands."""
    hop, win = om._HOP, om._WIN
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-i", path, "-vn", "-sn", "-dn", "-ac", "1",
           "-ar", str(om.SOUND_RATE), "-f", "s16le", "-"]
    raw = []
    _run_pipe(cmd, 2, lambda buf: raw.append(buf), cancel)
    x = np.frombuffer(b"".join(raw), "<i2").astype(np.float32) / 32768.0
    if len(x) < win:
        return np.zeros((0, om._BANDS.shape[1]), np.float32)
    fr = np.lib.stride_tricks.sliding_window_view(x, win)[::hop]
    e = (np.abs(np.fft.rfft(fr * om._HANN, axis=1)) ** 2).astype(np.float32) @ om._BANDS
    return 10.0 * np.log10(e + 1e-10)


def band_moves(a: np.ndarray, b: np.ndarray, slack: int = 3) -> np.ndarray:
    """For each of *a*'s loud frames, at the best of a few frames' lag and with the overall gain
    matched, the share of the bands that carry it (within 30 dB of its loudest, in either file)
    that moved _CHECK_SOUND_DB or more against *b*.  A tone or a song mixed under a line, an echo
    or a new pitch moves some of them a lot; a lossy codec or a resample moves none much."""
    if not len(a) or not len(b):
        return np.ones(1, np.float32)
    loud = a.max(axis=1) > a.max() - 50.0
    best, best_share = None, None
    for lag in range(-slack, slack + 1):
        i0, j0 = max(0, -lag), max(0, lag)
        n = min(len(a) - i0, len(b) - j0)
        if n <= 0:
            continue
        x, y, m = a[i0:i0 + n], b[j0:j0 + n], loud[i0:i0 + n]
        if not m.any():
            continue
        x, y = x[m], y[m]
        g = float(np.median(x - y))
        d = np.abs(x - y - g)
        top = np.maximum(x.max(axis=1, keepdims=True), y.max(axis=1, keepdims=True) + g)
        w = (x > top - 30.0) | (y + g > top - 30.0)
        moved = ((d > _CHECK_SOUND_DB) & w).sum(axis=1) / np.maximum(1, w.sum(axis=1))
        share = float((moved > _CHECK_BANDS).mean())
        if best_share is None or share < best_share:
            best, best_share = moved, share
    return best if best is not None else np.ones(1, np.float32)


def sounds_differ(a: np.ndarray, b: np.ndarray, slack: int = 3) -> float:
    """The share of *a*'s loud frames that sound unlike *b*'s (see :func:`band_moves`)."""
    if not len(a) or not len(b):
        return 1.0
    # a rebuild much shorter or longer than the file is not the file
    if abs(len(a) - len(b)) / S_FPS > _CHECK_LENGTH_S:
        return 1.0
    return float((band_moves(a, b, slack) > _CHECK_BANDS).mean())


def rebuilds_alike(ent, member_path, lib: "Library", cancel=None) -> bool:
    """True when *ent*'s recipe, made from *lib* (the modder's sources), gives back a file that
    looks and sounds like *member_path*, the pack's own file."""
    kind = ent["kind"]
    work = pad_temp.mkdtemp(prefix="pad-ownmedia-check-")
    try:
        dst = os.path.join(work, "rebuilt" + os.path.splitext(member_path)[1].lower())
        try:
            if not _make(ent, lib, dst, cancel):
                return False
        except Cancelled:
            raise
        except Exception:                                        # noqa: BLE001
            return False
        if _sha1(dst) == ent.get("sha1"):
            return True
        if kind == PICTURE:
            return frames_differ(_check_picture(member_path), _check_picture(dst), 0) == 0.0
        if kind == VIDEO:
            a, b = _check_frames(member_path, cancel), _check_frames(dst, cancel)
            if abs(len(a) - len(b)) / _CHECK_FPS > _CHECK_LENGTH_S + 0.2:
                return False
            if frames_differ(a, b) > _CHECK_FRAMES:
                return False
            if not (ent.get("info") or {}).get("acodec"):
                return True
        return sounds_differ(_band_db(member_path, cancel), _band_db(dst, cancel)) \
            <= _CHECK_FRAMES
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _strip_one(zip_path, lib, res, src_ix, where, say, progress_cb, cancel):
    work = pad_temp.mkdtemp(prefix="pad-ownmedia-")
    try:
        with zipfile.ZipFile(zip_path) as zin:
            infos = zin.infolist()
            media = [i for i in infos if not i.is_dir() and kind_of(i.filename)
                     and i.filename != RECIPE]
            entries = []
            gone = set()
            for n, zi in enumerate(media):
                if cancel and cancel():
                    raise Cancelled()
                if progress_cb:
                    progress_cb(n, len(media), "Looking for %d of %d in your sources: %s"
                                % (n + 1, len(media), zi.filename))
                kind = kind_of(zi.filename)
                p = os.path.join(work, "m%d%s" % (n, os.path.splitext(zi.filename)[1].lower()))
                with zin.open(zi) as f, open(p, "wb") as out:
                    shutil.copyfileobj(f, out)
                got = member_prints(p, kind, cancel)
                hit = None
                if got is not None:
                    pr, info, extra = got
                    hit = lib.find(pr)
                if hit is None:
                    res.kept.append(where + zi.filename)
                    continue
                e = lib.entries[hit.index]
                start = lib.refine(hit, pr, cancel) if kind == VIDEO else hit.start
                ent = {"member": zi.filename, "kind": kind, "size": zi.file_size,
                       "sha1": _sha1(p), "info": _info_json(info),
                       "from": {"source": -1, "start": round(start, 3),
                                "whole": bool(hit.whole)},
                       "prints": pr.to_json()}
                ent.update(extra)
                if progress_cb:
                    progress_cb(n, len(media), "Checking %d of %d rebuilds from your sources: %s"
                                % (n + 1, len(media), zi.filename))
                if not rebuilds_alike(ent, p, lib, cancel):
                    # changed after the cut (a caption, a grade, slow motion...): the recipe
                    # would rebuild the plain cut and lose that, so the file stays in the pack
                    res.kept.append(where + zi.filename)
                    res.changed.append(where + zi.filename)
                    continue
                if hit.index not in src_ix:
                    src_ix[hit.index] = len(res.sources)
                    res.sources.append({"name": os.path.basename(e.path), "size": e.size,
                                        "duration": round(e.info.duration, 3)})
                ent["from"]["source"] = src_ix[hit.index]
                entries.append(ent)
                gone.add(zi.filename)
                res.left_out.append(where + zi.filename)
            nested = [i for i in infos if i.filename.lower().endswith(".zip")]
            rebuilt = {}
            for zi in nested:
                p = os.path.join(work, "z_" + os.path.basename(zi.filename))
                with zin.open(zi) as f, open(p, "wb") as out:
                    shutil.copyfileobj(f, out)
                try:
                    zipfile.ZipFile(p).close()
                except zipfile.BadZipFile:
                    continue
                before = len(res.left_out)
                _strip_one(p, lib, res, src_ix, where + zi.filename + "/", say, progress_cb,
                           cancel)
                if len(res.left_out) > before:
                    rebuilt[zi.filename] = p
            if not entries and not rebuilt:
                return
            tmp = zip_path + ".own.tmp"
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zout:
                for zi in infos:
                    if zi.filename in gone or zi.filename == RECIPE:
                        continue
                    if zi.filename in rebuilt:
                        zout.write(rebuilt[zi.filename], zi.filename,
                                   compress_type=zi.compress_type)
                        continue
                    with zin.open(zi) as f, zout.open(zi, "w") as out:
                        shutil.copyfileobj(f, out)
                zout.writestr(RECIPE, json.dumps({
                    "kind": KIND, "version": VERSION, "sources": res.sources,
                    "entries": entries, "nested": sorted(rebuilt)}, indent=1))
        os.replace(tmp, zip_path)
    finally:
        shutil.rmtree(work, ignore_errors=True)


# --------------------------------------------------------------------------
# import: rebuild them from the owner's copies
# --------------------------------------------------------------------------

def about(zip_path) -> Optional[dict]:
    """``{"sources": [...], "count": n}`` when *zip_path* is a pack that left media out."""
    try:
        with zipfile.ZipFile(zip_path) as z:
            return _about(z)
    except (OSError, zipfile.BadZipFile, ValueError, KeyError):
        return None


def _about(z):
    try:
        rec = json.loads(z.read(RECIPE).decode("utf-8"))
    except KeyError:
        return None
    if rec.get("kind") != KIND:
        return None
    ents = rec.get("entries") or []
    out = {"sources": list(rec.get("sources") or []), "count": len(ents),
           "names": [e.get("member", "") for e in ents]}
    for name in rec.get("nested") or ():
        try:
            with z.open(name) as f:
                inner = _about(zipfile.ZipFile(_Seekable(f.read())))
        except (KeyError, zipfile.BadZipFile):
            inner = None
        if inner:
            out["count"] += inner["count"]
            out["names"] += inner["names"]
            for s in inner["sources"]:
                if s not in out["sources"]:
                    out["sources"].append(s)
    return out


def _Seekable(data):
    import io
    return io.BytesIO(data)


def count_words(names):
    """"3 videos, 2 sounds and 1 picture" of the files *names*."""
    n = {VIDEO: 0, SOUND: 0, PICTURE: 0}
    for name in names:
        k = kind_of(name)
        if k:
            n[k] += 1
    parts = ["%d %s%s" % (c, k, "" if c == 1 else "s") for k, c in n.items() if c]
    if not parts:
        return "no files"
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def sources_words(ab, limit=6):
    """The sources a pack needs, one line each: "Name.mkv (1:36:12)"."""
    lines = []
    for s in ab.get("sources", [])[:limit]:
        d = float(s.get("duration") or 0)
        t = ("%d:%02d:%02d" % (d // 3600, d % 3600 // 60, d % 60) if d >= 3600 else
             "%d:%02d" % (d // 60, d % 60)) if d else ""
        lines.append("%s%s" % (s.get("name", "?"), " (%s)" % t if t else ""))
    more = len(ab.get("sources", [])) - limit
    if more > 0:
        lines.append("and %d more" % more)
    return lines


@dataclass
class RebuildResult:
    rebuilt: List[str] = field(default_factory=list)
    missing: List[str] = field(default_factory=list)
    needed: List[str] = field(default_factory=list)


def rebuild_zip(zip_path, out_path, folders: Sequence[str], log_cb=None, progress_cb=None,
                cancel=None, library: Optional[Library] = None) -> RebuildResult:
    """Write *out_path*: the pack *zip_path* with every file its recipe left out made again from
    the files in *folders*.  A file not found there stays out and is named in ``missing``."""
    say = _say(log_cb)
    lib = library or Library(folders, log_cb, progress_cb, cancel)
    res = RebuildResult()
    _rebuild_one(zip_path, out_path, lib, res, "", say, progress_cb, cancel)
    return res


def _rebuild_one(zip_path, out_path, lib, res, where, say, progress_cb, cancel):
    work = pad_temp.mkdtemp(prefix="pad-ownmedia-")
    try:
        with zipfile.ZipFile(zip_path) as zin:
            try:
                rec = json.loads(zin.read(RECIPE).decode("utf-8"))
            except KeyError:
                rec = {"entries": [], "nested": []}
            made = {}
            ents = rec.get("entries") or []
            for n, ent in enumerate(ents):
                if cancel and cancel():
                    raise Cancelled()
                name = ent["member"]
                if progress_cb:
                    progress_cb(n, len(ents), "Making %d of %d from your files: %s"
                                % (n + 1, len(ents), name))
                p = os.path.join(work, "r%d%s" % (n, os.path.splitext(name)[1].lower()))
                try:
                    ok = _make(ent, lib, p, cancel)
                except Cancelled:
                    raise
                except Exception as err:                         # noqa: BLE001
                    say("Could not make %s: %s" % (name, err), "warning")
                    ok = False
                if ok:
                    made[name] = p
                    res.rebuilt.append(where + name)
                else:
                    res.missing.append(where + name)
                    src = (rec.get("sources") or [{}] * 999)[ent.get("from", {}).get("source", 0)]
                    nm = src.get("name") if isinstance(src, dict) else None
                    if nm and nm not in res.needed:
                        res.needed.append(nm)
            nested = {}
            for name in rec.get("nested") or ():
                p_in = os.path.join(work, "zin_" + os.path.basename(name))
                p_out = os.path.join(work, "zout_" + os.path.basename(name))
                try:
                    with zin.open(name) as f, open(p_in, "wb") as out:
                        shutil.copyfileobj(f, out)
                except KeyError:
                    continue
                _rebuild_one(p_in, p_out, lib, res, where + name + "/", say, progress_cb,
                             cancel)
                nested[name] = p_out
            missing_here = {e["member"] for e in ents} - set(made)
            with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zout:
                for zi in zin.infolist():
                    if zi.filename == RECIPE:
                        continue
                    if zi.filename in nested:
                        zout.write(nested[zi.filename], zi.filename)
                        continue
                    data = zin.read(zi)
                    if missing_here and zi.filename == _MODPACK_MANIFEST:
                        data = _drop_from_manifest(data, missing_here)
                    zout.writestr(zi, data)
                for name, p in made.items():
                    zout.write(p, name)
    finally:
        shutil.rmtree(work, ignore_errors=True)


_MODPACK_MANIFEST = ".modpack.json"


def _drop_from_manifest(data, missing):
    """A mod pack's manifest without the files that could not be made (so the import neither
    expects nor counts them)."""
    try:
        man = json.loads(data.decode("utf-8"))
    except ValueError:
        return data
    files = man.get("files")
    if isinstance(files, list):
        man["files"] = [f for f in files if f not in missing]
        man["file_count"] = len(man["files"])
    return json.dumps(man, indent=2).encode("utf-8")


def _make(ent, lib: Library, dst, cancel=None) -> bool:
    kind = ent["kind"]
    pr = Prints.from_json(ent["prints"])
    info = Info(**{k: v for k, v in (ent.get("info") or {}).items()
                   if k in Info.__dataclass_fields__})
    # the very file, when the owner has it (a song bought from the same shop)
    for e in lib.entries:
        if e.size == ent.get("size") and _sha1(e.path) == ent.get("sha1"):
            shutil.copyfile(e.path, dst)
            return True
    hit = lib.find(pr)
    if hit is None:
        return False
    e = lib.entries[hit.index]
    if kind == PICTURE:
        return _make_picture(e, hit, ent, info, dst)
    start = lib.refine(hit, pr, cancel) if kind == VIDEO else hit.start
    dur = info.duration or (len(pr) / pr.fps if pr.fps else 0)
    if kind == VIDEO:
        return _make_video(e.path, start, dur, info, dst, cancel)
    return _make_sound(e.path, start, dur, info, ent.get("rms_db"), dst)


def _cut_args(start, dur):
    a = []
    if start > 0:
        a += ["-ss", "%.3f" % start]
    return a


def _make_video(src, start, dur, info: Info, dst, cancel=None) -> bool:
    from .video import VideoInfo, transcode_video_to
    ext = os.path.splitext(dst)[1].lower()
    cut = dst + ".cut.mkv"
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-y"] + _cut_args(start, dur) + [
        "-i", src, "-t", "%.3f" % dur, "-map", "0:v:0", "-map", "0:a:0?",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "12", "-pix_fmt", "yuv420p",
        "-c:a", "pcm_s16le", "-sn", "-dn", cut]
    r = subprocess.run(cmd, capture_output=True, timeout=1800, creationflags=_CREATE_FLAGS)
    if r.returncode != 0 or not os.path.isfile(cut):
        return False
    try:
        slot = VideoInfo(dst, vcodec=info.vcodec, width=info.width, height=info.height,
                         fps=info.fps, duration=dur, has_audio=info.has_audio,
                         audio_rate=info.rate, audio_channels=info.channels,
                         container=ext.lstrip("."))
        ok, _what = transcode_video_to(cut, dst, slot, match_length=True, best_quality=True,
                                       cancel_cb=cancel)
        return bool(ok) and os.path.isfile(dst)
    finally:
        try:
            os.remove(cut)
        except OSError:
            pass


_AUDIO_CODEC = {".mp3": ["-c:a", "libmp3lame", "-q:a", "2"],
                ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
                ".opus": ["-c:a", "libopus", "-b:a", "160k"],
                ".flac": ["-c:a", "flac"],
                ".m4a": ["-c:a", "aac", "-b:a", "256k"],
                ".aac": ["-c:a", "aac", "-b:a", "256k"],
                ".aif": ["-c:a", "pcm_s16be"], ".aiff": ["-c:a", "pcm_s16be"]}
_WAV_CODEC = {"u8": "pcm_u8", "s16": "pcm_s16le", "s24": "pcm_s24le", "s32": "pcm_s32le",
              "flt": "pcm_f32le", "s16p": "pcm_s16le", "fltp": "pcm_f32le"}


def _make_sound(src, start, dur, info: Info, rms_db, dst) -> bool:
    ext = os.path.splitext(dst)[1].lower()
    af = []
    if rms_db is not None:
        here = _rms_db(src, start, dur)
        if here is not None:
            g = max(-30.0, min(30.0, rms_db - here))
            if abs(g) >= 0.1:
                af.append("volume=%.2fdB" % g)
    cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-y"] + _cut_args(start, dur) + [
        "-i", src, "-t", "%.3f" % dur, "-vn", "-sn", "-dn", "-map", "0:a:0"]
    if af:
        cmd += ["-af", ",".join(af)]
    if info.channels:
        cmd += ["-ac", str(info.channels)]
    if info.rate:
        cmd += ["-ar", str(info.rate)]
    if ext == ".wav":
        fmt = (info.sample_fmt or "").lower()
        codec = info.acodec if info.acodec.startswith("pcm_") else _WAV_CODEC.get(fmt, "pcm_s16le")
        cmd += ["-c:a", codec]
    else:
        cmd += _AUDIO_CODEC.get(ext, [])
    cmd.append(dst)
    r = subprocess.run(cmd, capture_output=True, timeout=900, creationflags=_CREATE_FLAGS)
    return r.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0


def _make_picture(e: Entry, hit: Hit, ent, info: Info, dst) -> bool:
    from PIL import Image
    if e.picture is not None:
        img = Image.open(e.path)
        img.load()
    else:
        grab = dst + ".grab.png"
        cmd = [_ffmpeg(), "-v", "error", "-nostdin", "-y", "-ss", "%.3f" % hit.start, "-i",
               e.path, "-frames:v", "1", grab]
        r = subprocess.run(cmd, capture_output=True, timeout=120, creationflags=_CREATE_FLAGS)
        if r.returncode != 0 or not os.path.isfile(grab):
            return False
        img = Image.open(grab)
        img.load()
        os.remove(grab)
    w, h = info.width, info.height
    if not (w and h):
        return False
    _t, (cw, ch, x, y), _o = _picture_grey(img)
    # where the pack's picture had its picture (inside any bars of its own)
    mode = ent.get("mode") or "RGB"
    rect = ent.get("rect")
    canvas = Image.new("RGB", (w, h), (0, 0, 0))
    body = img.convert("RGB").crop((x, y, x + cw, y + ch))
    if rect:
        rw, rh, rx, ry = rect
        canvas.paste(body.resize((rw, rh), Image.LANCZOS), (rx, ry))
    else:
        canvas = body.resize((w, h), Image.LANCZOS)
    out = canvas.convert(mode if mode in ("RGB", "RGBA", "L", "LA") else "RGB")
    fmt = {".jpg": "JPEG", ".jpeg": "JPEG"}.get(os.path.splitext(dst)[1].lower())
    out.save(dst, format=fmt, quality=95) if fmt else out.save(dst, format=_pil_format(dst))
    return True


def _pil_format(path):
    ext = os.path.splitext(path)[1].lower()
    return {".png": "PNG", ".bmp": "BMP", ".gif": "GIF", ".tga": "TGA", ".webp": "WEBP",
            ".tif": "TIFF", ".tiff": "TIFF"}.get(ext, "PNG")
