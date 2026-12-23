"""The frames a Video row shows while the pointer moves over it (PAD-2345).

:func:`first` is a clip's first frame, :func:`strip` a sheet of ``N`` frames side by side, spread over the clip from its
first frame to its last.  Both are JPEG bytes, made once by ffmpeg (or by the maker's own video backend) and kept on disk
the way the small pictures are (``thumb_cache``).  No UI in here; ``webui/server.py`` serves them as ``/clip``.
"""

import concurrent.futures
import contextlib
import hashlib
import io
import os
import struct
import subprocess
import threading
import time

from . import thumb_cache, video
from .thumb_cache import stamp                      # noqa: F401 - for the callers here

VERSION = 1
N = 24
MAX_BYTES = 400 * 1024 * 1024
LONG = 150.0                        # seconds; a longer clip is read at N places instead of from end to end
RETRY = 60.0                        # a clip that gave no picture is not tried again for this long

_HEAD = struct.Struct("<8sQq")
_MAGIC = b"PADCLP%02d" % VERSION
_START, _END = b"\xff\xd8", b"\xff\xd9"
# on a busy PC the one frame somebody waits for goes before the whole clips being read
_HIGH, _LOW = (0x00008000, 0x00004000) if os.name == "nt" else (0, 0)      # ABOVE_ and BELOW_NORMAL_PRIORITY_CLASS

# a first frame never waits behind a sheet, nor a sheet the page asked for behind one made ahead
_firsts = threading.BoundedSemaphore(6)
_asked = threading.BoundedSemaphore(2)
_ahead = threading.BoundedSemaphore(1)
_lock = threading.Lock()
_making = {}                        # entry -> [lock, how many hold or wait for it]
_failed = {}                        # entry -> (head, when)
_trimmed = False


def cache_dir():
    base = os.environ.get("PAD_CLIP_CACHE")
    if base:
        return base
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "pinball_decryptor", "clips")


def entry_path(path, w, h, kind):
    key = "%d|%s|%d|%d|%s" % (VERSION, os.path.normcase(os.path.abspath(path)), w, h, kind)
    name = hashlib.sha1(key.encode("utf-8", "surrogatepass")).hexdigest()
    return os.path.join(cache_dir(), name[:2], name + ".clip")


def first(path, w, h):
    """The first frame of the clip *path* in a box of *w* x *h*, as JPEG bytes, or None when it gives no picture."""
    return _get(path, w, h, "first", _firsts, lambda: _first(path, w, h))


def strip(path, w, h, dur=0.0, ahead=False, wanted=None):
    """``N`` frames of the clip side by side, each in a box of *w* x *h*, as JPEG bytes, or None.  *dur* is its length
    in seconds when known; *ahead*: made before anyone asked, so it gives way; *wanted* is asked when the turn comes."""
    return _get(path, w, h, "strip", _ahead if ahead else _asked,
                lambda: _strip(path, w, h, dur), wanted)


def _get(path, w, h, kind, turn, make, wanted=None):
    try:
        st = os.stat(path)          # before the decode: a clip replaced meanwhile makes this entry out of date
    except (OSError, ValueError):
        return None
    head = _HEAD.pack(_MAGIC, st.st_size, st.st_mtime_ns)
    entry = entry_path(path, w, h, kind)

    def have():
        return thumb_cache._read(entry, head, _START, _END)
    data = have()
    if data is not None:
        return data
    with _one_at_a_time(entry), turn:
        data = have()               # another request made it while this one waited
        if data is not None or (wanted is not None and not wanted()):
            return data
        bad = _failed.get(entry)
        if bad and bad[0] == head and time.monotonic() - bad[1] < RETRY:
            return None
        try:
            data = make()
        except Exception:           # noqa: BLE001 - a clip nothing here can read: the row just shows no picture
            data = None
        if data is None:
            _failed[entry] = (head, time.monotonic())
            return None
        _failed.pop(entry, None)
        thumb_cache._write(entry, head + data)
    _trim_once()
    return data


@contextlib.contextmanager
def _one_at_a_time(entry):
    with _lock:
        rec = _making.setdefault(entry, [threading.Lock(), 0])
        rec[1] += 1
    try:
        with rec[0]:
            yield
    finally:
        with _lock:
            rec[1] -= 1
            if not rec[1]:
                _making.pop(entry, None)


# ---- the frames --------------------------------------------------------------------------------------------------
def _scale(w, h):
    """Fit the box in the shape a player draws the clip in (dar: its pixels need not be square)."""
    return "scale=w='max(2,round(min(%d,%d*dar)))':h='max(2,round(min(%d,%d/dar)))'" % (w, h, h, w)


def _ffmpeg(args, priority, timeout=60):
    ffmpeg = video.find_ffmpeg()
    if not ffmpeg:
        return b""
    r = subprocess.run([ffmpeg, "-v", "error", "-nostdin"] + args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                       stdin=subprocess.DEVNULL, timeout=timeout, creationflags=video._CREATE_FLAGS | priority)
    return r.stdout


def _jpeg(im):
    out = io.BytesIO()
    im.convert("RGB").save(out, "JPEG", quality=82, subsampling=0)
    return out.getvalue()


def _first(path, w, h):
    backend = video.backend_for(path)
    if backend is not None:
        im = _open(backend.frame_png(path, 0.0, w, h))
        return _jpeg(im) if im else None
    # one thread: starting more takes longer than the one frame does
    data = _ffmpeg(["-threads", "1", "-i", path, "-an", "-frames:v", "1", "-vf", _scale(w, h), "-f", "image2pipe",
                    "-c:v", "mjpeg", "-q:v", "3", "-"], _HIGH, timeout=20)
    return data if data.startswith(_START) and data.endswith(_END) else None


def _strip(path, w, h, dur):
    backend = video.backend_for(path)
    if not dur or dur <= 0:
        info = backend.info(path) if backend is not None else None
        dur = (getattr(info, "duration", 0) if backend is not None else video.probe_video_duration(path)) or 0.0
    if backend is not None:
        frames = [_open(backend.frame_png(path, at, w, h)) for at in _spots(dur)]
    elif dur > LONG:
        frames = _seek(path, w, h, dur)
    else:
        frames = _decode(path, w, h, dur)
    return _sheet(frames)


def _spots(dur):
    """Where in the clip each cell is, the last a touch before the end, where there is still a frame."""
    last = max(0.0, dur - 0.05)
    return [min(k * dur / (N - 1), last) for k in range(N)]


def _decode(path, w, h, dur):
    # round=up: a cell is the frame on screen at its time, so the first one is the first frame. tpad holds the last frame
    # long enough to reach the last cell.
    step = max(dur, 0.04) / (N - 1)
    data = _ffmpeg(["-an", "-i", path, "-vf", "setpts=PTS-STARTPTS,tpad=stop_mode=clone:stop_duration=%.6f,"
                    "fps=%.6f:round=up,%s" % (step * 2, 1 / step, _scale(w, h)), "-frames:v", str(N),
                    "-f", "image2pipe", "-c:v", "ppm", "-"], _LOW)
    return _ppms(data)


def _seek(path, w, h, dur):
    def one(at):
        return _ppms(_ffmpeg(["-threads", "1", "-ss", "%.3f" % at, "-i", path, "-an", "-frames:v", "1", "-vf",
                              _scale(w, h), "-f", "image2pipe", "-c:v", "ppm", "-"], _LOW))
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        return [got[0] if got else None for got in pool.map(one, _spots(dur))]


def _open(data):
    from PIL import Image
    if not data:
        return None
    im = Image.open(io.BytesIO(data))
    im.load()
    return im


def _ppms(data):
    """The pictures of a run of binary PPM files, as ffmpeg writes them (no comments)."""
    from PIL import Image
    out, at = [], 0
    while data[at:at + 3] == b"P6\n":
        size_end = data.index(b"\n", at + 3)
        w, h = (int(x) for x in data[at + 3:size_end].split())
        start = data.index(b"\n", size_end + 1) + 1
        at = start + w * h * 3
        if at > len(data):
            break
        out.append(Image.frombytes("RGB", (w, h), data[start:at]))
    return out


def _sheet(frames):
    """The frames in one row of exactly ``N`` cells; a frame that is missing is the one before it again."""
    from PIL import Image
    got = next((f for f in frames if f is not None), None)
    if got is None:
        return None
    cw, ch = got.size
    sheet = Image.new("RGB", (cw * N, ch))
    for k in range(N):
        if k < len(frames) and frames[k] is not None:
            got = frames[k] if frames[k].size == (cw, ch) else frames[k].resize((cw, ch))
        sheet.paste(got.convert("RGB"), (k * cw, 0))
    return _jpeg(sheet)


def _trim_once():
    """Tidy the folder in the background, once per run of the app."""
    global _trimmed
    with _lock:
        if _trimmed:
            return
        _trimmed = True
    threading.Thread(target=thumb_cache.trim, args=(MAX_BYTES,), kwargs={"folder": cache_dir(), "ext": ".clip"},
                     daemon=True, name="clip-trim").start()
