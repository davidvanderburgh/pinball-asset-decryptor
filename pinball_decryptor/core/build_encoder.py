"""The graphics card's H.264 encoder for replacement clips (PAD-2279).

Every Replace Video conversion goes through ``core.video.transcode_video_to``,
for every maker.  With the Video tab's "Use graphics card" on, an H.264 clip
this module says it can match is encoded by NVIDIA's NVENC; everything else,
and any clip NVENC fails on, is encoded by libx264 as always.  The tab ticks
it by default for Stern Spike 2, whose own video chip was tested with these
clips; the emulator decodes on the PC, so it proves nothing about a chip.

Only NVENC: AMD's encoder measured slower than libx264, and Quick Sync and
VideoToolbox could not be measured.  Left on the CPU because NVENC measured
worse there: a slot that needs a key frame every few frames, and a clip that
has to fit a number of bytes.  The figures are in
``docs/plans/gpu-build-encode.md``.

``PAD_BUILD_ENCODER`` overrides the tick box: ``x264`` (or ``cpu``) never uses
the card, ``nvenc`` always tries it.
"""

import logging
import mmap
import os
import subprocess
import tempfile
import threading

log = logging.getLogger(__name__)

#: ends the log detail of a clip the graphics card made; the caches of
#: converted clips read it back (:func:`made_by`)
NOTE = "made on the graphics card"

#: Signs the video stream of a clip the graphics card made, the way libx264
#: signs its own (Stern's clips carry libx264's).  It travels with the file, so
#: whoever records a conversion in a cache need not be told who made it
#: (:func:`made_by_file`).
_MARK = "7d1c5b0e6a4f4c0f9d3e2a8b5c9e1f42"

#: Best quality's constant quality: 7% bigger than libx264's CRF 16 and a
#: little closer to the source (VMAF 97.3, was 96.5) over a real retheme's 298
#: clips.  17 was twice the size, 23 lost quality.
BEST_CQ = 20

# NVENC takes no frame smaller than 145x49 or larger than 4096 either way.
_MIN_W, _MIN_H, _MAX_SIDE = 160, 64, 4096

_PROFILES = ("baseline", "constrained baseline", "main", "high")

_lock = threading.Lock()
_on = False
_works = {}             # ffmpeg path -> whether its NVENC makes a clip here
_active = 0             # clips NVENC is making right now


def set_enabled(on):
    global _on
    _on = bool(on)


def enabled():
    want = (os.environ.get("PAD_BUILD_ENCODER") or "").strip().lower()
    if want in ("x264", "libx264", "cpu", "off", "0"):
        return False
    return want == "nvenc" or _on


def _baseline(info):
    return "baseline" in (getattr(info, "profile", "") or "").lower()


def encoder_args(info):
    """The flags that stand in for ``-c:v libx264 -pix_fmt yuv420p``.  A
    Baseline stream has no B-frames, and neither has one whose level leaves
    no room to hold them back (:func:`_frames_held`)."""
    held = _frames_held(info)
    plain = _baseline(info) or 0 < held < 3
    return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-g", "250",
            "-bf", "0" if plain else "3", "-pix_fmt", "yuv420p"]


# H.264 table A-1: the macroblocks a decoder of each level has room to hold.
_DPB_MBS = {10: 396, 11: 900, 12: 2376, 13: 2376, 20: 2376, 21: 4752,
            22: 8100, 30: 8100, 31: 18000, 32: 20480, 40: 32768, 41: 32768,
            42: 34816, 50: 110400, 51: 184320, 52: 184320}


def _frames_held(info):
    """The decoded frames a clip of *info*'s size and level may ask the
    player to hold: what libx264 is held to as well (3 for Baseline, 4 with
    B-frames, never under 1).  0 when the level is unknown."""
    mbs = _DPB_MBS.get(getattr(info, "level", 0) or 0)
    if not mbs or not info.width or not info.height:
        return 0
    frame = ((info.width + 15) // 16) * ((info.height + 15) // 16)
    return max(1, min(mbs // frame, 3 if _baseline(info) else 4))


def level_args(args, info):
    """*args* with its ``-level`` turned into one NVENC takes, and the clip
    signed (:data:`_MARK`).

    Stern's own clips are 1360x768 labelled level 3.0, which is too low for
    that size.  libx264 writes the label regardless; NVENC refuses the clip.
    So it is left to pick a level, held to the frames the slot's level has
    room for, and the slot's level is stamped into the finished stream."""
    out, stamp = list(args), "sei_user_data=%s+h264_nvenc" % _MARK
    if "-level" in out:
        i = out.index("-level")
        out[i:i + 2] = ["-dpb_size", str(_frames_held(info) or 1)]
        stamp = "level=%d:%s" % (info.level, stamp)
    return out + ["-bsf:v", "h264_metadata=" + stamp]


def _probe(ffmpeg):
    """True when *ffmpeg* makes a one-frame clip on the card.  An ffmpeg that
    lists NVENC proves nothing: a full build does on any PC."""
    w, h = 256, 144
    fd, out = tempfile.mkstemp(prefix="pad-encprobe-", suffix=".mp4")
    os.close(fd)
    try:
        r = subprocess.run(
            [ffmpeg, "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
             "-s", "%dx%d" % (w, h), "-framerate", "30", "-i", "-",
             "-frames:v", "1"] + encoder_args(None)
            + ["-profile:v", "high", "-an", "-f", "mp4", out],
            input=bytes([96, 128, 160]) * (w * h), capture_output=True,
            timeout=20,
            creationflags=(getattr(subprocess, "CREATE_NO_WINDOW", 0)
                           if os.name == "nt" else 0))
        return r.returncode == 0 and os.path.getsize(out) > 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def available(ffmpeg):
    """Whether this PC's graphics card can make clips; tested once a run."""
    if not ffmpeg:
        return False
    with _lock:
        if ffmpeg not in _works:
            _works[ffmpeg] = _probe(ffmpeg)
            log.info("graphics card encoder: %s",
                     "works" if _works[ffmpeg] else "none")
        return _works[ffmpeg]


def suits(info, codec, max_bytes=None, match_bitrate=None, best_quality=False,
          keyint=0):
    """Whether NVENC matches the slot *info* describes as well as libx264
    does.  A slot nobody could read is not one to match."""
    if codec != "h264" or info is None or max_bytes or keyint:
        return False
    if getattr(info, "has_alpha", False):
        return False
    if (info.vcodec or "").lower() != "h264" \
            or (info.profile or "").strip().lower() not in _PROFILES:
        return False
    if not (_MIN_W <= info.width <= _MAX_SIDE
            and _MIN_H <= info.height <= _MAX_SIDE):
        return False
    return bool(best_quality or (match_bitrate and match_bitrate > 0))


class encoding:
    """``with encoding():`` round one clip on the card."""

    def __enter__(self):
        global _active
        with _lock:
            _active += 1

    def __exit__(self, *exc):
        global _active
        with _lock:
            _active -= 1
        return False


def failed(ffmpeg):
    """A clip failed on the card.  Stop using it for the rest of the run when
    its one-frame test now fails too -- but not while other clips are on it:
    a driver allows only so many at once, and the test would be one more."""
    with _lock:
        if _active or not _works.get(ffmpeg):
            return
        _works[ffmpeg] = _probe(ffmpeg)
        if not _works[ffmpeg]:
            log.warning("graphics card encoder stopped working; using libx264")


def made_by(detail):
    """``"gpu"`` when the conversion *detail* describes ran on the card."""
    return "gpu" if NOTE in (detail or "") else ""


def made_by_file(path):
    """``"gpu"`` when the clip at *path* carries the graphics card's mark."""
    try:
        with open(path, "rb") as f, \
                mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            return "gpu" if m.find(bytes.fromhex(_MARK)) >= 0 else ""
    except (OSError, ValueError):               # gone, or empty
        return ""


def usable_entry(entry):
    """Whether a cached conversion may be kept: with the graphics card off,
    one it made is converted again.  Turning it ON remakes nothing."""
    return not entry.get("enc") or enabled()
