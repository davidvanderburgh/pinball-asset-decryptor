"""Video processing for replacement assets — probing, frame extraction,
embedded-preview frame streaming, and format-matched transcoding.

The Replace-Video GUI tab lets users swap a game's video files.  A
replacement of (almost) any format / resolution is matched to the slot it
replaces — container / codec, resolution, frame rate, alpha channel, and
optionally duration — then written over the original so the normal Write
pipeline repacks it.  This module is the ffmpeg layer beneath that:

  - Metadata detection via ffprobe (codec / WxH / fps / duration / alpha)
  - Single-frame extraction (poster frame + scrubbing the seek bar)
  - Raw RGB frame streaming for the in-app embedded player
  - Transcoding an arbitrary input into the slot's native format, scaled to
    the slot's resolution, preserving alpha when the slot has it (ProRes)
  - Encoding rendered frames the other way, out to an H.264 MP4 (the Scenes
    window exports an animated scene through this)

ffmpeg / ffprobe discovery (and the no-console-window flag) is shared with
:mod:`core.audio`, so installing ffmpeg once lights up both tabs.
"""

import copy
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time

from .hidden_data import with_clean_args as _clean_args

from .audio import (_CREATE_FLAGS, _ffmpeg_banner, find_ffmpeg, find_ffprobe,
                    parse_banner_duration, probe_duration)
from . import pad_temp, video_pieces

# Video containers we treat as replaceable slots.
VIDEO_EXTS = (".mp4", ".mov", ".m4v", ".webm", ".ogv", ".avi", ".mkv")

# Replacement inputs the user may drop in (we transcode the rest via ffmpeg).
REPLACEMENT_EXTS = VIDEO_EXTS + (
    ".mpg", ".mpeg", ".wmv", ".flv", ".ts", ".3gp", ".gif")

# pix_fmt names that carry an alpha channel — used to keep transparency when
# re-encoding (Dutch Pinball's AAIW ships ProRes 4444 .mov with alpha).
_ALPHA_PIX_FMTS = {
    "yuva420p", "yuva422p", "yuva444p", "yuva444p10le", "yuva444p12le",
    "yuva420p10le", "yuva422p10le", "rgba", "bgra", "argb", "abgr",
    "ya8", "ya16le", "pal8",
}

# A see-through VP8 / VP9 clip keeps its see-through part as a second picture
# beside the first, and only a tag says so: ffmpeg names the format of the first
# (PAD-2462).
_VPX_ALPHA = {"yuv420p": "yuva420p", "yuv422p": "yuva422p", "yuv444p": "yuva444p"}


def alpha_reader_args(info):
    """The ffmpeg flags before ``-i`` that read the see-through part of the clip
    *info* describes: ffmpeg's own VP8 / VP9 readers drop it."""
    name = {"vp8": "libvpx", "vp9": "libvpx-vp9"}.get(
        (info.vcodec or "").lower() if info is not None and info.has_alpha else "")
    return ["-c:v", name] if name else []


# ---------------------------------------------------------------------------
# Pluggable backends for non-ffmpeg containers
# ---------------------------------------------------------------------------
#
# Most video lives in containers ffmpeg/ffprobe handle directly.  A few games
# use a custom format ffmpeg can't read — Dutch Pinball's The Big Lebowski
# stores its colour-DMD clips as ``.cdmd``.  A plugin registers a backend for
# such an extension so the generic Replace-Video machinery (scan, info,
# embedded preview, staging) works unchanged.
#
# A backend is any object exposing these methods (all may return None to opt
# out of a given capability):
#   info(path)                      -> VideoInfo or None
#   frame_png(path, pos, w, h)      -> PNG bytes or None   (poster / scrub)
#   open_stream(path, w, h, fps, start) -> a Popen-like with .read()/.poll()/
#                                          .terminate() yielding rgb24 frames
#   audio_path(path)                -> a sibling audio file path or None
#   encode(src_path, dst_path, reference_path) -> (ok, detail)

_BACKENDS = {}


def register_backend(ext, backend):
    """Register *backend* to handle files with extension *ext* (e.g. ".cdmd")."""
    _BACKENDS[ext.lower()] = backend


def backend_for(path):
    """Return the registered backend for *path*'s extension, or None."""
    if not path:
        return None
    return _BACKENDS.get(os.path.splitext(path)[1].lower())


def backend_exts():
    """Tuple of all extensions a custom backend handles (e.g. ``(".cdmd",)``)."""
    return tuple(_BACKENDS.keys())


class GeneratorStream:
    """Adapt a Python generator of fixed-size rgb24 frame bytes to the small
    Popen-like surface the embedded player's decode thread expects
    (``.read(n)`` returns one frame, ``.poll()`` / ``.terminate()``)."""

    def __init__(self, gen):
        self._gen = gen
        self._stopped = False
        self.returncode = None
        self.stdout = self  # the worker reads from proc.stdout

    def read(self, _n):
        if self._stopped:
            return b""
        try:
            return next(self._gen)
        except StopIteration:
            self.returncode = 0
            return b""
        except Exception:
            self.returncode = 1
            return b""

    def poll(self):
        return self.returncode

    def terminate(self):
        self._stopped = True
        if self.returncode is None:
            self.returncode = 0


class VideoInfo:
    """Metadata for a video file (from ffprobe, or a custom backend)."""

    def __init__(self, path, vcodec="", width=0, height=0, fps=0.0,
                 duration=0.0, has_audio=False, has_alpha=False,
                 pix_fmt="", container="", nframes=0,
                 audio_rate=0, audio_channels=0, profile="", level=0,
                 keyint=0):
        self.path = path
        self.vcodec = vcodec          # "h264", "vp9", "theora", "prores", …
        self.width = width
        self.height = height
        self.fps = fps                # frames per second (0.0 if unknown)
        self.duration = duration      # seconds
        self.has_audio = has_audio
        self.profile = profile        # "Main" / "High" / "Constrained Baseline"
        self.level = level            # H.264 level_idc x10 (31 == level 3.1)
        self.audio_rate = audio_rate          # Hz (0 = unknown)
        self.audio_channels = audio_channels  # 1 mono / 2 stereo (0 = unknown)
        self.has_alpha = has_alpha    # True for ProRes 4444 / VP9-alpha / …
        self.pix_fmt = pix_fmt
        self.container = container     # extension without the dot ("mp4")
        self.nframes = nframes         # frame count (custom backends; 0=unknown)
        self.keyint = keyint           # most frames between key frames (0=unknown)
        self.steady = False            # one frame rate throughout (a live probe only)

    #: every field but ``path`` (which is the real path at load time)
    FIELDS = ("vcodec", "width", "height", "fps", "duration", "has_audio",
              "has_alpha", "pix_fmt", "container", "nframes", "audio_rate",
              "audio_channels", "profile", "level", "keyint")

    def to_dict(self):
        """The probe's answer as JSON-able fields (for the probe cache)."""
        return {name: getattr(self, name) for name in self.FIELDS}

    @classmethod
    def from_dict(cls, data, path):
        """A :class:`VideoInfo` for *path* from :meth:`to_dict`'s fields
        (unknown keys ignored, missing ones at their defaults)."""
        return cls(path, **{k: v for k, v in data.items() if k in cls.FIELDS})

    def audio_summary(self):
        """Human audio-track summary — "44.1 kHz Stereo" — or "" for a silent
        clip and a bare "Audio" when the track exists but details didn't
        probe (custom backends, terse banners)."""
        if not self.has_audio:
            return ""
        parts = []
        if self.audio_rate:
            khz = self.audio_rate / 1000.0
            parts.append(("%g kHz" % round(khz, 1)))
        if self.audio_channels == 1:
            parts.append("Mono")
        elif self.audio_channels == 2:
            parts.append("Stereo")
        elif self.audio_channels > 2:
            parts.append("%dch" % self.audio_channels)
        return " ".join(parts) or "Audio"

    def __repr__(self):
        return (f"VideoInfo({self.vcodec}, {self.width}x{self.height}, "
                f"{self.fps:.2f}fps, {self.duration:.2f}s"
                f"{', alpha' if self.has_alpha else ''})")


def _parse_fps(rate):
    """Parse an ffprobe rate field like ``"30000/1001"`` into a float fps."""
    if not rate or rate in ("0/0", "N/A"):
        return 0.0
    try:
        if "/" in rate:
            num, den = rate.split("/", 1)
            den = float(den)
            return float(num) / den if den else 0.0
        return float(rate)
    except (ValueError, ZeroDivisionError):
        return 0.0


def detect_video_info(path):
    """Detect video metadata via ffprobe, or ``None`` if unavailable.

    Returns a :class:`VideoInfo`.  Falls back gracefully (``None``) when
    ffprobe is missing or the file isn't a video ffprobe understands — the
    slot list still shows the file, just without dimensions.  Files handled by
    a registered custom backend (e.g. ``.cdmd``) are delegated to it.
    """
    backend = backend_for(path)
    if backend is not None:
        return backend.info(path)

    if not path or not os.path.isfile(path):
        return None
    # A build probes the same clip several times over (the slot, its .orig/
    # snapshot, the user's file: staging asks twice, the engine's checks
    # twice more), each one an ffprobe process: a retheme of 300 clips paid
    # for well over a thousand of them (PAD-599).  An answer is kept for as
    # long as the file is the same size and modification time, and with the
    # same prober (an ffmpeg-only install reads a banner instead).
    key = _probe_key(path)
    if key is not None:
        with _PROBE_LOCK:
            hit = _PROBE_MEMO.get(key, _MISS)
            if hit is not _MISS:
                _probe_used(key)
        if hit is not _MISS:
            return copy.copy(hit) if hit is not None else None
    info = _probe_video_info(path)
    if info is not None and not getattr(info, "keyint", 0):
        # Neither ffprobe's stream summary nor the banner says how far apart
        # the key frames are; the MP4 sample table does, for free.
        from .video_quality import keyframe_interval
        info.keyint = keyframe_interval(path)
    if key is not None and key == _probe_key(path):
        with _PROBE_LOCK:
            if len(_PROBE_MEMO) >= _PROBE_MEMO_MAX:
                _PROBE_MEMO.clear()
            _PROBE_MEMO[key] = copy.copy(info) if info is not None else None
            _probe_used(key)
    return info


#: how many ffprobes :func:`probe_ahead` runs at once
_PROBE_WORKERS = min(8, max(2, (os.cpu_count() or 2) // 2))


def probe_ahead(paths):
    """Probe *paths* side by side, so :func:`detect_video_info` then answers
    each from its memo (PAD-2327: a project with 360 clips spent 30 s on one
    ffprobe after another before its build could begin).  Only the time
    changes: a clip that couldn't be probed here is probed again there."""
    from . import side_by_side
    side_by_side.ahead(detect_video_info, paths, _PROBE_WORKERS, "probe-ahead")


#: :func:`detect_video_info`'s answers, ``{(path, size, mtime_ns, prober):
#: VideoInfo or None}``; callers get a copy, since some adjust what they get
_PROBE_MEMO: dict = {}
_PROBE_MEMO_MAX = 20000
_PROBE_LOCK = threading.Lock()
_MISS = object()


#: the key sets of the :func:`kept_probes` blocks open now: each answer
#: :func:`detect_video_info` gives while one is open is noted in it
_PROBE_KEEPERS: list = []
#: the version of a :func:`kept_probes` file
KEPT_PROBES_VERSION = 1


def _probe_used(key):
    """Note *key* in every open :func:`kept_probes` block (under
    ``_PROBE_LOCK``)."""
    for keys in _PROBE_KEEPERS:
        keys.add(key)


class kept_probes:
    """PAD-1777: ffprobe's answers kept in *path* from one build to the next.

    The memo above lives as long as the process, so every build in a fresh
    app session probed every clip it sizes or converts again: a Godzilla
    project with 159 sets of random clips spent 29 s on nothing but ffprobe
    before a build had read the card.  Inside ``with kept_probes(path):``
    the answers *path* holds go into the memo (each still keyed by the file's
    size, modification time and prober, so a file that changed is probed
    again), and on the way out *path* is rewritten with the answers this
    block used, so a clip the project no longer has drops out of it.  An
    answer of None (no ffprobe, a timeout) is never kept.  Advisory: a
    missing or broken file costs one probe pass, and *path* None keeps
    nothing."""

    def __init__(self, path):
        self.path = path
        self.keys = set()

    def __enter__(self):
        if not self.path:
            return self
        prober = find_ffprobe()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            rows = (data.get("probes") or []
                    if data.get("version") == KEPT_PROBES_VERSION else [])
        except (OSError, ValueError, AttributeError):
            rows = []
        got = {}
        for row in rows:
            try:
                where, size, mtime_ns, info, named = row
                if not isinstance(info, dict):
                    continue
                got[(where, int(size), int(mtime_ns), prober)] =                     VideoInfo.from_dict(info, named)
            except (TypeError, ValueError):
                continue
        with _PROBE_LOCK:
            for key, info in got.items():
                _PROBE_MEMO.setdefault(key, info)
            _PROBE_KEEPERS.append(self.keys)
        return self

    def __exit__(self, *exc):
        if not self.path:
            return False
        with _PROBE_LOCK:
            try:
                _PROBE_KEEPERS.remove(self.keys)
            except ValueError:
                pass
            prober = find_ffprobe()
            rows = sorted([key[0], key[1], key[2], info.to_dict(),
                           getattr(info, "path", None) or key[0]]
                          for key in self.keys
                          for info in [_PROBE_MEMO.get(key)]
                          if info is not None and key[3] == prober)
        if os.environ.get("PAD_UI_CAPTURE"):
            return False
        tmp = self.path + ".tmp"
        try:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": KEPT_PROBES_VERSION, "probes": rows}, f)
            os.replace(tmp, self.path)
        except OSError:
            try:
                os.remove(tmp)
            except OSError:
                pass
        return False


def _probe_key(path):
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (os.path.normcase(os.path.abspath(path)), st.st_size,
            st.st_mtime_ns, find_ffprobe())


# ----------------------------------------------------------------------
# The per-project probe cache: ffprobe's answers, kept across app starts
# ----------------------------------------------------------------------
#: ``{rel: [size, mtime_ns, prober_tag, info_dict]}`` beside the project's
#: ``.hashcache.json``.  The memo above lives only as long as the process:
#: every app start, folder switch or manufacturer change ffprobed every
#: clip again, thousands of them on eight workers (PAD-797).  Advisory and
#: corrupt-tolerant, like the hash cache: a missing or broken sidecar
#: costs one probe pass.  A probe that answered None is not kept, so a
#: transient failure (a timeout) does not outlive the session.
PROBE_CACHE_FILE = ".probecache.json"


def prober_tag():
    """What probed: the ffprobe path, or "banner" for an ffmpeg-only
    install (the banner carries less, so its answers are kept apart)."""
    return find_ffprobe() or "banner"


def _cache_tag(path):
    """:func:`prober_tag`, and for the containers a see-through VP8 / VP9 clip
    comes in, that the probe looked for it (PAD-2462)."""
    vpx = os.path.splitext(path)[1].lower() in (".webm", ".mkv")
    return prober_tag() + ("+alpha" if vpx else "")


def load_probe_cache(folder):
    """The folder's probe cache; ``{}`` when absent or unreadable."""
    try:
        with open(os.path.join(folder, PROBE_CACHE_FILE), "r",
                  encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return {k: v for k, v in data.items()
                    if isinstance(k, str) and isinstance(v, list)
                    and len(v) == 4 and isinstance(v[3], dict)}
    except (OSError, ValueError):
        pass
    return {}


def save_probe_cache(folder, cache):
    """Best-effort persist.  Never in a capture run (PAD_UI_CAPTURE walks
    the user's real project and must leave it as it found it)."""
    if os.environ.get("PAD_UI_CAPTURE"):
        return False
    try:
        with open(os.path.join(folder, PROBE_CACHE_FILE), "w",
                  encoding="utf-8") as f:
            json.dump(cache, f)
        return True
    except OSError:
        return False


def probe_cache_lookup(cache, rel, path):
    """The cached :class:`VideoInfo` for *path* (keyed *rel*), or None when
    the file's size or mtime moved, the prober changed, or it is not
    there."""
    ent = cache.get(rel)
    if not ent:
        return None
    try:
        st = os.stat(path)
    except OSError:
        return None
    if (ent[0] != st.st_size or ent[1] != st.st_mtime_ns
            or ent[2] != _cache_tag(path)):
        return None
    try:
        return VideoInfo.from_dict(ent[3], path)
    except TypeError:
        return None


def probe_cache_store(cache, rel, path, info):
    """Remember *info* for *path* (keyed *rel*) when the file is still what
    was probed.  Returns whether the cache changed."""
    if info is None:
        return False
    try:
        st = os.stat(path)
    except OSError:
        return False
    cache[rel] = [st.st_size, st.st_mtime_ns, _cache_tag(path), info.to_dict()]
    return True


def cached_video_info(folder, rel, cache, path=None):
    """:func:`detect_video_info` through the folder's probe cache: the
    cached answer when size, mtime and prober still match, else a probe
    whose answer fills *cache* (the caller saves it)."""
    if path is None:
        path = os.path.join(folder, rel.replace("/", os.sep))
    info = probe_cache_lookup(cache, rel, path)
    if info is not None:
        return info
    info = detect_video_info(path)
    probe_cache_store(cache, rel, path, info)
    return info


def _probe_video_info(path):
    """:func:`detect_video_info`'s ffprobe (or ffmpeg banner) half."""
    ffprobe = find_ffprobe()
    if not ffprobe:
        # ffmpeg-only install (the frozen macOS/Linux apps bundle ffmpeg via
        # imageio-ffmpeg, whose wheel ships no ffprobe) -- parse the metadata
        # banner ``ffmpeg -i`` prints to stderr instead.
        return parse_video_banner(_ffmpeg_banner(path), path)
    try:
        r = subprocess.run(
            [ffprobe, "-v", "quiet", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=30,
            creationflags=_CREATE_FLAGS)
        if r.returncode != 0 or not r.stdout:
            return None
        data = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, OSError, ValueError):
        return None

    streams = data.get("streams", []) or []
    vstream = next((s for s in streams
                    if s.get("codec_type") == "video"), None)
    astream = next((s for s in streams
                    if s.get("codec_type") == "audio"), None)
    has_audio = astream is not None
    if vstream is None:
        return None

    pix_fmt = vstream.get("pix_fmt", "") or ""
    tags = {str(k).lower(): v for k, v in (vstream.get("tags") or {}).items()}
    if str(tags.get("alpha_mode", "")).strip() == "1":
        pix_fmt = _VPX_ALPHA.get(pix_fmt, pix_fmt)
    has_alpha = pix_fmt in _ALPHA_PIX_FMTS

    fps = _parse_fps(vstream.get("avg_frame_rate")
                     or vstream.get("r_frame_rate"))
    fmt = data.get("format", {}) or {}
    try:
        dur = float(fmt.get("duration") or vstream.get("duration") or 0.0)
    except (ValueError, TypeError):
        dur = 0.0

    try:
        level = int(vstream.get("level", 0) or 0)
    except (TypeError, ValueError):
        level = 0

    info = VideoInfo(
        path=path,
        vcodec=vstream.get("codec_name", "") or "",
        width=int(vstream.get("width", 0) or 0),
        height=int(vstream.get("height", 0) or 0),
        fps=fps,
        duration=dur,
        profile=vstream.get("profile", "") or "",
        level=level if level > 0 else 0,
        has_audio=has_audio,
        audio_rate=int((astream or {}).get("sample_rate", 0) or 0),
        audio_channels=int((astream or {}).get("channels", 0) or 0),
        has_alpha=has_alpha,
        pix_fmt=pix_fmt,
        container=os.path.splitext(path)[1].lstrip(".").lower(),
    )
    info.steady = fps > 0 and abs(_parse_fps(vstream.get("r_frame_rate")) - fps) < 0.01
    return info


# The video-stream line of an ffmpeg stderr banner, e.g.
#   Stream #0:0[0x1](und): Video: h264 (High) (avc1 / ...), yuv420p(tv,
#       bt709), 1920x1080 [SAR 1:1 DAR 16:9], 4276 kb/s, 29.97 fps, ...
_BANNER_VIDEO_RE = re.compile(r"Stream #[^\n]*?:\s*Video:\s*([^\n]+)")
_BANNER_ALPHA_RE = re.compile(r"^\s*alpha_mode\s*:\s*1\s*$", re.M | re.I)
_BANNER_SIZE_RE = re.compile(r",\s*(\d{2,5})x(\d{2,5})\b")
_BANNER_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s+fps")
_BANNER_TBR_RE = re.compile(r"(\d+(?:\.\d+)?)\s+tbr")


def parse_video_banner(text, path):
    """Build a :class:`VideoInfo` from an ffmpeg stderr banner, or ``None``
    when the banner has no video stream.  Fallback prober for ffmpeg-only
    installs (no ffprobe); the banner carries everything the slot list and
    the transcoder need — codec, pix_fmt, WxH, fps, duration, audio."""
    m = _BANNER_VIDEO_RE.search(text or "")
    if not m:
        return None
    line = m.group(1)
    # First comma-field is the codec chunk ("h264 (High) (avc1 / ...)"),
    # second is the pix_fmt ("yuv420p(tv, bt709, progressive)").
    fields = line.split(",")
    vcodec = fields[0].split()[0].strip() if fields[0].split() else ""
    # "h264 (Constrained Baseline) (avc1 / 0x31637661)" -> the FIRST
    # parenthesised group is the profile; the second is the container fourcc.
    pm = re.match(r"\s*[A-Za-z0-9_]+\s*\(([^)]+)\)", fields[0])
    profile = pm.group(1).strip() if pm else ""
    if profile.lower().startswith("0x") or "/" in profile:
        profile = ""              # that was the fourcc group, not a profile
    pix_fmt = ""
    if len(fields) > 1:
        pm = re.match(r"\s*([A-Za-z0-9]+)", fields[1])
        if pm:
            pix_fmt = pm.group(1)
    if _BANNER_ALPHA_RE.search(text):
        pix_fmt = _VPX_ALPHA.get(pix_fmt, pix_fmt)
    sm = _BANNER_SIZE_RE.search(line)
    fm = _BANNER_FPS_RE.search(line) or _BANNER_TBR_RE.search(line)
    return VideoInfo(
        path=path,
        vcodec=vcodec,
        width=int(sm.group(1)) if sm else 0,
        height=int(sm.group(2)) if sm else 0,
        fps=float(fm.group(1)) if fm else 0.0,
        duration=parse_banner_duration(text),
        profile=profile,
        has_audio=": Audio:" in (text or ""),
        audio_rate=_banner_audio_rate(text),
        audio_channels=_banner_audio_channels(text),
        has_alpha=pix_fmt in _ALPHA_PIX_FMTS,
        pix_fmt=pix_fmt,
        container=os.path.splitext(path)[1].lstrip(".").lower(),
    )


_BANNER_AUDIO_RE = re.compile(r"Stream #[^\n]*?:\s*Audio:\s*([^\n]+)")


def _banner_audio_rate(text):
    m = _BANNER_AUDIO_RE.search(text or "")
    if not m:
        return 0
    r = re.search(r"(\d{4,6})\s*Hz", m.group(1))
    return int(r.group(1)) if r else 0


def _banner_audio_channels(text):
    m = _BANNER_AUDIO_RE.search(text or "")
    if not m:
        return 0
    line = m.group(1).lower()
    if "mono" in line:
        return 1
    if "stereo" in line:
        return 2
    r = re.search(r"(\d+)\s+channels", line)
    if r:
        return int(r.group(1))
    if "5.1" in line:
        return 6
    return 0


def isobmff_brand(path):
    """The ISO-BMFF major brand of *path* (``b"isom"``, ``b"qt  "``, …), or
    ``None`` when the file isn't an MP4/QuickTime container at all.

    A 12-byte read, no ffmpeg — so a plugin can tell "this really is the same
    kind of container as the asset it's replacing" even on a machine with no
    ffmpeg installed.  Matches the ``ftyp`` sniff Extract uses to find the
    clips in the first place.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(12)
    except OSError:
        return None
    if len(head) < 12 or head[4:8] != b"ftyp":
        return None
    return head[8:12]


# ---------------------------------------------------------------------------
# Padding a clip to an exact byte size
#
# Some cards hold every asset at a fixed byte length: Stern patches video into
# the SD-card image in place, and JJP's scheme-3 titles read each asset's
# length out of a dongle-encrypted fl.dat that can be neither read nor
# rewritten.  A replacement therefore has to land on the slot's size to the
# byte, which sounds like it should cost quality — and doesn't, because both
# container formats carry a first-class "ignore these bytes" element for
# exactly this: an EBML ``Void`` for Matroska/WebM (the same one muxers write
# to reserve space for a SeekHead they will fill in later) and a ``free`` box
# for MP4/QuickTime.  Padding with those changes no frame at all.
#
# The EBML primitives are spelled out here rather than shared with
# jjp/crypto_v3.py, which needs its own copy: that module is also deployed
# flat into WSL/Docker as jjp_crypto_v3.py, where this package doesn't exist.
# ---------------------------------------------------------------------------

_EBML_MAGIC = b"\x1a\x45\xdf\xa3"
_EBML_SEGMENT_ID = b"\x18\x53\x80\x67"

_ISOBMFF_FIRST_BOXES = frozenset((b"ftyp", b"styp", b"moov", b"mdat", b"wide",
                                  b"free", b"skip", b"pnot"))


#: The kinds of video file :func:`container_kind` tells apart, in the words a
#: message uses, and the names each goes by.  MP4 and QuickTime are one kind:
#: the same boxes, which a player reads by content, whatever the name says.
MP4_KIND = "MP4 or QuickTime"
WEBM_KIND = "WebM"
MKV_KIND = "Matroska (MKV)"
_KIND_BY_EXT = {
    ".mp4": MP4_KIND, ".mov": MP4_KIND, ".m4v": MP4_KIND, ".3gp": MP4_KIND,
    ".webm": WEBM_KIND, ".mkv": MKV_KIND, ".ogv": "Ogg", ".avi": "AVI",
    ".mpg": "MPEG", ".mpeg": "MPEG", ".ts": "MPEG transport stream",
    ".wmv": "Windows Media", ".flv": "Flash video", ".gif": "GIF",
}


def named_kind(path):
    """The kind of video file *path*'s NAME says it is, or ``None``."""
    return _KIND_BY_EXT.get(os.path.splitext(path or "")[1].lower())


def container_kind(path):
    """The kind of video file *path* IS, by its first bytes, or ``None`` when
    they are none this knows (or it can't be read).  One short read, no
    ffmpeg."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096)
    except OSError:
        return None
    if head[4:8] in _ISOBMFF_FIRST_BOXES:
        return MP4_KIND             # an old QuickTime file has no ftyp
    if head[:4] == _EBML_MAGIC:
        # the DocType element (0x4282), a one-byte length, then the word
        return WEBM_KIND if re.search(rb"\x42\x82.webm", head[:256], re.S) \
            else MKV_KIND
    if head[:4] == b"OggS":
        return "Ogg"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return "AVI"
    if head[:4] in (b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3"):
        return "MPEG"
    if head[:1] == b"G" and head[188:189] == b"G" and head[376:377] == b"G":
        return "MPEG transport stream"
    if head[:4] == b"\x30\x26\xb2\x75":
        return "Windows Media"
    if head[:4] == b"FLV\x01":
        return "Flash video"
    if head[:6] in (b"GIF87a", b"GIF89a"):
        return "GIF"
    return None


def _read_ebml_size(data, off):
    """``(value, length)`` of the EBML variable-length size at *off*; value is
    None for the "unknown size" encoding or an unreadable one."""
    if off >= len(data):
        return None, -1
    first = data[off]
    if first == 0:
        return None, -1
    n, mask = 1, 0x80
    while not first & mask:
        mask >>= 1
        n += 1
    if n > 8 or off + n > len(data):
        return None, -1
    unknown = (0x80 >> (n - 1)) - 1
    value = first & unknown
    for i in range(1, n):
        value = (value << 8) | data[off + i]
        unknown = (unknown << 8) | 0xFF
    return (None if value == unknown else value), n


def _ebml_vint(value, length):
    """*value* as an EBML variable-length integer of exactly *length* bytes."""
    return ((1 << (7 * length)) | value).to_bytes(length, "big")


def _ebml_void(total):
    """A ``Void`` element occupying exactly *total* bytes, or None when *total*
    can't hold one (0 needs no element; 1 has no legal encoding)."""
    for slen in range(1, 9):
        body = total - 1 - slen
        if body < 0:
            return None
        if body <= (1 << (7 * slen)) - 2:
            return b"\xec" + _ebml_vint(body, slen) + b"\x00" * body
    return None


def pad_matroska_to_size(data, target):
    """Pad a Matroska / WebM clip to exactly *target* bytes, or None.

    The slack goes in a ``Void`` at the end of the Segment.  Appending there
    moves nothing, so every SeekHead / Cues offset stays valid (they are all
    relative to the start of the Segment's data, so even widening the
    Segment's own size field is safe) — and the decoded frames are bit-for-bit
    what they were.
    """
    if not data.startswith(_EBML_MAGIC) or len(data) > target:
        return None
    hdr_size, hdr_len = _read_ebml_size(data, len(_EBML_MAGIC))
    if hdr_size is None:
        return None
    seg_off = len(_EBML_MAGIC) + hdr_len + hdr_size
    if data[seg_off:seg_off + 4] != _EBML_SEGMENT_ID:
        return None
    body_size, size_len = _read_ebml_size(data, seg_off + 4)
    if body_size is None:
        return None
    body_off = seg_off + 4 + size_len
    if body_off + body_size != len(data):
        return None            # something follows the Segment — don't guess
    head, body = data[:seg_off], data[body_off:]
    # Try the width the size field already has, so the payload doesn't move at
    # all; widen to the maximum only if the bigger Segment won't fit in it.
    for slen in (size_len, 8):
        void_len = target - len(head) - 4 - slen - body_size
        if void_len < 0 or void_len == 1:
            continue           # 1 byte can't carry an element header
        if body_size + void_len > (1 << (7 * slen)) - 2:
            continue
        void = b"" if void_len == 0 else _ebml_void(void_len)
        if void_len and void is None:
            continue
        out = (head + _EBML_SEGMENT_ID + _ebml_vint(body_size + void_len, slen)
               + body + void)
        if len(out) == target:
            return out
    return None


def pad_isobmff_to_size(data, target):
    """Pad an MP4 / QuickTime clip to exactly *target* bytes with a trailing
    ``free`` box, which compliant demuxers skip — ``moov`` / ``mdat`` are left
    untouched.  Returns None when *data* already overshoots."""
    pad = target - len(data)
    if pad < 0:
        return None
    if pad == 0:
        return data
    if pad < 8:
        # No room for a box header; a few bytes after the last complete box
        # are where a demuxer stops anyway.
        return data + b"\x00" * pad
    if pad < 0x1_0000_0000:
        return data + pad.to_bytes(4, "big") + b"free" + b"\x00" * (pad - 8)
    # 64-bit box: the size word is 1 and the real size follows the type.
    return (data + (1).to_bytes(4, "big") + b"free"
            + pad.to_bytes(8, "big") + b"\x00" * (pad - 16))


def pad_video_to_size(data, target):
    """Return *data* padded to exactly *target* bytes without changing a frame,
    or None when it isn't a container we can pad (or already overshoots)."""
    if len(data) > target:
        return None
    if data.startswith(_EBML_MAGIC):
        return pad_matroska_to_size(data, target)
    if len(data) >= 8 and data[4:8] in _ISOBMFF_FIRST_BOXES:
        return pad_isobmff_to_size(data, target)
    return None


# 8-bit 4:2:0 — the only pixel format an embedded H.264 decoder is guaranteed
# to handle (yuvj420p is the same layout with full-range flags).
SAFE_PIX_FMTS = {"yuv420p", "yuvj420p", ""}


def same_pix_fmt(a, b):
    """Whether two pixel formats are interchangeable to a hardware decoder.

    The 8-bit 4:2:0 family is one format as far as the machine is concerned
    (``yuv420p`` and ``yuvj420p`` are the same layout with different range
    flags, and ``""`` is "we couldn't read it"); anything else — 10-bit, 4:2:2,
    4:4:4 — has to match the slot's own clip exactly, because that clip is the
    only proof of what the decoder accepts.
    """
    a, b = (a or ""), (b or "")
    if a in SAFE_PIX_FMTS and b in SAFE_PIX_FMTS:
        return True
    return a == b


def base_fps(path):
    """The frame rate the stream itself is stamped with, or 0.0.  An Ogg clip (BoF's) has no average rate to read, so
    :func:`detect_video_info` says 0 for it; the banner's "tbr" is there in every install."""
    m = re.search(r"([\d.]+) tbr", _ffmpeg_banner(path) or "")
    return _parse_fps(m.group(1)) if m else 0.0


def probe_video_duration(path):
    """Best-effort total duration in seconds (via ffprobe), else 0.0."""
    return probe_duration(path)


def extract_frame_png(path, pos, width, height):
    """Render the single frame at *pos* seconds of *path* to PNG bytes.

    Scaled to fit *width* x *height* (aspect preserved, the scale filter uses
    ``force_original_aspect_ratio=decrease``).  Returns PNG bytes decodable by
    Pillow, or ``None`` when ffmpeg is unavailable / the render fails.  Used
    for the poster frame and for scrubbing the seek bar while paused.
    """
    backend = backend_for(path)
    if backend is not None:
        return backend.frame_png(path, pos, width, height)

    ffmpeg = find_ffmpeg()
    if not ffmpeg or not path or not os.path.isfile(path):
        return None
    w = max(16, int(width))
    h = max(16, int(height))
    cmd = [ffmpeg, "-v", "error"]
    if pos and pos > 0.05:
        cmd += ["-ss", f"{pos:.3f}"]
    cmd += [
        "-i", path,
        "-frames:v", "1",
        "-vf", f"scale={w}:{h}:force_original_aspect_ratio=decrease",
        "-f", "image2pipe", "-vcodec", "png", "-",
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=30,
                           creationflags=_CREATE_FLAGS)
        if r.returncode == 0 and r.stdout[:8] == b"\x89PNG\r\n\x1a\n":
            return r.stdout
    except (subprocess.TimeoutExpired, OSError):
        pass
    return None


def extract_frames_png(path, positions, width, height):
    """:func:`extract_frame_png` at each of *positions*, as a list without the
    frames that could not be read.

    One ffmpeg reads them all, each through a seek of its own, which saves
    starting one per frame; the pictures are the same (PAD-2334).  Anything
    but a full set of frames is read again one by one."""
    positions = list(positions)
    ffmpeg = find_ffmpeg()
    if len(positions) > 1 and ffmpeg and backend_for(path) is None \
            and path and os.path.isfile(path):
        got = _frames_at_once(ffmpeg, path, positions, width, height)
        if len(got) == len(positions):
            return got
    one_by_one = (extract_frame_png(path, at, width, height)
                  for at in positions)
    return [png for png in one_by_one if png]


def _frames_at_once(ffmpeg, path, positions, width, height):
    """The PNGs one ffmpeg makes of *positions*; [] when it fails."""
    scale = (f"scale={max(16, int(width))}:{max(16, int(height))}"
             ":force_original_aspect_ratio=decrease")
    cmd = [ffmpeg, "-v", "error", "-nostdin"]
    graph = []
    for i, pos in enumerate(positions):
        cmd += ["-threads", "1"]
        if pos and pos > 0.05:
            cmd += ["-ss", f"{pos:.3f}"]
        cmd += ["-i", path]
        graph.append(f"[{i}:v:0]trim=end_frame=1,setpts=0,{scale}[v{i}]")
    graph.append("".join(f"[v{i}]" for i in range(len(positions)))
                 + f"concat=n={len(positions)}:v=1:a=0")
    cmd += ["-filter_complex", ";".join(graph), "-vsync", "passthrough",
            "-f", "image2pipe", "-vcodec", "png", "-threads", "1", "-"]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=60,
                           creationflags=_CREATE_FLAGS)
    except (subprocess.TimeoutExpired, OSError):
        return []
    if r.returncode:
        return []
    start, end = b"\x89PNG\r\n\x1a\n", b"IEND\xaeB`\x82"
    out, at = [], 0
    while r.stdout.startswith(start, at):
        stop = r.stdout.find(end, at)
        if stop < 0:
            return []
        out.append(r.stdout[at:stop + len(end)])
        at = stop + len(end)
    return out


def open_raw_stream(path, width, height, fps, start=0.0):
    """Open an ffmpeg process emitting raw ``rgb24`` frames of *width* x
    *height* at *fps*, beginning at *start* seconds.

    Returns the ``subprocess.Popen`` (read ``width*height*3`` bytes per frame
    from ``proc.stdout``) or ``None`` if ffmpeg is unavailable.  The embedded
    player's decode thread consumes this; the caller terminates the process to
    stop playback.  Custom-backend files return a :class:`GeneratorStream`
    wrapping the backend's Python frame generator (same read/poll/terminate
    surface), so the player treats both identically.
    """
    backend = backend_for(path)
    if backend is not None:
        return backend.open_stream(path, width, height, fps, start)

    ffmpeg = find_ffmpeg()
    if not ffmpeg or not path or not os.path.isfile(path):
        return None
    w = max(16, int(width))
    h = max(16, int(height))
    cmd = [ffmpeg, "-v", "error"]
    if start and start > 0.05:
        # -ss before -i: fast input seek, accurate enough for preview.
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", path, "-an",
            "-vf", f"scale={w}:{h}",
            "-f", "rawvideo", "-pix_fmt", "rgb24"]
    if fps and fps > 0:
        cmd += ["-r", f"{fps:.4f}"]
    cmd.append("-")
    try:
        return subprocess.Popen(
            cmd, stdout=subprocess.PIPE,
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=_CREATE_FLAGS)
    except OSError:
        return None


def encode_frames_to_mp4(frames, out_path, fps=12.0, progress=None):
    """Encode rendered RGB frames into an H.264 MP4 at *fps*.

    *frames* is any iterable of equally-sized ``PIL.Image`` objects, and a
    GENERATOR is the point of it: the Scenes window exports a scene by
    re-rendering it a frame at a time, and holding a long one all at once is
    the thing that can't be done — a ~1900-frame TMNT static loop is about
    6 GB of 1360x768 images when nothing needs more than one of them.  Each
    frame is converted and piped straight into ffmpeg as raw bytes, so peak
    memory is one frame however long the scene runs.

    *progress*, if given, is called with the number of frames written so far
    (the export runs on a worker thread and the window reports it).

    Returns the number of frames written.

    Raises:
        RuntimeError: ffmpeg is missing, or the encode failed.
        ValueError: *frames* yielded nothing.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError(
            "ffmpeg is needed to write an MP4 and it isn't installed here. "
            "Install ffmpeg and try again, or save the scene as a GIF.")
    it = iter(frames)
    for first in it:
        if first is not None:
            break
    else:
        raise ValueError("No frames to encode")
    first = first.convert("RGB")
    w, h = first.size
    rate = max(1.0, min(float(fps or 12.0), 240.0))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".",
                exist_ok=True)
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-nostats",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (w, h),
           "-framerate", "%.6f" % rate, "-i", "-"]
    # yuv420p halves the chroma planes, so H.264 needs even dimensions.  A
    # scene stage is 1360x768, but one screen isolated out of it need not be.
    if w % 2 or h % 2:
        cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
    cmd += ["-an", "-c:v", "libx264", "-crf", "20", "-preset", "fast",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", out_path]

    err = tempfile.TemporaryFile()

    def _tail():
        try:
            err.seek(0)
            return err.read()[-500:].decode("utf-8", "replace").strip()
        except (OSError, ValueError):
            return ""

    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                                stdout=subprocess.DEVNULL, stderr=err,
                                creationflags=_CREATE_FLAGS)
    except OSError as e:
        err.close()
        raise RuntimeError("could not run ffmpeg: %s" % e)

    written = [0]

    def _write(img):
        if img is None:
            return
        if img.mode != "RGB":
            img = img.convert("RGB")
        if img.size != (w, h):
            # Every frame of one scene is the stage size; a stray mismatch
            # would desync the raw stream into diagonal garbage from that
            # frame on, so it goes onto a black frame of the right size.
            from PIL import Image
            fitted = Image.new("RGB", (w, h))
            fitted.paste(img, (0, 0))
            img = fitted
        proc.stdin.write(img.tobytes())
        written[0] += 1
        if progress is not None:
            progress(written[0])

    try:
        try:
            _write(first)
            for img in it:
                _write(img)
            proc.stdin.close()
            proc.wait(timeout=900)
        except (OSError, ValueError, subprocess.TimeoutExpired) as e:
            # A broken pipe means ffmpeg died early — its own last words are
            # the useful half of the message, not the write error.
            proc.kill()
            raise RuntimeError("ffmpeg failed: %s\n%s" % (e, _tail()))
        if proc.returncode != 0:
            raise RuntimeError("ffmpeg failed (exit %d): %s"
                               % (proc.returncode, _tail()))
    finally:
        err.close()
    return written[0]


def play_video_windowed(path, start=0.0):
    """Play *path* (video + audio) in an ffplay window — the fallback used
    when Pillow is missing so there's no in-app frame canvas.  Returns the
    ``Popen`` handle or ``None`` when ffplay is unavailable."""
    from .audio import find_ffplay
    ffplay = find_ffplay()
    if not ffplay or not path or not os.path.isfile(path):
        return None
    cmd = [ffplay, "-autoexit", "-loglevel", "quiet"]
    if start and start > 0.05:
        cmd += ["-ss", f"{start:.3f}"]
    cmd.append(path)
    try:
        return subprocess.Popen(
            cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=_CREATE_FLAGS)
    except OSError:
        return None


def audio_source_for(path):
    """Return the file whose audio track should accompany *path* during
    preview.  For ffmpeg-readable video that's the file itself; a custom
    backend may point at a sibling track (``.cdmd`` clips ship a ``.wav``)."""
    backend = backend_for(path)
    if backend is not None:
        ap = backend.audio_path(path)
        return ap if ap and os.path.isfile(ap) else None
    return path


# ---------------------------------------------------------------------------
# Transcoding arbitrary input -> the slot's container / codec / resolution
# ---------------------------------------------------------------------------

def encode_replacement(src_path, dst_path, slot_info, reference_path,
                       match_length=False):
    """Stage *src_path* into *dst_path* for a slot.

    Routes to a custom backend's encoder when the slot's format has one
    (``.cdmd``), else to the ffmpeg :func:`transcode_video_to` path.
    *reference_path* is the original slot file (the backend may read geometry /
    frame count from it).  Returns ``(ok, detail)``.
    """
    backend = backend_for(dst_path) or backend_for(reference_path)
    if backend is not None:
        return backend.encode(src_path, dst_path, reference_path)
    return transcode_video_to(src_path, dst_path, slot_info,
                              match_length=match_length)

# ffmpeg encoder flags per VIDEO CODEC — keyed by the ffprobe codec name of
# the clip already in the slot, because that clip is the only proof of what
# the machine's decoder accepts.  A container says far less than it looks
# like it does: .webm is VP8 *or* VP9, .mov is H.264 or ProRes, .mkv is
# anything at all.  Re-encoding a VP8 slot to VP9 because "webm means VP9"
# hands an embedded player a codec it may not have — and that failure looks
# exactly like the H.264-profile one this module already guards: the demuxer
# still finds the sound (which plays) while the picture stays black.
_ENCODERS = {
    # libvpx-vp9 at its defaults (cpu-used 1, single-threaded rows) encodes
    # long clips at a small fraction of realtime — a full-song 1360x768
    # video can take the better part of an hour.  good/4 with row
    # multithreading is several times faster at near-identical quality for
    # this material.  ``-row-mt`` is a VP9-only private option, so the VP8
    # encoder gets the two flags it does understand and no more.
    "h264":   (["-c:v", "libx264", "-pix_fmt", "yuv420p"], ["-c:a", "aac"]),
    "vp9":    (["-c:v", "libvpx-vp9", "-pix_fmt", "yuv420p",
                "-deadline", "good", "-cpu-used", "4", "-row-mt", "1"],
               ["-c:a", "libopus"]),
    "vp8":    (["-c:v", "libvpx", "-pix_fmt", "yuv420p",
                "-deadline", "good", "-cpu-used", "4"],
               ["-c:a", "libvorbis"]),
    "theora": (["-c:v", "libtheora", "-q:v", "7"], ["-c:a", "libvorbis"]),
    "mpeg4":  (["-c:v", "mpeg4", "-qscale:v", "3"], ["-c:a", "libmp3lame"]),
    "prores": (["-c:v", "prores_ks", "-profile:v", "3",
                "-pix_fmt", "yuv422p10le"], ["-c:a", "pcm_s16le"]),
}

# The encoder each codec is produced by — the same table, for callers that
# want the name rather than the flags (the "What this slot needs" recipe).
_ENCODER_NAMES = {c: v[0][1] for c, v in _ENCODERS.items()}

# What each container may legally hold.  A slot's codec is only copied when
# the output container can actually carry it; anything else falls back to the
# container's own default below.
_CONTAINER_CODECS = {
    ".mp4":  ("h264", "mpeg4"),
    ".m4v":  ("h264", "mpeg4"),
    ".mov":  ("h264", "prores", "mpeg4"),
    ".mkv":  ("h264", "vp9", "vp8", "theora", "mpeg4", "prores"),
    ".webm": ("vp9", "vp8"),
    ".ogv":  ("theora",),
    ".avi":  ("mpeg4",),
}

# Used when the slot's own clip was never probed (no ffmpeg/ffprobe on this
# machine, or a file it couldn't read) — the historical extension-picks-codec
# behaviour, which is right for every stock file we have ever seen.
_DEFAULT_CODEC = {
    ".mp4": "h264", ".m4v": "h264", ".mkv": "h264", ".mov": "h264",
    ".webm": "vp9", ".ogv": "theora", ".avi": "mpeg4",
}

# Alpha is carried by exactly one encoder per container, so a transparent
# slot's codec is decided by the container rather than by what it holds.
_ALPHA_CODEC_ARGS = {
    ".mov": (["-c:v", "prores_ks", "-profile:v", "4444",
              "-pix_fmt", "yuva444p10le"], ["-c:a", "pcm_s16le"]),
    ".webm": (["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p",
               "-deadline", "good", "-cpu-used", "4", "-row-mt", "1"],
              ["-c:a", "libopus"]),
}
# a see-through VP8 slot stays VP8, as every VP8 slot does (PAD-2462)
_VP8_ALPHA_ARGS = (["-c:v", "libvpx", "-pix_fmt", "yuva420p", "-auto-alt-ref", "0",
                    "-deadline", "good", "-cpu-used", "4"],
                   ["-c:a", "libvorbis"])


def encoder_codec(ext, alpha=False, slot_codec=""):
    """Which codec a re-encode into *ext* should produce, or ``None`` when
    *ext* isn't a container we can write.

    *slot_codec* is the ffprobe codec name of the clip being replaced; it wins
    whenever *ext* can carry it, so a VP8 slot stays VP8 and a ProRes slot
    stays ProRes.  Unknown / unprobed / illegal-for-this-container falls back
    to the container's default.  Alpha slots are decided by the container (see
    :data:`_ALPHA_CODEC_ARGS`), so they report that codec instead.
    """
    default = _DEFAULT_CODEC.get(ext)
    if default is None:
        return None
    if alpha and ext in _ALPHA_CODEC_ARGS:
        if ext == ".mov":
            return "prores"
        return "vp8" if (slot_codec or "").strip().lower() == "vp8" else "vp9"
    codec = (slot_codec or "").strip().lower()
    if codec in _ENCODERS and codec in _CONTAINER_CODECS.get(ext, ()):
        return codec
    return default


def _video_codec_args(ext, alpha, slot_codec=""):
    """Return ``(video_args, audio_args)`` ffmpeg flags for output *ext*.

    The codec is :func:`encoder_codec`'s answer — the slot's own codec where
    the container can carry it, else the container's default; *alpha* keeps a
    transparency channel where the format supports it (ProRes 4444 for .mov,
    VP9-alpha for .webm).  Returns ``(None, None)`` for an unsupported ext.
    """
    codec = encoder_codec(ext, alpha, slot_codec)
    if codec is None:
        return (None, None)
    if alpha and ext in _ALPHA_CODEC_ARGS:
        vargs, aargs = _VP8_ALPHA_ARGS if codec == "vp8" else _ALPHA_CODEC_ARGS[ext]
    else:
        vargs, aargs = _ENCODERS[codec]
    return (list(vargs), list(aargs))


def _is_vpx(vargs):
    """Whether *vargs* drives one of the libvpx encoders (VP8 or VP9), both
    of which need ``-crf`` + ``-b:v 0`` spelled out for constant quality."""
    return "libvpx" in vargs or "libvpx-vp9" in vargs


def _piece_rate(slot, source):
    """The frame rate a conversion for *slot* comes out at.  A Theora slot
    (Barrels of Fun) doesn't say its own, and gets the replacement's."""
    if slot is not None and slot.fps > 0:
        return slot.fps
    return source.fps if source is not None and source.steady else 0.0


def _vpx_quality_args(vargs, info, best=False):
    """Constant quality for a libvpx encode into the slot *info* (nothing for
    any other encoder): with no explicit rate control the default varies by
    ffmpeg build, and older ones target 256 kbps, visibly blocky at slot
    resolutions.

    VP9 takes ``-b:v 0`` as "no ceiling".  VP8 takes it as "no rate given",
    drops to its default rate and ignores the quality number: a 1360x768 film
    came out at 680 kbps whatever it was asked for (PAD-2771).  So VP8 gets
    the ceiling every best-quality clip has, far above what it needs, and a
    floor under the quantizer: without one it pours that room into the frames
    that are easy anyway (an animated film came out twice the size for one
    VMAF point)."""
    if not _is_vpx(vargs):
        return []
    crf = ["-crf", "20" if best else "32"]
    if "libvpx" in vargs:
        return crf + ["-qmin", "12" if best else "20",
                      "-b:v", str(best_quality_cap(info))]
    return crf + ["-b:v", "0"]


# ffprobe profile name -> the x264 ``-profile:v`` value that reproduces it.
# Anything not listed (High 10, High 4:2:2, …) has no 8-bit 4:2:0 equivalent,
# so we leave x264 on its own default rather than pinning something wrong.
_X264_PROFILES = {
    "baseline": "baseline",
    "constrained baseline": "baseline",
    "main": "main",
    "high": "high",
}


# The same profiles ordered lowest-first.  A decoder that plays a stream at
# one profile plays everything below it, so the clip already in the slot puts
# a CEILING on what a replacement may use: above it the stream still demuxes
# (the sound plays) and the picture stays black.
_PROFILE_RANK = {"baseline": 0, "constrained baseline": 0, "main": 1,
                 "high": 2}


def profile_rank(info):
    """Where *info*'s H.264 profile sits in :data:`_PROFILE_RANK`, or ``None``
    when it isn't H.264 or isn't a profile we can order (High 10, 4:2:2, …).
    ``None`` means "no opinion" — callers compare only when both sides rank."""
    if info is None or (info.vcodec or "").lower() != "h264":
        return None
    return _PROFILE_RANK.get((info.profile or "").strip().lower())


def _h264_profile_args(info, scaled_to_slot):
    """``-profile:v`` / ``-level`` flags reproducing *info*'s H.264 profile.

    The clip already on the card is proof of what the machine's decoder
    accepts, so an H.264 replacement is encoded to the *same* profile rather
    than to libx264's default (High).  Embedded players — Spike 2's i.MX6
    among them — commonly decode a lower profile only, and a stream above it
    demuxes fine (the sound plays) while the picture stays black.  The level
    is pinned only when the output keeps the slot's exact dimensions, since a
    level is a statement about resolution/bitrate limits.
    """
    if not info or (info.vcodec or "").lower() != "h264":
        return []
    prof = _X264_PROFILES.get((info.profile or "").strip().lower())
    if not prof:
        return []
    args = ["-profile:v", prof]
    if scaled_to_slot and info.level and 9 < info.level < 100:
        args += ["-level", "%.1f" % (info.level / 10.0)]
    return args


# A slot whose clip puts its key frames at most this many frames apart needs
# that spacing kept.  Every song video on a Spike 2 Metallica card is x264
# ``keyint=4`` -- all 27 clips over a minute long, while the short callouts run
# 30 to 250 -- and a full-length replacement with a key frame every 60 frames
# played stuttering and slowed the whole machine down until it missed
# switches (PAD-298).  The game evidently jumps around inside those clips and
# pays for every frame between key frames each time.  Above this the slot's
# spacing is just whatever its encoder defaulted to and proves nothing.
SHORT_KEYINT = 8


def short_keyint(info):
    """The slot's key-frame spacing when it is one a replacement has to keep
    (see :data:`SHORT_KEYINT`), else 0."""
    k = getattr(info, "keyint", 0) or 0
    return k if 0 < k <= SHORT_KEYINT else 0


def keyint_conflict(info, slot_info):
    """Why *info*'s key frames are too far apart for the slot *slot_info*
    describes, or ``None``.  Like the profile, the slot's spacing is a
    ceiling: closer is fine, and either side unknown is no opinion."""
    need = short_keyint(slot_info)
    have = getattr(info, "keyint", 0) or 0
    if not need or not have or have <= need:
        return None
    return ("it has a key frame every %d frames and this slot's clip has one "
            "every %d" % (have, need))


def _keyint_args(info):
    """``-g`` for an encode into a slot whose key-frame spacing has to be
    kept (:func:`short_keyint`); nothing otherwise, which leaves the
    encoder's own default exactly as it always was."""
    k = short_keyint(info)
    return ["-g", str(k)] if k else []


_THEORA_LOCK = threading.Lock()
_THEORA_BROKEN = {}                      # (ffmpeg, its size and date) -> bool


def theora_encoder_broken(ffmpeg):
    """Whether *ffmpeg*'s libtheora writes damaged clips. The Windows build of ffmpeg 8.1.2 the prerequisites
    installer fetches does: every frame that builds on the one before it comes out as garbage blocks, with no error
    (PAD-2289). Asked of the encoder itself, once per ffmpeg: a second of moving picture, encoded and read back.
    A check that cannot run says no."""
    try:
        st = os.stat(ffmpeg)
        key = (ffmpeg, st.st_size, st.st_mtime_ns)
    except (OSError, TypeError):
        key = (ffmpeg, 0, 0)
    with _THEORA_LOCK:
        if key not in _THEORA_BROKEN:
            _THEORA_BROKEN[key] = _try_theora(ffmpeg)
        return _THEORA_BROKEN[key]


def _try_theora(ffmpeg):
    head = [ffmpeg, "-hide_banner", "-v", "error", "-nostdin"]
    try:
        with tempfile.TemporaryDirectory(prefix="pad_theora_") as d:
            clip = os.path.join(d, "t.ogv")
            made = subprocess.run(_clean_args(head + ["-y", "-f", "lavfi", "-i", "testsrc=s=320x192:r=25:d=1",
                                                      "-pix_fmt", "yuv420p", "-c:v", "libtheora", "-q:v", "7", clip]),
                                  stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                                  creationflags=_CREATE_FLAGS)
            if made.returncode or not os.path.isfile(clip):
                return False
            read = subprocess.run(head + ["-i", clip, "-f", "null", "-"], stdin=subprocess.DEVNULL,
                                  capture_output=True, timeout=60, creationflags=_CREATE_FLAGS)
            return bool(read.returncode or read.stderr.strip())
    except (OSError, subprocess.SubprocessError):
        return False


def theora_args(ffmpeg, vargs):
    """What to add after *vargs* so a Theora clip comes out whole: every frame a key frame when this ffmpeg's encoder
    damages the others (about twice the size), nothing otherwise. Goes after any other ``-g``."""
    return ["-g", "1"] if "libtheora" in vargs and theora_encoder_broken(ffmpeg) else []


# How each container is named on the "What this slot needs" panel.  Every
# extension used to render as "MP4 (<ext>)", so a Spooky .ogv and a JJP .webm
# both read as MP4 — which is exactly the assumption that put an H.264 recipe
# under a WebM slot.
_CONTAINER_NAMES = {
    ".mov": "QuickTime (.mov)",
    ".mp4": "MP4 (.mp4)",
    ".m4v": "MP4 (.m4v)",
    ".mkv": "Matroska (.mkv)",
    ".webm": "WebM (.webm)",
    ".ogv": "Ogg (.ogv)",
    ".avi": "AVI (.avi)",
}


def dropin_spec(info, ext):
    """What a replacement must look like to go onto the card untouched, as an
    ordered ``[(label, value)]`` describing the clip already in the slot.

    The clip on the card is the only authority on what the machine's decoder
    accepts, so every line is read off *info* rather than asserted here.
    ``None`` when there is nothing probed to read.
    """
    if info is None:
        return None
    out = [("Container", _CONTAINER_NAMES.get(ext, "MP4 (%s)" % (ext or ".mp4")))]
    out.append(("Video codec", (info.vcodec or "?").upper()))
    # Profile is only listed for H.264, where it is a decode ceiling worth
    # matching.  ffprobe reports a bare "0" for VP8/VP9, which rendered as a
    # "Profile: 0" row that meant nothing to anyone reading it.
    if info.profile and (info.vcodec or "").lower() == "h264":
        lvl = ("  level %.1f" % (info.level / 10.0)
               if info.level and 9 < info.level < 100 else "")
        out.append(("Profile", "%s%s" % (info.profile, lvl)))
    out.append(("Pixel format", "%s (8-bit 4:2:0)" % info.pix_fmt
                if info.pix_fmt in SAFE_PIX_FMTS and info.pix_fmt
                else (info.pix_fmt or "?")))
    if info.width and info.height:
        out.append(("Frame size", "%d x %d" % (info.width, info.height)))
    if info.fps:
        out.append(("Frame rate", "%.6g fps" % info.fps))
    if short_keyint(info):
        out.append(("Key frames", "every %d frames or closer"
                    % short_keyint(info)))
    if info.duration:
        out.append(("Length", "%.2f s" % info.duration))
    # Worth stating outright: most Spike 2 clips carry no audio track, and a
    # replacement can bring one.  A Spike 2 machine never plays it: its player
    # has no sound output (PAD-2661; core/clip_track puts it on a game sound).
    out.append(("Audio", "none" if not info.has_audio
                else "%d Hz, %d ch" % (info.audio_rate, info.audio_channels)))
    return out


def dropin_ffmpeg_command(info, ext, src="input.mov", dst="output"):
    """An ffmpeg command line that turns *src* into a drop-in for the clip
    *info* describes, or ``None`` when it can't be built.

    For users who would rather encode their own files than let the app do it —
    a tester tunes his own key-frame interval so long clips play smoothly on
    the machine, and without knowing the target he was guessing.  Everything
    that isn't dictated by the slot (bitrate, preset, and the key-frame
    interval unless the slot needs a short one) is deliberately left out, so
    it can be tuned without fighting the parts that have to match.
    """
    if info is None or not info.width or not info.height:
        return None
    codec = (info.vcodec or "").lower()
    # The slot's own codec, not the container's default: a libx264 line under
    # a .webm slot isn't merely suboptimal, ffmpeg refuses to mux it at all.
    enc = _ENCODER_NAMES.get(codec) or _ENCODER_NAMES.get(
        _DEFAULT_CODEC.get(ext or ".mp4", "h264"))
    args = ["ffmpeg", "-i", src, "-c:v", enc]
    if codec == "h264":
        prof = _X264_PROFILES.get((info.profile or "").strip().lower())
        if prof:
            args += ["-profile:v", prof]
            if info.level and 9 < info.level < 100:
                args += ["-level", "%.1f" % (info.level / 10.0)]
    args += ["-pix_fmt", info.pix_fmt or "yuv420p",
             "-vf", "scale=%d:%d" % (info.width, info.height)]
    if info.fps:
        args += ["-r", "%.6g" % info.fps]
    args += _keyint_args(info)
    args += ["-an", dst + (ext or ".mov")]
    return " ".join(args)


def _encode_timeout(duration):
    """Wall-clock cap in seconds for one ffmpeg encode of a *duration*-second
    clip.

    The cap exists only to catch a truly hung ffmpeg — it must never kill an
    encode that is merely slow.  A flat 900s did exactly that: VP9 on a slow
    machine can run well below realtime, so a full-song replacement (a
    9-minute GNR webm) could need more than 15 minutes.  Long clips go in
    pieces on every core now (:mod:`core.video_pieces`), but one that is
    encoded whole after all still needs the time.  Scale with
    the clip length (20x realtime is far slower than any working encode),
    bounded to [15 minutes, 4 hours]; unknown length gets a flat hour.
    """
    if not duration or duration <= 0:
        return 3600
    return max(900, min(int(duration * 20), 4 * 3600))


def _timeout_error(seconds):
    """Human-readable failure detail for an encode that hit the wall-clock
    cap (str(TimeoutExpired) would dump the whole ffmpeg command line)."""
    return (f"re-encode timed out after {seconds // 60} minutes — ffmpeg was "
            f"found and ran, but converting this clip is too slow on this "
            f"machine.  Try a shorter clip, or supply one already in the "
            f"slot's exact format (container/codec/resolution/fps) so it "
            f"copies through without re-encoding")


# An encoding ffmpeg prints stats to stderr every ~half second, so a long
# silence means it's wedged (source on a dropped network share, cloud file
# that won't download), not slow.  This catches a hung ffmpeg in minutes
# even though the wall-clock cap above is sized for hours-long slow encodes.
_STALL_LIMIT = 300


def _stall_error():
    return (f"ffmpeg produced no output for {_STALL_LIMIT // 60} minutes and "
            f"was stopped — the replacement file may be unreadable (network "
            f"drive dropped?  cloud placeholder not downloaded?).  Check it "
            f"plays in a video player, then try again")


#: Headrooms for the byte-budget ladder: how much of the budget an attempt
#: aims at.  Only the FIRST is a guess — every later one is applied to a rate
#: corrected by what the previous attempt actually produced
#: (:func:`_corrected_bitrate`), so the ladder is a safety margin rather than
#: the whole of the search.
_BUDGET_HEADROOMS = (0.92, 0.80, 0.62)


def _corrected_bitrate(vbps, size, budget, headroom):
    """The ``-b:v`` for the next attempt after one asking *vbps* muxed to
    *size* bytes against *budget*.

    The old ladder just re-asked for a smaller slice of the budget and hoped
    the encoder obeyed.  libvpx-vp9 does not: single-pass VBR at 1360x768
    overshoots ``-b:v`` by about 1.6x on real material, so 0.92 → 0.80 → 0.62
    (a 33% span) could not close a gap that needed 60%, and all three attempts
    landed within a couple of per cent of each other — a 2.17 MB clip "shrunk"
    to 2.14 MB against a 1.67 MB slot, three times over (PAD-192).

    Scaling the rate by what the encoder DID rather than by what it was asked
    makes the next attempt land near ``budget × headroom`` whatever the
    encoder's ratio is, so the same ladder serves VP8, VP9 and x264.  It only
    ever reduces: this is called only on an overshoot, where
    ``budget × headroom < size``.
    """
    return max(40_000, int(vbps * (budget * headroom) / max(1, size)))


def _encoder_is_stuck(size, prev_size):
    """Whether an attempt got no smaller than the one before it, meaning the
    encoder has hit its own quality floor and the budget is simply out of
    reach for this clip at this resolution.

    At the coarsest quantizer libvpx still emits what the picture costs — a
    noisy 1360x768 source pinned at ``q=63`` holds ~1.35 Mbps no matter how
    low ``-b:v`` goes.  Re-asking is then pure wall-clock (each attempt is a
    full encode), and the honest answer is the one the caller already gives:
    the clip has to be shorter or simpler.
    """
    return prev_size is not None and size >= prev_size * 0.98


def _two_pass_wanted(vargs):
    """Whether a byte-budgeted encode with *vargs* should run libvpx's
    analysis pass first.

    VP9's single-pass rate controller is advisory — it cannot know what the
    rest of the clip costs, so it spends early and overshoots (measured at
    1.58-1.66x across the whole ladder on 1360x768 material).  The stats file
    from a first pass makes the second one land within ~4% of the target,
    which is inside the ladder's own headroom, so the FIRST attempt fits and
    nothing is re-encoded twice.  It is not slower in practice: the analysis
    pass is cheap (~20% of an encode) and it replaces two further full
    attempts that were going to fail anyway.

    x264 needs none of this — its single-pass VBR already tracks ``-b:v``.
    """
    return _is_vpx(vargs)


def _pass_args(two_pass, pass_no, passlog):
    """``-pass``/``-passlogfile`` for one attempt, or nothing at all."""
    if not two_pass:
        return []
    return ["-pass", str(pass_no), "-passlogfile", passlog]


def _run_budgeted_attempt(build_cmd, two_pass, scratch, limit, cancel_cb):
    """Run one attempt of a byte-budgeted encode.

    *build_cmd(pass_no, out_path)* returns the argv; with *two_pass* it is
    called twice, the analysis pass writing to *scratch* (a throwaway beside
    the real output, so ffmpeg picks the muxer off the extension exactly as
    it does for the real thing and no format has to be named twice).  Returns
    the last run's ``(rc, stderr, abort)``.
    """
    if two_pass:
        rc, stderr, abort = _run_ffmpeg_watched(build_cmd(1, scratch), limit,
                                                cancel_cb)
        if abort or rc != 0:
            return rc, stderr, abort
    return _run_ffmpeg_watched(build_cmd(2 if two_pass else 0, None), limit,
                               cancel_cb)


def _pass_workspace(two_pass, ext):
    """``(work_dir, passlogfile, scratch_output)`` for a two-pass encode, or
    three Nones when the encode needs none — a build replaces hundreds of
    clips, and only the handful over their slot ever runs two passes."""
    if not two_pass:
        return None, None, None
    work = pad_temp.mkdtemp(prefix="pad_vidbudget_")
    return (work, os.path.join(work, "pass"),
            os.path.join(work, "analysis" + (ext or ".webm")))


def _run_ffmpeg_watched(cmd, limit, cancel_cb=None):
    """Run an ffmpeg encode under a watchdog instead of one blocking wait.

    Returns ``(returncode, stderr_tail, abort)`` where *abort* is ``None``
    for a normal exit, or ``"cancelled"`` / ``"stall"`` / ``"timeout"`` when
    the process was killed (user cancel, no stderr activity for
    :data:`_STALL_LIMIT` seconds, or *limit* seconds total).  Distinguishing
    stalled from slow is what lets the wall-clock cap be generous: a working
    encode streams stats to stderr continuously, a wedged one goes silent.
    """
    proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE,
                            creationflags=_CREATE_FLAGS)
    tail = bytearray()
    last_activity = [time.monotonic()]

    def _drain():
        try:
            for chunk in iter(lambda: proc.stderr.read1(4096), b""):
                last_activity[0] = time.monotonic()
                tail.extend(chunk)
                if len(tail) > 131072:      # keep only the recent stderr
                    del tail[:-65536]
        except (OSError, ValueError):
            pass

    reader = threading.Thread(target=_drain, daemon=True)
    reader.start()
    start = time.monotonic()
    abort = None
    while proc.poll() is None:
        now = time.monotonic()
        if cancel_cb is not None and cancel_cb():
            abort = "cancelled"
        elif now - last_activity[0] > _STALL_LIMIT:
            abort = "stall"
        elif now - start > limit:
            abort = "timeout"
        if abort:
            proc.kill()
            proc.wait()
            break
        try:                                # back the moment it is done
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            pass
    reader.join(timeout=5)
    return proc.returncode, bytes(tail), abort


# The fewest bits per pixel per second an H.264 conversion is given, whatever
# the clip it replaces was encoded at: twice the bar the Write warning and the
# Check-card report call blocky (core.video_quality.BLOCKY_BPP).  It only
# decides anything when that clip is itself lean -- a few of Stern's long
# attract loops, or a project extracted from a card an older version built.
CONVERT_FLOOR_BPP = 0.06

# "Best quality" (the Video tab option, for a card built with room to spare):
# an H.264 conversion at constant quality instead of the replaced clip's
# bitrate.  CRF 16 is near-transparent for this material; x264's preset and
# every other setting stay what a conversion has always used, so the stream
# is shaped exactly like the ones the machine already plays and only the
# bits spent differ.  The peak is capped for the decoder's sake at
# BEST_MAX_BPP of the slot's own pixel rate (20 Mbps at 1360x768/30 fps,
# half as much again as the highest-rate stock clip measured, 13.3 Mbps on
# Godzilla 1.16) and never above BEST_MAX_BPS.
BEST_CRF = 16
BEST_MAX_BPP = 0.64
BEST_MAX_BPS = 20_000_000


def best_quality_cap(info):
    """The peak bitrate a best-quality conversion into a slot shaped like
    *info* may reach."""
    if info is None or info.width <= 0 or info.height <= 0:
        return BEST_MAX_BPS
    fps = info.fps if info.fps > 0 else 30.0
    return int(min(BEST_MAX_BPS, BEST_MAX_BPP * info.width * info.height * fps))


def _rate_str(bps):
    """``7.4 Mbps`` / ``820 kbps`` for a log line."""
    if bps >= 1e6:
        return "%.1f Mbps" % (bps / 1e6)
    return "%d kbps" % round(bps / 1000)


def atempo_chain(speed):
    """An ffmpeg audio filter playing sound *speed* times as fast at its
    own pitch (PAD-1232).  One ``atempo`` takes 0.5-2.0 on older ffmpeg
    builds, so a bigger change is a chain of them."""
    parts = []
    speed = float(speed)
    while speed > 2.0:
        parts.append(2.0)
        speed /= 2.0
    while speed < 0.5:
        parts.append(0.5)
        speed /= 0.5
    parts.append(speed)
    return ",".join("atempo=%.6f" % p for p in parts)


def speed_words(mine, stock):
    """How much a *mine*-second clip is slowed down or sped up to run
    *stock* seconds, the way the Video tab says it: "2.5% slower",
    "20% faster", "same speed" (PAD-1232)."""
    if not mine or not stock:
        return ""
    pct = (1.0 - float(mine) / float(stock)) * 100.0
    if abs(pct) < 0.05:
        return "same speed"
    n = abs(pct)
    num = ("%.1f" % n) if n < 10 else ("%d" % round(n))
    return "%s%% %s" % (num, "slower" if pct > 0 else "faster")


def transcode_video_to(src_path, dst_path, original_info,
                       match_length=False, cancel_cb=None, max_bytes=None,
                       match_bitrate=None, best_quality=False, colour=None,
                       loop=False, stretch=False):
    """Transcode *src_path* into *dst_path*, whose extension selects the
    output container / codec.

    With the graphics card turned on (:mod:`core.build_encoder`), a clip it
    can match is encoded there, and by libx264 when that fails or comes out
    above the slot's profile or level.

    Resolution, frame rate, and (where the format allows) the alpha channel
    are matched to *original_info* so the result drops into the slot it
    replaces.  When *match_length* is set, the result is trimmed or padded to
    the original's duration; with *loop* too, a shorter source is played
    over and over until it fills that duration (PAD-1226) instead of holding
    its last frame; with *stretch* instead, the source is slowed down or sped
    up (picture and sound together, the sound keeping its pitch) so it runs
    exactly that duration (PAD-1232).  *cancel_cb* (returns truthy to abort) is polled
    during the encode so a user Cancel stops ffmpeg promptly.  Returns
    ``(ok, actions)`` — *actions* is a short human-readable summary; on
    failure *ok* is False and *actions* is an error.

    The slot's own AUDIO shape is matched too: a slot whose clip has no audio
    track gets a replacement with none either.  Nearly every Spike 2 clip is
    silent and the game plays its own sound.  A Spike 2 machine never plays a
    track inside a clip (PAD-2661: its player has no sound output), so one
    only takes up room on the card; ``core/clip_track`` is how it is heard.  The
    test is per-SLOT, not a blanket rule: a census of 2251 clips across five
    titles found Led Zeppelin, Godzilla, Jaws and John Wick entirely silent
    but Deadpool carrying audio on 7 of its 99, so the clip being replaced is
    the only thing worth matching.

    *max_bytes*, when given, is a byte budget the muxed result should land
    under — for slots whose size is pinned (Sonic-era JJP, Spike 2), where a
    clip that overshoots has to be re-encoded again at build time and pays a
    second generation of loss for it.  Folding the budget into this encode
    makes that one encode instead of two.  It is a target, not a guarantee:
    if the budget still can't be met the oversized result is returned anyway
    (with a note), because the build's own fit is a better place to fail than
    a staging step that would otherwise drop the user's clip entirely.

    *match_bitrate*, when given and there is no budget, is the bitrate of the
    clip being replaced, and an H.264 encode is held to it (never below
    :data:`CONVERT_FLOOR_BPP`) instead of left on x264's default constant
    quality.  That default (CRF 23) is a statement about the SOURCE, not the
    slot: a user's 3.7 Mbps export for a 7.6 Mbps Godzilla clip came out at
    967 kbps, under the blocky bar, and every one of the 533 replaced clips on
    that user's card was such a conversion (PAD-171).  The rate is capped, not
    just targeted: a bare ``-b:v`` overshot that clip by a quarter.

    *best_quality* (no budget) replaces that held rate with a constant-quality
    H.264 encode (:data:`BEST_CRF`, peak capped by :func:`best_quality_cap`)
    scaled with Lanczos: for a card built with the room to carry it, the clip
    comes out as good as its source allows rather than as big as the stock
    clip was.  A VP8/VP9 slot gets the same idea at libvpx's scale.

    *colour*, a :class:`core.colour_profile.Profile`, is applied to every
    frame after the scale (PAD-305).

    Requires ffmpeg.
    """
    from . import build_encoder
    options = dict(match_length=match_length, cancel_cb=cancel_cb,
                   max_bytes=max_bytes, match_bitrate=match_bitrate,
                   best_quality=best_quality, colour=colour, loop=loop,
                   stretch=stretch)
    if build_encoder.enabled():
        ffmpeg = find_ffmpeg()
        codec = encoder_codec(
            os.path.splitext(dst_path)[1].lower(),
            bool(original_info and original_info.has_alpha),
            (original_info.vcodec or "") if original_info else "")
        if (build_encoder.suits(original_info, codec, max_bytes, match_bitrate,
                                best_quality, short_keyint(original_info))
                and build_encoder.available(ffmpeg)):
            with build_encoder.encoding():
                ok, detail = _transcode_with(
                    src_path, dst_path, original_info,
                    build_encoder.encoder_args(original_info), **options)
            if ok and not _above_slot(dst_path, original_info):
                return True, ", ".join(
                    a for a in (detail, build_encoder.NOTE) if a)
            if detail == "cancelled":
                return False, detail
            if not ok:
                build_encoder.failed(ffmpeg)
    return _transcode_with(src_path, dst_path, original_info, None, **options)


def _surround_args(source, slot_info):
    """``-ac`` bringing *source*'s surround sound down to the slot's channels
    (two when the slot's aren't known); nothing for stereo and mono.  A film's
    usual 5.1 layout is one libopus refuses, so the whole conversion of such a
    clip into a VP9 slot failed (PAD-2771)."""
    have = (getattr(source, "audio_channels", 0) or 0) if source else 0
    want = (getattr(slot_info, "audio_channels", 0) or 2) if slot_info else 2
    return ["-ac", str(want)] if have > 2 and have > want else []


def _above_slot(path, slot_info):
    """Whether the H.264 clip at *path* came out at a higher profile or level
    than the slot's own, or can't be read back at all."""
    made = detect_video_info(path)
    rank, slot_rank = profile_rank(made), profile_rank(slot_info)
    if rank is None or (slot_rank is not None and rank > slot_rank):
        return True
    return bool(slot_info.level and slot_info.level > 9
                and (made.level or 0) > slot_info.level)


def _transcode_with(src_path, dst_path, original_info, gpu_args,
                    match_length=False, cancel_cb=None, max_bytes=None,
                    match_bitrate=None, best_quality=False, colour=None,
                    loop=False, stretch=False):
    """One go at :func:`transcode_video_to`: by *gpu_args*, the graphics
    card's H.264 flags, or with ``None`` by the processor."""
    from . import build_encoder
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "need ffmpeg to convert video"
    ext = os.path.splitext(dst_path)[1].lower()
    alpha = bool(original_info and original_info.has_alpha)
    slot_codec = ((original_info.vcodec or "") if original_info else "").lower()
    vargs, aargs = _video_codec_args(ext, alpha, slot_codec)
    if vargs is None:
        return False, f"unsupported target format {ext}"
    h264 = "libx264" in vargs
    if gpu_args:
        vargs = list(gpu_args)
    source = detect_video_info(src_path)
    reader = alpha_reader_args(source) if alpha else []
    aargs += _surround_args(source, original_info)

    actions = []
    # Worth one word in the log when the slot's own codec is what we encoded
    # to rather than the container's default — that IS the difference between
    # a clip that plays and one that plays black, and nothing else says it.
    chosen = encoder_codec(ext, alpha, slot_codec)
    if chosen and chosen != _DEFAULT_CODEC.get(ext):
        actions.append("%s (the slot's own codec)" % chosen.upper())
    vf = []
    scaled_to_slot = bool(original_info and original_info.width > 0
                          and original_info.height > 0)
    if original_info and original_info.width > 0 and original_info.height > 0:
        # Scale to the slot's exact dimensions (games expect a fixed canvas);
        # pad after a decrease-fit so odd aspect ratios letterbox instead of
        # stretching.
        vf.append(
            f"scale={original_info.width}:{original_info.height}"
            f":force_original_aspect_ratio=decrease"
            + (":flags=lanczos" if best_quality else ""))
        vf.append(
            f"pad={original_info.width}:{original_info.height}"
            f":(ow-iw)/2:(oh-ih)/2"
            + (":color=#00000000" if alpha else ""))
        actions.append(f"→{original_info.width}x{original_info.height}")
    if colour is not None:
        vf.extend(colour.ffmpeg_filters())
        actions.append(colour.label())

    # Length matching: trim a longer source, pad a shorter one.  enc_dur is
    # how many seconds of video the encode will actually produce — it drives
    # the wall-clock cap below, and the byte budget when there is one.
    src_dur = probe_duration(src_path)
    enc_dur = src_dur
    cap_to = None
    looped = False
    stretched = ""
    if match_length and original_info and original_info.duration > 0:
        target = original_info.duration
        if stretch and src_dur and abs(src_dur - target) > 0.05:
            # PAD-1232: retime the whole source to the slot's length; -t
            # still cuts at it, so a rounding frame can't run over.
            factor = target / src_dur
            vf.insert(0, "setpts=PTS*%.6f" % factor)
            if original_info.fps > 0:
                # resampled here, not only by -r: -r alone dropped a slowed
                # clip's last frame (1 s at 10 fps slowed to 3 s: 2.9 s)
                vf.insert(1, "fps=%.4f" % original_info.fps)
            vf.append("tpad=stop_mode=clone:stop_duration=0.25")
            stretched = atempo_chain(1.0 / factor)
            cap_to = target
            enc_dur = target
            actions.append("%s %.1fs→%.1fs (%s)" % (
                "slow" if factor > 1 else "speed up", src_dur, target,
                speed_words(src_dur, target)))
        elif src_dur > target + 0.05:
            cap_to = target
            enc_dur = target
            actions.append(f"trim {src_dur:.1f}s→{target:.1f}s")
        elif src_dur and src_dur < target - 0.05 and loop:
            # PAD-1226: repeat the whole source (-stream_loop before -i)
            # and cut the endless stream at the slot's length.
            looped = True
            cap_to = target
            enc_dur = target
            actions.append(f"loop {src_dur:.1f}s→{target:.1f}s")
        elif src_dur and src_dur < target - 0.05:
            vf.append(
                f"tpad=stop_mode=clone:stop_duration={target - src_dur:.3f}")
            enc_dur = target
            actions.append(f"pad {src_dur:.1f}s→{target:.1f}s")

    # Match the slot's audio shape (see the docstring).  Only when we actually
    # probed the slot: an unprobed original is not evidence that it is silent.
    silent = original_info is not None and not original_info.has_audio
    if silent:
        actions.append("no audio (slot has none)")

    # Rate control.  Without a budget this is the replaced clip's own bitrate
    # (H.264, when it is known) or a fixed-quality encode whose muxed size
    # falls where it falls.  With one, the budget buys bitrate ×
    # the seconds actually being produced (enc_dur, AFTER any trim/pad — the
    # source's own length would set the rate by the wrong clip), and the
    # result is measured and retried smaller if it overshoots.
    budget = max_bytes if (max_bytes and max_bytes > 0
                           and enc_dur and enc_dur > 0) else None
    abps = 0 if silent else 96_000       # reserve bits for an audio track
    limit = _encode_timeout(enc_dur)
    over = ""

    # Without a budget, an H.264 encode is held to the bitrate of the clip it
    # replaces (see the docstring).  The floor is judged on the slot's own
    # geometry, which is what the output has.
    # Best quality runs at constant quality first and keeps vmatch as its
    # FLOOR: a picture simple enough to come in under the replaced clip's
    # bitrate is encoded again at that bitrate, so a best-quality clip never
    # gets fewer bits than a normal build would give it.
    vmatch = None
    best = bool(best_quality and not budget)
    best_cap = best_quality_cap(original_info) if best else 0
    if (not budget and h264
            and match_bitrate and match_bitrate > 0):
        floor = 0
        if (original_info and original_info.width > 0
                and original_info.height > 0):
            fps = original_info.fps if original_info.fps > 0 else 30.0
            floor = CONVERT_FLOOR_BPP * (original_info.width
                                         * original_info.height * fps)
        vmatch = int(max(match_bitrate - abps, floor))

    # A budgeted libvpx encode gets its analysis pass, and each retry a rate
    # corrected by what the last one actually produced — without both, a VP9
    # slot's budget is missed on all three attempts and the build pays a
    # second generation of loss re-encoding what this step was meant to fit
    # (PAD-192; the same ladder runs in shrink_video_to_size).
    two_pass = bool(budget) and _two_pass_wanted(vargs)
    work, passlog, scratch = _pass_workspace(two_pass, ext)
    headrooms = (list(_BUDGET_HEADROOMS) if budget
                 else [None, None] if (best and vmatch) else [None])
    vbps = None
    prev_size = None
    floored = False
    try:
        for i, hr in enumerate(headrooms):
            if budget and vbps is None:            # only the first is a guess
                vbps = max(40_000, int(budget * 8 * hr / enc_dur) - abps)

            def build_cmd(pass_no, out, _vbps=vbps, _floored=floored):
                cmd = [ffmpeg, "-y"]
                if looped:
                    cmd += ["-stream_loop", "-1"]
                cmd += reader + ["-i", src_path]
                if vf:
                    cmd += ["-vf", ",".join(vf)]
                if original_info and original_info.fps > 0:
                    cmd += ["-r", f"{original_info.fps:.4f}"]
                cmd += vargs
                if h264:
                    pinned = _h264_profile_args(original_info,
                                                scaled_to_slot)
                    cmd += (build_encoder.level_args(pinned, original_info)
                            if gpu_args else pinned)
                cmd += _keyint_args(original_info)
                cmd += theora_args(ffmpeg, vargs)
                if budget:
                    cmd += ["-b:v", str(_vbps)]
                    if pass_no != 1:               # stats pass needs no cap
                        cmd += ["-maxrate", str(_vbps),
                                "-bufsize", str(_vbps * 2)]
                elif vmatch and (_floored or not best):
                    cmd += ["-b:v", str(vmatch), "-maxrate", str(vmatch),
                            "-bufsize", str(vmatch * 2)]
                elif best and h264:
                    cmd += (["-cq", str(build_encoder.BEST_CQ), "-b:v", "0"]
                            if gpu_args else ["-crf", str(BEST_CRF)])
                    cmd += ["-maxrate", str(best_cap),
                            "-bufsize", str(best_cap * 2)]
                else:
                    cmd += _vpx_quality_args(vargs, original_info, best)
                if silent or pass_no == 1:
                    cmd += ["-an"]
                else:
                    if stretched:
                        cmd += ["-af", stretched]
                    cmd += aargs
                    if budget:
                        cmd += ["-b:a", str(abps)]
                if cap_to is not None:
                    cmd += ["-t", f"{cap_to:.3f}"]
                cmd += _pass_args(two_pass, pass_no, passlog)
                cmd.append(out or dst_path)
                return _clean_args(cmd)          # Simon (2026-12-04): no hidden personal data

            try:
                # A long VP9 / VP8 / Theora clip goes in pieces on every core;
                # whole when it doesn't suit or the pieces don't work out.
                made = None
                if i == 0 and original_info and video_pieces.suits(
                        vargs, alpha, enc_dur, _piece_rate(original_info, source),
                        budget):
                    made = video_pieces.encode(
                        ffmpeg, (["-stream_loop", "-1"] if looped else [])
                        + reader + ["-i", src_path], vf,
                        f"{_piece_rate(original_info, source):.4f}", cap_to,
                        dst_path, vargs,
                        _keyint_args(original_info) + theora_args(ffmpeg, vargs),
                        enc_dur, _vpx_quality_args(vargs, original_info, best),
                        _run_ffmpeg_watched, limit, _STALL_LIMIT,
                        audio=(None if silent or not (source and source.has_audio) else
                               (["-af", stretched] if stretched else []) + aargs
                               + (["-b:a", str(abps)] if budget else [])),
                        budget=budget, gop=short_keyint(original_info),
                        cancel_cb=cancel_cb, log=actions.append)
                if made == "cancelled":
                    return False, "cancelled"
                rc, stderr, abort = (0, b"", None) if made else \
                    _run_budgeted_attempt(build_cmd, two_pass, scratch, limit,
                                          cancel_cb)
            except OSError as e:
                return False, str(e)
            if abort == "cancelled":
                return False, "cancelled"
            if abort == "stall":
                return False, _stall_error()
            if abort == "timeout":
                return False, _timeout_error(limit)
            if rc != 0 or not os.path.isfile(dst_path) \
                    or os.path.getsize(dst_path) == 0:
                err = stderr.decode("utf-8", "replace").strip().splitlines()
                return False, (err[-1] if err
                               else f"ffmpeg failed (code {rc})")

            size = os.path.getsize(dst_path)
            if not budget or size <= budget:
                if (best and vmatch and not floored and enc_dur
                        and size * 8 / enc_dur < vmatch * 0.95):
                    floored = True         # again, at the replaced clip's rate
                    continue
                if budget:
                    actions.append(f"fitted to the slot's {budget} bytes")
                elif best and enc_dur:
                    actions.append("best quality, %s%s" % (
                        _rate_str(size * 8 / enc_dur),
                        " (held up to the clip it replaces)" if floored
                        else ""))
                elif vmatch and enc_dur:
                    # The number a user compares against their own export and
                    # the stock clip, so it is what came out, not what was
                    # asked for.
                    actions.append("encoded at %s (the clip it replaces is %s)"
                                   % (_rate_str(size * 8 / enc_dur),
                                      _rate_str(match_bitrate)))
                return True, ", ".join(a for a in actions if a)
            over = (f"still {size} bytes against the slot's {budget} — "
                    f"the build will re-encode it to fit")
            if _encoder_is_stuck(size, prev_size):
                break
            prev_size = size
            if i + 1 < len(headrooms):
                vbps = _corrected_bitrate(vbps, size, budget,
                                          headrooms[i + 1])
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)

    # Budget missed on every attempt.  The clip is staged anyway: the build's
    # own fit handles it exactly as it did before there was a budget here, and
    # refusing at this point would drop the user's replacement for a quality
    # optimisation rather than a correctness problem.
    actions.append(over)
    return True, ", ".join(a for a in actions if a)


def remux_video_to(src_path, dst_path, original_info, cancel_cb=None):
    """Repackage *src_path* into *dst_path*'s container without re-encoding it.

    For the replacement that already IS the clip the slot needs and is only
    wrapped wrong: a tester encoded his to the slot's codec, resolution and frame
    rate but wrote it as ``.mp4`` where the card's clip is QuickTime, and the
    build then refused it as a drop-in (right — the wrapper really is part of
    what the machine reads).  Re-encoding to fix a container costs a whole
    generation of quality for nothing; a stream copy rewrites only the
    container boxes and leaves every coded frame bit-for-bit identical.

    The slot's AUDIO shape still applies (see :func:`transcode_video_to`): a
    silent slot gets a silent replacement.  Returns ``(ok, actions)``.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "need ffmpeg to repackage video"
    ext = os.path.splitext(dst_path)[1].lower()
    cmd = [ffmpeg, "-y", "-i", src_path, "-c", "copy"]
    actions = ["repackaged as %s (no re-encode)" % (ext or "the slot's format")]
    if original_info is not None and not original_info.has_audio:
        cmd += ["-an"]
        actions.append("no audio (slot has none)")
    cmd.append(dst_path)
    cmd = _clean_args(cmd)                 # Simon (2026-12-04): no hidden personal data

    limit = _encode_timeout(probe_duration(src_path))
    try:
        rc, stderr, abort = _run_ffmpeg_watched(cmd, limit, cancel_cb)
    except OSError as e:
        return False, str(e)
    if abort == "cancelled":
        return False, "cancelled"
    if abort == "stall":
        return False, _stall_error()
    if abort == "timeout":
        return False, _timeout_error(limit)
    if rc == 0 and os.path.isfile(dst_path) \
            and os.path.getsize(dst_path) > 0:
        return True, ", ".join(actions)
    err = stderr.decode("utf-8", "replace").strip().splitlines()
    return False, (err[-1] if err else f"ffmpeg failed (code {rc})")


def shrink_video_to_size(src_path, dst_path, max_bytes, original_info=None,
                         attempts=3, cancel_cb=None):
    """Re-encode *src_path* into *dst_path* (same container/codec/resolution)
    targeting a muxed file no larger than *max_bytes*.

    Needed for in-place asset patching (e.g. Stern Spike 2), where a
    replacement must fit the original file's exact byte slot — the filesystem
    isn't resized, so the new bytes have to be ``<= max_bytes``.  Derives a
    video bitrate from the clip's duration and the byte budget, hard-caps the
    rate (``-maxrate`` / ``-bufsize``), and retries with a smaller budget if
    the muxed result still overshoots.  Returns ``(ok, detail)`` — on success
    *detail* is the final byte size as a string; on failure it's an error
    message.  The caller pads the (``<= max_bytes``) result up to the exact
    slot size.  Requires ffmpeg.
    """
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        return False, "need ffmpeg to shrink video"
    if max_bytes <= 0:
        return False, "no byte budget"
    ext = os.path.splitext(dst_path)[1].lower()
    info = original_info or detect_video_info(src_path)
    alpha = bool(info and info.has_alpha)
    source = detect_video_info(src_path)
    reader = alpha_reader_args(source) if alpha else []
    vargs, aargs = _video_codec_args(
        ext, alpha, ((info.vcodec or "") if info else "").lower())
    if vargs is None:
        return False, f"unsupported target format {ext}"
    aargs += _surround_args(source, info)
    # The byte budget buys bitrate × the length of the clip being ENCODED, so
    # the duration has to come from the source.  *original_info* is a format
    # template — a caller may pass the SLOT's own clip to pin resolution, frame
    # rate and codec — and taking the length from that sets the rate by the
    # wrong clip: a 9-second replacement budgeted as if it were the slot's
    # 3-second original comes out three times over, on every retry.
    dur = probe_duration(src_path)
    if not dur or dur <= 0:
        dur = info.duration if info and info.duration > 0 else 0
    if not dur or dur <= 0:
        return False, "could not determine clip duration"
    # Reserve some bits for an audio track (if any) + container overhead.
    abps = 96_000 if (info is None or info.has_audio) else 0

    vf = []
    if info and info.width > 0 and info.height > 0:
        vf.append(f"scale={info.width}:{info.height}"
                  f":force_original_aspect_ratio=decrease")
        vf.append(f"pad={info.width}:{info.height}:(ow-iw)/2:(oh-ih)/2"
                  + (":color=#00000000" if alpha else ""))

    headrooms = list(_BUDGET_HEADROOMS)[:max(1, attempts)]
    two_pass = _two_pass_wanted(vargs)
    work, passlog, scratch = _pass_workspace(two_pass, ext)
    last_err = ""
    vbps = None
    prev_size = None
    try:
        for i, hr in enumerate(headrooms):
            if vbps is None:                       # only the first is a guess
                vbps = max(40_000, int(max_bytes * 8 * hr / dur) - abps)

            def build_cmd(pass_no, out, _vbps=vbps):
                cmd = [ffmpeg, "-y"] + reader + ["-i", src_path]
                if vf:
                    cmd += ["-vf", ",".join(vf)]
                if info and info.fps > 0:
                    cmd += ["-r", f"{info.fps:.4f}"]
                cmd += vargs
                if "libx264" in vargs:
                    cmd += _h264_profile_args(info, scaled_to_slot=bool(vf))
                cmd += _keyint_args(info)
                cmd += theora_args(ffmpeg, vargs)
                cmd += ["-b:v", str(_vbps)]
                # The analysis pass only collects statistics, so it is given
                # neither the rate cap nor the audio track: both cost time and
                # neither changes what the second pass is told.
                if pass_no != 1:
                    cmd += ["-maxrate", str(_vbps),
                            "-bufsize", str(_vbps * 2)]
                if abps and pass_no != 1:
                    cmd += aargs + ["-b:a", str(abps)]
                else:
                    cmd += ["-an"]
                cmd += _pass_args(two_pass, pass_no, passlog)
                cmd.append(out or dst_path)
                return _clean_args(cmd)          # Simon (2026-12-04): no hidden personal data

            limit = _encode_timeout(dur)
            try:
                made = None
                if i == 0 and info and video_pieces.suits(
                        vargs, alpha, dur, _piece_rate(info, source), max_bytes):
                    made = video_pieces.encode(
                        ffmpeg, reader + ["-i", src_path], vf,
                        f"{_piece_rate(info, source):.4f}", None, dst_path, vargs,
                        _keyint_args(info) + theora_args(ffmpeg, vargs), dur,
                        None, _run_ffmpeg_watched, limit, _STALL_LIMIT,
                        audio=(aargs + ["-b:a", str(abps)]
                               if abps and source and source.has_audio else None),
                        budget=max_bytes, gop=short_keyint(info),
                        cancel_cb=cancel_cb)
                if made == "cancelled":
                    return False, "cancelled"
                rc, stderr, abort = (0, b"", None) if made else \
                    _run_budgeted_attempt(build_cmd, two_pass, scratch, limit,
                                          cancel_cb)
            except OSError as e:
                return False, str(e)
            if abort == "cancelled":
                return False, "cancelled"
            if abort == "stall":
                return False, _stall_error()
            if abort == "timeout":
                return False, _timeout_error(limit)
            if rc == 0 and os.path.isfile(dst_path):
                sz = os.path.getsize(dst_path)
                if 0 < sz <= max_bytes:
                    return True, str(sz)
                last_err = f"re-encode landed at {sz} > {max_bytes} bytes"
                if _encoder_is_stuck(sz, prev_size):
                    break
                prev_size = sz
                if i + 1 < len(headrooms):
                    vbps = _corrected_bitrate(vbps, sz, max_bytes,
                                              headrooms[i + 1])
            else:
                err = stderr.decode("utf-8", "replace").strip().splitlines()
                last_err = err[-1] if err else f"ffmpeg failed (code {rc})"
                break
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
    return False, last_err or "could not shrink to fit"
