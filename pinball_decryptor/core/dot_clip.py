"""PAD-2781: a stretch of any clip as the pictures of a dot-matrix animation.

Nothing here knows a maker: a stretch and a piece of the picture go in, and a number of small pictures in the display's
own shades come out, at the pace the game shows them.  Each picture is ``uint8 [height, width]``, 0 (dark) to
``shades - 1``.

The dither is ordered (a fixed 4 x 4 pattern): a part of the picture that stands still stays still on the display, and
the pictures pack smaller than with error diffusion, whose grain crawls.
"""

import os
import subprocess
import tempfile

import numpy as np

from . import clip_cut, film_picture, video
from .clip_cut import CutError

KEEP, FIT = "keep", "fit"       # the clip's own speed, or the whole stretch in the time the animation has
#: the looks tried in turn until the whole animation fits the room the game has for it: (shades used, dithered,
#: smoothed).  A picture with less grain packs smaller.
LOOKS = ((16, True, False), (16, False, False), (8, False, False), (6, False, False), (4, False, False),
         (4, False, True), (3, False, True), (2, False, True))      # smoothed: 4 shades and fewer only
_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]], np.float32) + 0.5) / 16


def offered(mfr):
    """Whether *mfr*'s games have animations a clip can become."""
    return mfr is not None and bool(mfr.capabilities.replace_image) and mfr.dot_shades() > 1


def read(path):
    """``{"w", "h", "seconds"}`` of a clip or a GIF; :class:`CutError` says what is wrong with it."""
    return clip_cut.read(path)


def dots(grey, shades=16, dither=True, levels=0):
    """The *grey* pictures (``[..., height, width]``, 0 to 255) in the display's *shades*.  *levels*: how many of them
    to use, spread over the whole range; fewer pack smaller (0: all)."""
    n = min(levels or shades, shades) - 1
    v = np.asarray(grey, np.float32) * (n / 255.0)
    if dither:
        h, w = v.shape[-2:]
        v = np.floor(v + np.tile(_BAYER, (h // 4 + 1, w // 4 + 1))[:h, :w])
    else:
        v = np.floor(v + 0.5)
    return np.rint(np.clip(v, 0, n) * ((shades - 1) / n)).astype(np.uint8)


def stretched(grey):
    """The pictures *grey* with their darkest parts black and their brightest white, all by the same amount."""
    lo, hi = np.percentile(grey, (1, 99))
    if hi - lo < 8:                                 # one flat colour
        return grey
    return np.clip((grey.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)


def balanced(grey):
    """The pictures *grey* stretched, with as much of them above the middle shade as below: in two to four shades a dark
    film would be black otherwise."""
    v = stretched(grey).astype(np.float32) / 255
    middle = min(max(float(np.median(v)), 0.02), 0.98)
    return np.rint(255 * v ** min(max(np.log(0.5) / np.log(middle), 0.4), 2.5)).astype(np.uint8)


def greys(source, start, end, box, size, count, fps, how=KEEP, cancelled=lambda: False):
    """*count* grey pictures of *size* ``(width, height)`` from *start* to *end* (seconds) of the clip *source*, shown
    *fps* a second: ``uint8 [count, height, width]``, or None when *cancelled* said to stop.  *box* as
    :func:`clip_cut.save`'s: the piece of the picture kept, or None for all of it with black around it.

    With KEEP a stretch too long for the animation is cut, and the last picture of one too short stays; with FIT it is
    made faster or slower to last as long as the animation."""
    (w, h), count, fps = size, int(count), float(fps)
    start = max(0.0, float(start))
    long = float(end) - start
    if count < 1 or fps <= 0 or min(w, h) < 1:
        raise CutError("This animation has no pictures to fill.")
    if long < clip_cut.SHORTEST:
        raise CutError("There is nothing left between the two handles.")
    info = video.detect_video_info(source)
    clear = bool(info is not None and info.has_alpha)
    hdr = "" if clear else film_picture.hdr_kind(source)
    if hdr and not film_picture.can_convert():
        hdr = ""
    chain = ["setpts=(PTS-STARTPTS)*%.9f" % (count / fps / long if how == FIT else 1.0), clip_cut._SQUARE,
             "format=%s" % ("gbrap" if clear else "yuv444p10le" if hdr else "yuv444p")]
    if clear:                                       # see-through parts are dark on the display
        chain.append("premultiply=inplace=1")
    if box is None:
        chain += ["scale=%d:%d:force_original_aspect_ratio=decrease:flags=area" % (w, h)] + film_picture.to_sdr(hdr)
        chain += ["format=rgb24", "pad=%d:%d:(ow-iw)/2:(oh-ih)/2" % (w, h)]
    else:
        if not (0 < float(box[2]) <= 1.0001 and 0 < float(box[3]) <= 1.0001):
            raise CutError("There is nothing left in the box.")
        x, y, pw, ph = clip_cut._pixels(box, clip_cut.picture(source))
        chain += ["crop=%d:%d:%d:%d" % (pw, ph, x, y), "scale=%d:%d:flags=area" % (w, h)] + film_picture.to_sdr(hdr)
    chain += ["fps=%.6f:start_time=0" % fps, "format=rgb24"]
    reader = video.alpha_reader_args(info) if clear else []
    args = [clip_cut._ffmpeg(), "-v", "error", "-nostdin"] + reader + [
        "-ss", "%.6f" % start, "-t", "%.6f" % long, "-i", os.path.abspath(source), "-map", "0:V:0", "-an",
        "-vf", ",".join(chain), "-frames:v", str(count), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    out, one = [], w * h * 3
    with tempfile.TemporaryFile() as err:
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err,
                                creationflags=video._CREATE_FLAGS)
        try:
            while len(out) < count:
                if cancelled():
                    return None
                raw = proc.stdout.read(one)
                if len(raw) < one:
                    break
                rgb = np.frombuffer(raw, np.uint8).reshape(h, w, 3).astype(np.float32)
                out.append(np.rint(rgb @ np.array([0.299, 0.587, 0.114], np.float32)).astype(np.uint8))
        finally:
            if len(out) >= count or cancelled():
                proc.kill()
            proc.stdout.close()
            proc.wait()
        if not out:
            err.seek(0)
            said = err.read().decode("utf-8", "replace").strip().splitlines()
            raise CutError("PAD could not read pictures from this part of the clip.%s" % (" " + said[-1] if said else ""))
    out += [out[-1]] * (count - len(out))
    return np.stack(out)


def smoothed(grey):
    """The pictures *grey* with each dot the middle one of the nine around it: grain goes, edges stay."""
    h, w = grey.shape[-2:]
    pad = np.pad(grey, ((0, 0), (1, 1), (1, 1)), "edge")
    return np.median(np.stack([pad[:, y:y + h, x:x + w] for y in range(3) for x in range(3)]), axis=0).astype(np.uint8)


def fitted(grey, fits, shades=16, dither=True, cancelled=lambda: False):
    """``(pictures, look, room)``: the *grey* pictures in the first of :data:`LOOKS` the game has room for.
    *fits(pictures)* says how many of them fit as they are, ``{"exact", "away"}``, or None when that cannot be told:
    the first look is taken then.  *room* is its answer for the look taken.  None when *cancelled* said to stop."""
    few, soft, got = None, None, None
    # a display with fewer shades than the looks start with: dithered in all of its own first
    for look in (((shades, True, False),) if shades < 16 else ()) + LOOKS:
        levels, dithered, smooth = look
        if levels > shades or dithered and not dither:
            continue
        if cancelled():
            return None
        if levels <= 4 and few is None:
            few = balanced(grey)
        if smooth and soft is None:
            soft = smoothed(few)
        pics = dots(soft if smooth else few if levels <= 4 else grey, shades, dithered, levels)
        got = (pics, look, fits(pics))
        if got[2] is None or got[2]["exact"] >= len(pics):
            break
    return got


def packed(pics):
    """The pictures as bytes, two dots a byte, the left one low, row after row (a picture starts on its own byte)."""
    flat = pics.reshape(len(pics), -1)
    if flat.shape[1] % 2:
        flat = np.pad(flat, ((0, 0), (0, 1)))
    return (flat[:, 0::2] | (flat[:, 1::2] << 4)).astype(np.uint8).tobytes()


def save_pngs(pics, folder, shades=16):
    """Write the pictures as grey PNGs ``folder/0001.png`` on, and return their paths."""
    from PIL import Image
    os.makedirs(folder, exist_ok=True)
    paths = []
    for i, pic in enumerate(pics):
        path = os.path.join(folder, "%04d.png" % (i + 1))
        Image.fromarray((pic.astype(np.uint16) * 255 // (shades - 1)).astype(np.uint8), "L").save(path + ".part", "PNG")
        os.replace(path + ".part", path)
        paths.append(path)
    return paths
