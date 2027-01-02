"""Which pictures make one dot-matrix animation on Spike 1 and S.A.M., and how fast the game plays it (PAD-2781).

The games share one picture engine (:mod:`..pinmame_classic.sam_anim`).  An animation is a run of picture numbers the
game steps through, and the last picture of a run carries record flag 2 (every one of 7 Spike 1 cards and 20 S.A.M.
files has the flag; nothing marks a first picture).  So a run ends at the flag and wherever the pictures change size.

The pace is not in the picture table.  Each effect's own code sleeps a number of ticks, 60 a second, between pictures:
:func:`paces` takes the sleep that follows the animation's last picture number in the code, and believes it only when
every place that names that picture agrees.  Any other animation has no known pace, and gets the game's usual one.

Extract writes what it found to ``.dmd_animations.json``, which :func:`frames_of` reads.  A project extracted before
that is read from its source card, once.
"""
from __future__ import annotations

import collections
import json
import logging
import os
import re

import numpy as np

from ...core.flipbooks import MIN_FRAMES, Anim, frames_from
from ...core.longpath import ext as _lp
from ..pinmame_classic import sam_anim

log = logging.getLogger(__name__)

RECORD = ".dmd_animations.json"
VERSION = 1
TICK_HZ = 60
USUAL = 3                       # ticks a picture, when the program names too few paces to tell
_ENOUGH = 5                     # animations of known pace, to tell a game's usual one from
LAST_FLAG = 2                   # record flag: the last picture of an animation
_SLOWEST = 30                   # ticks: a longer sleep is a pause, not a pace
_NEAR = 0x400                   # bytes of code between a picture number and the sleep of its loop, at the most
_SAM_CODE = 0x400000            # the S.A.M. program is in the first 4 MB of the file
_SLEEPERS = re.compile(r"display_show.*sleep|sys_proc_sleepj$")
_PLAYER = re.compile(r"game_play_animationjjj")

_CACHE = {}
_CARD = {}                      # "card": the source card last measured against, for as long as the window is open


# ------------------------------------------------------------------ which pictures
def runs(art, glyphs=()):
    """``[[picture number, ...], ...]``: the animations of the picture table *art*.  *glyphs*: numbers that are letters
    of a font.  A run that ends without the flag counts only when a picture in it is stored as the change from the one
    before: plain pictures that lie side by side are no animation."""
    base, out, cur = sam_anim.bases(art), [], []
    glyphs = set(glyphs)

    def done(marked):
        if len(cur) >= MIN_FRAMES and (marked or any(base.get(r.number) is not None for r in cur)):
            out.append([r.number for r in cur])
        cur.clear()
    for r in art.records:
        if r.number in glyphs:
            done(False)
            continue
        if cur and (r.width, r.height) != (cur[-1].width, cur[-1].height):
            done(False)
        cur.append(r)
        if r.flags & LAST_FLAG:
            done(True)
    done(False)
    return out


# ------------------------------------------------------------------ how fast
class Program:
    """A 32-bit ARM program: its *words* from address *base*.  *starts*: where its functions start; *sleepers*: the
    addresses of the calls that show a picture and sleep ``r0`` ticks; *players*: of those that play pictures ``r0``
    to ``r1`` at ``r2`` ticks each."""

    def __init__(self, words, base, starts=(), sleepers=(), players=()):
        self.w = np.asarray(words, np.uint32)
        self.base = base
        self.starts = np.unique(np.asarray(sorted(starts), np.int64))
        w = self.w
        at = np.flatnonzero((w & 0x0F000000) == 0x0B000000)
        off = (w[at] & 0xFFFFFF).astype(np.int64)
        off[off >= 0x800000] -= 0x1000000
        self.calls, self.targets = at, base + (at + 2 + off) * 4
        self.sleepers, self.players = set(sleepers), set(players)

    def argument(self, at, reg):
        """The constant in register *reg* at each of the instructions *at*, or -1: looks a few instructions back."""
        out = np.full(len(at), -1, np.int64)
        todo = np.ones(len(at), bool)
        for k in range(1, 9):
            i = at - k
            w = np.where(i >= 0, self.w[np.maximum(i, 0)], 0xEA000000)
            to = ((w >> 12) & 15) == reg
            mov = (w & 0xFFFF0000) == (0xE3A00000)
            val = _immediate(w)
            wide = (w & 0xFFF00000) == 0xE3000000
            val = np.where(wide, ((w >> 4) & 0xF000) | (w & 0xFFF), val)
            lit = (w & 0xFF7F0000) == 0xE51F0000
            val = np.where(lit, self._literal(i, w), val)
            hit = todo & to & (mov | wide | lit)
            out[hit] = val[hit]
            todo &= ~hit
            # the register comes from somewhere else, or the code before this is not what ran before it
            other = to & ((w & 0x0C000000) == 0) & ((w & 0x01800000) != 0x01000000)
            other |= to & ((w & 0x0C100000) == 0x04100000)
            todo &= ~(other | ((w & 0x0E000000) == 0x0A000000))
        return out

    def _literal(self, i, w):
        off = (w & 0xFFF).astype(np.int64)
        j = i + 2 + np.where(w & 0x00800000, off, -off) // 4
        good = (j >= 0) & (j < len(self.w))
        return np.where(good, self.w[np.where(good, j, 0)], 0).astype(np.int64)

    def constants(self, wanted):
        """``{value: [instruction index, ...]}`` of the *wanted* values the code names."""
        w, i = self.w, np.arange(len(self.w))
        val = np.full(len(w), -1, np.int64)
        for mask, op in ((0x0FEF0000, 0x03A00000), (0x0FF0F000, 0x03500000)):     # mov, cmp
            hit = (w & mask) == op
            val[hit] = _immediate(w[hit])
        hit = (w & 0x0FF00000) == 0x03000000                                      # movw
        val[hit] = ((w[hit] >> 4) & 0xF000) | (w[hit] & 0xFFF)
        hit = (w & 0x0F7F0000) == 0x051F0000                                      # ldr from the literals
        val[hit] = self._literal(i[hit], w[hit])
        # a number made in two steps (S.A.M.): mov r, #high, then add or sub ..., r, #low a few instructions on
        mov, rd = (w & 0x0FEF0000) == 0x03A00000, (w >> 12) & 15
        for op, sign in ((0x02800000, 1), (0x02400000, -1)):
            at = np.flatnonzero((w & 0x0FF00000) == op)
            low, rn = _immediate(w[at]), (w[at] >> 16) & 15
            todo = np.ones(len(at), bool)
            for k in range(1, 9):
                j = np.maximum(at - k, 0)
                hit = todo & mov[j] & (rd[j] == rn)
                val[at[hit]] = _immediate(w[j[hit]]) + sign * low[hit]
                todo &= ~hit
        out = collections.defaultdict(list)
        for at in np.flatnonzero(np.isin(val, np.fromiter(wanted, np.int64, len(wanted)))):
            out[int(val[at])].append(int(at))
        return out


def _immediate(w):
    w = np.asarray(w, np.uint64)
    turn = ((w >> np.uint64(8)) & np.uint64(15)) * np.uint64(2)
    v = w & np.uint64(255)
    return (((v >> turn) | (v << (np.uint64(32) - turn))) & np.uint64(0xFFFFFFFF)).astype(np.int64)


def spike1_program(elf):
    """The :class:`Program` of a Spike 1 game, from its own symbols."""
    from .spike1_adjustments import _Elf
    e = _Elf(elf)
    main = e.sym("main")
    text = next(s for s in e.sections if s["addr"] and s["addr"] <= main < s["addr"] + s["size"])
    words = np.frombuffer(elf, "<u4", count=text["size"] // 4, offset=text["off"])
    lo, hi = text["addr"], text["addr"] + text["size"]
    return Program(words, lo, [(v - lo) // 4 for v in e.syms.values() if lo <= v < hi],
                   [v for k, v in e.syms.items() if _SLEEPERS.search(k)], [v for k, v in e.syms.items() if _PLAYER.search(k)])


def sam_program(data):
    """The :class:`Program` of a S.A.M. file, which has no symbols: the calls that show and sleep are the ones made from
    many places whose first argument is nearly always a small number."""
    code = bytes(data[:_SAM_CODE])
    words = np.frombuffer(code, "<u4", count=len(code) // 4)
    prog = Program(words, 0, np.flatnonzero((words & 0xFFFF4000) == 0xE92D4000))
    first = prog.argument(prog.calls, 0)
    for to, n in zip(*np.unique(prog.targets, return_counts=True)):
        if n <= 40:
            continue
        arg = first[prog.targets == to]
        small = arg[(arg >= 1) & (arg <= 12)]
        if len(small) > 0.6 * n and len(np.unique(small)) >= 4:
            prog.sleepers.add(int(to))
    return prog


def paces(prog, found):
    """``({last picture: ticks}, usual ticks)`` of the animations *found* (:func:`runs`) in the program *prog*."""
    asleep = np.isin(prog.targets, np.fromiter(prog.sleepers, np.int64, len(prog.sleepers)))
    at, ticks = prog.calls[asleep], prog.argument(prog.calls[asleep], 0)
    good = (ticks >= 2) & (ticks <= _SLOWEST)           # a loop that sleeps 1 may well count them: that says nothing
    at, ticks = at[good], ticks[good]
    ends = {run[-1]: run for run in found}
    said = collections.defaultdict(set)
    plays = prog.calls[np.isin(prog.targets, np.fromiter(prog.players, np.int64, len(prog.players)))]
    for last, t in zip(prog.argument(plays, 1).tolist(), prog.argument(plays, 2).tolist()):
        if last in ends and 1 <= t <= _SLOWEST:
            said[last].add(t)
    big = {last: run for last, run in ends.items() if last > 255}       # a small number is too often something else
    named = prog.constants({n for last, run in big.items() for n in (run[0], last, last + 1)})
    func = lambda i: int(np.searchsorted(prog.starts, i, "right"))      # noqa: E731
    for last, run in big.items():
        # the loop ends on its last picture, or before the one after it: that one starts the next animation too, so it
        # counts only in code that also names this one's first
        homes = {func(i) for i in named.get(run[0], ())}
        for i in named.get(last, []) + [i for i in named.get(last + 1, ()) if func(i) in homes]:
            f = func(i)
            end = prog.starts[f] if f < len(prog.starts) else len(prog.w)
            begin = prog.starts[f - 1] if f else 0
            k = int(np.searchsorted(at, i))
            if k < len(at) and at[k] < min(end, i + _NEAR // 4):
                said[last].add(int(ticks[k]))
            elif k and at[k - 1] >= max(begin, i - _NEAR // 4):
                said[last].add(int(ticks[k - 1]))
    known = {last: int(next(iter(t))) for last, t in said.items() if len(t) == 1}
    some = collections.Counter(t for t in known.values() if t > 1).most_common(1)
    usual = some[0][0] if some and len(known) >= _ENOUGH else USUAL
    return known, usual


# ------------------------------------------------------------------ the project's record
def _write(out_dir, art, glyphs, rels, program):
    found = runs(art, glyphs)
    pace, usual = {}, USUAL
    try:
        pace, usual = paces(program(), found)
    except Exception:                                               # noqa: BLE001 - the pictures are known without it
        log.exception("animation paces")
    doc = {"version": VERSION, "usual": usual,
           "anims": [{"ticks": pace.get(run[-1], 0), "rels": [rels(n) for n in run]} for run in found]}
    path = os.path.join(out_dir, RECORD)
    with open(_lp(path + ".part"), "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    os.replace(_lp(path + ".part"), _lp(path))
    return len(found), len(pace)


def write_spike1(art, elf, out_dir):
    """Keep the animations of a Spike 1 card: ``(animations, how many have a known pace)``."""
    from . import spike1_images
    rels = spike1_images.rel_paths(art)
    glyphs = [num for _n, _h, gl in art.fonts for num, _c in gl]
    return _write(out_dir, art, glyphs, rels.__getitem__, lambda: spike1_program(elf))


def write_sam(data, out_dir):
    """Keep the animations of a S.A.M. file, as :func:`write_spike1`; ``(0, 0)`` for a title with none."""
    from . import sam_anim_assets, sam_images
    try:
        art = sam_anim.read_table(data)
    except sam_anim.SamAnimError:
        return 0, 0
    stills = sam_images.read_art(data)
    moving = sam_anim.animation_numbers(data, art)

    def rel(n):
        if n in moving:
            return "%s/%s" % (sam_anim_assets.FOLDER, sam_anim_assets.png_name(n))
        return sam_images.rel_path(stills, n)
    return _write(out_dir, art, stills.glyph_of, rel, lambda: sam_program(data))


def _source(assets_dir):
    """The card *assets_dir* was extracted from, or "" when it is not there any more."""
    from ...core.extract_source import read_extract_source
    src = (read_extract_source(assets_dir) or {}).get("input_path") or ""
    return src if os.path.isfile(src) else ""


class _Originals(dict):
    """The card's own pictures, each decoded when it is asked for."""

    def __init__(self, data, art):
        super().__init__()
        self._data, self._recs, self._base = data, art.records, sam_anim.bases(art)

    def __missing__(self, n):
        chain = [n]
        while (b := self._base.get(chain[-1])) is not None and b not in self:
            chain.append(b)
        for k in reversed(chain):
            b = self._base.get(k)
            self[k] = sam_anim.decode_record(self._data, self._recs[k], None if b is None else dict.get(self, b))
        return dict.__getitem__(self, n)


def room_for(assets_dir, era, rels, pics, others=None):
    """How many of the pictures *pics* the game has room for as they are, in the places of *rels*: ``{"exact",
    "away", "left"}`` (away: those that go to the card's free page, left: the bytes still free there), or None when the
    source card is not at hand.  *others*: ``{rel: file}`` of the other pictures replaced, which take room as well."""
    src = _source(assets_dir)
    if not src:
        return None
    st = os.stat(src)
    key = (src, st.st_mtime_ns, st.st_size, era)
    card = _CARD.get("card")                    # held here: the window may close while this works
    if card is None or card["key"] != key:
        # parity: dispatch, each era keeps its pictures in its own file
        if era == "sam":
            from . import sam_audio
            data = sam_audio.read_image(src)[0]
            art = sam_anim.read_table(data)
            owned, size = sam_anim.animation_numbers(data, art), 0
        else:
            from .spike1 import read_picture_art
            art, _elf, data, size = read_picture_art(src)
            owned = {r.number for r in art.records}
        card = _CARD["card"] = {"key": key, "art": art, "data": data, "owned": owned, "size": size,
                                "originals": _Originals(data, art), "others": {}}
    from .sam_anim_assets import parse_png_stem
    from .spike1_images import FrontPage
    art = card["art"]
    edits = {}
    for rel, pic in [(r, _picked(card["others"], r, p)) for r, p in (others or {}).items() if r not in rels] + list(zip(rels, pics)):
        n = parse_png_stem(os.path.splitext(os.path.basename(rel))[0])
        if pic is None or n not in card["owned"] or n >= len(art.records):
            continue
        rec = art.records[n]
        if (rec.height, rec.width) == pic.shape:
            edits[n] = pic
    mine = {n for n in (parse_png_stem(os.path.splitext(os.path.basename(r))[0]) for r in rels) if n in edits}
    front = FrontPage(art, card["size"]) if card["size"] else None
    plan = sam_anim.plan_write(card["data"], art, card["originals"], edits, card["owned"],
                               spare=front if front is not None and front.free else None)
    # a plain picture (S.A.M. writes those the other way) always fits
    return {"exact": len(pics) - sum(plan.how.get(n, "exact") != "exact" for n in mine), "away": len(plan.away & mine),
            "left": front.room if front is not None else 0}


def _picked(kept, rel, path):
    """The replacement *path* in shades, *kept* while the window is open; None when it can't be read."""
    from PIL import Image

    from .sam_anim_assets import from_image
    try:
        st = os.stat(path)
        key = (path, st.st_mtime_ns, st.st_size)
        if kept.get(rel, (None,))[0] != key:
            with Image.open(path) as im:
                im.load()
                kept[rel] = (key, from_image(im))
        return kept[rel][1]
    except Exception:                                   # noqa: BLE001 - Write says it of a picture it can't read
        return None


def forget_card():
    """The window is closed: let go of the card's pictures."""
    _CARD.clear()


def _from_card(assets_dir, era):
    """Read the animations of a project extracted before PAD kept them, from the card it came from."""
    src = _source(assets_dir)
    if not src:
        return False
    # parity: dispatch, each era keeps its pictures in its own file
    if era == "sam":
        from . import sam_audio
        return bool(write_sam(sam_audio.read_image(src)[0], assets_dir)[0])
    from .spike1 import read_picture_art
    art, elf, _data, _size = read_picture_art(src)
    return bool(write_spike1(art, elf, assets_dir)[0])


def _stamp(assets_dir):
    try:
        st = os.stat(_lp(os.path.join(assets_dir, RECORD)))
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


def _load(assets_dir, era):
    """``(frames, {animation name: known ticks or 0}, usual ticks)`` of a project, cached per record."""
    key = (os.path.normcase(os.path.abspath(assets_dir)), era)
    stamp = _stamp(assets_dir)
    got = _CACHE.get(key)
    if got and got[0] == stamp:
        return got[1]
    out = ({}, {}, USUAL)
    try:
        if stamp is None and any(os.path.isdir(_lp(os.path.join(assets_dir, d))) for d in ("animations", "images")):
            _from_card(assets_dir, era)
            stamp = _stamp(assets_dir)
        if stamp is not None:
            with open(_lp(os.path.join(assets_dir, RECORD)), encoding="utf-8") as f:
                out = _read(json.load(f))
    except Exception as exc:                                        # noqa: BLE001 - a card with no picture table, say
        log.warning("animations of %s: %s", assets_dir, exc)
    _CACHE[key] = (stamp, out)
    return out


def _read(doc):
    if doc.get("version") != VERSION:
        return {}, {}, USUAL
    usual = int(doc["usual"])
    known, anims = {}, []
    for a in doc["anims"]:
        rels = [str(r) for r in a["rels"]]
        name = "%d to %d" % tuple(int(re.search(r"img(\d+)", os.path.basename(r)).group(1)) for r in (rels[0], rels[-1]))
        known[name] = int(a["ticks"])
        anims.append(Anim(name, name, float(TICK_HZ), True, [(r, known[name] or usual) for r in rels]))
    # a pace PAD only takes for likely is not stated as the time a picture is on screen
    frames = {rel: fr if known[fr.name] else fr._replace(shown=0) for rel, fr in frames_from(anims).items()}
    return frames, known, usual


def frames_of(assets_dir, era):
    """``{rel: flipbooks.Frame}`` over every dot-matrix animation of the project."""
    return _load(assets_dir, era)[0] if assets_dir else {}


def pace_of(assets_dir, era, name):
    """``(pictures a second, known)`` of the animation called *name*."""
    _frames, known, usual = _load(assets_dir, era)
    ticks = known.get(name, 0)
    return TICK_HZ / (ticks or usual), bool(ticks)
