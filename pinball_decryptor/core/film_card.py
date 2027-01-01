"""PAD-2774: whether the graphics card plays a film that has to be read whole, and how ffmpeg is told to.

There is no list of cards here.  :func:`choose` gives the same few seconds of the film itself to the card and to the
processor, and takes the card only when it gives the same pictures at the same times, and sooner.  So no card, a weak
one, a film it cannot play and a driver that shows something else all end the same way: the processor plays the film.

The card is only given up half way through for :class:`Failed`; ``core.film_draft`` then reads that part again without it.
"""

import io
import os
import sys
import time
from collections import namedtuple

WORTH = 600.0                   # seconds: trying the card takes longer than it saves on a shorter film
TRIAL = 20.0                    # seconds of the film both play
PLACES = (0.5, 0.35, 0.65)      # where in the film; the next one when nothing is to be seen there
ENOUGH = 5                      # pictures of the processor's: when it is behind the card by then, it need not go on
APART = 6.0                     # of 255: one picture from the card and from the processor differ by less, on average
STILL = 90.0                    # seconds without a picture: the card hangs

#: ffmpeg's ways to a card, by system.  The Windows one works with every maker's card, and is as fast as NVIDIA's own.
WAYS = {"win32": (("d3d11va", "d3d11"), ("cuda", "cuda")),
        "linux": (("cuda", "cuda"), ("vaapi", "vaapi")),
        "darwin": (("videotoolbox", "videotoolbox_vld"),)}
#: what a card's picture is once it is back in memory, by how the film stores it.  No card plays any other kind.
BACK = {"yuv420p": "nv12", "yuvj420p": "nv12", "yuv420p10le": "p010le"}


class Failed(Exception):
    """The card did not play what it was given to the end."""


class Card(namedtuple("Card", "way frames back")):
    """``args`` go in front of ffmpeg's input; ``down`` is the filter that fetches a picture from the card."""
    __slots__ = ()

    @property
    def args(self):
        return ["-hwaccel", self.way, "-hwaccel_output_format", self.frames]

    @property
    def down(self):
        return "hwdownload,format=" + self.back


class Held:
    """A stretch of a film in memory, in the place of its :class:`film_keys.Keys`."""

    def __init__(self, index, start, end, stop):
        kept = io.BytesIO()
        index.stretch(kept, start, end, stop)
        self.data = kept.getvalue()

    def stretch(self, out, _start, _end, stop=lambda: False):
        data = memoryview(self.data)
        for at in range(0, len(data), 1 << 20):
            if stop():
                return
            out.write(data[at:at + (1 << 20)])


def cards(pix_fmt, seconds):
    """The cards worth trying for a film of *seconds* whose pictures are stored as *pix_fmt*."""
    back = BACK.get(pix_fmt)
    if back is None or seconds < WORTH or os.environ.get("PAD_FILM_CARD") == "0":
        return []
    return [Card(way, frames, back) for way, frames in WAYS.get(sys.platform, ())]


def choose(pix_fmt, seconds, play, shows, stop=lambda: False):
    """``(the Card to play the film with or None, how many times as fast it is)``.

    *play(card, start, seconds, put)* reads a part of the film, *card* None for the processor, and hands each picture to
    *put(time, picture)*; *shows(picture)* says whether anything is to be seen in it."""
    for place in PLACES:
        start, slow = seconds * place, None
        for card in cards(pix_fmt, seconds):
            # the card first: the film is not in memory yet, and that must count against it, not for it
            fast = _played(play, card, start, stop)
            if fast is None or stop():
                continue
            slow = slow or _played(play, None, start, stop, fast[0])
            if slow is None or stop():
                return None, 0.0
            if not any(shows(pic) for _t, pic in slow[1]):
                break
            times = slow[0] / (len(slow[1]) - 1) / max(fast[0] / (len(fast[1]) - 1), 0.0001)
            if times > 1 and same(fast[1][:len(slow[1])] if slow[2] else fast[1], slow[1]):
                return card, times
        else:
            return None, 0.0
    return None, 0.0


class _Enough(Exception):
    pass


def _played(play, card, start, stop, behind=None):
    """``(seconds from the first picture to the last, [(time, picture)], whether it was cut short)``, or None when that
    did not go through.  It is cut short once it has taken longer than *behind* seconds."""
    got, when = [], []

    def put(at, pic):
        got.append((at, pic))
        when.append(time.perf_counter())
        if behind is not None and len(got) >= ENOUGH and when[-1] - when[0] > behind:
            raise _Enough()
    short = False
    try:
        play(card, start, TRIAL, put)
    except _Enough:
        short = True
    except Exception:                                           # noqa: BLE001 - why does not matter: it cannot
        return None
    return None if stop() or len(got) < 2 else (when[-1] - when[0], got, short)


def same(a, b):
    """Whether the pictures *a* and *b* are as good as the same, at the same times."""
    import numpy as np
    return len(a) == len(b) and all(
        abs(s - t) < 0.002 and float(np.abs(p.astype(np.int16) - q.astype(np.int16)).mean()) <= APART
        for (s, p), (t, q) in zip(a, b))
