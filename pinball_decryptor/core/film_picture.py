"""What a film's picture needs before a piece of it can go on a machine: the black bars burned into it found, and the
colors of an HDR film brought to the ones a machine's screen shows."""

import os
import re
import subprocess
import threading

from . import video

# ---- black bars burned into the film ------------------------------------------------------
#: MEASURED 2026-09-17 with this function over all 35 films of the collection: all seven
#: 1920x1080 frames carry the picture inside black bars burned into the frame (1964 and
#: 1969 1920x800 at y=140, 1965 1920x784 at y=148, 1967 1920x790 at y=148, 1974 1918x806
#: at 2,130, 1975 1920x746 at y=170, 1985 1916x1034 at 2,22); 1954 (1488x1080) has 4 px
#: side edges and 1973, 2001 and 2002 (1920x824) 4 px top edges; the other 24 (1440x1080,
#: and 1920x792 to 1920x1040) none. "Fill the frame" on a barred film would fill it with
#: the film's own bars, so the picture is found first.
BAR_POINTS = (0.1, 0.3, 0.5, 0.7, 0.9)     # where in the film to look, as fractions


def inside_bars(ffmpeg, film, size, duration, points=BAR_POINTS, seconds=1.0):
    """The picture inside black bars burned into ``film`` (*size* pixels, *duration* seconds), as ``(w, h, x, y)``, or
    None when the film has no bars (or they cannot be told apart). cropdetect runs for ``seconds`` at each point and the
    boxes are UNITED: bars are the same all film long, and a dark scene only ever makes one sample's box smaller."""
    fw, fh = size
    if not (fw and fh):
        return None
    boxes = []
    for p in points:
        at = max(0.0, min(duration * p, duration - seconds)) if duration else 0.0
        try:
            r = subprocess.run([ffmpeg, "-v", "info", "-nostdin", "-ss", "%.3f" % at, "-i", film,
                                "-map", "0:V:0", "-t", "%.3f" % seconds, "-an", "-sn", "-dn",
                                "-vf", "cropdetect=limit=24:round=2:reset=0", "-f", "null", "-"],
                               capture_output=True, timeout=120, stdin=subprocess.DEVNULL,
                               creationflags=video._CREATE_FLAGS)
        except (OSError, subprocess.TimeoutExpired):
            continue
        found = re.findall(rb"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
        if found:
            w, h, x, y = (int(v) for v in found[-1])
            if w > 0 and h > 0:
                boxes.append((x, y, x + w, y + h))
    if not boxes:
        return None
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if w >= fw - 4 and h >= fh - 4:
        return None                                  # no bars
    if w < fw * 0.5 or h < fh * 0.5:
        return None                                  # too much to be bars: a dark film, not a frame
    return (w, h, x0, y0)


# ---- HDR ----------------------------------------------------------------------------------
_KINDS = {b"smpte2084": "smpte2084", b"arib-std-b67": "arib-std-b67"}
_known = {}
_can = {}
_lock = threading.Lock()


def hdr_kind(path, ffmpeg=None):
    """How the video *path* stores its brightness when it is HDR ("smpte2084", which is HDR10 and Dolby Vision's base,
    or "arib-std-b67", which is HLG), or "" for an ordinary one."""
    ffmpeg = ffmpeg or video.find_ffmpeg()
    try:
        st = os.stat(path)
    except OSError:
        return ""
    key = (os.path.abspath(path), st.st_size, st.st_mtime_ns)
    with _lock:
        if key in _known:
            return _known[key]
    try:
        r = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", key[0]], capture_output=True, timeout=60,
                           stdin=subprocess.DEVNULL, creationflags=video._CREATE_FLAGS)
    except (OSError, TypeError, subprocess.TimeoutExpired):
        return ""
    kind = ""
    for line in r.stderr.splitlines():
        if b"Video:" in line:                        # the first one is the film; a poster comes after it
            kind = next((v for k, v in _KINDS.items() if k in line), "")
            break
    with _lock:
        _known[key] = kind
    return kind


def can_convert(ffmpeg=None):
    """Whether this PC's ffmpeg can bring HDR colors to ordinary ones (it is built with zimg)."""
    ffmpeg = ffmpeg or video.find_ffmpeg()
    if ffmpeg not in _can:
        try:
            r = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, timeout=60,
                               stdin=subprocess.DEVNULL, creationflags=video._CREATE_FLAGS)
            _can[ffmpeg] = b" zscale " in r.stdout and b" tonemap " in r.stdout
        except (OSError, TypeError, subprocess.TimeoutExpired):
            return False
    return _can[ffmpeg]


def to_sdr(kind, pixels="yuv420p"):
    """The ffmpeg filters that bring a picture of :func:`hdr_kind` *kind* to ordinary colors, [] for "".

    100 nits is a machine's white. mobius leaves everything up to a third of that as it is and presses the highlights
    together above it; hable, ffmpeg's usual advice, came out a third darker than the film (measured on six scenes of
    a 2160p disc, PAD-2468)."""
    if not kind:
        return []
    return ["zscale=tin=%s:min=bt2020nc:pin=bt2020:rin=tv:t=linear:npl=100" % kind, "format=gbrpf32le",
            "zscale=p=bt709", "tonemap=mobius:param=0.3:desat=0", "zscale=t=bt709:m=bt709:r=tv", "format=%s" % pixels]
