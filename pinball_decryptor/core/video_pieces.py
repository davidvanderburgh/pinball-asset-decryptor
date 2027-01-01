"""A long VP9, VP8 or Theora clip, encoded in pieces on every core (PAD-2771).

libvpx and libtheora use few cores for one clip: Theora one, VP8 a few, VP9
about eight threads' worth at twice the work.  A short clip doesn't matter
(several convert at once); a song-length one was minutes on two or three
cores.  Here the clip is:

1. **split** by one ffmpeg that runs exactly the filters, frame rate and
   length cut the whole-clip encode would, into lossless video on a pipe, cut
   here into pieces of :data:`PIECE_FRAMES`.  The same ffmpeg writes the
   sound track, so picture and sound come from one clock;
2. **encoded** a piece per core, one thread each (:data:`_SLOTS` is shared by
   every clip being converted);
3. **joined** without re-encoding.  The encoders put a key frame every 128
   frames anyway, so a join costs no extra one.

VP9 in pieces at the whole clip's own settings is only 1.5x faster (the work
is the same, there are just more hands), so most pieces use the realtime
encoder at a quality number that gives the same picture (:func:`_vp9_step`).

Any trouble returns ``None`` and the caller encodes the clip whole, as before.
"""

import io
import json
import math
import os
import re
import shutil
import subprocess
import threading
import time

from .audio import _CREATE_FLAGS, find_ffprobe
from .hidden_data import with_clean_args as _clean_args
from . import pad_temp

#: Shorter clips are one job each, as before.
MIN_SECONDS = 60.0
#: With fewer cores than this there is nothing to gain.
MIN_CORES = 4
#: libvpx's own key-frame distance, so a piece is one key frame and its
#: followers and a join adds none.
PIECE_FRAMES = 128
#: The lossless pieces stop (and the clip is encoded whole) before the temp
#: drive has less than this left.
MIN_FREE = 3 << 30

_CORES = os.cpu_count() or 1
#: Lossless pieces cut ahead of the encoders, in bytes: about two minutes
#: of 1360x768.  Plenty to do keeps every core busy to the end.
MAX_AHEAD = 2 << 30
#: One slot per core for every clip being converted together.
_SLOTS = threading.BoundedSemaphore(_CORES)

#: Matroska element ids the cutter knows; anything else is passed over whole.
_SEGMENT = b"\x18\x53\x80\x67"
_CLUSTER = b"\x1f\x43\xb6\x75"

_CODECS = {"libvpx": "vp8", "libvpx-vp9": "vp9", "libtheora": "theora"}


def codec_of(vargs):
    """``vp8`` / ``vp9`` / ``theora`` for the encoder *vargs* drives, or
    ``""`` for one that uses every core by itself."""
    for name, codec in _CODECS.items():
        if name in vargs:
            return codec
    return ""


def suits(vargs, alpha, seconds, fps, budget=None):
    """Whether a clip is worth encoding in pieces, and can be."""
    codec = codec_of(vargs)
    if not codec or alpha or _CORES < MIN_CORES:
        return False
    if not seconds or seconds < MIN_SECONDS or not fps or fps <= 0:
        return False
    # Theora only takes a quality number here; held to a size it is rare
    # enough to stay one job.
    return not (budget and codec == "theora")


def piece_frames(codec, gop=0):
    """Frames per piece: a multiple of the slot's key-frame spacing *gop*
    when it has to be kept, and of libtheora's own 12."""
    step = gop or (12 if codec == "theora" else 0)
    return max(step, PIECE_FRAMES // step * step) if step else PIECE_FRAMES


#: The split runs a step above the encoders it feeds, or sixteen of them leave
#: it too little to keep them busy (Windows only; 0 elsewhere).
_AHEAD = getattr(subprocess, "ABOVE_NORMAL_PRIORITY_CLASS", 0)


def _wide_pipe():
    """``(readable file, writable descriptor)`` of a pipe with room for a few
    megabytes.  Windows gives a plain one 4 KB, so ffmpeg stood still for
    every read: the split took 1.6 times as long as into a file."""
    size = 8 << 20
    if os.name == "nt":
        import _winapi
        import msvcrt
        r, w = _winapi.CreatePipe(None, size)
        r, w = msvcrt.open_osfhandle(r, os.O_RDONLY), msvcrt.open_osfhandle(w, 0)
    else:
        r, w = os.pipe()
        try:
            import fcntl
            fcntl.fcntl(w, getattr(fcntl, "F_SETPIPE_SZ", 1031), 1 << 20)
        except (ImportError, OSError):
            pass
    return os.fdopen(r, "rb", buffering=0), w


def _pieces(source, length):
    """Cut the Matroska stream *source* into ``(header, frames)`` pairs of
    *length* frames: the header and any run of its clusters is a file of its
    own.  The split writes one frame to a cluster."""
    stream = io.BufferedReader(source, 4 << 20)

    def element():
        """The next element as ``(id, bytes before its content, size)``."""
        first = stream.read(1)
        if not first:
            return None
        ident = first + stream.read(8 - first[0].bit_length())
        lead = stream.read(1)
        if not lead or not lead[0]:
            raise _Trouble("the split stopped halfway")
        width = 9 - lead[0].bit_length()
        raw = lead + stream.read(width - 1)
        size = int.from_bytes(raw, "big") & ((1 << 7 * width) - 1)
        return ident, ident + raw, size

    def content(size):
        data = stream.read(size)
        if len(data) != size:
            raise _Trouble("the split stopped halfway")
        return data

    head = b""
    while True:
        got = element()
        if got is None:
            return
        ident, raw, size = got
        if ident == _CLUSTER:
            break
        head += raw if ident == _SEGMENT else raw + content(size)
    ahead = [raw + content(size)]

    def frames():
        for _ in range(length):
            if not ahead:
                return
            yield ahead.pop()
            while True:
                got = element()
                if got is None:
                    return
                ident, raw, size = got
                data = content(size)
                if ident == _CLUSTER:
                    ahead.append(raw + data)
                    break
    while ahead:
        yield head, frames()


def _labels(ffmpeg, src_args, vf, fps, work, run, limit, cancel_cb):
    """The colour labels the whole encode's frames would carry, as a
    ``setparams`` filter, or ``""`` for full-range ones.  Ut Video can't say
    "not labelled" and turns full range into limited, so the first is put
    right on every piece and the second goes through H.264 instead."""
    first = os.path.join(work, "first.mkv")
    cmd = [ffmpeg, "-y"] + list(src_args)
    if vf:
        cmd += ["-vf", ",".join(vf)]
    rc, _err, abort = run(
        cmd + ["-r", fps, "-an", "-sn", "-dn", "-frames:v", "1", "-pix_fmt",
               "yuv420p", "-c:v", "libx264", "-preset", "ultrafast", "-qp",
               "0", first], limit, cancel_cb)
    if abort == "cancelled":
        raise _Cancelled()
    probe = find_ffprobe()
    if rc or abort or not probe:
        return ""
    got = subprocess.run(
        [probe, "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=color_range,color_space,color_transfer,color_primaries",
         "-of", "json", first], stdin=subprocess.DEVNULL, capture_output=True,
        timeout=60, creationflags=_CREATE_FLAGS)
    try:
        tags = json.loads(got.stdout.decode("utf-8", "replace"))["streams"][0]
    except (ValueError, KeyError, IndexError):
        return ""
    if tags.get("color_range", "tv") not in ("tv", "unknown"):
        return ""
    return "setparams=range=%s:colorspace=%s:color_trc=%s:color_primaries=%s" % tuple(
        tags.get(k, "unknown") for k in ("color_range", "color_space",
                                         "color_transfer", "color_primaries"))


class _Trouble(Exception):
    """The pieces can't make this clip: encode it whole."""


class _Cancelled(Exception):
    pass


class _Clip:
    """One clip's split, its pieces and the encodes running on them."""

    def __init__(self, work, keep, run, limit):
        self.work = work
        self.keep = keep                 # lossless pieces wanted again
        self.run = run                   # video._run_ffmpeg_watched
        self.limit = limit
        self.cond = threading.Condition()
        self.pieces = {}                 # index -> (path, frames)
        self.split_done = False
        self.stop = threading.Event()
        self.error = ""
        self.tasks = []                  # (priority, index, out, jobs)
        self.left = 0                    # tasks not finished
        self.sizes = {}                  # index -> bytes of its piece
        self.waiting = 0                 # bytes of pieces not encoded yet
        self.threads = []
        self.on_piece = None
        self.procs = []
        self.heard = time.monotonic()    # when the split last gave anything

    def piece(self, index):
        return os.path.join(self.work, "piece%05d.mkv" % index)

    # -- split -----------------------------------------------------------

    def fail(self, why):
        with self.cond:
            self.error = self.error or why
            self.stop.set()
            self.cond.notify_all()

    def start_split(self, cmd, length):
        t = threading.Thread(target=self._guard, args=(self._split, cmd, length),
                             daemon=True)
        t.start()
        self.threads.append(t)

    def _guard(self, fn, *args):
        try:
            fn(*args)
        except _Cancelled:
            pass
        except Exception as e:                # noqa: BLE001 - any fault falls back
            self.fail(str(e) or type(e).__name__)

    def _split(self, cmd, length):
        source, sink = _wide_pipe()
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=sink,
                                    stderr=subprocess.PIPE, bufsize=0,
                                    creationflags=_CREATE_FLAGS | _AHEAD)
        except OSError:
            source.close()
            raise
        finally:
            os.close(sink)
        self.procs.append(proc)
        err = bytearray()

        def drain():
            try:
                for chunk in iter(lambda: proc.stderr.read(4096), b""):
                    err.extend(chunk)
                    del err[:-4096]
            except (OSError, ValueError):
                pass
        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            for index, (head, frames) in enumerate(_pieces(source, length)):
                self._add(index, head, frames)
            rc = proc.wait()
            reader.join(timeout=5)
            if rc or not self.pieces:
                lines = err.decode("utf-8", "replace").strip().splitlines()
                raise _Trouble(lines[-1] if lines else "the split failed (%d)" % rc)
            with self.cond:
                self.split_done = True
                self.cond.notify_all()
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            source.close()

    def _add(self, index, head, frames):
        """Write one piece as its frames arrive."""
        path = self.piece(index)
        size = count = 0
        with open(path, "wb") as f:
            f.write(head)
            for frame in frames:
                if self.stop.is_set():
                    raise _Cancelled()
                self.heard = time.monotonic()
                if not count and shutil.disk_usage(self.work).free < MIN_FREE:
                    raise _Trouble("not enough free space for the pieces")
                f.write(frame)
                size += len(frame)
                count += 1
        with self.cond:
            self.pieces[index] = (path, count)
            if self.on_piece:
                self.on_piece(index)
            self.cond.notify_all()
            # Read no further while the encoders have plenty to do: ffmpeg
            # waits on its pipe, and the disk holds a few pieces, not a film.
            self.sizes[index] = size
            self.waiting += size
            while (not self.keep and self.waiting > MAX_AHEAD
                   and self.left > _CORES + 8 and not self.stop.is_set()):
                self.cond.wait(0.5)
                self.heard = time.monotonic()

    # -- encodes ---------------------------------------------------------

    def submit(self, index, jobs, out, priority=1):
        """Queue the ffmpeg commands *jobs* (run in turn) that make *out*
        from piece *index*; waits for the piece when it isn't cut yet."""
        with self.cond:
            self.tasks.append((priority, index, out, jobs))
            self.left += 1
            if len(self.threads) < _CORES + 1:
                t = threading.Thread(target=self._guard, args=(self._worker,),
                                     daemon=True)
                self.threads.append(t)
                t.start()
            self.cond.notify_all()

    def _take(self):
        ready = [t for t in self.tasks if t[1] in self.pieces]
        if not ready:
            return None
        task = min(ready)
        self.tasks.remove(task)
        return task

    def _worker(self):
        while True:
            while not _SLOTS.acquire(timeout=0.25):
                if self.stop.is_set():
                    return
            try:
                with self.cond:
                    task = self._take()
                if task is not None:
                    self._encode(task)
                    continue
            finally:
                _SLOTS.release()
            with self.cond:
                if self.stop.is_set():
                    return
                if not any(t[1] in self.pieces for t in self.tasks):
                    self.cond.wait(0.5)

    def _encode(self, task):
        _prio, index, out, jobs = task
        for cmd in jobs:
            rc, err, abort = self.run(cmd, self.limit, self.stop.is_set)
            if abort == "cancelled":
                raise _Cancelled()
            if abort or rc:
                lines = err.decode("utf-8", "replace").strip().splitlines()
                raise _Trouble("piece %d: %s" % (
                    index, abort or (lines[-1] if lines else "code %s" % rc)))
        if not os.path.isfile(out) or not os.path.getsize(out):
            raise _Trouble("piece %d came out empty" % index)
        with self.cond:
            self.left -= 1
            if not self.keep:
                self.waiting -= self.sizes.get(index, 0)
                os.remove(self.pieces[index][0])
            self.cond.notify_all()

    def wait(self, cancel_cb, stall, split=False):
        """Until every queued encode is done (and, with *split*, the split)."""
        while True:
            with self.cond:
                if self.error:
                    raise _Trouble(self.error)
                if not self.left and (self.split_done or not split):
                    return
                if self.split_done and any(t[1] not in self.pieces
                                           for t in self.tasks):
                    raise _Trouble("the clip is shorter than it says")
                self.cond.wait(0.25)
                if (not self.split_done
                        and time.monotonic() - self.heard > stall):
                    raise _Trouble("the replacement stopped being readable")
            if cancel_cb is not None and cancel_cb():
                raise _Cancelled()

    def close(self):
        self.stop.set()
        with self.cond:
            self.cond.notify_all()
        for p in self.procs:
            try:
                p.kill()
            except OSError:
                pass
        for t in self.threads:
            t.join(timeout=10)


# -- what each piece is encoded with -------------------------------------

def _swap(vargs, **values):
    """*vargs* with the values of the named options replaced."""
    out = list(vargs)
    for name, value in values.items():
        flag = "-" + name.replace("_", "-")
        if flag in out:
            out[out.index(flag) + 1] = value
        else:
            out += [flag, value]
    return out


def _vp9_step(index, crf, count):
    """``(deadline, quality number)`` for piece *index* of *count*, in a clip
    whose whole encode would run ``good`` at *crf*.

    Against ``good`` / cpu-used 4, on nine pieces each of a film and a
    computer-animated one (1360x768): ``realtime`` / 6 two numbers up is a
    quarter of the work, 7% bigger and 0.8 VMAF lower, three up the same size
    and 1.3 lower; ``good`` / 5 is as much work, 5% smaller and as good.  One
    in four of those keeps two whole clips of over five minutes within 4.5-6% of
    the size and 0.8-0.95 VMAF.  They take four times as long as the others,
    so the last ones have none: one started there would be finishing alone on
    an idle computer."""
    if index % 4 == 0 and index < count * 0.85:
        return "good", crf
    return "realtime", crf + (3 if index % 4 == 2 else 2)


def _vp9_args(vargs, deadline, crf, speed="5"):
    return _swap(vargs, deadline=deadline, row_mt="0", cpu_used=speed) + [
        "-crf", str(crf), "-b:v", "0"]


def encode(ffmpeg, src_args, vf, fps, cap_to, dst, vargs, extra, seconds,
           quality, run, limit, stall, audio=None, budget=None, gop=0,
           cancel_cb=None, log=None):
    """Make *dst* in pieces.  ``True`` when it is made, ``"cancelled"``, or
    ``None`` when the caller has to encode the clip whole.

    *src_args* is the input (``-i`` and what goes before it), *vf* the filter
    list, *fps* the ``-r`` value as written for a whole encode, *cap_to* the
    ``-t`` in seconds or ``None``.  *vargs* / *extra* are the whole encode's
    encoder flags and key-frame flags, *quality* its rate control without a
    budget (``["-crf", "32", ...]``), *audio* its sound flags or ``None`` for
    no track.  *run* is :func:`core.video._run_ffmpeg_watched`.
    """
    codec = codec_of(vargs)
    # Theora's "nothing changed" frames are empty packets.  ffmpeg 6 loses some
    # reading them back from .ogv, every ffmpeg from Matroska; NUT keeps them.
    ext = ".nut" if codec == "theora" else os.path.splitext(dst)[1].lower()
    length = piece_frames(codec, gop)
    work = pad_temp.mkdtemp(prefix="pad_vidpieces_")
    clip = _Clip(work, bool(budget), run, limit)
    sound = os.path.join(work, "sound.mka") if audio is not None else None

    def piece_cmd(index, args, tail=(), out=None):
        return _clean_args(
            [ffmpeg, "-y", "-threads", "1", "-r", fps, "-i",
             clip.piece(index), "-r", fps]
            + (["-vf", labels] if labels else [])
            + list(args) + list(extra) + ["-threads", "1", "-an"]
            + list(tail) + [out])

    try:
        cut = ["-t", "%.3f" % cap_to] if cap_to is not None else []
        cmd = [ffmpeg, "-y"] + list(src_args)
        if vf:
            cmd += ["-vf", ",".join(vf)]
        cmd += ["-r", fps, "-an", "-sn", "-dn", "-pix_fmt", "yuv420p"]
        # Ut Video is a third of H.264's work to write and read back, at
        # twice the size: fine while pieces come and go, too much when a size
        # limit keeps them all.
        labels = "" if budget else _labels(ffmpeg, src_args, vf, fps, work,
                                           run, limit, cancel_cb)
        if labels:
            cmd += ["-c:v", "utvideo", "-pred", "left"]
        else:
            cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-qp", "0",
                    "-x264-params", "keyint=%d:min-keyint=%d:scenecut=0"
                    % (length, length)]
        cmd += cut + ["-cluster_time_limit", "1", "-f", "matroska", "pipe:1"]
        if sound:
            cmd += ["-vn", "-sn", "-dn"] + list(audio) + cut + [sound]
        if budget:
            made = _to_size(clip, cmd, piece_cmd, codec, vargs, ext, sound,
                            budget, seconds, float(fps), length, cancel_cb,
                            stall)
        else:
            made = _to_quality(clip, cmd, piece_cmd, codec, vargs, ext,
                               quality, seconds * float(fps), length,
                               cancel_cb, stall)
        for _ in range(4):
            files = next(made)
            _join(ffmpeg, clip, files, fps, sound, dst, run, limit, cancel_cb)
            if not budget or os.path.getsize(dst) <= budget:
                return True
            made.send(os.path.getsize(dst))
        raise _Trouble("could not be brought down to its size")
    except _Cancelled:
        return "cancelled"
    except (_Trouble, StopIteration, OSError) as e:
        if log:
            log("encoding in pieces didn't work (%s), so the clip was "
                "encoded in one go" % (e or "no more steps"))
        return None
    finally:
        clip.close()
        shutil.rmtree(work, ignore_errors=True)


def _to_quality(clip, split_cmd, piece_cmd, codec, vargs, ext, quality,
                frames, length, cancel_cb, stall):
    """Every piece once, at the whole clip's quality."""
    files = {}
    crf = int(quality[quality.index("-crf") + 1]) if codec == "vp9" else 0

    def add(index):
        out = os.path.join(clip.work, "done%05d%s" % (index, ext))
        first = 1
        if codec == "vp9":
            deadline, q = _vp9_step(index, crf, frames / length)
            args = _vp9_args(vargs, deadline, q,
                             "5" if deadline == "good" else "6")
            # the slow kind first, so the clip never ends waiting for one
            first = 0 if deadline == "good" else 1
        else:
            # VP8: cpu-used 5 is a fifth less work than 4 for the same picture
            args = (_swap(vargs, cpu_used="5") if codec == "vp8"
                    else list(vargs)) + list(quality)
        files[index] = out
        clip.submit(index, [piece_cmd(index, args, out=out)], out, first)
    clip.on_piece = add
    clip.start_split(split_cmd, length)
    clip.wait(cancel_cb, stall, split=True)
    yield files


# The quality numbers the sample pieces are tried at.
_TRIES = (35, 47)
_CRF_MIN, _CRF_MAX = 10, 63


def _spread(items, n):
    """*n* of *items*, evenly spread."""
    items = list(items)
    n = max(0, min(n, len(items)))
    return [items[(2 * k + 1) * len(items) // (2 * n)] for k in range(n)]


def _to_size(clip, split_cmd, piece_cmd, codec, vargs, ext, sound, budget,
             seconds, fps, length, cancel_cb, stall):
    """Every piece at one quality (within a step), as good as *budget* lets
    it be.  Yields the files to join; sent the joined size when it was over,
    it takes the pieces down and yields again."""
    clip.start_split(split_cmd, length)
    if codec == "vp8":
        yield from _vp8_to_size(clip, piece_cmd, vargs, ext, sound, budget,
                                seconds, cancel_cb, stall)
        return
    asked = set()                             # (index, crf) encoded or queued

    def name(index, crf):
        return os.path.join(clip.work, "done%05d_%d%s" % (index, crf, ext))

    # All "good": at the low rates of a tight slot the realtime encoder gives
    # four VMAF points away, and today's two passes leave the time for it.
    def queue(index, crf):
        if (index, crf) not in asked:
            asked.add((index, crf))
            out = name(index, crf)
            clip.submit(index, [piece_cmd(
                index, _vp9_args(vargs, "good", crf), out=out)], out)

    def size(index, crf):
        return os.path.getsize(name(index, crf))

    def encode_all(want):
        for index, crf in want.items():
            queue(index, crf)
        clip.wait(cancel_cb, stall)
        return sum(size(i, c) for i, c in want.items())

    # A few pieces from all over the clip say what quality number fits it,
    # while the rest is still being split.
    about = max(1, int(seconds * fps / length))
    sample = _spread(range(about), max(4, min(8, _CORES, about // 4)))
    room = budget * 0.985 - (seconds * 12_000 if sound else 0)
    share = room * len(sample) / max(1.0, seconds * fps / length)
    if share <= 0:
        raise _Trouble("no room for the picture")
    for index in sample:
        for crf in _TRIES:
            queue(index, crf)
    clip.wait(cancel_cb, stall)
    seen = [sum(size(i, crf) for i in sample) for crf in _TRIES]
    slope = min(0.2, max(0.02, math.log(seen[0] / seen[1])
                         / (_TRIES[1] - _TRIES[0])))
    exact = _TRIES[0] + math.log(seen[0] / share) / slope
    if exact > _CRF_MAX + 4:
        raise _Trouble("could not be brought down to its size")
    clip.wait(cancel_cb, stall, split=True)
    indexes = sorted(clip.pieces)
    exact = min(_CRF_MAX, max(_CRF_MIN, exact))
    low = int(exact)
    want = {i: low for i in indexes}
    for i in _spread(indexes, math.ceil((exact - low) * len(indexes))):
        want[i] = min(_CRF_MAX, low + 1)
    if sound:
        room = budget * 0.99 - os.path.getsize(sound)
    total = encode_all(want)
    while True:
        for _ in range(6):
            if total > room:
                step, target = 1, room * 0.995
            elif total < room * 0.97:
                step, target = -1, room * 0.99
            else:
                break
            edge = min(want.values()) if step > 0 else max(want.values())
            if (edge >= _CRF_MAX if step > 0 else edge <= _CRF_MIN):
                break
            # the pieces furthest the other way first, so they stay within a
            # step of each other
            group = [i for i in indexes if want[i] == edge]
            each = total / len(indexes) * slope
            need = math.ceil((total - target) / each) if step > 0 \
                else int((target - total) / each)
            if need < 1:
                break
            for i in _spread(group, need):
                want[i] += step
            total = encode_all(want)
        if total > room:
            raise _Trouble("could not be brought down to its size")
        over = yield {i: name(i, c) for i, c in want.items()}
        room -= (over - budget) + budget * 0.005
        yield None


def _vp8_to_size(clip, piece_cmd, vargs, ext, sound, budget, seconds,
                 cancel_cb, stall):
    """libvpx's two passes on every piece, all at one rate: VP8's quality
    number can't go low enough to fit a tight slot."""
    clip.wait(cancel_cb, stall, split=True)
    room = budget * 0.99 - (os.path.getsize(sound) if sound else 0)
    rate = room * 8 / seconds * 0.97
    for attempt in range(3):
        if rate < 40_000:
            break
        files = {}
        for index in sorted(clip.pieces):
            out = os.path.join(clip.work, "done%05d_%d%s" % (index, attempt, ext))
            stats = os.path.join(clip.work, "pass%05d_%d" % (index, attempt))
            bps = str(int(rate))
            args = list(vargs) + ["-b:v", bps]
            clip.submit(index, [
                piece_cmd(index, args, ["-pass", "1", "-passlogfile", stats],
                          stats + ext),
                piece_cmd(index, args + ["-maxrate", bps, "-bufsize",
                                         str(int(rate * 2))],
                          ["-pass", "2", "-passlogfile", stats], out)], out)
            files[index] = out
        clip.wait(cancel_cb, stall)
        total = sum(os.path.getsize(p) for p in files.values())
        if total <= room:
            over = yield files
            room -= (over - budget) + budget * 0.005
            yield None
        rate *= room / total * 0.97
    raise _Trouble("could not be brought down to its size")


def _join(ffmpeg, clip, files, fps, sound, dst, run, limit, cancel_cb):
    """Put the pieces and the sound into *dst* without re-encoding.  Each
    piece's length is written out from the running frame count, so no rounding
    adds up over the clip."""
    rate = float(fps)
    listing = os.path.join(clip.work, "pieces.txt")
    frames = 0
    with open(listing, "w", encoding="utf-8", newline="\n") as f:
        f.write("ffconcat version 1.0\n")
        for index in sorted(files):
            n = clip.pieces[index][1]
            f.write("file %s\nduration %.6f\n" % (
                os.path.basename(files[index]),
                round((frames + n) / rate, 6) - round(frames / rate, 6)))
            frames += n
    # -copyts: a sound track that starts a moment late stays that late
    # -v verbose: its packet count is there in every ffmpeg; before 7 the
    # progress line has no frame count when nothing is encoded
    cmd = [ffmpeg, "-y", "-v", "verbose", "-copyts", "-f", "concat", "-i", listing]
    if sound:
        cmd += ["-i", sound, "-map", "0:v:0", "-map", "1:a:0"]
    cmd += ["-c", "copy", dst]
    rc, err, abort = run(_clean_args(cmd), limit, cancel_cb)
    if abort == "cancelled":
        raise _Cancelled()
    text = err.decode("utf-8", "replace")
    if abort or rc or not os.path.isfile(dst):
        raise _Trouble("the join failed: %s" % (text.strip().splitlines() or [abort])[-1])
    count = re.findall(r"\(video\): (\d+) packets muxed", text)
    if not count or int(count[-1]) != frames:
        raise _Trouble("the join has %s of %d frames" % (
            count[-1] if count else "no", frames))
