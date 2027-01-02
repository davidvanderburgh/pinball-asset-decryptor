"""The dot-matrix pictures of a WPC game ROM: read them all, and put changed ones back (PAD-2782).

Plain bytes in and out, no files and no GUI, so the Chicago Gaming remakes (the same ROMs) use it too.

Where the pictures are
----------------------
* **Full screens.**  The graphics table (:mod:`.wpc_decode` finds it) has a 3-byte pointer for each *plane*: one bit a
  dot, 128 x 32.  Two planes one after the other are the two halves of a picture in four shades, the bright
  one (two thirds) and the dark one (one third): mostly in that order, see :mod:`.wpc_shades`.  A few stand alone, in
  two shades.
* **Animation frames.**  The animation table leads to sub-tables of plain bitmaps of any size up to the screen's, with
  one plane, both, or the two halves as two entries one after the other.

How a plane is stored
---------------------
The first byte says how it is packed (``VALID_ENCODINGS``); a byte above 0x0B is not a picture, so two such entries in
a row are the end of the table.  0 is raw, 1 and 2 are run lengths (down the columns, along the rows), 4 and 5 the
same through a bit code.  6 to B are drawn OVER the picture two entries back (the same half of the previous frame):
their bytes are literal, left as they are ("skip"), or flipped ("xor").  :attr:`Plane.shown` is what is on the display
once it is drawn.  The first games (Terminator 2, part of Party Zone) have planes with no such byte: run lengths down
the columns from the first byte on (:data:`BARE`).  3 is Black Rose's alone, a code for each run of dots.  Tales of the
Arabian Nights scrambles the first byte (:func:`_scramble`); everything here works on a plain copy of its ROM.

Writing
-------
:func:`write` packs each changed plane every way this ROM itself uses (its code may not have the others), puts it in
its own place when it fits and into free space when it does not: the 0xFF tail of a 16 KB page, or the place of another
plane that moved.  The pointers carry a page, so a plane can go to any.  A frame drawn over a changed one keeps its own
look: what it took over from the picture below becomes part of it.  Animation frames are plain bitmaps, so they always
fit.
"""

import collections
import functools
import itertools
import re
import zlib

import numpy as np

from . import wpc_decode as _wd
from .wpc_shades import DARK_FIRST

WIDTH, HEIGHT = 128, 32
PLANE = 512
#: a plane with no packing byte: run lengths down the columns
BARE = 0x10
LITERAL, SKIP, XOR = 0, 1, 2
#: the most entries the table can have before this stops looking
_MOST = 4000
#: bytes of a page's 0xFF tail left alone: a 0xFF there may still belong to what comes before
_MARGIN = 16
_PAGE = _wd.PAGE_LENGTH

_COLS = np.array([r * 16 + c for c in range(16) for r in range(32)])
_ROWS = np.arange(PLANE)
#: pictures a second: each animation has its own pace in the game's code; 20 timed in PinMAME went from 3 to 17, half
#: of them faster than 11
PACE = 10.0


class ArtError(Exception):
    pass


#: one plane of the graphics table.  *index*: its entry; *at*, *size*: its bytes in the ROM; *packing*: 0 to 0x0B or
#: BARE; *bits*: 512 bytes; *kind*: LITERAL / SKIP / XOR of each (None when all are literal); *shown*: 512 bytes, with
#: what it is drawn over; *sound*: nothing else in the ROM has any of its bytes
Plane = collections.namedtuple("Plane", "index at size packing bits kind shown sound")
#: one animation frame's bitmap.  *at*: its bytes; *stride*: bytes a row
Bitmap = collections.namedtuple("Bitmap", "at width height stride")
#: one picture the user sees.  *name*: ``pic0012-0013`` or ``anim003/frame000-001``; *planes*: entries of the graphics
#: table or Bitmaps, in ROM order; *also*: other entries that show the same picture; *shades*: 2 or 4
Picture = collections.namedtuple("Picture", "name width height planes also")


def shades(pic):
    return 2 ** len(pic.planes)


# -- reading ----------------------------------------------------------------

class _Reach(bytes):
    """ROM bytes that remember the highest one read: where a packed plane ends."""
    top = -1

    def __getitem__(self, i):
        last = (i.stop or 0) - 1 if isinstance(i, slice) else i
        if last > self.top:
            self.top = last
        return bytes.__getitem__(self, i)


def _order(packing):
    """Where the n-th byte of a plane packed this way goes."""
    return _COLS if packing in (1, 4, 6, 8, 10, BARE) else _ROWS


def _bare(raw, at):
    """``(512 bytes, end)`` of a plane with no packing byte, or None."""
    end, mark, out = len(raw), raw[at], bytearray()
    at += 1
    while len(out) < PLANE:
        if at >= end:
            return None
        if raw[at] == mark:
            if at + 2 >= end:
                return None
            out += bytes([raw[at + 2]]) * max(1, raw[at + 1])
            at += 3
        else:
            out.append(raw[at])
            at += 1
    bits = bytearray(PLANE)
    for n, where in enumerate(_COLS):
        bits[where] = out[n]
    return bytes(bits), at


def _packed(rom, at):
    """``(packing, bits, kind, size)`` of the plane at *at*, or None."""
    rom.data.top = -1
    if bytes.__getitem__(rom.data, at) > 0x0B:
        return None
    p = _wd.decode_full_frame_image(rom, at, _wd.DmdPlane(address=at))
    if p.status != _wd.PLANE_VALID or rom.data.top >= rom.size - 1:
        return None
    return _as_layer(p) + (rom.data.top + 1 - at,)


def _as_layer(p):
    """``(packing, bits, kind)`` of a decoded plane."""
    if p.skipped:
        return p.encoding, p.data, bytes(SKIP if s else LITERAL for s in p.skipped)
    if p.xor_flags:
        return (p.encoding, bytes(x if f else d for d, x, f in zip(p.data, p.xor_bits, p.xor_flags)),
                bytes(XOR if f else LITERAL for f in p.xor_flags))
    return p.encoding, p.data, None


def _over(bits, kind, under):
    """What the display shows once the layer is drawn over *under*."""
    if kind is None:
        return bits
    b, k, u = (np.frombuffer(x, np.uint8) for x in (bits, kind, under))
    return np.where(k == LITERAL, b, np.where(k == SKIP, u, u ^ b)).astype(np.uint8).tobytes()


def _table(rom, table):
    """``[where each entry leads, or None]`` of the graphics table."""
    out, bad, end = [], 0, rom.size - 3
    while len(out) < _MOST and table + 3 * len(out) <= end:
        at = _wd.resolve_table_ptr(rom, table + 3 * len(out))
        if at is not None and rom.data[at] > 0x0B:
            at = None
        bad = 0 if at is not None else bad + 1
        out.append(at)
        if bad > 1:
            break
        if at is not None and at > table:       # the pictures start where the table ends
            end = min(end, at - 3)
    while out and out[-1] is None:
        out.pop()
    return out


def _bare_table(rom, table):
    """As :func:`_table` for a game with planes that have no packing byte: any first byte will do."""
    out, end = [], rom.size - 3
    while len(out) < _MOST and table + 3 * len(out) <= end:
        at = _wd.resolve_table_ptr(rom, table + 3 * len(out))
        if at is None or bytes.__getitem__(rom.data, at) == 0xFF:
            break
        out.append(at)
        if at > table:
            end = min(end, at - 3)
    return out


def _read_planes(rom, table):
    """``{entry: (at, size, packing, bits, kind)}``."""
    raw = bytes(rom.data)
    found, got = _table(rom, table), {}

    def nexts(entries):
        spots = sorted(set(a for a in entries if a is not None))
        return dict(zip(spots, spots[1:] + [(a // _PAGE + 1) * _PAGE for a in spots[-1:]]))
    after = nexts(found)
    for at in after:
        one = _packed(rom, at)
        if one:
            got[at] = one
    exact = sum(1 for at in got if at + got[at][3] == after[at])
    if len(found) < 2 or exact < 0.6 * len(after):
        # the first games: a plane is known by where it ends, which is where the next one starts
        bare = _bare_table(rom, table)
        after2, got2, unsure = nexts(bare), {}, []
        for at in after2:
            one, plain = _packed(rom, at), _bare(raw, at)
            if plain and plain[1] == after2[at]:
                got2[at] = (BARE, plain[0], None, plain[1] - at)
            elif one and at + one[3] == after2[at]:
                got2[at] = one
            else:
                unsure.append((at, one, plain))
        if len(after2) < 12 or len(got2) < 0.5 * len(after2):
            return {}
        # The last one of a page, or one before a place PAD emptied.  The emptied plane is still there, so the right
        # way ends where that begins; failing that, read the wrong way a plane is noise
        def leads(at, to):
            one, plain = at < to and _packed(rom, at), at < to and _bare(raw, at)
            return bool(one and at + one[3] == to or plain and plain[1] == to)
        typed = any(one[0] != BARE for one in got2.values())
        for at, one, plain in unsure:
            ways = [(BARE, plain[0], None, plain[1] - at)] if plain else []
            if one and (typed or not plain):
                ways.append(one)
            ways = [w for w in ways if at + w[3] <= after2[at]]
            if ways:
                got2[at] = min(ways, key=lambda w: (not leads(at + w[3], after2[at]), int(_edges(w[1]).sum())))
        found, got = bare, got2
    return {i: (at,) + _sized(got[at]) for i, at in enumerate(found) if at in got}


def _sized(one):
    packing, bits, kind, size = one
    return size, packing, bits, kind


class Art:
    """Every picture of one ROM.  *planes*: ``{entry: Plane}``; *pictures*: ``{name: Picture}`` in ROM order; *runs*:
    ``[(name, [picture name, ...])]`` the animations; *packings*: how this ROM packs its planes."""

    def __init__(self, raw, rom, table, planes, pictures, runs, used):
        self.raw, self.rom, self.table = raw, rom, table
        self.planes, self.pictures, self.runs, self.used = planes, pictures, runs, used
        self.packings = {p.packing for p in planes.values()}
        self.scramble = None

        #: names of the pictures whose first plane is the dark half
        self.dark_first = {
            name for name, p in pictures.items() if len(p.planes) == 2 and not isinstance(p.planes[0], Bitmap)
            and zlib.crc32(planes[p.planes[0]].shown + planes[p.planes[1]].shown) in DARK_FIRST}
        # one routine draws a whole animation, and a frame of it with hardly a middle shade could not be told by watching
        for _name, names in runs:
            dark = [n for n in names if n in self.dark_first]
            if len(dark) * 4 >= len(names) * 3:
                self.dark_first.update(n for n in names if len(pictures[n].planes) == 2)

    def order(self, pic):
        """The bit of the shade that each of the picture's planes holds."""
        return (0,) if len(pic.planes) == 1 else (0, 1) if pic.name in self.dark_first else (1, 0)

    def pixels(self, pic):
        """The picture as ``uint8 [height, width]``, shades 0 to ``shades(pic) - 1``."""
        out = np.zeros((pic.height, pic.width), np.uint8)
        for n, plane in zip(self.order(pic), pic.planes):
            if isinstance(plane, Bitmap):
                bits = np.frombuffer(self.raw, np.uint8, plane.stride * plane.height, plane.at)
                bits = bits.reshape(plane.height, plane.stride)
            else:
                bits = np.frombuffer(self.planes[plane].shown, np.uint8).reshape(HEIGHT, WIDTH // 8)
            out += np.unpackbits(bits, axis=1, bitorder="little")[:, :pic.width] << n
        return out


def _search(rom):
    """``(table, planes)`` of a game whose picture table is not where the others tell of it (Gilligan's Island): a long
    row of pointers in the fixed 32 KB that lead to planes.  ``(None, {})`` if there is none."""
    raw, last = bytes(rom.data), rom.base_page_index + len(rom.data) // _PAGE - 2
    at = len(raw) - 2 * _PAGE
    while at < len(raw) - 150:
        end = at
        while end + 3 <= len(raw) and 0x40 <= raw[end] < 0x80 and rom.base_page_index <= raw[end + 2] < last:
            end += 3
        if end - at >= 150:
            stored = _read_planes(rom, at)
            if stored:
                return at, stored
        at = max(end, at + 1)
    return None, {}


def _scramble(raw):
    """``(key, distance)`` of a game that stores a plane's first byte as ``(packing + the byte that far on) ^ key``, or
    None.  Both are in the code that draws a plane: ``ldb ,x+ / eorb #key / subb n,x / cmpb #12``."""
    got = re.search(rb"\xe6\x80\xc8(.)\xe0([\x00-\x0f])\xc1\x0c", raw[-2 * _PAGE:], re.S)
    return got and (got.group(1)[0], got.group(2)[0] + 1)


def _unscrambled(raw, rom, table, scramble):
    """*raw* with the first byte of each plane as the other games have it."""
    (key, far), plain = scramble, bytearray(raw)
    for n in range(_MOST):
        at = _wd.resolve_table_ptr(rom, table + 3 * n)
        packing = None if at is None or at + far >= len(raw) else ((raw[at] ^ key) - raw[at + far]) & 0xFF
        if packing is None or packing > 0x0B:
            break
        plain[at] = packing
    return bytes(plain)


def _scrambled(raw, starts, scramble):
    """The way back, for planes at *starts*.  From the last one on: a short plane's byte further on can be the first of
    the next."""
    (key, far), out = scramble, bytearray(raw)
    for at in sorted(starts, reverse=True):
        out[at] = ((out[at] + out[at + far]) & 0xFF) ^ key
    return bytes(out)


def plain_rom(raw):
    """*raw* with its planes as the other games have them; *raw* itself for every game but Tales of the Arabian Nights."""
    scramble = _scramble(raw)
    if not scramble:
        return raw
    rom = _wd.WpcRom(raw)
    at = _wd.find_table_addresses(rom).graphics_ptr_rom
    table = None if at is None else _wd.resolve_table_ptr(rom, at)
    return raw if table is None else _unscrambled(raw, rom, table, scramble)


def read_art(raw):
    """The :class:`Art` of the game ROM *raw*.  :class:`ArtError` says why there is none."""
    return _read_art(bytes(raw))


@functools.lru_cache(maxsize=4)
def _read_art(raw):
    try:
        rom = _wd.WpcRom(raw)
    except ValueError as e:
        raise ArtError(str(e))
    tables = _wd.find_table_addresses(rom)
    if tables.graphics_ptr_rom is None:
        raise ArtError("The picture table was not found in this ROM.")
    table = _wd.resolve_table_ptr(rom, tables.graphics_ptr_rom)
    scramble = _scramble(raw) if table is not None else None
    if scramble:
        raw = _unscrambled(raw, rom, table, scramble)
    rom.data = _Reach(raw)
    stored = _read_planes(rom, table) if table is not None else {}
    if not stored:
        table, stored = _search(rom)
    rom.data = raw
    spans = {(at, at + size) for at, size, _p, _b, _k in stored.values()}
    boxes = _animations(rom, tables)
    spans |= {(b.at, b.at + b.stride * b.height) for _n, b in _each_bitmap(boxes)}
    if stored:
        spans.add((table, table + 3 * (max(stored) + 1)))
    clean = _apart(spans)
    planes = {}
    for i, (at, size, packing, bits, kind) in sorted(stored.items()):
        under = planes[i - 2].shown if i - 2 in planes else bytes(PLANE)
        planes[i] = Plane(i, at, size, packing, bits, kind, _over(bits, kind, under), (at, at + size) in clean)
    pictures = collections.OrderedDict((p.name, p) for p in _screens(planes))
    runs = _runs(planes, pictures)
    for name, frames in boxes:
        run = []
        for f in frames:
            if all((b.at, b.at + b.stride * b.height) in clean for b in f.planes):
                pictures[f.name] = f
                run.append(f.name)
        # a clip goes into pictures of one size and one number of shades
        parts = [list(g) for _k, g in itertools.groupby(
            run, key=lambda n: (pictures[n].width, pictures[n].height, len(pictures[n].planes)))]
        parts = [p for p in parts if len(p) > 1]
        runs += [(name if len(parts) == 1 else "%s (%d)" % (name, n), p) for n, p in enumerate(parts, 1)]
    if not pictures:
        raise ArtError("This game keeps its pictures in a way PAD can't read.")
    art = Art(raw, rom, table, planes, pictures, runs, sorted(spans))
    art.scramble = scramble
    return art


def reread(art, raw):
    """*art* again from the ROM *raw* that :func:`write` made of it: the same entries, by their new pointers."""
    rom = _wd.WpcRom(raw)
    rom.base_page_index = art.rom.base_page_index
    if art.scramble:
        raw = _unscrambled(raw, rom, art.table, art.scramble)
    planes, seen = {}, {}
    rom.data = _Reach(raw)
    for n, was in art.planes.items():
        at = _wd.resolve_table_ptr(rom, art.table + 3 * n)
        if at is None:
            raise ArtError("A picture's pointer leads nowhere in the new game ROM.")
        bare = was.packing == BARE
        if (at, bare) not in seen:
            plain = _bare(raw, at) if bare else None
            seen[at, bare] = (BARE, plain[0], None, plain[1] - at) if plain else None if bare else _packed(rom, at)
        if seen[at, bare] is None:
            raise ArtError("A picture can't be read in the new game ROM.")
        packing, bits, kind, size = seen[at, bare]
        under = planes[n - 2].shown if n - 2 in planes else bytes(PLANE)
        planes[n] = Plane(n, at, size, packing, bits, kind, _over(bits, kind, under), True)
    rom.data = raw
    new = Art(raw, rom, art.table, planes, art.pictures, art.runs, art.used)
    new.dark_first, new.scramble = art.dark_first, art.scramble
    return new


def _apart(spans):
    """Those of *spans* (``(start, end)``) that share no byte with another."""
    out, order, top = set(), sorted(spans), -1
    for n, (a, b) in enumerate(order):
        if a >= top and (n + 1 == len(order) or b <= order[n + 1][0]):
            out.add((a, b))
        top = max(top, b)
    return out


# -- planes into pictures ---------------------------------------------------

def _edges(bits):
    dots = np.unpackbits(np.frombuffer(bits, np.uint8).reshape(HEIGHT, 16), axis=1, bitorder="little")
    return np.concatenate([(dots[:, 1:] != dots[:, :-1]).ravel(), (dots[1:] != dots[:-1]).ravel()])


def _agree(a, b):
    """How well two planes go together as the halves of one picture, 0 to 1: the share of outlines in both.  None when
    one of them is empty, which says nothing."""
    ea, eb = _edges(a), _edges(b)
    least = min(int(ea.sum()), int(eb.sum()))
    return None if least < 8 else float((ea & eb).sum()) / least


def _screens(planes):
    """The full screens: pairs of planes, and the planes that go with neither neighbour."""
    good = [i for i in sorted(planes) if planes[i].sound]
    have = set(good)
    # the best way to cut the table into pairs and singles, from its end
    best, take = {}, {}
    score = functools.lru_cache(None)(lambda i: _pair_value(planes[i], planes[i + 1]))
    for i in reversed(good):
        best[i], take[i] = best.get(i + 1, 0.0), 1
        if i + 1 in have and planes[i].packing != BARE and planes[i + 1].packing != BARE:
            two = score(i) + best.get(i + 2, 0.0)
            if two > best[i]:
                best[i], take[i] = two, 2
    out, same, i = [], {}, 0
    while i <= (good[-1] if good else -1):
        if i not in have:
            i += 1
            continue
        mine = tuple(range(i, i + take[i]))
        key = tuple((planes[n].at, planes[n].shown) for n in mine)
        if key in same:
            out[same[key]].also.append(mine)
        elif any(any(planes[n].shown) for n in mine):
            same[key] = len(out)
            out.append(Picture("pic" + "-".join("%04d" % n for n in mine), WIDTH, HEIGHT, mine, []))
        i += take[i]
    return out


def _pair_value(a, b):
    """What it is worth to take *a* and *b* as one picture (below 0: they are not)."""
    fit = _agree(a.shown, b.shown)
    even = 0.1 if a.index % 2 == 0 else -0.1
    return (0.05 if fit is None else fit - 0.35) + even


def _runs(planes, pictures):
    """The full screens that follow each other as an animation: four or more in a row, each much like the last."""
    from .wpc_extract import SCENE_SEQ_MAX_DIFF_RATIO, SCENE_SEQ_MIN_FRAMES, SCENE_SEQ_MIN_LIT
    out, run, before = [], [], None

    def close():
        if len(run) >= SCENE_SEQ_MIN_FRAMES:
            out.append(("screen%04d" % pictures[run[0]].planes[0], list(run)))
        run.clear()
    for pic in pictures.values():
        lit = functools.reduce(lambda a, b: a | b,
                               (np.frombuffer(planes[n].shown, np.uint8) for n in pic.planes))
        lit = np.unpackbits(lit)
        if int(lit.sum()) < SCENE_SEQ_MIN_LIT:
            close()
            before = None
            continue
        if before is None or pic.planes[0] != before[1] + 1 or len(pic.planes) != before[2] or (
                int((lit != before[0]).sum()) > lit.size * SCENE_SEQ_MAX_DIFF_RATIO):
            close()
        run.append(pic.name)
        before = (lit, pic.planes[-1], len(pic.planes))
    close()
    return out


def _animations(rom, tables):
    """``[(name, [Picture, ...])]`` of the animation table, and of the font table, where some games keep more of them:
    those are numbered from 500 on."""
    subs, known = [], set()
    for first, pointer in ((0, tables.animation_ptr_rom), (500, tables.font_ptr_rom)):
        master = None if pointer is None else _wd.resolve_table_ptr(rom, pointer)
        for sub in _wd.enumerate_sub_tables(rom, master, max_tables=300) if master is not None else ():
            if not sub.table_height and sub.rom_offset not in known:    # one with a height is a font
                known.add(sub.rom_offset)
                subs.append((first + sub.sub_table_idx, sub))
    out, seen = [], set()
    for number, sub in subs:
        boxes = []
        for i in sub.frame_indices:
            f = _wd.decode_vsi_frame(rom, sub, i)
            at = _wd._resolve_vsi_image_addr(rom, sub, i) if f.valid else None
            # parity: 0xFE keeps its second half behind a pointer, and nothing shows how the game joins the two
            boxes.append((i, f, at) if f.valid and rom.data[at] in (0x00, 0xFD, 0xFF) else None)
        name, frames, n = "anim%03d" % number, [], 0
        while n < len(boxes):
            if boxes[n] is None:
                n += 1
                continue
            i, f, at = boxes[n]
            stride = (f.width + 7) // 8
            one = Bitmap(at + 5, f.width, f.height, stride)
            planes, label = (one,), "%03d" % i
            if f.data_high is not None:
                planes = (one, one._replace(at=one.at + stride * f.height))
            elif n + 1 < len(boxes) and boxes[n + 1] is not None:
                j, g, at2 = boxes[n + 1]
                if g.data_high is None and at2 != at and (f.width, f.height, f.h_off, f.v_off) == (
                        g.width, g.height, g.h_off, g.v_off):
                    planes, label, n = (one, one._replace(at=at2 + 5)), "%03d-%03d" % (i, j), n + 1
            n += 1
            # a bitmap two frames share belongs to the first
            if f.width <= WIDTH and f.height <= HEIGHT and not seen & {p.at for p in planes}:
                seen |= {p.at for p in planes}
                frames.append(Picture("%s/frame%s" % (name, label), f.width, f.height, planes, []))
        if frames:
            out.append((name, frames))
    return out


def _each_bitmap(boxes):
    return [(f.name, p) for _name, frames in boxes for f in frames for p in f.planes]


# -- packing ----------------------------------------------------------------

def _pieces(data):
    """``[(value, count up to 255)]`` of the runs in *data*."""
    out, i = [], 0
    data = bytes(data)
    while i < len(data):
        j = i + 1
        while j < len(data) and data[j] == data[i] and j - i < 255:
            j += 1
        out.append((data[i], j - i))
        i = j
    return out


def _free_mark(values, least=1):
    """A byte from *least* up that is none of *values*, or None."""
    used = set(values)
    return next((b for b in range(least, 256) if b not in used), 0 if 0 not in used and least == 1 else None)


def _pack_runs(data, least=1):
    """Packings 1 and 2 (and a BARE plane, whose mark must not look like a packing byte): the mark, then bytes and
    ``mark, count, value`` runs."""
    mark = _free_mark(data, least)
    if mark is None:
        return None
    out = bytearray([mark])
    for value, n in _pieces(data):
        out += bytes([mark, n, value]) if n > 3 else bytes([value]) * n
    return bytes(out)


class _Bits:
    """The bit code of packings 4, 5, A and B: eight chosen bytes cost 2 to 8 bits, any other 9."""

    def __init__(self, chosen):
        self.chosen = list(chosen)[:8]
        self.code = {b: ("1" * min(n + 1, 8) + ("0" if n < 7 else "")) for n, b in reversed(list(
            enumerate(self.chosen)))}
        self.out = []

    def cost(self, b):
        return len(self.code[b]) if b in self.code else 9

    def put(self, b):
        self.out.append(self.code.get(b) or "0" + format(b, "08b"))

    def done(self):
        text = "".join(self.out)
        text += "0" * (-len(text) % 8)
        head = bytes(self.chosen + [0] * (8 - len(self.chosen)))
        return head + int(text, 2).to_bytes(len(text) // 8, "big") if text else head


def _chosen_by(tokens_of):
    """Pack ``tokens_of(cost)`` (the bytes to send, given what each costs) with the best eight bytes for it."""
    cost, best = (lambda b: 9), None
    for _turn in range(6):
        sent = tokens_of(cost)
        code = _Bits([b for b, _n in collections.Counter(sent).most_common(8)])
        sent = tokens_of(code.cost)
        for b in sent:
            code.put(b)
        got = code.done()
        if best is not None and len(got) >= len(best):
            break
        best, cost = got, code.cost
    return best


def _pack_code(data):
    """Packings 4 and 5: as 1 and 2, through the bit code."""
    mark = _free_mark(data)
    if mark is None:
        return None
    runs = _pieces(data)

    def tokens(cost):
        out = []
        for value, n in runs:
            if cost(mark) + cost(n) + cost(value) < n * cost(value):
                out += [mark, n, value]
            else:
                out += [value] * n
        return out
    return bytes([mark]) + _chosen_by(tokens)


def _stretches(kind):
    """``[(is it skipped, start, end)]`` in turn."""
    out, i = [], 0
    while i < len(kind):
        j = i
        while j < len(kind) and kind[j] == kind[i]:
            j += 1
        out.append((kind[i] == SKIP, i, j))
        i = j
    return out


def _skip_tokens(data, kind):
    """What packings 8 to B send: how it starts, then ``count, bytes`` and ``count`` to skip, in turn.  A count is one byte; a longer
    stretch has a 0 of the other sort in the middle, as in the games' own pictures."""
    parts = []
    for skip, a, b in _stretches(kind):
        while b - a > 255:
            parts += [(skip, a, a + 255), (not skip, a, a)]
            a += 255
        parts.append((skip, a, b))
    out = [0 if parts[0][0] else 1]             # a flag first, not a count: 0 when it starts with a skip
    for skip, a, b in parts:
        out.append(b - a)
        if not skip:
            out += data[a:b]
    return out


def _pack_xor(data, kind):
    """Packings 6 and 7: literal bytes, and ``mark, count, bits to flip`` runs.  To skip is to flip nothing."""
    mark = _free_mark(d for d, k in zip(data, kind) if k == LITERAL)
    if mark is None:
        return None
    out, i = bytearray([mark]), 0
    flips = [None if k == LITERAL else 0 if k == SKIP else d for d, k in zip(data, kind)]
    while i < len(data):
        if flips[i] is None:
            out.append(data[i])
            i += 1
            continue
        j = i
        while j < len(data) and flips[j] == flips[i] and j - i < 255:
            j += 1
        out += bytes([mark, j - i, flips[i]])
        i = j
    return bytes(out)


def _pack_dots(bits):
    """Packing 3, see :func:`.wpc_decode._decode_03`."""
    dots = np.concatenate([[0], np.unpackbits(np.frombuffer(bits, np.uint8), bitorder="little")])
    ends = np.flatnonzero(np.diff(dots)) + 1
    code = ""
    for run in np.diff(np.concatenate([[0], ends, [len(dots)]])).tolist():
        more = (run - 1) // 15
        code += _wd.RUN_MORE * more + _wd.RUN_CODES[run - 15 * more]
    code += _wd.RUN_END
    code += "0" * (-len(code) % 8)
    return int(code, 2).to_bytes(len(code) // 8, "big")


def pack(bits, kind, packing):
    """The plane *bits* / *kind* packed as *packing*, or None when it can't be."""
    order = _order(packing)
    data = np.frombuffer(bits, np.uint8)[order].tobytes()
    if kind is None:
        body = {0: lambda: bits, 1: lambda: _pack_runs(data), 2: lambda: _pack_runs(data),
                BARE: lambda: _pack_runs(data, 0x0C), 3: lambda: _pack_dots(bits), 4: lambda: _pack_code(data),
                5: lambda: _pack_code(data)}.get(packing, lambda: None)()
    else:
        kinds = np.frombuffer(kind, np.uint8)[order].tobytes()
        if packing in (6, 7):
            body = _pack_xor(data, kinds)
        elif packing in (8, 9) and XOR not in kinds:
            body = bytes(_skip_tokens(data, kinds))
        elif packing in (10, 11) and XOR not in kinds:
            body = _chosen_by(lambda _cost: _skip_tokens(data, kinds))
        else:
            body = None
    if body is None:
        return None
    return body if packing == BARE else bytes([packing]) + body


def unpack(data):
    """``(bits, kind, size)`` of the packed plane *data* (one with a packing byte)."""
    rom = _wd.WpcRom(bytes(data) + bytes(0x40000 - len(data)))
    rom.data = _Reach(rom.data)
    one = _packed(rom, 0)
    return one and one[1:]


@functools.lru_cache(maxsize=20000)
def _smallest(bits, kind, packings):
    """The plane packed the smallest way of *packings*, read back to be sure of it, or None."""
    best = None
    for packing in packings:
        got = pack(bits, kind, packing)
        if got is not None and (best is None or len(got) < len(best[1])):
            best = packing, got
    if best is None:
        return None
    packing, got = best
    if packing == BARE:
        back = _bare(got, 0)
        right = back == (bits, len(got))
    else:
        back = unpack(got)
        under = bytes(range(256)) * 2           # what both are drawn over, for the comparison
        right = back[2] == len(got) and _over(back[0], back[1], under) == _over(bits, kind, under)
    if not right:
        raise ArtError("A picture did not read back right once packed.")
    return got


# -- writing ----------------------------------------------------------------

#: what :func:`write` did.  *raw*: the new ROM; *written*: picture names; *moved*: those that went to free space;
#: *over*: ``{name: bytes it was short of}`` of the ones left out; *carried*: names of unchanged pictures in which a
#: change shows too; *left*: free bytes after it
Written = collections.namedtuple("Written", "raw written moved over carried left")


def halves(px, order):
    """The planes (packed rows) of a picture in shades 0 to 3 (0 to 1 for one plane).  *order*: :meth:`Art.order`."""
    return [np.packbits((px >> n) & 1, axis=1, bitorder="little") for n in order]


def write(art, edits):
    """:class:`Written` for *edits* ``{picture name: uint8 [height, width] of shades}``.  The checksum is left to
    :func:`.wpc_words.balance`."""
    raw = bytearray(art.raw)
    want, whose, written = {}, {}, []
    for name, px in edits.items():
        pic = art.pictures[name]
        if np.array_equal(px, art.pixels(pic)):
            continue
        written.append(name)
        bits = halves(px, art.order(pic))
        if isinstance(pic.planes[0], Bitmap):
            for plane, new in zip(pic.planes, bits):
                _into(raw, plane, new)
            continue
        for planes in [pic.planes] + pic.also:
            for n, new in zip(planes, bits):
                want[n], whose[n] = new.tobytes(), name
    over, carry = {}, set()
    while True:
        place = _place(art, {n: w for n, w in want.items() if whose[n] not in over}, carry)
        if not place.missed:
            break
        # A frame drawn over a changed one that no longer fits shows the change too; only then does a changed
        # picture go, the one that needs most first, so that the most of them fit.
        follow = {n for group, _need in place.missed for n in group if n not in want or whose[n] in over}
        if follow - carry:
            carry |= follow
            continue
        group, need = max(place.missed, key=lambda m: m[1])
        for name in {whose[n] for n in group if n in want}:
            over[name] = need
    for at, data in place.bytes.items():
        raw[at:at + len(data)] = data
    for n, at in place.pointers.items():
        entry = art.table + 3 * n
        raw[entry:entry + 3] = _pointer(art.rom, at)
    moved = {whose[n] for n in place.pointers if n in whose and whose[n] not in over}
    names = {n: p.name for p in art.pictures.values() for planes in [p.planes] + p.also for n in planes
             if not isinstance(n, Bitmap)}
    carried = sorted({names[n] for n in place.carried if n in names})
    done = [n for n in written if n not in over]
    if art.scramble:
        raw = _scrambled(raw, {place.pointers.get(n, p.at) for n, p in art.planes.items()}, art.scramble)
    return Written(bytes(raw), done, sorted(moved), over, carried, place.left)


def _into(raw, plane, rows):
    """Animation frame bits *rows* into the ROM.  The dots past the frame's width keep what they had."""
    spare = plane.stride * 8 - plane.width
    keep = (0xFF << (8 - spare)) & 0xFF if spare else 0
    for y in range(plane.height):
        a = plane.at + y * plane.stride
        row = bytearray(rows[y].tobytes())
        row[-1] = (row[-1] & ~keep & 0xFF) | (raw[a + plane.stride - 1] & keep)
        raw[a:a + plane.stride] = row


def _pointer(rom, at):
    page = at // _PAGE
    if page >= rom.total_pages - 2:
        addr = _wd.BASE_CODE_ADDR_NONPAGED + at - (rom.total_pages - 2) * _PAGE
        return bytes([addr >> 8, addr & 0xFF, _wd.NONPAGED_BANK_INDICATOR])
    addr = _wd.BASE_CODE_ADDR_PAGED + at % _PAGE
    return bytes([addr >> 8, addr & 0xFF, rom.base_page_index + page])


_Placed = collections.namedtuple("_Placed", "bytes pointers missed carried left")


def _layers(art, want, carry):
    """``({entry: (bits, kind)} of the planes that change, entries whose look changes without being asked to)``."""
    shown, out, carried = {}, {}, set()
    empty = bytes(PLANE)
    for n, p in art.planes.items():
        below = art.planes.get(n - 2)
        was, now = (below.shown if below else empty), shown.get(n - 2, below.shown if below else empty)
        if n not in want and (p.kind is None or was == now):
            continue
        goal = want.get(n, p.shown)
        if p.kind is None:
            if goal != p.shown:
                out[n], shown[n] = (goal, None), goal
            continue
        kept = _over(p.bits, p.kind, now)
        if n in carry and n not in want:
            shown[n] = kept
            carried.add(n)
            continue
        if kept != goal:
            bits, kind = bytearray(p.bits), bytearray(p.kind)
            for i, (a, b) in enumerate(zip(kept, goal)):
                if a != b:
                    bits[i], kind[i] = b, LITERAL
            out[n] = bytes(bits), bytes(kind)
        shown[n] = goal
    return out, carried


def _place(art, want, carry):
    """Where the planes go so that the entries of *want* show what it says."""
    layers, carried = _layers(art, want, carry)
    full = tuple(sorted(p for p in art.packings if p in (0, 1, 2, 4, 5)))
    thin = tuple(sorted(p for p in art.packings if 6 <= p <= 11))
    at_of = collections.defaultdict(list)
    for n, p in art.planes.items():
        at_of[p.at].append(n)
    data, pointers, moving, freed = {}, {}, [], []
    for at, entries in at_of.items():
        groups = collections.defaultdict(list)
        for n in entries:
            groups[layers.get(n)].append(n)
        if set(groups) == {None}:
            continue
        old = art.planes[entries[0]]
        stays = None in groups
        for layer, group in groups.items():
            if layer is None:
                continue
            ways = (BARE,) if old.packing == BARE else full if layer[1] is None else thin
            new = _smallest(layer[0], layer[1], ways)
            if new is None:
                moving.append((PLANE + 1, None, group, old.size))
            elif not stays and old.sound and len(new) <= old.size:
                data[at], stays = new, True
            else:
                moving.append((len(new), new, group, old.size))
        if not stays and old.sound:
            freed.append((at, at + old.size))
    room = [list(r) for r in _tails(art)]
    spare = [list(r) for r in _joined(freed)]
    missed = []
    for size, new, group, had in sorted(moving, key=lambda m: -m[0]):
        # a page's empty tail first: the old places are only taken when there is nothing else
        spot = new and (_best(room, size) or _best(spare, size))
        if not spot:
            missed.append((group, max(1, size - had)))
            continue
        data[spot[0]] = new
        for n in group:
            pointers[n] = spot[0]
        spot[0] += size
    return _Placed(data, pointers, missed, carried, sum(b - a for a, b in room + spare))


def _best(rooms, size):
    fits = [r for r in rooms if r[1] - r[0] >= size]
    return min(fits, key=lambda r: r[1] - r[0]) if fits else None


def _tails(art):
    """``[(start, end)]`` the unused ends of the ROM's pages (the last 32 KB are the game's own)."""
    out, raw = [], art.raw
    for page in range(art.rom.total_pages - 2):
        end = (page + 1) * _PAGE
        start = page * _PAGE + len(raw[page * _PAGE:end].rstrip(b"\xff")) + _MARGIN
        start = max([start] + [b for a, b in art.used if a < end and b > page * _PAGE])
        if end - start > 8:
            out.append((start, end))
    return out


def _joined(spans):
    """*spans* with neighbours of one page made one."""
    out = []
    for a, b in sorted(spans):
        if out and out[-1][1] == a and out[-1][0] // _PAGE == (b - 1) // _PAGE:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def room(art):
    """The free bytes of the ROM for pictures that grow."""
    return sum(b - a for a, b in _tails(art))
