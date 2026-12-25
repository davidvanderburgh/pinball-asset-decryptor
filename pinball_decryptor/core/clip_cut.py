"""PAD-2344 Use part of a clip: a stretch of a clip, and a piece of its picture, saved as a clip of its own.

The part kept is saved in the project's "Cut clips" folder in the shape of the slot it is for, so from there it is a
replacement file like any other: the build converts it to the slot's format and never has to put bars round it.  An
index in the folder says which clip each cut came from, so that it can be moved or made longer later (as
``core/song_cut.py`` does for songs).

A *box* is the piece of the picture kept, ``(x, y, width, height)`` as fractions of the picture as it is SHOWN, or None
for all of it.
"""

import os
import subprocess
import tempfile
import threading

from . import film_picture, song_cut, video
from .checksums import CUT_CLIPS_DIR

SHORTEST = 0.1                  # seconds: less than this kept is a slip of the handles
_SIZES = (1, 1.5, 2, 3, 4)      # how much bigger than its slot a cut is kept, at the most

# the picture as a player shows it: ffmpeg has already turned a phone's clip upright, this makes its pixels square
_SQUARE = "scale=w='max(2,round(iw*sar))':h=ih:flags=lanczos,setsar=1"


class CutError(Exception):
    """What went wrong, in a sentence for the window."""


def offered(mfr):
    """Whether *mfr* has the Video tab's "Use part of a clip"."""
    return mfr is not None and bool(mfr.capabilities.replace_video)


def _ffmpeg():
    found = video.find_ffmpeg()
    if not found:
        raise CutError("Using part of a clip needs ffmpeg, and PAD cannot find it.")
    return found


def _run(args, cancelled, progress=None):
    """Run ffmpeg to its end: ``(worked, what it said last)``, or None when *cancelled* said to stop."""
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen([_ffmpeg(), "-v", "error", "-nostdin", "-y", "-progress", "pipe:1"] + args,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                creationflags=video._CREATE_FLAGS)

        def _listen():
            for line in proc.stdout:
                name, _eq, value = line.strip().partition(b"=")
                if name == b"out_time_us" and progress is not None and value.isdigit():
                    progress(int(value) / 1e6)
        reader = threading.Thread(target=_listen, daemon=True, name="pad-clip-cut-progress")
        reader.start()
        try:
            while True:
                try:
                    proc.wait(0.1)
                    break
                except subprocess.TimeoutExpired:
                    if cancelled():
                        return None
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            reader.join(5)
            proc.stdout.close()
        err.seek(0)
        said = err.read().decode("utf-8", "replace").strip().splitlines()
    return proc.returncode == 0, said[-1] if said else ""


def picture(path):
    """``(width, height)`` the clip *path* is shown at, measured on its first frame: its header can say otherwise of a
    clip filmed upright, or one whose pixels are not square."""
    r = subprocess.run([_ffmpeg(), "-v", "error", "-nostdin", "-i", os.path.abspath(path), "-map", "0:V:0", "-an",
                        "-frames:v", "1", "-vf", _SQUARE, "-f", "image2pipe", "-c:v", "ppm", "-"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120,
                       creationflags=video._CREATE_FLAGS)
    try:
        magic, w, h = r.stdout[:64].split()[:3]
        if magic != b"P6":
            raise ValueError
        return int(w), int(h)
    except ValueError:
        said = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise CutError("This file has no picture PAD can read.%s" % (" " + said[-1] if said else "")) from None


def read(path):
    """What the window needs to know of the clip *path*: ``{"w", "h", "seconds"}``."""
    if video.backend_for(path) is not None:
        raise CutError("This kind of clip cannot be cut here. Pick a video file, such as an MP4 or a MOV.")
    w, h = picture(path)
    seconds = video.probe_video_duration(path) or 0.0
    if seconds < SHORTEST:
        raise CutError("This clip is too short to cut.")
    return {"w": w, "h": h, "seconds": seconds}


def largest_box(size, slot):
    """The largest piece of a *size* picture that has the shape of *slot*, in the middle of it."""
    (w, h), (sw, sh) = size, slot
    if min(w, h, sw, sh) <= 0:
        return (0.0, 0.0, 1.0, 1.0)
    bw, bh = min(1.0, h * sw / sh / w), min(1.0, w * sh / sw / h)
    return ((1 - bw) / 2, (1 - bh) / 2, bw, bh)


def fits(box, size, slot):
    """Whether *box* of a *size* picture has the shape of *slot*, give or take a pixel."""
    (_x, _y, bw, bh), (w, h), (sw, sh) = box, size, slot
    if min(w, h, sw, sh) <= 0:
        return True
    return abs(bw * w - bh * h * sw / sh) <= max(2.0, bw * w * 0.005)


def _pixels(box, size):
    """*box* in whole pixels of a *size* picture."""
    w, h = size
    x, y, bw, bh = (float(v) for v in box)
    pw, ph = (max(2, min(n, int(round(k * n)))) for k, n in ((bw, w), (bh, h)))
    return max(0, min(w - pw, int(round(x * w)))), max(0, min(h - ph, int(round(y * h)))), pw, ph


def _even(n):
    return max(2, int(round(n / 2.0)) * 2)


def out_size(kept, slot, whole=False, sizes=_SIZES):
    """The size to save a *kept* piece at.  A piece is saved at its slot's size, or at a multiple of it when it has more
    detail than that, so its shape is the slot's to the pixel.  The *whole* picture keeps its own shape."""
    (w, h), (sw, sh) = kept, slot
    if sw <= 0 or sh <= 0:
        return _even(w), _even(h)
    if whole:
        k = min(1.0, max(sizes) * sw / w, max(sizes) * sh / h)
        return _even(w * k), _even(h * k)
    sizes = [(int(sw * k), int(sh * k)) for k in sizes
             if sw * k == int(sw * k) and sh * k == int(sh * k) and not (int(sw * k) % 2 or int(sh * k) % 2)]
    return next((s for s in sizes if s[0] >= w - 2), sizes[-1])


def save(source, start, end, box, slot, project, slot_alpha=False, cancelled=lambda: False, progress=None,
         crf=10, sound=True, sizes=_SIZES):
    """Keep *start* to *end* (seconds) and *box* of the clip *source* in *project*, for a slot of the size *slot*: the
    new file's path, or None when *cancelled* said to stop.  No file that is there already is touched: a slot may be
    using it.  *progress* is told how far it is, 0 to 1.  An HDR clip is brought to ordinary colors, which is what a
    machine shows.  *crf*: x264's quality; *sound*: keep the clip's sound; *sizes*: as :func:`out_size`'s."""
    start, long = max(0.0, float(start)), float(end) - max(0.0, float(start))
    if long < SHORTEST:
        raise CutError("There is nothing left between the two handles.")
    if box is not None and not (0 < float(box[2]) <= 1.0001 and 0 < float(box[3]) <= 1.0001):
        raise CutError("There is nothing left in the box.")
    size = picture(source)
    info = video.detect_video_info(source)
    clear = bool(slot_alpha and info is not None and info.has_alpha)
    hdr = "" if clear else film_picture.hdr_kind(source)
    if hdr and not film_picture.can_convert():
        hdr = ""
    # every pixel with its own colour, so that the box can start on any of them
    chain = ["setpts=PTS-STARTPTS", _SQUARE,
             "format=%s" % ("yuva444p" if clear else "yuv444p10le" if hdr else "yuv444p")]
    kept = size
    if box is not None:
        x, y, *kept = _pixels(box, size)
        chain.append("crop=%d:%d:%d:%d" % (kept[0], kept[1], x, y))
    w, h = out_size(kept, slot, whole=box is None, sizes=sizes)
    if (w, h) != tuple(kept):
        chain.append("scale=%d:%d:flags=lanczos" % (w, h))
    chain += film_picture.to_sdr(hdr) + ["setsar=1"]
    if clear:
        ext = ".mov"
        codecs = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-c:a", "pcm_s16le"]
    else:
        ext = ".mp4"
        codecs = ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p",
                  "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"]
    path = song_cut.claim(os.path.join(project, CUT_CLIPS_DIR), source, ext, "Clip")
    part = path + ".part" + ext
    done = False
    try:
        # an alpha VP8 or VP9 clip loses its see-through part in ffmpeg's own reader
        reader = video.alpha_reader_args(info) if clear else []
        got = _run(reader + ["-ss", "%.6f" % start, "-t", "%.6f" % long, "-i", os.path.abspath(source),
                             "-map", "0:V:0"] + (["-map", "0:a:0?"] if sound else ["-an"])
                   + ["-map_metadata", "-1", "-vf", ",".join(chain)]
                   + codecs + [part], cancelled,
                   None if progress is None else lambda t: progress(max(0.0, min(1.0, t / long))))
        if got is None:
            return None
        worked, said = got
        if not worked or not video.probe_video_duration(part):
            raise CutError("The part could not be saved.%s" % (" " + said if said else ""))
        if cancelled():
            return None
        os.replace(part, path)
        done = True
    finally:
        if not done:
            for p in (part, path):
                try:
                    os.remove(p)
                except OSError:
                    pass
    try:
        song_cut.remember(project, path, source, start, start + long, box=None if box is None else [float(v) for v in box],
                          slot=list(slot))
    except OSError:                                             # the cut is saved; only going back to it is lost
        pass
    return path


def find(project, path):
    """``{"source", "start", "end", "box"}`` when *path* is a cut of *project* and its clip is still there as it was,
    or None."""
    got = song_cut.recall(project, CUT_CLIPS_DIR, path)
    try:
        box = got["box"]
        return {"source": got["source"], "start": float(got["start"]), "end": float(got["end"]),
                "box": None if box is None else tuple(float(v) for v in box[:4])}
    except (KeyError, TypeError, ValueError):
        return None
