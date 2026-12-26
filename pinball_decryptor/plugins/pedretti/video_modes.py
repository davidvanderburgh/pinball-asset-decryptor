"""Video modes on Pedretti's Tales of the Arabian Nights Remake (PAD-2510): what Write puts in the update.

The project's video modes are ``<extract>/modes/<slug>/video_mode.json``, made in the Video Modes tab like any other.
The game is Chicago Gaming's "z5" engine, so the player is Cactus Canyon's (``plugins/cgc/vm_cgc_runtime.h``) and the
mode is compiled as it is for that one (``plugins/cgc/video_modes.py`` compile_first).  What differs is how it gets
there: PAD has no compiler for this machine, so the player is in the library built once for the custom modes
(``tools/pedretti_emu/modes/mkpedmodes.py``), and the video mode is data inside the game program, ``block`` here.

Funhouse 2.0's update has none of this: its game is Pedretti's own C++ program, which draws with SDL.
"""
import struct

from ..cgc import video_modes as CV

#: struct vmc_block in vm_cgc_runtime.h: mark, length, band top, bands, pays, pack bytes, picture bytes, spare; names
HEAD = struct.Struct("<4sIi5I64s64s")
MARK = b"PVM1"

VideoModeError = CV.CGCVideoModeError


def _pad(b):
    return b + bytes(-len(b) % 16)


def _name(s):
    return CV._c_text(s).encode("ascii")[:63]


def block(m):
    """The compiled video mode *m* (compile_first's) as the player reads it."""
    bands, words = list(m["bands"]), list(m["pays"].words)
    body = b"".join(_pad(b) for b in (
        b"".join(struct.pack("<2i", *b) for b in bands), struct.pack("<%di" % len(words), *words), m["pack"], m["set"]))
    return HEAD.pack(MARK, HEAD.size + len(body), m["band_top"], len(bands), len(words), len(m["pack"]), len(m["set"]),
                     0, _name(m["slug"]), _name(m["title"])) + body


def starts(mk):
    """What starts a video mode on the machine, in the person's words."""
    return CV.lit_rule({"hold_name": mk.VIDEO["hold_name"]})


def pack(assets_dir, mk, log=None):
    """``(slug, data)`` of the project's video mode, ``("", b"")`` with none.  *mk*: mkpedmodes.  Raises
    :class:`VideoModeError` naming what stops it."""
    slugs = CV.video_slugs(assets_dir)
    if not slugs:
        return "", b""
    say = log or (lambda *a, **k: None)
    m = CV.compile_first(assets_dir, slugs, say, "in an update")
    data = block(m)
    say("Video mode %s: built for %s (%d pictures as dots, %d bytes); it starts on %s." % (
        m["slug"], mk.GAME, m["pictures"], len(data), starts(mk)), "info")
    return m["slug"], data
