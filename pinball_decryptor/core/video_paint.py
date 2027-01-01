"""What every video PAD draws itself shares: a font that has the letters, and one way into an .mp4 (PAD-2342, PAD-2469).

:func:`write_mp4` takes the pictures one at a time and writes H.264 and AAC a browser plays while it loads.
"""
from __future__ import annotations

import os
import subprocess
import tempfile
import threading


class PaintError(Exception):
    """Why ffmpeg wrote no video, in its own words."""


def system_faces():
    """Fonts of the system with the letters the app's own face lacks."""
    win = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    return [os.path.join(win, n) for n in ("segoeuib.ttf", "YuGothB.ttc", "meiryob.ttc", "msgothic.ttc", "msyhbd.ttc",
                                           "malgunbd.ttf")] + [
        "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", "/System/Library/Fonts/Hiragino Sans GB.ttc",
        "/System/Library/Fonts/Helvetica.ttc", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]


def missing(font, text):
    """How many letters of *text* the *font* draws as its empty box."""
    def shape(ch):
        m = font.getmask(ch)
        return m.size, bytes(m)
    box = shape("\uffff")
    return sum(1 for ch in set(text) if not ch.isspace() and shape(ch) == box)


def font(size, text=""):
    from PIL import ImageFont
    from .video_mode.fonts import STAND_IN_FACE
    best = None
    for face in [STAND_IN_FACE] + system_faces():
        try:
            f = ImageFont.truetype(face, size)
            lost = missing(f, text)
        except (OSError, ValueError):
            continue
        if not lost:
            return f
        if best is None or lost < best[0]:
            best = (lost, f)
    return best[1] if best else ImageFont.load_default(size)


#: how wide write_mp4's small pictures are
PREVIEW_WIDE = 480


def write_mp4(out, size, fps, frames, wav="", crf=20, each=None, under=None,
              preview=""):
    """Write *frames* (bytes-like rgb24 pictures of *size*) and the sound of *wav* to *out*.  *out* is only replaced by
    a finished video: a fault, or anything raised by *frames* or by *each* (called with the number of every picture
    before it goes in), leaves it as it was.  *frames* is closed at the end if it can be.

    *under* = (file, graph) puts the pictures onto another video, inside ffmpeg: *graph* makes [v] of [0:v], the
    pictures, and [1:v], the video in *file*. *preview* (with *under*): a folder that gets a small .jpg of every second of
    the video as it is made, 000001.jpg on. Numbered and not one file written again and again: Windows refuses to replace
    a file somebody is looking at, and that would end the video."""
    from .audio import _CREATE_FLAGS, find_ffmpeg
    fd, tmp = tempfile.mkstemp(prefix=".pad-video-", suffix=".mp4", dir=os.path.dirname(os.path.abspath(out)))
    os.close(fd)
    proc, tail = None, bytearray()
    cmd = [find_ffmpeg(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % size, "-r", str(fps), "-i", "-"]
    if under:
        cmd += ["-i", under[0]]
    if wav:
        cmd += ["-i", wav]
    seen = bool(under and preview)
    if under:
        cmd += ["-filter_complex", under[1] + (";[v]split[film][look];[look]fps=1,scale=%d:-2,format=yuvj420p[small]"
                                               % PREVIEW_WIDE if seen else ""), "-map", "[film]" if seen else "[v]"]
    else:
        cmd += ["-map", "0:v", "-vf", "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"]
    if wav:
        cmd += ["-map", "%d:a" % (2 if under else 1), "-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv",
            "-movflags", "+faststart", "-f", "mp4", tmp]
    if seen:
        cmd += ["-map", "[small]", "-q:v", "5", "-f", "image2", os.path.join(preview, "%06d.jpg")]
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                creationflags=_CREATE_FLAGS)
        drain = threading.Thread(target=lambda: tail.extend(proc.stderr.read()), daemon=True)
        drain.start()
        try:
            for i, frame in enumerate(frames):
                if each is not None:
                    each(i)
                try:
                    proc.stdin.write(frame)
                except OSError:                         # ffmpeg went away: its own words say why
                    break
            try:
                proc.stdin.close()
            except OSError:
                pass
        finally:
            if hasattr(frames, "close"):
                frames.close()
        code = proc.wait(timeout=120)
        drain.join(5)
        if code:
            raise PaintError("ffmpeg could not write the video:\n%s"
                             % (tail.decode("utf-8", "replace").strip()[-600:] or "error %d" % code))
        if each is not None:
            each(-1)
        os.replace(tmp, out)
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        try:
            os.remove(tmp)
        except OSError:
            pass
    return out
