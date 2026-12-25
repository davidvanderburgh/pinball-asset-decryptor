"""PAD-2440: show chosen clips of a Spike 2 game's in-game video player at full frame.

Godzilla plays its in-game clips through one function, ``clip_play(name, loop, crop label)``, and
the label picks how far the player's scene zooms (:mod:`.full_frame`).  The label belongs to the
moment, so :mod:`.full_frame` can only take the zoom off every clip.  This takes it off the clips
the project names: ``clip_play`` first looks the clip's name up in a list, and a clip on the list
is played with no label, which the game itself plays as ``Normal``.

* ``clip_play+0x10`` (``mov r6, r2``, the label kept) becomes ``bl`` to the look-up.  The first two
  words stay the game's: a mode's runtime hooks them.
* the look-up fits in the function itself.  Its no-label path is a second copy of the label path
  with the name ``Normal``; that copy becomes a jump into the first, which leaves room for it.
* the list goes in the program's extension segment, after the words it replaced, so a card a build
  already patched can be put back (:func:`unplan`).

Everything is found by pattern (:func:`find`).  A program of another shape raises
:class:`FullFrameError` and only the whole-project option is offered.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

from .clip_moments import MomentError, _bl_target, _Prog

NORMAL = "Normal"
#: ahead of the list in the extension segment, then the stock words
MAGIC = b"PADFULL1"

#: clip_play's head: the frame, then the name, the loop flag and the label kept
_HEAD = (0xe92d43f0, 0xe24dd014, 0xe1a04000, 0xe1a08001)
_KEEP_LABEL = 0xe1a06002                    # mov r6, r2
#: the no-label path: words fixed in every build (None: an address or a branch)
_NULL_PATH = (None, 0xe28d2004, None, 0xe28d000c, 0xe59360c8, None, 0xe1a00004, 0xe28d100c, 0xe12fff36, 0xe59d200c,
              None, None, 0xe242000c, 0xe1500003, None, 0xe3550000, None, 0xe2422004, 0xf57ff05f, 0xe1923f9f,
              0xe2431001, 0xe182cf91, 0xe35c0000, None, 0xeafffff9)
#: the label path from its ``mov r1, r6`` on
_LABEL_PATH = (0xe1a01006, 0xe28d2004, 0xe28d000c, 0xe59360c8)
#: how far into the function the two paths are looked for (instructions)
BODY = 120
#: the look-up's words, less the two that load the list's address (see :func:`_stub`)
STUB_WORDS = 21


class FullFrameError(ValueError):
    pass


@dataclass
class Site:
    va: int                                 # clip_play
    path_va: int                            # its no-label path
    join_va: int                            # the label path, past its ``mov r1, r6``
    normal_va: int                          # the game's own "Normal"
    names: list = field(default_factory=list)       # the clips a build already put on the list
    stock: bytes = b""                      # the stock no-label path of a patched program

    @property
    def patched(self):
        return bool(self.stock)


def _movwt(rd, value):
    out = []
    for op, half in ((0xe3000000, value & 0xffff), (0xe3400000, value >> 16)):
        out.append(op | (half >> 12) << 16 | rd << 12 | half & 0xfff)
    return out


def _half(w, rd, top):
    """The 16 bits of an unconditional ``movw``/``movt`` into *rd*, or None."""
    if w is None or (w & 0xfff0f000) != ((0xe3400000 if top else 0xe3000000) | rd << 12):
        return None
    return (w >> 4) & 0xf000 | w & 0xfff


def _branch(op, at, to):
    return op | ((to - at - 8) >> 2) & 0xffffff


def _target(w, va):
    """Where a ``b``/``bl`` of any condition at *va* goes, or None."""
    if w is None or (w & 0x0e000000) != 0x0a000000 or w >> 28 == 15:
        return None
    return _bl_target(w & 0x00ffffff | 0xeb000000, va)


def _stub(list_va):
    lo, hi = _movwt(3, list_va)
    return [_KEEP_LABEL,
            0xe3540000, 0x012fff1e,         # cmp r4, #0; bxeq lr          no name
            lo, hi,                         # r3 = the list
            0xe1a0c004,                     # next: mov ip, r4
            0xe4d32001, 0xe4dc1001,         # same: ldrb r2, [r3], #1; ldrb r1, [ip], #1
            0xe1520001, 0x1a000003,         # cmp r2, r1; bne skip
            0xe3520000, 0x1afffff9,         # cmp r2, #0; bne same
            0xe3a06000, 0xe12fff1e,         # mov r6, #0; bx lr            on the list: no label
            0xe3520000, 0x14d32001,         # skip: cmp r2, #0; ldrbne r2, [r3], #1
            0x1afffffc,                     # bne skip
            0xe5d32000, 0xe3520000,         # ldrb r2, [r3]; cmp r2, #0
            0x1afffff0, 0xe12fff1e]         # bne next; bx lr


def _words(values):
    return struct.pack("<%dI" % len(values), *values)


def _is_null_path(prog, va):
    for i, want in enumerate(_NULL_PATH):
        w = prog.word_at(va + 4 * i)
        if w is None or want is not None and w != want:
            return False
    return _normal_at(prog, va, 0, 2) is not None


def _normal_at(prog, va, lo, hi):
    a, b = _half(prog.word_at(va + 4 * lo), 1, False), _half(prog.word_at(va + 4 * hi), 1, True)
    at = None if a is None or b is None else a | b << 16
    return at if at and prog.cstr(at) == NORMAL else None


def _site(prog, va):
    """The :class:`Site` of a clip_play whose head is at *va*, or None."""
    end = va + 4 * BODY
    join = [a + 4 for a in range(va, end, 4)
            if all(prog.word_at(a + 4 * i) == w for i, w in enumerate(_LABEL_PATH))]
    if len(join) != 1:
        return None
    hook = prog.word_at(va + 0x10)
    if hook == _KEEP_LABEL:
        paths = [a for a in range(va, end, 4) if _is_null_path(prog, a)]
        if len(paths) != 1:
            return None
        path, room = paths[0], range(paths[0] + 12, paths[0] + 4 * len(_NULL_PATH), 4)
        # nothing outside the freed words may branch into them
        for a in range(va - 0x1000, va + 0x1000, 4):
            if a not in room and _target(prog.word_at(a), a) in room:
                return None
        return Site(va, path, join[0], _normal_at(prog, path, 0, 2))
    stub = _bl_target(hook or 0, va + 0x10)
    if stub is None or not va < stub < end:
        return None
    path = stub - 12
    lo, hi = _half(prog.word_at(stub + 12), 3, False), _half(prog.word_at(stub + 16), 3, True)
    normal = _normal_at(prog, path, 0, 1)
    if lo is None or hi is None or normal is None:
        return None
    list_va, size = lo | hi << 16, 4 * len(_NULL_PATH)
    if [prog.word_at(stub + 4 * i) for i in range(STUB_WORDS)] != _stub(list_va):
        return None
    o = prog.va2off(list_va)
    if o is None or prog.raw[o - size - len(MAGIC):o - size] != MAGIC:
        return None
    names, at = [], o
    while prog.raw[at:at + 1] not in (b"\0", b""):
        nul = prog.raw.index(b"\0", at)
        names.append(prog.raw[at:nul].decode("latin1"))
        at = nul + 1
    return Site(va, path, join[0], normal, names, prog.raw[o - size:o])


def find(raw):
    """The :class:`Site` of the game program *raw*. Raises :class:`FullFrameError`, in words."""
    try:
        prog = _Prog(raw)
    except MomentError as e:
        raise FullFrameError(str(e)) from None
    head = _words(_HEAD)
    found = []
    for va, o, size in prog.code:
        i = prog.raw.find(head, o, o + size)
        while i >= 0:
            if (i - o) % 4 == 0:
                site = _site(prog, va + i - o)
                if site:
                    found.append(site)
            i = prog.raw.find(head, i + 1, o + size)
    if len(found) != 1:
        raise FullFrameError("the game program's clip player was not found (%d candidates)" % len(found))
    return found[0]


def plan(raw, names, base_va):
    """``(writes, blob)`` that make the program play exactly the clips *names* with no zoom: the
    ``[(file offset, bytes)]`` to change and what goes at *base_va* in the extension segment. An
    empty *names* puts a patched program back and leaves a stock one alone."""
    site = find(raw)
    names = sorted(set(names))
    if names == site.names:
        return [], b""
    if not names:
        return unplan(raw, site), b""
    prog = _Prog(raw)
    path_o = prog.va2off(site.path_va)
    size = 4 * len(_NULL_PATH)
    head = MAGIC + (site.stock or prog.raw[path_o:path_o + size])
    blob = head + b"".join(n.encode("latin1") + b"\0" for n in names) + b"\0"
    blob += bytes(-len(blob) % 4)
    body = _movwt(1, site.normal_va) + [_branch(0xea000000, site.path_va + 8, site.join_va)] + _stub(base_va + len(head))
    body += [0xe320f000] * (len(_NULL_PATH) - len(body))
    return [(prog.va2off(site.va + 0x10), _words([_branch(0xeb000000, site.va + 0x10, site.path_va + 12)])),
            (path_o, _words(body))], blob


def unplan(raw, site=None):
    """The writes that put a patched program's player back (``[]`` for a stock one)."""
    site = site or find(raw)
    if not site.patched:
        return []
    prog = _Prog(raw)
    return [(prog.va2off(site.va + 0x10), _words([_KEEP_LABEL])), (prog.va2off(site.path_va), site.stock)]


def offered(raw):
    """Whether *raw* is a program whose clips can be shown at full frame one by one."""
    try:
        find(raw)
    except (FullFrameError, ValueError, struct.error, IndexError):
        return False
    return True


# ---- the project's side ----------------------------------------------------------------------
#: the project sidecar's key: ``{slot rel: the clip's name in the game}``.  Not there: the clips
#: play as the card has them.  There but empty: none is full frame, a list on the card comes off.
KEY = "video_full_frame_slots"


def clean(raw):
    """``{rel: name}`` from a sidecar's value."""
    return {rel: n for rel, n in raw.items() if isinstance(rel, str) and isinstance(n, str) and n} \
        if isinstance(raw, dict) else {}


def load(project):
    """The project's ticked clips ``{rel: name}``, or ``None`` when it says nothing of them."""
    from ...core import staged_changes
    data = staged_changes.load(project) if project else None
    return clean(data[KEY]) if isinstance(data, dict) and isinstance(data.get(KEY), dict) else None


def names_of(project, ticked):
    """The clip names a Write lists for *ticked*: each clip's, and those of the random clips and
    the themes' clips that play in its place (:mod:`.clip_variants`)."""
    from . import clip_variants as CV
    extra, themes = CV.load(project) or {}, CV.theme_clips(project)
    out = []
    for rel, name in sorted(ticked.items()):
        out.append(name)
        out += [CV.variant_name(name, k) for k in range(2, 2 + len(extra.get(rel) or ()))]
        out += [CV.theme_name(name, n) for n in sorted(themes.get(rel) or ())]
    return list(dict.fromkeys(out))


class Job:
    """One Write's list: *names* (empty: take the list on the card off), and how it went."""

    def __init__(self, names, log):
        self.names, self.log = list(names), log
        self.ok = False

    def fail(self, why):
        if self.names:
            self.log("Full frame: the %d ticked clip%s keep the game's zoom (%s)."
                     % (len(self.names), "" if len(self.names) == 1 else "s", why), "warning")
        else:
            self.log("Full frame: the clips this card already shows at full frame stay so (%s)." % why, "warning")

    def done(self, changed):
        self.ok = True
        if self.names:
            self.log("Full frame: the game shows %d clip%s without its zoom."
                     % (len(self.names), "" if len(self.names) == 1 else "s"), "info")
        elif changed:
            self.log("Full frame: every clip has the game's own zoom again.", "info")


def job(project, log):
    """The project's :class:`Job`, or ``None`` when it asks for nothing."""
    ticked = load(project)
    return None if ticked is None else Job(names_of(project, ticked), log)
