"""PAD-2440: show chosen clips of a Stern game's in-game video player at full frame.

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

Fallout, a Spike 3 title, has the same function in 64-bit code (PAD-2508).  There the look-up takes the
whole no-label path: the words are found where the function first tests the name (``cbz x21``), and a
clip on the list, or one played with no label, goes through the label path with the game's ``Normal``.
Fallout has the function twice, once for each of its two video players: both get the list.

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


# ---- the 64-bit player (Spike 3) ----
#: the no-label path past its ``adrp``/``add x2, "Normal"``, up to its last branch
_PATH64 = (0xf94002a6, 0x910063f6, 0xd28000c3, 0xb9400045, 0x910023f9, 0xaa1503e0, 0xaa1903e1, 0x79400844,
             0xf940c8c2, 0xf90007f6, 0xb9001be5, 0x79000ac4, 0xf9000be3, 0x39007bff, 0xd63f0040, 0xf94007e0,
             0xeb16001f)
#: the label path's first words; the test of the label is the word ahead of them
_LABEL64 = (0xf94002a1, 0x910063f6, 0xaa1403e0, 0xf940c837, 0xf90007f6)
_KEEP64 = (0xaa0203f4, 0xaa0003f5)          # mov x20, x2 (the label); mov x21, x0 (the name)
_SET_PLAYER64, _NOP64 = 0xaa0003f3, 0xd503201f      # mov x19, x0; nop
PATH64_WORDS = 20
#: the look-up past the list's address: every word is the same in every build
_LOOK64 = (0xaa1503e2,                      # next: mov x2, x21
           0x38401423, 0x38401444,          # same: ldrb w3, [x1], #1; ldrb w4, [x2], #1
           0x6b04007f, 0x54000061,          # cmp w3, w4; b.ne skip
           0x35ffff83, 0x14000007,          # cbnz w3, same; b hit
           0x34000063, 0x38401423,          # skip: cbz w3, over; ldrb w3, [x1], #1
           0x17fffffe,                      # b skip
           0x39400023, 0x35fffea3)          # over: ldrb w3, [x1]; cbnz w3, next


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
    hook_va: int = 0                        # 64-bit: the test of the name, where the look-up is entered
    test_va: int = 0                        # 64-bit: the test of the label
    skip_va: int = 0                        # 64-bit: where a play with no name goes on
    others: list = field(default_factory=list)      # 64-bit: the same function for the game's other players

    @property
    def wide(self):
        return bool(self.hook_va)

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
    return Site(va, path, join[0], normal, _names_at(prog.raw, o), prog.raw[o - size:o])


class _Prog64:
    """The 64-bit counterpart of :class:`.clip_moments._Prog`: what :func:`_find64` asks of it."""

    def __init__(self, raw):
        from .progreloc import PF_X, PT_LOAD, seg_maps
        self.raw = bytes(raw)
        if self.raw[:4] != b"\x7fELF" or struct.unpack_from("<H", self.raw, 18)[0] != 183:
            raise FullFrameError("not a 64-bit ARM game program")
        phoff, (size, n) = struct.unpack_from("<Q", self.raw, 32)[0], struct.unpack_from("<HH", self.raw, 54)
        segs = []
        for i in range(n):
            t, flags, off, va, _pa, fs, ms = struct.unpack_from("<IIQQQQQ", self.raw, phoff + i * size)
            if t == PT_LOAD:
                segs.append((va, off, fs, ms, flags))
        self.off2va, self.va2off = seg_maps(segs)
        self.code = [(va, o, fs) for va, o, fs, _ms, fl in segs if fl & PF_X]

    word_at = _Prog.word_at
    cstr = _Prog.cstr

    def find(self, words):
        """The VAs where *words* are in the code."""
        key = _words(words)
        for va, o, fs in self.code:
            i = self.raw.find(key, o, o + fs)
            while i >= 0:
                if (i - o) % 4 == 0:
                    yield va + i - o
                i = self.raw.find(key, i + 1, o + fs)


def _adrp_add(rd, at, value):
    pages = (value >> 12) - (at >> 12)
    if not -1 << 20 <= pages < 1 << 20:
        raise FullFrameError("the list is too far from the game program's clip player")
    return [0x90000000 | (pages & 3) << 29 | (pages >> 2 & 0x7ffff) << 5 | rd,
            0x91000000 | (value & 0xfff) << 10 | rd << 5 | rd]


def _address64(prog, va, rd):
    """What the ``adrp``/``add`` at *va* load into *rd*, or None."""
    a, b = prog.word_at(va), prog.word_at(va + 4)
    if a is None or b is None or a & 0x9f00001f != 0x90000000 | rd or b & 0xffc003ff != 0x91000000 | rd << 5 | rd:
        return None
    pages = (a >> 5 & 0x7ffff) << 2 | a >> 29 & 3
    pages -= (pages & 1 << 20) << 1
    return ((va >> 12) + pages << 12) + (b >> 10 & 0xfff)


def _jump64(at, to):
    return 0x14000000 | (to - at >> 2) & 0x3ffffff


def _cbz64(rt, at, to, nonzero=False):
    return (0xb5000000 if nonzero else 0xb4000000) | (to - at >> 2 & 0x7ffff) << 5 | rt


def _target64(w, va):
    """Where a ``b``, ``bl``, ``b.cond``, ``cbz`` or ``tbz`` at *va* goes, or None."""
    if w is None:
        return None
    if w & 0x7c000000 == 0x14000000:
        bits, imm = 26, w & 0x3ffffff
    elif w & 0xff000010 == 0x54000000 or w & 0x7e000000 == 0x34000000:
        bits, imm = 19, w >> 5 & 0x7ffff
    elif w & 0x7e000000 == 0x36000000:
        bits, imm = 14, w >> 5 & 0x3fff
    else:
        return None
    return va + 4 * (imm - ((imm >> bits - 1) << bits))


def _stub64(site, list_va):
    """The look-up, in the no-label path's place (x21 the name, x20 the label, x0 the player)."""
    at = site.path_va
    return ([_cbz64(21, at, at + 60)] + _adrp_add(1, at + 4, list_va) + list(_LOOK64)
            + [_cbz64(20, at + 60, at + 72, True)]                      # a label, and not on the list
            + _adrp_add(20, at + 64, site.normal_va)                    # hit: "Normal"
            + [_cbz64(21, at + 72, site.skip_va), _jump64(at + 76, site.hook_va + 4)])


def _site64(prog, path, patched):
    """The :class:`Site` whose no-label path (or the look-up in its place) is at *path*, or None."""
    lo = path - 4 * BODY
    near = range(lo, path, 4)
    tests = [a for a in near if all(prog.word_at(a + 4 + 4 * i) == w for i, w in enumerate(_LABEL64))]
    hooks = [a for a in near if prog.word_at(a - 4) == _SET_PLAYER64
             and (prog.word_at(a) == _jump64(a, path) if patched
                  else (prog.word_at(a) or 0) & 0xff00001f == 0xb4000015)]
    if len(tests) != 1 or len(hooks) != 1 or not hooks[0] < tests[0]:
        return None
    test, hook = tests[0], hooks[0]
    kept = [[a for a in range(hook - 0x60, hook, 4) if prog.word_at(a) == w] for w in _KEEP64]
    if [len(k) for k in kept] != [1, 1]:
        return None
    normal = _address64(prog, path + (64 if patched else 0), 20 if patched else 2)
    if not normal or prog.cstr(normal) != NORMAL:
        return None
    skip = _target64(prog.word_at(path + 72 if patched else hook), path + 72 if patched else hook)
    if skip is None or not hook < skip < test:
        return None
    site = Site(kept[0][0], path, test + 4, normal, hook_va=hook, test_va=test, skip_va=skip)
    if not patched:
        room = range(path, path + 4 * PATH64_WORDS, 4)
        into = [a for a in range(path - 0x2000, path + 0x2000, 4)
                if a not in room and _target64(prog.word_at(a), a) in room]
        return site if into == [test] and prog.word_at(test) == _cbz64(20, test, path) else None
    list_va = _address64(prog, path + 4, 1)
    o = prog.va2off(list_va) if list_va else None
    size = 4 * PATH64_WORDS
    if o is None or prog.word_at(test) != _NOP64 or prog.raw[o - size - len(MAGIC):o - size] != MAGIC \
            or [prog.word_at(path + 4 * i) for i in range(PATH64_WORDS)] != _stub64(site, list_va):
        return None
    site.names, site.stock = _names_at(prog.raw, o), prog.raw[o - size:o]
    return site


def _find64(raw):
    prog = _Prog64(raw)
    found = [_site64(prog, va - 8, False) for va in prog.find(_PATH64)]
    found += [_site64(prog, va - 12, True) for va in prog.find(_LOOK64)]
    found = sorted((s for s in found if s), key=lambda s: s.va)
    if len({tuple(s.names) for s in found}) > 1 or len({s.patched for s in found}) > 1:
        raise FullFrameError("the game program's clip players do not carry the same list")
    if found:
        found[0].others = found[1:]
    return found[:1]


def _names_at(raw, at):
    names = []
    while raw[at:at + 1] not in (b"\0", b""):
        nul = raw.index(b"\0", at)
        names.append(raw[at:nul].decode("latin1"))
        at = nul + 1
    return names


def _prog(raw):
    return _Prog64(raw) if raw[4:5] == b"\x02" else _Prog(raw)


def _found_one(found):
    if len(found) != 1:
        raise FullFrameError("the game program's clip player was not found (%d candidates)" % len(found))
    return found[0]


def find(raw):
    """The :class:`Site` of the game program *raw*. Raises :class:`FullFrameError`, in words."""
    if raw[4:5] == b"\x02":
        return _found_one(_find64(raw))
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
    return _found_one(found)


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
    prog = _prog(raw)
    if site.wide:
        return _plan64(prog, site, names, base_va)
    path_o = prog.va2off(site.path_va)
    size = 4 * len(_NULL_PATH)
    head = MAGIC + (site.stock or prog.raw[path_o:path_o + size])
    blob = head + b"".join(n.encode("latin1") + b"\0" for n in names) + b"\0"
    blob += bytes(-len(blob) % 4)
    body = _movwt(1, site.normal_va) + [_branch(0xea000000, site.path_va + 8, site.join_va)] + _stub(base_va + len(head))
    body += [0xe320f000] * (len(_NULL_PATH) - len(body))
    return [(prog.va2off(site.va + 0x10), _words([_branch(0xeb000000, site.va + 0x10, site.path_va + 12)])),
            (path_o, _words(body))], blob


def _plan64(prog, site, names, base_va):
    """:func:`plan` for a 64-bit program: each player's own stock words and list, one after the other."""
    writes, blob = [], b""
    listed = b"".join(n.encode("latin1") + b"\0" for n in names) + b"\0"
    for s in [site] + site.others:
        path_o = prog.va2off(s.path_va)
        blob += MAGIC + (s.stock or prog.raw[path_o:path_o + 4 * PATH64_WORDS])
        writes += [(prog.va2off(s.hook_va), _words([_jump64(s.hook_va, s.path_va)])),
                   (prog.va2off(s.test_va), _words([_NOP64])),
                   (path_o, _words(_stub64(s, base_va + len(blob))))]
        blob += listed
        blob += bytes(-len(blob) % 4)
    return writes, blob


def unplan(raw, site=None):
    """The writes that put a patched program's player back (``[]`` for a stock one)."""
    site = site or find(raw)
    if not site.patched:
        return []
    prog = _prog(raw)
    if site.wide:
        return [w for s in [site] + site.others for w in (
            (prog.va2off(s.hook_va), _words([_cbz64(21, s.hook_va, s.skip_va)])),
            (prog.va2off(s.test_va), _words([_cbz64(20, s.test_va, s.path_va)])),
            (prog.va2off(s.path_va), s.stock))]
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
