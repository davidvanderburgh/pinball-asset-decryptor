"""PAD-2485: a clip, a sound or a picture cut from the person's own film, for a mode of any maker's game.

The cutting is Stern's (plugins/stern/film_cut.py): the spans, the black bars, the sound level and the frame. What
differs from one maker to the next is only what the game can play, and that is read here off the maker's own checker
(``media_exts``) and the title's port report: the clip's format (:data:`ENCODE`), its size (:func:`frame`), and
which of the three a title can use at all (:func:`takes`), with the reason when it can't.
"""

import os

from . import screen_layout, staged_modes

#: ffmpeg's arguments for a clip, by the file ending the game plays
ENCODE = {
    "webm": ["-c:v", "libvpx", "-b:v", "4M", "-an"],          # Unity on Linux: VP8 only
    "ogv": ["-c:v", "libtheora", "-q:v", "8", "-an"],
    "mp4": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", "-an",
            "-movflags", "+faststart"],
    "mkv": ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", "-an"],
}
_CONTAINER = {"webm": "webm", "ogv": "ogg", "mp4": "mp4", "mkv": "matroska"}

#: a mode's sounds a cut can become: its key, and what the dialog calls it
MOMENTS = (("sound_start", "When the mode starts"), ("sound_shot", "On each shot"),
           ("sound_complete", "When it is completed"), ("sound_end", "When the mode ends"),
           ("music", "As its music, on a loop"))

#: the clip's size on a title that names no screen size of its own
FRAME = (1280, 720)

#: the custom modes capabilities whose games play a mode's own files at all
CAPS = ("jjp_modes", "spooky_modes", "pb_modes", "bof_modes", "ap_modes", "dp_modes")
#: why the others can't: said in the matrix (scripts/parity.py)
CANT = {
    "spike1_modes": "its modes use the game's own sounds and show nothing of their own, so there is nothing to put a "
                    "film cut in",
    "cgc_modes": "its modes use the game's own sounds and show nothing of their own, so there is nothing to put a "
                 "film cut in",
    "pedretti_modes": "its modes use the game's own sounds and show nothing of their own, so there is nothing to put "
                      "a film cut in",
}


def offered(mfr):
    """Whether *mfr*'s modes can be given a cut from a film."""
    return staged_modes.capability(mfr) in CAPS


def media_exts(mod, port, kind):
    """The file endings *port*'s game plays for *kind* ("sound_file", "picture_file", "video_file"), best first."""
    m = mod.mk()
    for owner in (m, mod.ms() if hasattr(mod, "ms") else None):
        ask = getattr(owner, "media_exts", None)
        if ask is not None:
            return tuple(ask(port, kind))
    return tuple(getattr(m, "MEDIA_EXTS", {}).get(kind, ()))


def form_keys(mod, port):
    """The mode keys the title's page offers."""
    groups = getattr(mod, "form_groups", None)
    if groups is None:                              # JJP draws every key on every title
        return set(mod.mk().KEYS)
    return {k for _title, keys in groups(port) for k in keys}


def moments(mod, port):
    """``[(key, words)]``: the mode's sounds a cut can become on this title."""
    if not media_exts(mod, port, "sound_file"):
        return []
    keys = form_keys(mod, port)
    return [(k, words) for k, words in MOMENTS if k in keys]


def takes(mod, port):
    """``{"clip"|"sound"|"still": {"ok", "why", "ext"}}``: what a cut can give a mode on this title."""
    keys = form_keys(mod, port)
    video = next((e for e in media_exts(mod, port, "video_file") if e in ENCODE), "") if "video" in keys else ""
    picture = "picture" in keys and "png" in media_exts(mod, port, "picture_file")
    sound = bool(moments(mod, port))
    return {
        "clip": {"ok": bool(video), "ext": video, "why": "" if video else "This game can't show a mode's own video."},
        "sound": {"ok": sound, "ext": "wav" if sound else "",
                  "why": "" if sound else "This game can't play a mode's own sound files."},
        "still": {"ok": picture, "ext": "png" if picture else "",
                  "why": "" if picture else "This game can't show a mode's own picture."},
    }


def frame(port):
    """``(w, h)`` a clip is cut at: the game's screen, or 1280x720 where that screen is bigger (a 1080p clip costs the
    game's computer more than it shows)."""
    size = (screen_layout.geometry(port) or {}).get("size") or FRAME
    w, h = int(size[0]), int(size[1])
    return FRAME if h > 768 else (w - w % 2, h - h % 2)


def encode(ext, ffmpeg):
    """``(arguments, container)`` that make a clip of *ext* (:func:`..plugins.stern.film_cut.cut_clip`'s ``encode``)."""
    from .video import theora_args
    args = list(ENCODE[ext])
    return args + theora_args(ffmpeg, args), _CONTAINER[ext]


def free_name(folder, stem, ext, taken=()):
    """A file name of *stem* that nothing in *folder* and nothing in *taken* has, whatever the capitals."""
    try:
        used = {n.lower() for n in os.listdir(folder)}
    except OSError:
        used = set()
    used |= {str(n).lower() for n in taken}
    name, n = "%s.%s" % (stem, ext), 2
    while name.lower() in used:
        name, n = "%s_%d.%s" % (stem, n, ext), n + 1
    return name
