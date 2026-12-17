"""PAD-2177: Pokemon's native species roster and Discover encounter pools (Spike 3).

Stern Pokemon (LE and Pro 0.88) keeps its species and its wild encounters in the game
program, not in the Godot project:

* the **roster** is one ``std::map<u32 dex, species>`` the program builds at boot from a
  stack array of 56-byte records (377 species in 0.88). A record is ``u32 dex`` (the map
  key) at +0, ``u32 dex`` at +8, ``char *name`` at +16, ``u32 value`` +24 (40/60/80 by
  stage), ``u32 evolves-from dex`` +28, ``u32 type`` +32 and ``u32 second type`` +36,
  ``u32 asset id`` +40, ``u32 collection slot`` +44 (0 = not collectible; 245 are) and
  ``u32 flag`` +48. The records are made by code, so this module reads them by running the
  game's own initialiser under unicorn and catching the array it hands the map.
* the **encounter pools** are one read-only block (room for 242) of 240 ``{u32 dex, u32 weight}`` rows,
  four biomes back to back: Forest (biome 2) 75 rows at +0, Lake (biome 0, "Coast" in the
  program's own biome switch) 53 at +0x260, Desert (biome 1) 56 at +0x410 and Mountain
  (biome 3) 56 at +0x5d0. Three functions read it: the
  Discover pick (a weighted roll that skips the species just met), the pool getter and the
  biome's species list. Each makes a biome's start with ``add xD, xBase, #offset``; the
  pick and the list take its length from ``mov xN, #count`` (Desert and Mountain share
  one), and the list reserves ``count * 4`` bytes with one more ``mov``.

A pool edit rewrites the 240 rows and those offset, count and size instructions, so the
four biomes can share the 242 rows of room out any way (the program's size never changes). Desert
and Mountain share one count, so the shorter of the two is filled up to the other's length
with weight-0 copies of its own first row: never picked, listed twice in that biome's
species list. A species has to be one the program knows (in the roster) and collectible.

Pools that outgrow those 242 rows (PAD-2177 round 2, PokeyCat: "allow expansion of the rows")
leave the program as it is and go to the card's 64-bit runtime in ``dex.cfg``: it maps a block
of its own within reach of the code (``adrp`` reaches 4 GB), fills it, and repoints the three
functions' base (each makes it with ``adrp`` + ``add``; nine pairs, three a function) and their
offset, count and size immediates. The same base is the program's anchor for other tables after
the pools (+0x7a0 and on), so the pairs that lead to those (two in the pick) are left alone.
An offset past 4095 bytes is a multiple of 4096 (``add`` with ``lsl #12``), so in the big
layout an array that would start past 4 KB starts on the next 4 KB.

Phase 3, species the program lacks: the game's screens take a species' words and pictures
from its Godot pack, keyed by dex number (``data/pokemon_data.txt``, one CSV row each, and
``scenes/shared_items/gfx/char_3_up/left/<dex>_<NAME>...png``). Every row there with a
picture that the program has no record for (six legendaries in stock 0.88, or any the owner
adds in the Godot project) can be met: the card's runtime adds the record to the species map
(``species`` lines in ``dex.cfg``) and a player property to keep it in.
"""

import csv
import io
import os
import struct

STAGED_KEY = "pokemon_pools"

#: The titles whose program carries this roster and these pools (0.88, LE and Pro).
TITLES = ("pokemon_le", "pokemon_pro")

#: Biome index -> name, as the program's own biome switch has them (biome 0 is "Coast"
#: there; its menus say Lake).
BIOMES = ("Lake", "Desert", "Forest", "Mountain")
_ALIASES = {"lake": 0, "coast": 0, "desert": 1, "forest": 2, "mountain": 3}
#: The order the pools sit in the block (and the order a file lists them in).
ORDER = (2, 0, 1, 3)

#: The stock 0.88 layout: rows of room in the block (the four arrays, with the 8-byte pad
#: after Forest and after Lake), and per biome (first row, row count).
TOTAL_ROWS = 242
_STOCK = {2: (0, 75), 0: (76, 53), 1: (130, 56), 3: (186, 56)}
#: The instruction immediates that carry it (offsets in bytes, counts, list sizes; 13 is
#: Desert and Mountain's shared count).
_OFFS = {0: 0x260, 1: 0x410, 3: 0x5d0}
_COUNTS = {2: 0x4b, 0: 0x35, 13: 0x38}
_SIZES = {2: 0x12c, 0: 0xd4, 13: 0xe0}
MAX_WEIGHT = 10000
#: The most rows the card's runtime lays out when the pools outgrow the game's own block (a
#: count is a ``movz`` and a list size ``4 * count`` is one too, so a biome could have 16383).
MAX_ROWS = 8192

_REC = 56

#: The program's type numbers: 0 is none, then the types in alphabetical order (as the Godot
#: data's energy_type columns name them).
TYPES = ("", "Bug", "Dark", "Dragon", "Electric", "Fairy", "Fighting", "Fire", "Flying", "Ghost",
         "Grass", "Ground", "Ice", "Normal", "Poison", "Psychic", "Rock", "Steel", "Water")
#: Where the game's Godot pack keeps the species' words and the pictures it lists.
GODOT_DATA = "data/pokemon_data.txt"
GODOT_PICTURES = "scenes/shared_items/gfx/char_3_up/left/"


class DexError(ValueError):
    """The program isn't one this reads, or a pool edit can't go in."""


class Species:
    __slots__ = ("dex", "name", "value", "evolves_from", "type1", "type2", "asset", "slot",
                 "flag")

    def __init__(self, rec, name):
        (self.dex, _k, _n, self.value, self.evolves_from, self.type1, self.type2,
         self.asset, self.slot, self.flag) = struct.unpack_from("<I4xI4xQIIIIIII", rec, 0)
        self.name = name

    @property
    def collectible(self):
        return self.slot > 0

    @classmethod
    def made(cls, dex, name, value, evolves_from, type1, type2):
        """A species the program lacks, as the card's runtime will add it (no cry: asset 0)."""
        rec = struct.pack("<I4xI4xQIIIIIII4x", dex, dex, 0, value, evolves_from, type1, type2,
                          0, 0, 0)
        return cls(rec, name)

    def facts(self):
        return [self.dex, self.name, self.value, self.evolves_from, self.type1, self.type2]


class Dex:
    """What the program *raw* has: ``species`` ``{dex: Species}`` (the roster, in dex
    order) and ``pools`` ``{biome index: [(dex, weight)]}``."""

    anchors = None                  # the pool base's pairs, when pools can outgrow the block

    def __init__(self, raw):
        from .stock_scan64 import Program64, ScanError
        try:
            self._p = p = Program64(raw)
        except ScanError as e:
            raise DexError(str(e)) from None
        self.raw = bytes(raw)
        self.species, self.map_addr = _roster(p, self.raw)
        self.stock_n = len(self.species)
        self.new = {}               # dex -> Species: what the Godot data adds (add_species)
        self.props = _props(p, self.raw)
        self.base, self.sites = _pool_sites(p, self.raw, set(self.species))
        self.base_off = p.va2off(self.base)
        self.anchors = _pool_anchors(p, self.raw, self.base, self.sites)
        self.pools = {}
        for biome, (row, n) in _STOCK.items():
            o = self.base_off + 8 * row
            self.pools[biome] = [struct.unpack_from("<II", self.raw, o + 8 * i)
                                 for i in range(n)]

    def add_species(self, found):
        """Take the species *found* (``[Species]``, :func:`godot_species` or :func:`load_new`)
        that the program has no record for: pools may then name them."""
        for s in found:
            if s.dex not in self.species or s.dex in self.new:
                self.species[s.dex] = s
                self.new[s.dex] = s
        self.species = dict(sorted(self.species.items()))

    def new_needed(self, pools):
        """The added species the card must carry, in dex order: those *pools* meet, and any
        added one that evolves (in steps) from one of them."""
        want = {d for rows in (pools or {}).values() for d, w in rows if w > 0 and d in self.new}
        grew = True
        while grew:
            grew = False
            for s in self.new.values():
                if s.dex not in want and s.evolves_from in want:
                    want.add(s.dex)
                    grew = True
        return sorted(want)

    def name(self, dex):
        s = self.species.get(dex)
        return s.name if s else ""

    @property
    def room(self):
        """The most rows the pools can take: the game's own block, or the card runtime's."""
        return MAX_ROWS if self.anchors else TOTAL_ROWS

    def lookup(self, who):
        """The dex number of *who* (a number, ``#25`` or a name), or None."""
        who = str(who).strip()
        if who.lstrip("#").isdigit():
            dex = int(who.lstrip("#"))
            return dex if dex in self.species else None
        for s in self.species.values():
            if s.name.lower() == who.lower():
                return s.dex
        return None

    # -- CSV / TSV -----------------------------------------------------------------------
    def pools_text(self, pools=None, sep=","):
        """The pools as CSV (or TSV with *sep* tab): ``biome,dex,name,weight`` a row."""
        out = io.StringIO()
        w = csv.writer(out, delimiter=sep, lineterminator="\n")
        w.writerow(["biome", "dex", "name", "weight"])
        for biome in ORDER:
            for dex, weight in (pools or self.pools)[biome]:
                w.writerow([BIOMES[biome], dex, self.name(dex), weight])
        return out.getvalue()

    def roster_text(self, sep=","):
        """The roster as CSV / TSV, for reference: every species the program knows, then the
        ones the card can add (``added`` yes)."""
        out = io.StringIO()
        w = csv.writer(out, delimiter=sep, lineterminator="\n")
        w.writerow(["dex", "name", "evolves_from", "type1", "type2", "value",
                    "collection_slot", "added"])
        for s in self.species.values():
            w.writerow([s.dex, s.name, s.evolves_from or "", s.type1, s.type2, s.value,
                        s.slot or "", "yes" if s.dex in self.new else ""])
        return out.getvalue()

    def parse_pools(self, text):
        """``{biome: [(dex, weight)]}`` from CSV / TSV *text* (``biome``, ``dex`` or
        ``name``, ``weight``; a header row; tab or comma). Raises :class:`DexError` naming
        the first bad line."""
        lines = text.lstrip("﻿").splitlines()
        if not lines:
            raise DexError("the file is empty")
        sep = "\t" if "\t" in lines[0] else (";" if lines[0].count(";") > lines[0].count(",")
                                            else ",")
        rows = list(csv.reader(lines, delimiter=sep))
        head = [h.strip().lower() for h in rows[0]]
        if "biome" not in head or "weight" not in head or not ({"dex", "name"} & set(head)):
            raise DexError("the first line has to name the columns: biome, dex (or name) "
                           "and weight")
        col = {h: i for i, h in enumerate(head)}
        by_name = {}
        for s in self.species.values():
            by_name.setdefault(s.name.lower(), s.dex)
        pools = {b: [] for b in range(4)}
        for ln, r in enumerate(rows[1:], 2):
            if not any(c.strip() for c in r):
                continue
            def cell(k):
                i = col.get(k)
                return r[i].strip() if i is not None and i < len(r) else ""
            b = _ALIASES.get(cell("biome").lower())
            if b is None:
                raise DexError("line %d: %r is not a biome (Forest, Lake, Desert or "
                               "Mountain)" % (ln, cell("biome")))
            d = cell("dex")
            if d:
                try:
                    dex = int(d.lstrip("#"))
                except ValueError:
                    raise DexError("line %d: %r is not a dex number" % (ln, d)) from None
            else:
                dex = by_name.get(cell("name").lower())
                if dex is None:
                    raise DexError("line %d: the game has no species called %r"
                                   % (ln, cell("name")))
            try:
                weight = int(cell("weight"))
            except ValueError:
                raise DexError("line %d: %r is not a whole-number weight"
                               % (ln, cell("weight"))) from None
            pools[b].append((dex, weight))
        self.check(pools)
        return pools

    def check(self, pools):
        """Raise :class:`DexError` when *pools* can't go into this program."""
        for b in ORDER:
            rows = pools.get(b) or []
            if not any(w > 0 for _d, w in rows):
                raise DexError("%s needs at least one species with a weight above 0"
                               % BIOMES[b])
            for dex, w in rows:
                s = self.species.get(dex)
                if s is None:
                    raise DexError("%s: the game has no species %d (it knows %d, up to %d)"
                                   % (BIOMES[b], dex, len(self.species), max(self.species)))
                if not s.collectible and self.props is None:
                    raise DexError("%s: %s (%d) can't be caught in this game"
                                   % (BIOMES[b], s.name, dex))
                if not 0 <= w <= MAX_WEIGHT:
                    raise DexError("%s: %s has weight %d; weights go from 0 to %d"
                                   % (BIOMES[b], s.name, w, MAX_WEIGHT))
        if fits(pools):
            return
        if not self.anchors:
            raise DexError("the pools need %d rows and the game has room for %d (Desert and "
                           "Mountain each take the longer one's length)"
                           % (_layout(pools)[1], TOTAL_ROWS))
        need = _layout(pools, big=True)[1]
        if need > MAX_ROWS:
            raise DexError("the pools need %d rows and the card has room for %d (Desert and "
                           "Mountain each take the longer one's length)" % (need, MAX_ROWS))

    # -- species made catchable (PAD-2177 phase 2) --------------------------------------
    def made_catchable(self, pools):
        """The dex numbers *pools* meet (weight above 0) that the game can't keep: each gets a
        player property of its own on the card (:meth:`dex_cfg`), in dex order."""
        return sorted({d for rows in (pools or {}).values() for d, w in rows
                       if w > 0 and d in self.species and not self.species[d].collectible})

    def extra_properties(self, pools):
        """``[(name, flags)]``: the player properties the card adds after the game's own, in
        table order (``pok_pk_0002`` for Ivysaur, as the game names its own)."""
        if self.props is None:
            return []
        return [("pok_pk_%04d" % d, self.props.flags) for d in self.made_catchable(pools)]

    def dex_cfg(self, pools):
        """``dex.cfg`` for the 64-bit runtime: the property table and species map of THIS
        program, the rows it adds and the slot each species is kept in. "" when *pools*
        make no species catchable."""
        dexes = self.made_catchable(pools)
        new = self.new_needed(pools)
        big = bool(pools) and not fits(pools)
        if big:
            self.check(pools)
        if not (dexes or new or big) or self.props is None:
            return ""
        pr = self.props
        slot = {d: pr.count + i for i, d in enumerate(dexes)}
        out = ["# PAD-2177: Pokemon species the card makes catchable or adds",
               "props 0x%x 0x%x %d" % (pr.table_got, pr.count_got, pr.count),
               "map 0x%x %d" % (self.map_addr, self.stock_n)]
        if big:
            out += self._moved_cfg(pools)
        out += ["prop %s %d" % (n, f) for n, f in self.extra_properties(pools)]
        out += ["slot %d %d" % (d, slot[d]) for d in dexes if d not in self.new]
        for d in new:
            s = self.new[d]
            out.append("species %d %d %d %d %d 0 %d %d %s" % (
                d, s.value, s.evolves_from, s.type1, s.type2, slot.get(d, 0), 1 if d in slot else 0,
                _cfg_name(s.name)))
        return "\n".join(out) + "\n"

    # -- pools past the game's own block: the runtime's (PAD-2177 round 2) ---------------------
    def moved(self, pools):
        """``(rows, pins, anchors)`` for *pools* too big for the game's block: the block the
        runtime lays out (``[(dex, weight)]``), ``[(VA, stock word, new word)]`` for the offset,
        count and size instructions, and ``[(adrp VA, adrp word, add VA, add word)]`` for the
        base the runtime repoints at its block."""
        self.check(pools)
        first, need = _layout(pools, big=True)
        n13 = max(len(pools[1]), len(pools[3]))
        rows = [(0, 0)] * need
        for b in ORDER:
            n = n13 if b in (1, 3) else len(pools[b])
            r = list(pools[b])
            r += [(r[0][0], 0)] * (n - len(r))
            rows[first[b]:first[b] + n] = r
        pins = []
        for kind, va, old in self._site_words():
            pins.append((va, old, _site_word(kind[0], kind[1], old, first, pools)))
        anchors = []
        for a, u in self.anchors:
            anchors.append((a, self._word(a), u, self._word(u)))
        return rows, pins, anchors

    def _word(self, va):
        return struct.unpack_from("<I", self.raw, self._p.va2off(va))[0]

    def _site_words(self):
        return [((kind, key), va, self._word(va)) for kind, key, va in self.sites]

    def _moved_cfg(self, pools):
        rows, pins, anchors = self.moved(pools)
        first = _layout(pools, big=True)[0]
        n13 = max(len(pools[1]), len(pools[3]))
        out = ["pools %d" % len(rows)]
        for b in ORDER:
            n = n13 if b in (1, 3) else len(pools[b])
            out.append("rows %d %s" % (first[b], " ".join(
                "%d %d" % r for r in rows[first[b]:first[b] + n])))
        out += ["anchor 0x%x 0x%08x 0x%x 0x%08x" % a for a in anchors]
        out += ["pin 0x%x 0x%08x 0x%08x" % p for p in pins]
        return out

    def relocated(self, pools, at):
        """The program as the runtime leaves it in memory with *pools* in a block at link
        address *at*, and that block's bytes: what :meth:`moved` says, applied here (for the
        proof that runs the game's own pick on it, and the tests)."""
        rows, pins, anchors = self.moved(pools)
        buf = bytearray(self.raw)
        for va, _old, new in pins:
            struct.pack_into("<I", buf, self._p.va2off(va), new)
        for a, wa, u, wu in anchors:
            struct.pack_into("<I", buf, self._p.va2off(a), adrp_word(wa, a, at))
            struct.pack_into("<I", buf, self._p.va2off(u), add_lo_word(wu, at))
        return bytes(buf), struct.pack("<%dI" % (2 * len(rows)), *[v for r in rows for v in r])

    # -- the patch -----------------------------------------------------------------------
    def patched(self, pools):
        """The program with *pools* in place of its own (same size). Pools too big for the
        game's block leave it as it is: the card's runtime puts them in (:meth:`moved`)."""
        self.check(pools)
        if not fits(pools):
            return self.raw
        first, _need = _layout(pools)
        n0, n2 = len(pools[0]), len(pools[2])
        n13 = max(len(pools[1]), len(pools[3]))
        rows = [(0, 0)] * TOTAL_ROWS
        for b, n in ((2, n2), (0, n0), (1, n13), (3, n13)):
            r = list(pools[b])
            r += [(r[0][0], 0)] * (n - len(r))
            rows[first[b]:first[b] + n] = r
        buf = bytearray(self.raw)
        struct.pack_into("<%dI" % (2 * TOTAL_ROWS), buf, self.base_off,
                         *[v for r in rows for v in r])
        for (kind, key), va, old in self._site_words():
            struct.pack_into("<I", buf, self._p.va2off(va),
                             _site_word(kind, key, old, first, pools))
        return bytes(buf)


def fits(pools):
    """True when *pools* fit the game's own block (:data:`TOTAL_ROWS`)."""
    return _layout(pools)[1] <= TOTAL_ROWS


def _layout(pools, big=False):
    """``({biome: first row}, rows used)`` for *pools*: Forest, Lake, Desert, Mountain in
    that order (:data:`ORDER`), each after the first on a 16-byte boundary as the program's own arrays are
    (so the stock pools give the stock block back byte for byte). *big*: the runtime's block,
    where an array that would start past 4095 bytes starts on the next 4 KB (an ``add``
    immediate is 12 bits, or 12 bits shifted 12)."""
    n13 = max(len(pools[1]), len(pools[3]))
    first, row = {}, 0
    for b, n in ((2, len(pools[2])), (0, len(pools[0])), (1, n13), (3, n13)):
        row += row & 1
        if big and 8 * row > 0xfff:
            row = (row + 511) // 512 * 512
        first[b] = row
        row += n
    return first, row


def _site_word(kind, key, w, first, pools):
    """The instruction *w* of one pool site with *pools* laid out from *first*."""
    n13 = max(len(pools[1]), len(pools[3]))
    if kind == "off":
        off = 8 * first[key]
        sh, imm = (1, off >> 12) if off > 0xfff else (0, off)
        return (w & ~((1 << 22) | (0xfff << 10))) | (sh << 22) | (imm << 10)
    n = n13 if key == 13 else len(pools[key])
    return (w & ~(0xffff << 5)) | ((n if kind == "count" else 4 * n) << 5)


def adrp_word(w, pc, target):
    """``adrp`` *w* (at *pc*) made to give *target*'s 4 KB page."""
    d = (target >> 12) - (pc >> 12)
    if not -(1 << 20) <= d < (1 << 20):
        raise DexError("0x%x is out of an adrp's reach of 0x%x" % (target, pc))
    d &= (1 << 21) - 1
    return (w & 0x9f00001f) | ((d & 3) << 29) | ((d >> 2) << 5)


def add_lo_word(w, target):
    """The ``add`` after an ``adrp`` (*w*) made to add *target*'s low 12 bits."""
    return (w & ~((1 << 22) | (0xfff << 10))) | ((target & 0xfff) << 10)


def _pool_anchors(p, raw, base, sites):
    """``[(adrp VA, add VA)]``: the pairs in the three pool functions that make the pool
    base for the pools (three a function), or None when this build has some other shape. The
    base is also the program's anchor for tables after the pools; a pair whose register next
    meets ``add #imm`` past the pools is one of those, and is left out."""
    import capstone
    import re
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    funcs = {p.func_start(va) for _k, _b, va in sites}
    out, per = [], {}
    for a, u, _k in p.address_sites(base):
        f = p.func_start(a)
        if f not in funcs:
            continue
        o = p.va2off(u)
        ins = list(cs.disasm(raw[o:o + 4 * 24], u))
        if not ins or ins[0].mnemonic != "add":
            return None
        reg = ins[0].op_str.split(",")[0].strip()
        pool = None
        for i in ins[1:]:
            ops = [x.strip() for x in i.op_str.split(",")]
            if not any(re.fullmatch(reg, x) for x in ops[1:]):
                continue
            if i.mnemonic == "add" and len(ops) == 3 and ops[2].startswith("#"):
                pool = int(ops[2][1:], 0) < 8 * TOTAL_ROWS
            else:
                pool = True                        # Forest: the base itself
            break
        if pool is None:
            return None
        if pool:
            out.append((a, u))
            per[f] = per.get(f, 0) + 1
    if len(funcs) != 3 or sorted(per.values()) != [3, 3, 3]:
        return None
    return out


# -- the player properties (PAD-2177 phase 2) ------------------------------------------------

class Props:
    """Where the program keeps its player properties: ``table_got`` and ``count_got`` (the GOT
    words the code reaches the table and its count through), ``count`` (rows, "invalid" first),
    ``names`` (in table order) and ``flags`` (a dex row's, ``pok_pk_0001``'s)."""

    def __init__(self, table_got, count_got, count, names, flags):
        self.table_got, self.count_got, self.count = table_got, count_got, count
        self.names, self.flags = names, flags


def _props(p, raw):
    """:class:`Props` of the program, or None when its table isn't found. The table is 24-byte
    rows ``{-1, name, flags}`` opening with an "invalid" row; each player's store is malloc'd as
    count x 8 at boot, so a longer table (the runtime's dex.cfg) is all a new property needs."""
    got_lo, _o, got_n = p.sections.get(".got", (0, 0, 0))
    ptrs = p.ptrs
    for at, to in ptrs.items():
        if _cstr(raw, p, to) != "invalid" or (at + 24) not in ptrs:
            continue
        names, k = ["invalid"], 1
        while True:
            nm = _cstr(raw, p, ptrs.get(at + 24 * k, 0)) if (at + 24 * k) in ptrs else ""
            if not nm or not nm.replace("_", "a").isalnum():
                break
            names.append(nm)
            k += 1
        if k < 50:
            continue
        base, count = at - 8, k
        tgot = [a for a, t in ptrs.items() if t == base and got_lo <= a < got_lo + got_n]
        users = {p.func_start(r) for g in tgot for r in p.references(g)}
        best, cgot = 0, 0
        for a, t in ptrs.items():
            if not got_lo <= a < got_lo + got_n:
                continue
            o = p.va2off(t)
            if o is None or o + 8 > len(raw) or struct.unpack_from("<Q", raw, o)[0] != count:
                continue
            n = len({p.func_start(r) for r in p.references(a)} & users)
            if n > best:
                best, cgot = n, a
        if len(tgot) != 1 or not cgot:
            return None
        o = p.va2off(base + 24 * names.index(next((n for n in names if n[-4:].isdigit()), names[1])) + 16)
        return Props(tgot[0], cgot, count, names, struct.unpack_from("<Q", raw, o)[0])
    return None


# -- the roster ------------------------------------------------------------------------------

def _cstr(raw, p, va):
    o = p.va2off(va)
    if o is None:
        return ""
    e = raw.find(b"\0", o, o + 64)
    if e <= o:
        return ""
    try:
        return raw[o:e].decode("utf-8")
    except UnicodeDecodeError:
        return raw[o:e].decode("latin-1")      # Flabebe's accents are Latin-1 in 0.88


def _cfg_name(name):
    """A name as dex.cfg carries it: one line, ASCII, at most 39 bytes."""
    import unicodedata
    n = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return " ".join(n.split())[:39] or "?"


# -- the species the game's Godot data adds (phase 3) ---------------------------------------------

def godot_species(text, pictures, known=None):
    """``[Species]`` for the rows of the Godot species data *text* (``pokemon_data.txt``)
    that have a picture (*pictures*: the dex numbers the picture folder has). *known*
    (``{dex: Species}``, the program's) names the species a row evolves from."""
    rows = list(csv.DictReader(io.StringIO(text.lstrip("\ufeff"))))
    by_name = {}
    for s in (known or {}).values():
        by_name.setdefault(s.name.lower(), s.dex)
    for r in rows:
        try:
            by_name.setdefault((r.get("name") or "").strip().lower(), int(r.get("number") or 0))
        except ValueError:
            pass
    out = []
    for r in rows:
        try:
            dex = int((r.get("number") or "").strip())
        except ValueError:
            continue
        name = (r.get("name") or "").strip()
        if not 0 < dex < 9999 or not name or dex not in pictures:
            continue
        try:
            value = int((r.get("hit_points") or "").strip() or 40)
        except ValueError:
            value = 40
        evo = (r.get("evolves_from") or "").strip()
        evo_dex = 0 if evo.lower() in ("", "blank") else by_name.get(evo.lower(), 0)

        def kind(col):
            t = (r.get(col) or "").strip().capitalize()
            return TYPES.index(t) if t in TYPES else 0
        out.append(Species.made(dex, name, value, evo_dex, kind("energy_type_1"),
                                kind("energy_type_2")))
    return out


def _picture_dexes(names):
    out = set()
    for n in names:
        digits = ""
        for c in n:
            if not c.isdigit():
                break
            digits += c
        if digits and n.lower().endswith((".png", ".png.import")):
            out.add(int(digits))
    return out


def pack_godot(read):
    """``(species data text, picture dex numbers)`` from a Godot pack (``read(offset, n)``),
    or None when it has no species data."""
    from . import godot_pck as G
    pack = G.parse(read)
    e = pack.by_path.get(GODOT_DATA)
    if e is None or not G.readable(e):
        return None
    text = read(e.offset, e.size).decode("utf-8", "replace")
    names = [x.path[len(GODOT_PICTURES):] for x in pack.entries
             if x.path.startswith(GODOT_PICTURES) and "/" not in x.path[len(GODOT_PICTURES):]]
    return text, _picture_dexes(names)


def project_godot(project):
    """The same from the Godot project an Extract made in *project*, when it has the species
    data (the owner's own edits: new rows and pictures). None otherwise."""
    if not project:
        return None
    from . import spike3_godot_project as GP
    try:
        found = GP.find_projects(project)
    except OSError:
        return None
    for d, _pack, _engine in found:
        data = os.path.join(d, *GODOT_DATA.split("/"))
        pics = os.path.join(d, *GODOT_PICTURES.split("/"))
        if os.path.isfile(data) and os.path.isdir(pics):
            with open(data, encoding="utf-8", errors="replace") as f:
                return f.read(), _picture_dexes(os.listdir(pics))
    return None


def card_godot(card):
    """The same from the Godot pack on the Spike 3 card *card*, or None."""
    from . import spike3_card, spike3_godot
    from .ext4 import Ext4Reader
    vol = spike3_card.open_games(card)
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        for _path, node in spike3_godot.card_packs(reader):
            got = pack_godot(spike3_godot.node_reader(reader, node))
            if got is not None:
                return got
    finally:
        close = getattr(vol, "close", None)
        if close:
            close()
    return None


def _roster(p, raw):
    """``{dex: Species}``: the array the roster initialiser hands its map, caught by
    running the initialiser (the one function that names "Bulbasaur") under unicorn."""
    import capstone
    from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm64_const import UC_ARM64_REG_SP, UC_ARM64_REG_LR, UC_ARM64_REG_PC, \
        UC_ARM64_REG_X0
    i = raw.find(b"\0Bulbasaur\0")
    if i < 0:
        raise DexError("this program has no Pokemon roster")
    name_va = p.off2va(i + 1)
    starts = sorted({p.func_start(a) for a in p.references(name_va)})
    if len(starts) != 1:
        raise DexError("this program's roster wasn't found")
    start = starts[0]
    end = p.next_start(start)
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    pg = 0x1000
    for off, va, fsz, msz, _flg in p.loads:
        lo, hi = va & ~(pg - 1), (va + msz + pg - 1) & ~(pg - 1)
        try:
            mu.mem_map(lo, hi - lo)
        except UcError:
            pass
        mu.mem_write(va, raw[off:off + fsz])
    for at, to in p.ptrs.items():
        try:
            mu.mem_write(at, struct.pack("<Q", to))
        except UcError:
            pass
    stk, size = 0x7F000000, 0x400000
    mu.mem_map(stk - size // 2, size)
    ret = 0x5F000000
    mu.mem_map(ret, pg)
    mu.reg_write(UC_ARM64_REG_SP, stk)
    mu.reg_write(UC_ARM64_REG_LR, ret)

    def x(n):
        return mu.reg_read(UC_ARM64_REG_X0 + n)

    got, held = [], []
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    o = p.va2off(start)
    targets = {int(ins.op_str.lstrip("#"), 16)
               for ins in cs.disasm(raw[o:o + (end - start)], start) if ins.mnemonic == "bl"}

    def call(uc, addr, _size, _ud):
        a, n = x(1), x(2)
        if 50 <= n <= 5000 and stk - size // 2 <= a < stk:
            try:
                first = struct.unpack("<Q", bytes(uc.mem_read(a + 16, 8)))[0]
            except UcError:
                first = 0
            if first == name_va:
                got.append(bytes(uc.mem_read(a, n * _REC)))
                held.append(x(0))
                uc.emu_stop()
                return
        d, c = x(0), x(1)
        if stk - size // 2 <= d < stk and c < 256 and x(2) < size // 2:
            uc.mem_write(d, bytes([c]) * x(2))      # memset, the one other call before it
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))

    for t in targets:
        mu.hook_add(UC_HOOK_CODE, call, begin=t, end=t)
    try:
        mu.emu_start(start, ret, count=2_000_000)
    except UcError:
        pass
    if not got:
        raise DexError("this program's roster couldn't be read")
    blob = got[0]
    out = {}
    for k in range(0, len(blob), _REC):
        rec = blob[k:k + _REC]
        s = Species(rec, _cstr(raw, p, struct.unpack_from("<Q", rec, 16)[0]))
        out[s.dex] = s
    return dict(sorted(out.items())), held[0]


# -- the pools -------------------------------------------------------------------------------

def _pool_base(p, raw, dexes):
    """The address of the first pool: the first run of 60+ ``{roster dex, weight}`` rows."""
    import numpy as np
    w = np.frombuffer(raw[:len(raw) // 8 * 8], dtype="<u4").reshape(-1, 2)
    ok = np.isin(w[:, 0], np.array(sorted(dexes), dtype="<u4")) & (w[:, 1] > 0) & \
        (w[:, 1] <= 1000)
    run = 0
    for i, v in enumerate(ok.tolist()):
        run = run + 1 if v else 0
        if run == 60:
            return p.off2va(8 * (i - 59))
    raise DexError("this program has no encounter pools")


def _pool_sites(p, raw, dexes):
    """``(pool block address, [(kind, key, instruction VA)])``: every instruction that
    places or sizes a biome's pool. Raises :class:`DexError` unless the stock layout is
    there exactly (3 of each offset, 2 of each count, 1 of each list size)."""
    import capstone
    base = _pool_base(p, raw, dexes)
    funcs = sorted({p.func_start(a) for a, _u, _k in p.address_sites(base)})
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    by_off = {v: k for k, v in _OFFS.items()}
    by_cnt = {v: k for k, v in _COUNTS.items()}
    by_size = {v: k for k, v in _SIZES.items()}
    sites = []
    for f in funcs:
        e = p.next_start(f)
        o = p.va2off(f)
        found = []
        for ins in cs.disasm(raw[o:o + (e - f)], f):
            ops = [s.strip() for s in ins.op_str.split(",")]
            if ins.mnemonic == "add" and len(ops) == 3 and ops[0].startswith("x") \
                    and ops[2].startswith("#"):
                v = int(ops[2][1:], 0)
                if v in by_off:
                    found.append(("off", by_off[v], ins.address))
            elif ins.mnemonic == "mov" and len(ops) == 2 and ops[0].startswith("x") \
                    and ops[1].startswith("#"):
                w = struct.unpack_from("<I", raw, o + (ins.address - f))[0]
                if (w & 0xFFE00000) != 0xD2800000:        # movz x, #imm16 only
                    continue
                v = int(ops[1][1:], 0)
                if v in by_cnt:
                    found.append(("count", by_cnt[v], ins.address))
                elif v in by_size:
                    found.append(("size", by_size[v], ins.address))
        if any(k == "off" for k, _b, _a in found):
            sites += found
    want = {("off", b): 3 for b in _OFFS}
    want.update({("count", k): 2 for k in _COUNTS})
    want.update({("size", k): 1 for k in _SIZES})
    have = {}
    for kind, key, _a in sites:
        have[(kind, key)] = have.get((kind, key), 0) + 1
    if have != want:
        raise DexError("this build's encounter pools aren't laid out the way PAD knows")
    return base, sites


# -- the project -----------------------------------------------------------------------------

def load(project):
    """``{biome: [(dex, weight)]}`` the project stages, or None."""
    if not project:
        return None
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
    except Exception:                                   # noqa: BLE001 - unreadable sidecar
        return None
    if not isinstance(raw, dict) or not isinstance(raw.get("pools"), dict):
        return None
    try:
        return {int(b): [(int(d), int(w)) for d, w in rows]
                for b, rows in raw["pools"].items()}
    except (TypeError, ValueError):
        return None


def load_new(project):
    """``[Species]``: the added species staged with the pools (what the Godot data said of
    them when the pools were saved), for the card write."""
    if not project:
        return []
    from ...core import staged_changes
    try:
        raw = staged_changes.load(project).get(STAGED_KEY)
        rows = raw.get("new") or [] if isinstance(raw, dict) else []
        return [Species.made(int(d), str(n), int(v), int(e), int(t1), int(t2))
                for d, n, v, e, t1, t2 in rows]
    except (TypeError, ValueError, AttributeError):
        return []


def save(project, pools, d=None):
    """Stage *pools* (None puts the game's own back), with the facts of the added species
    they need (*d*'s :meth:`Dex.new_needed`)."""
    from ...core import staged_changes
    data = staged_changes.load(project)
    if pools:
        data[STAGED_KEY] = {"pools": {str(b): [[x, w] for x, w in pools[b]]
                                      for b in range(4)}}
        if d is not None and d.new_needed(pools):
            data[STAGED_KEY]["new"] = [d.new[x].facts() for x in d.new_needed(pools)]
    else:
        data.pop(STAGED_KEY, None)
    staged_changes.save(project, data)



# ---- the app's Encounters page (webui/tabs/playopts.py)
_CARD_DEX = {}


def card_dex(card, project=None):
    """The :class:`Dex` of *card*'s game program, read once per card file (it runs the game's roster builder),
    with the species its Godot data adds: the project's own Godot project when it has one, else the card's pack."""
    import copy
    st = os.stat(card)
    key = (os.path.abspath(card), st.st_mtime_ns, st.st_size)
    got = _CARD_DEX.get(key)
    if got is None:
        from .title_reader import spike3_game_program
        game, _ver, raw = spike3_game_program(card)
        if game not in TITLES:
            raise DexError("this card's game is not Pokemon")
        d = Dex(raw)
        try:
            godot = card_godot(card)
        except Exception:                               # noqa: BLE001 - no pack: the program's species only
            godot = None
        _CARD_DEX.clear()
        _CARD_DEX[key] = got = (d, godot)
    d, godot = got
    godot = project_godot(project) or godot
    out = copy.copy(d)
    out.species, out.new = dict(d.species), {}
    if godot:
        out.add_species(godot_species(godot[0], godot[1], d.species))
    return out


def current(project, d):
    """The pools the card will carry: the project's, else the game's own."""
    pools = load(project)
    return pools if pools is not None else {b: list(r) for b, r in d.pools.items()}


def page_state(project, d):
    """What the Encounters page draws: each place's species with weight and chance, and whether it all fits."""
    pools = current(project, d)
    try:
        d.check(pools)
        problem = ""
    except DexError as e:
        problem = str(e)
    places = []
    for b in ORDER:
        rows = pools.get(b, [])
        total = sum(w for _x, w in rows)
        places.append({"biome": b, "name": BIOMES[b], "total": total,
                       "rows": [{"dex": x, "name": d.name(x) or "#%d" % x, "weight": w,
                                 "pct": round(100.0 * w / total, 1) if total else 0.0,
                                 "added": x in d.species and not d.species[x].collectible,
                                 "extra": x in d.new} for x, w in rows]})
    return {"offered": True, "edited": load(project) is not None, "problem": problem, "places": places,
            "used": _layout(pools, big=not fits(pools))[1], "room": d.room, "stock_room": TOTAL_ROWS,
            "species": d.stock_n,
            "catchable": sum(1 for s in d.species.values() if s.collectible), "max_weight": MAX_WEIGHT,
            "added": [d.name(x) for x in d.made_catchable(pools) if x not in d.new],
            "new": [d.name(x) for x in d.new_needed(pools)], "can_add": len(d.new)}


def set_weight(project, d, biome, dex, weight):
    """Change one species' weight in one place (0: never met there). Raises DexError when it can't be."""
    pools = current(project, d)
    biome, dex, weight = int(biome), int(dex), int(weight)
    pools[biome] = [(x, weight if x == dex else w) for x, w in pools[biome]]
    d.check(pools)
    save(project, pools, d)
    return pools


def add_row(project, d, biome, who, weight=10):
    """Put the species *who* (number or name) in one place with *weight*. Raises DexError."""
    pools = current(project, d)
    biome, weight = int(biome), int(weight)
    dex = d.lookup(who)
    if dex is None:
        raise DexError("the game has no Pokemon called %r" % str(who).strip())
    if any(x == dex for x, _w in pools[biome]):
        raise DexError("%s is in %s already" % (d.name(dex), BIOMES[biome]))
    pools[biome] = pools[biome] + [(dex, weight)]
    d.check(pools)
    save(project, pools, d)
    return pools


def remove_row(project, d, biome, dex):
    """Take the species *dex* out of one place. Raises DexError when that leaves it empty."""
    pools = current(project, d)
    biome, dex = int(biome), int(dex)
    pools[biome] = [(x, w) for x, w in pools[biome] if x != dex]
    if not pools[biome]:
        raise DexError("%s needs at least one Pokemon" % BIOMES[biome])
    d.check(pools)
    save(project, pools, d)
    return pools


def import_file(project, d, path):
    """Stage the pools in a CSV/TSV file (they replace the project's). Raises DexError or OSError."""
    with open(path, encoding="utf-8-sig") as f:
        pools = d.parse_pools(f.read())
    save(project, pools, d)
    return pools


def _sep(path):
    return "\t" if path.lower().endswith((".tsv", ".txt")) else ","


def export_pools(project, d, path):
    """Save the pools the card will carry to *path* (tab-separated for .tsv/.txt)."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(d.pools_text(current(project, d), sep=_sep(path)))


def export_species(d, path):
    """Save the game's whole species list to *path*."""
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(d.roster_text(sep=_sep(path)))

def patch(pools, log=None, added=(), carried=True):
    """A ``patch(raw, rel, first)`` callback for :func:`.spike3_settings._patch_in_place`
    that puts *pools* into each game program (the title's and a modes card's copy).
    *added*: the species the card's runtime adds (:func:`load_new`), which pools may name.
    *carried*: False when the card has no ``dex.cfg`` (it can't carry the 64-bit runtime): the rows only the
    runtime can serve come out first (:func:`without_runtime`), and pools that still outgrow the game's block
    leave the program as it is."""
    log = log or (lambda *a, **k: None)

    def run(raw, _rel, first):
        try:
            d = Dex(raw)
            d.add_species(added)
            want = pools
            if not carried:
                want, out = without_runtime(d, pools)
                if first and out:
                    log("Encounters: %s left out, because this card can't carry the mode software the game needs "
                        "to name and keep %s." % (_and(d.name(x) or "#%d" % x for x in out),
                                                   "it" if len(out) == 1 else "them"), "warning")
                if not fits(want):
                    return raw
            new = d.patched(want)
        except DexError as e:
            if first:
                raise
            return raw
        if first:
            log("Encounter pools: %s%s." % (", ".join(
                "%s %d" % (BIOMES[b], len(want[b])) for b in ORDER),
                "" if fits(want) else " (more than the game's own %d rows: the card's mode "
                "runtime holds them)" % TOTAL_ROWS))
        return new

    return run


def without_runtime(d, pools):
    """``(pools, out)``: *pools* without the species only the card's runtime can serve (added ones: the game's
    catch text names a Pokemon from its own species map, which lacks them; and ones made catchable: the game
    has nowhere to keep them), and those species' dex numbers. A place left empty gets the game's own rows."""
    need = set(d.new) | set(d.made_catchable(pools))
    out = sorted({x for rows in pools.values() for x, _w in rows if x in need})
    kept = {}
    for b, rows in pools.items():
        kept[b] = [(x, w) for x, w in rows if x not in need]
        if not any(w > 0 for _x, w in kept[b]):
            kept[b] = list(d.pools[b])
    return kept, out


def _and(names):
    names = list(names)
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def write(card, assets_dir, log=None, key_source=None, vol=None, whole=None, carried=True):
    """Put the project's staged pools into the built card *card*; True when it did. *carried*: whether the card
    has the runtime's ``dex.cfg`` (:func:`patch`)."""
    pools = load(assets_dir)
    if not pools:
        return False
    from . import spike3_settings
    run = patch(pools, log, load_new(assets_dir), carried=carried)
    if vol is not None:
        spike3_settings._patch_programs(vol, run, log or (lambda *a, **k: None), whole=whole)
    else:
        spike3_settings._patch_in_place(card, run, log=log, key_source=key_source)
    return True
