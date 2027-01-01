"""PAD-2551 Bring a picture to life: a moving clip made from one still picture, as long and as large as its slot.

A slow zoom, a pan, or a depth drift in which the subject moves over the background behind it (``core/cutout.py`` finds
the subject, on this PC).  The clip is an ordinary replacement file in the project's "Moving pictures" folder, so every
maker's build takes it like any other clip.  An index in the folder says which picture and move each came from.

A *view* is the piece of the picture that is seen at one moment, ``(x, y, width, height)`` as fractions of the picture.
It always has the slot's shape and never leaves the picture, so no edge ever shows.  :func:`views` is all there is to a
move; ``webui/static/js/core/stillmove.js`` is the same in the page, for the preview.

The frames are drawn here and not with ffmpeg's zoompan, which moves in whole pixels: a slow move shakes.
"""

import collections
import concurrent.futures
import math
import os
import subprocess
import tempfile
from fractions import Fraction

from . import clip_cut, cutout, song_cut, video
from .checksums import STILL_CLIPS_DIR

# core/image.py's REPLACEMENT_EXTS without .ico, written out: that module loads Pillow, and the Video tab
# reads this at start-up (a test keeps the two the same)
PICTURE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tga", ".webp", ".tiff", ".tif")
_CLIP_EXTS = (".gif", ".webp")          # can be a clip: one that cannot be read is left to the clip code
MOVES = ("still", "zoom_in", "zoom_out", "pan", "depth")
WAYS = {"pan": ("left", "right", "up", "down"), "depth": ("in", "left", "right")}
AMOUNTS = {"gentle": 0.08, "medium": 0.18, "strong": 0.35}
DEPTH_PART = 0.5            # the subject's move in a depth drift, of the same amount of a pan
FAR = 0.35                  # how much of the subject's move the background makes
RAMP = 0.15                 # of a one-way move, to get up to speed and to stop
MAX_SIDE = 4096             # of the picture that is drawn from
DEFAULT_SECONDS = 5.0
NO_SUBJECT = "PAD found no subject in this picture. Pick another move."


class StillError(Exception):
    """What went wrong, in a sentence for the window."""


def offered(mfr):
    """Whether *mfr* has the Video tab's "Bring a picture to life"."""
    return mfr is not None and bool(mfr.capabilities.replace_video)


def is_picture(path):
    """Whether the file *path* is one still picture.  An animated GIF, WebP or PNG is a clip."""
    ext = os.path.splitext(path or "")[1].lower()
    if ext not in PICTURE_EXTS:
        return False
    from .image import open_picture
    try:
        with open_picture(path) as im:
            return ext in (".tif", ".tiff") or getattr(im, "n_frames", 1) <= 1
    except Exception:                                       # noqa: BLE001 - Pillow raises all kinds
        return ext not in _CLIP_EXTS


# ------------------------------------------------------------------ the move
def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def progress(t, back):
    """How far a move is, 0 to 1, at *t* (0 to 1) of the clip.  *back*: there and back, else one way."""
    if back:
        return 0.5 - 0.5 * math.cos(2 * math.pi * t)
    r = RAMP
    if t < r:
        return t * t / (2 * r * (1 - r))
    if t > 1 - r:
        return 1 - (1 - t) * (1 - t) / (2 * r * (1 - r))
    return (t - r / 2) / (1 - r)


def _closer(box, focus, by):
    """*box* made smaller by the part *by*, with the point *focus* staying where it is on the screen."""
    x, y, w, h = box
    fx, fy = _clamp(focus[0], x, x + w), _clamp(focus[1], y, y + h)
    s = 1 - by
    return (fx - (fx - x) * s, fy - (fy - y) * s, w * s, h * s)


def _path(box, way, amount):
    """The views a pan starts and ends on: ``(from, to)``.  *amount*: how far, of the view's size, or None for as far as
    the picture goes."""
    x, y, w, h = box
    side = way in ("left", "right")
    at, size, across, wide = (x, w, y, h) if side else (y, h, x, w)
    if amount is None and 1 - size > AMOUNTS["strong"] * size:
        far, lo, k = 1 - size, 0.0, 1.0
    else:
        amount = AMOUNTS["strong"] if amount is None else amount
        k = min(1.0, 1 / ((1 + amount) * size))             # no room beside the view: a smaller one has some
        far = amount * size * k
        lo = _clamp(at + size / 2 - size * k / 2 - far / 2, 0.0, max(0.0, 1 - size * k - far))
    size, across, wide = size * k, across + (wide - wide * k) / 2, wide * k
    a, b = (lo + far, lo) if way in ("left", "up") else (lo, lo + far)
    return tuple((v, across, size, wide) if side else (across, v, wide, size) for v in (a, b))


def _between(a, b, p):
    return tuple(m + (n - m) * p for m, n in zip(a, b))


def views(spec, t):
    """The view of every layer at *t* (0 to 1) of the clip, back to front: the picture alone, or for "depth" the
    background and then the subject."""
    box, move = tuple(spec["box"]), spec["move"]
    if move == "still":
        return [box]
    p = progress(t, spec["back"])
    amount = AMOUNTS.get(spec["amount"])
    if move in ("zoom_in", "zoom_out"):
        return [_closer(box, spec["focus"], amount * (p if move == "zoom_in" else 1 - p))]
    if move == "pan":
        return [_between(*_path(box, spec["way"], amount), p)]
    amount *= DEPTH_PART
    if spec["way"] == "in":
        return [_closer(box, spec["focus"], amount * FAR * p), _closer(box, spec["focus"], amount * p)]
    a, b = _path(box, spec["way"], amount)
    near, middle = _between(a, b, p), _between(a, b, 0.5)
    return [_between(middle, near, FAR), near]


def clean(spec, size, slot):
    """*spec*, as the page or the index has it, made whole for a *size* picture and a *slot*: every key there and every
    value one that works."""
    spec = spec if isinstance(spec, dict) else {}
    move = spec.get("move") if spec.get("move") in MOVES else "zoom_in"
    ways = WAYS.get(move, ("",))
    amounts = tuple(AMOUNTS) + (("all",) if move == "pan" else ())

    def _numbers(value, n):
        try:
            got = [float(v) for v in value]
        except (TypeError, ValueError):
            return None
        return got if len(got) == n and all(math.isfinite(v) for v in got) else None
    box = _numbers(spec.get("box"), 4)
    if not box or not (0 < box[2] <= 1.0001 and 0 < box[3] <= 1.0001) or not clip_cut.fits(box, size, slot):
        box = clip_cut.largest_box(size, slot)
    w, h = min(1.0, box[2]), min(1.0, box[3])
    x, y = _clamp(box[0], 0.0, 1 - w), _clamp(box[1], 0.0, 1 - h)
    focus = _numbers(spec.get("focus"), 2) or (x + w / 2, y + h / 2)
    return {"move": move, "way": spec.get("way") if spec.get("way") in ways else ways[0],
            "amount": spec.get("amount") if spec.get("amount") in amounts else "medium",
            "back": bool(spec.get("back", True)), "whole": bool(spec.get("whole")) and move == "still",
            "box": [x, y, w, h], "focus": [_clamp(focus[0], x, x + w), _clamp(focus[1], y, y + h)]}


# ------------------------------------------------------------------ the picture
def read(path):
    """The picture *path*, RGBA and the way up it was taken."""
    try:
        return cutout.open_upright(path, MAX_SIDE)
    except cutout.CutoutError as e:
        raise StillError(str(e)) from e


def filled(im, gone):
    """*im* with the part *gone* (0 to 1) painted over from what is around it, for the background a subject moves over."""
    import numpy as np
    from PIL import Image
    whole = np.asarray(im.convert("RGBA"), np.float32) / 255
    alpha = whole[..., 3:]
    keep = (np.asarray(gone, np.float32) < 0.02).astype(np.float32)[..., None]
    if not keep.any():
        return im.convert("RGBA")
    # each level half the size of the last, every pixel the mean of the known ones under it
    levels = [(np.concatenate([whole[..., :3] * alpha, alpha], 2) * keep, keep)]
    while max(levels[-1][0].shape[:2]) > 1:
        c, k = levels[-1]
        pad = ((0, c.shape[0] % 2), (0, c.shape[1] % 2), (0, 0))
        c, k = (np.pad(a, pad) for a in (c, k))
        levels.append(tuple(a[0::2, 0::2] + a[1::2, 0::2] + a[0::2, 1::2] + a[1::2, 1::2] for a in (c, k)))
    c, k = levels.pop()
    below = c / np.maximum(k, 1e-9)
    while levels:
        c, k = levels.pop()
        h, w = c.shape[:2]
        up = np.dstack([np.asarray(Image.fromarray(below[..., n]).resize((w, h), Image.BICUBIC if min(below.shape[:2]) > 3
                                                                        else Image.BILINEAR)) for n in range(4)])
        sure = np.minimum(k, 1)
        below = c / np.maximum(k, 1e-9) * sure + up * (1 - sure)
    below = np.clip(below, 0, 1)
    rgb = below[..., :3] / np.maximum(below[..., 3:], 1e-4)
    out = np.where(keep > 0, whole, np.dstack([np.clip(rgb, 0, 1), below[..., 3]]))
    return Image.fromarray(np.rint(out * 255).astype(np.uint8), "RGBA")


def grown(mask):
    """*mask* and a rim around it, for a background with nothing of the subject left at its edge."""
    import numpy as np
    from PIL import Image, ImageFilter
    level = Image.fromarray(np.rint(np.clip(mask, 0, 1) * 255).astype(np.uint8))
    for _ in range(max(1, round(max(level.size) / 340))):
        level = level.filter(ImageFilter.MaxFilter(5))
    return np.asarray(level, np.float32) / 255


def layers(im, mask):
    """The background with the subject gone, and the subject alone: what "depth" moves.  *mask* (0 to 1) is the
    subject's.  Raises :class:`StillError` when there is none."""
    if not 0.01 <= float(mask.mean()) <= 0.97:
        raise StillError(NO_SUBJECT)
    return [filled(im, grown(mask)), cutout.matte(im, mask)]


# ------------------------------------------------------------------ the clip
def shape(slot, fps, seconds, size):
    """What a clip for *slot* is made at: ``(width, height, frames a second, how many frames)``."""
    sw, sh = slot
    if sw <= 0 or sh <= 0:
        k = min(1.0, 1920 / size[0], 1080 / size[1])
        w, h = (max(2, round(n * k / 2) * 2) for n in size)
    elif sw % 2 or sh % 2:
        w, h = clip_cut.out_size((sw, sh), slot)
    else:
        w, h = sw, sh
    fps = fps if 5 <= (fps or 0) <= 120 else 30
    ntsc = Fraction(round(fps) * 1000, 1001)                 # "29.97" is 30000/1001, not 2997/100
    rate = ntsc if abs(fps - ntsc) < 0.006 else Fraction(fps).limit_denominator(1001)
    return w, h, rate, max(2, round((seconds or DEFAULT_SECONDS) * rate))


def moment(i, n, back):
    """Where frame *i* of *n* is in the move, 0 to 1.  There and back, the clip can be repeated without a jump."""
    return i / n if back else i / (n - 1)


def draw(pics, spec, t, size, clear=False):
    """One frame, *size* pixels, of the layers *pics*: RGBA when *clear*, else RGB on black."""
    from PIL import Image
    out = None
    if spec["whole"]:
        im, (w, h) = pics[0], size
        k = min(w / im.size[0], h / im.size[1])
        fit = tuple(max(1, round(n * k)) for n in im.size)
        out = Image.new("RGBA", size, (0, 0, 0, 0))
        out.paste(im.resize(fit, Image.LANCZOS), ((w - fit[0]) // 2, (h - fit[1]) // 2))
    else:
        for im, (x, y, w, h) in zip(pics, views(spec, t)):
            iw, ih = im.size
            box = (max(0.0, x * iw), max(0.0, y * ih), min(iw, (x + w) * iw), min(ih, (y + h) * ih))
            one = im.resize(size, Image.LANCZOS, box=box)
            if out is None:
                out = one
            else:
                out.alpha_composite(one)
    if clear:
        return out
    base = Image.new("RGBA", size, (0, 0, 0, 255))
    base.alpha_composite(out)
    return base.convert("RGB")


def _near_size(pics, spec, size):
    """*pics* no larger than the closest view needs, which is quicker to draw from."""
    from PIL import Image
    if spec["whole"]:
        return pics
    least = min(v[-1][2] for v in (views(spec, t / 8) for t in range(9)))
    k = 2.0 * size[0] / (least * pics[0].size[0])
    if k >= 0.8:
        return pics
    small = tuple(max(1, round(n * k)) for n in pics[0].size)
    return [p.resize(small, Image.LANCZOS) for p in pics]


def _frames(pics, spec, size, n, clear):
    """The bytes of every frame in turn, drawn a few at a time."""
    if spec["move"] == "still":
        one = draw(pics, spec, 0, size, clear).tobytes()
        for _ in range(n):
            yield one
        return
    def _one(i):                                            # noqa: E306
        return draw(pics, spec, moment(i, n, spec["back"]), size, clear).tobytes()
    many = max(1, min(4, (os.cpu_count() or 2) // 2))
    with concurrent.futures.ThreadPoolExecutor(many, thread_name_prefix="pad-still-clip") as pool:
        waiting, i = collections.deque(), 0
        while i < n or waiting:
            while i < n and len(waiting) < 2 * many:
                waiting.append(pool.submit(_one, i))
                i += 1
            yield waiting.popleft().result()


def mp4(h):
    """How a clip *h* pixels high is written as an MP4: ``(what ffmpeg's scale needs, its output options)``."""
    # what a player takes a clip of this size for when it does not look at the tags
    matrix = "bt709" if h >= 720 else "smpte170m"
    return "flags=lanczos+accurate_rnd:out_color_matrix=%s:out_range=tv" % matrix, [
        "-c:v", "libx264", "-preset", "medium", "-crf", "10", "-pix_fmt", "yuv420p", "-colorspace", matrix,
        "-color_primaries", matrix, "-color_trc", matrix, "-color_range", "tv",
        "-c:a", "aac", "-b:a", "256k", "-movflags", "+faststart"]


def _claim(project, source, ext):
    """A new, empty file in the project's "Moving pictures" folder.  No file there is touched: a slot may be using it."""
    folder = os.path.join(project, STILL_CLIPS_DIR)
    os.makedirs(folder, exist_ok=True)
    base = os.path.splitext(os.path.basename(source))[0][:80].rstrip() + " (moving)"
    n = 1
    while True:
        path = os.path.join(folder, "%s%s%s" % (base, "" if n == 1 else " %d" % n, ext))
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def save(source, pics, spec, slot, fps, seconds, project, slot_alpha=False, sound=None, cancelled=lambda: False,
         progress=None):
    """Make the clip of *spec* from *pics* (the picture, or its :func:`layers` for "depth") in *project*: the new file's
    path, or None when *cancelled* said to stop.  *source*: the picture's file.  *sound*: a clip whose sound it gets.
    *progress* is told how far it is, 0 to 1."""
    if not video.find_ffmpeg():
        raise StillError("Making a clip needs ffmpeg, and PAD cannot find it.")
    spec = clean(spec, pics[0].size, slot)
    w, h, rate, n = shape(slot, fps, seconds, pics[0].size)
    pics = [p.convert("RGBA") for p in _near_size(pics, spec, (w, h))]
    clear = bool(slot_alpha and pics[0].getchannel("A").getextrema()[0] < 255)
    if clear:
        ext, vf = ".mov", []
        codecs = ["-c:v", "prores_ks", "-profile:v", "4444", "-pix_fmt", "yuva444p10le", "-alpha_bits", "16",
                  "-c:a", "pcm_s16le"]
    else:
        scale, codecs = mp4(h)
        ext, vf = ".mp4", ["-vf", "scale=%s,format=yuv420p" % scale]
    long = float(n / rate)
    path = _claim(project, source, ext)
    part = path + ".part" + ext
    done, proc = False, None
    frames = _frames(pics, spec, (w, h), n, clear)
    err = tempfile.TemporaryFile()
    try:
        proc = subprocess.Popen(
            [video.find_ffmpeg(), "-v", "error", "-nostdin", "-y", "-f", "rawvideo", "-pix_fmt", "rgba" if clear else "rgb24",
             "-s", "%dx%d" % (w, h), "-r", "%d/%d" % (rate.numerator, rate.denominator), "-i", "-"]
            + (["-i", os.path.abspath(sound), "-map", "0:v:0", "-map", "1:a:0?"] if sound else [])
            + ["-map_metadata", "-1"] + vf + codecs + ["-t", "%.6f" % long, part],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=err, creationflags=video._CREATE_FLAGS)
        for i, one in enumerate(frames):
            if cancelled():
                return None
            try:
                proc.stdin.write(one)
            except OSError:                                 # the writer says why, below
                break
            if progress is not None:
                progress((i + 1) / n)
        try:
            proc.stdin.close()
        except OSError:
            pass
        while True:
            try:
                proc.wait(0.1)
                break
            except subprocess.TimeoutExpired:
                if cancelled():
                    return None
        if proc.returncode or not video.probe_video_duration(part):
            err.seek(0)
            said = err.read().decode("utf-8", "replace").strip().splitlines()
            raise StillError("The clip could not be saved.%s" % (" " + said[-1] if said else ""))
        if cancelled():
            return None
        os.replace(part, path)
        done = True
    finally:
        frames.close()
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            try:
                proc.stdin.close()
            except OSError:
                pass
        err.close()
        if not done:
            cutout.drop(part, path)
    try:
        song_cut.remember(project, path, source, 0.0, long, still=dict(spec, sound=bool(sound)), slot=list(slot))
    except OSError:                                         # the clip is saved; only going back to it is lost
        pass
    return path


def find(project, path):
    """``{"source", "still"}`` when *path* is a clip made here for *project* and its picture is still there as it was,
    or None."""
    got = song_cut.recall(project, STILL_CLIPS_DIR, path)
    if not got or not isinstance(got.get("still"), dict):
        return None
    return {"source": got["source"], "still": got["still"]}
