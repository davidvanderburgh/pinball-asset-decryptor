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
        need = _layout(pools)[1]
        if need > TOTAL_ROWS:
            raise DexError("the pools need %d rows and the game has room for %d (Desert and "
                           "Mountain each take the longer one's length)" % (need, TOTAL_ROWS))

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
        if not (dexes or new) or self.props is None:
            return ""
        pr = self.props
        slot = {d: pr.count + i for i, d in enumerate(dexes)}
        out = ["# PAD-2177: Pokemon species the card makes catchable or adds",
               "props 0x%x 0x%x %d" % (pr.table_got, pr.count_got, pr.count),
               "map 0x%x %d" % (self.map_addr, self.stock_n)]
        out += ["prop %s %d" % (n, f) for n, f in self.extra_properties(pools)]
        out += ["slot %d %d" % (d, slot[d]) for d in dexes if d not in self.new]
        for d in new:
            s = self.new[d]
            out.append("species %d %d %d %d %d 0 %d %d %s" % (
                d, s.value, s.evolves_from, s.type1, s.type2, slot.get(d, 0), 1 if d in slot else 0,
                _cfg_name(s.name)))
        return "\n".join(out) + "\n"

    # -- the patch -----------------------------------------------------------------------
    def patched(self, pools):
        """The program with *pools* in place of its own (same size)."""
        self.check(pools)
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
        offs = {b: 8 * first[b] for b in (0, 1, 3)}
        counts = {0: n0, 2: n2, 13: n13}
        for kind, key, va in self.sites:
            o = self._p.va2off(va)
            w = struct.unpack_from("<I", buf, o)[0]
            if kind == "off":
                w = (w & ~(0xfff << 10)) | (offs[key] << 10)
            elif kind == "count":
                w = (w & ~(0xffff << 5)) | (counts[key] << 5)
            else:
                w = (w & ~(0xffff << 5)) | ((4 * counts[key]) << 5)
            struct.pack_into("<I", buf, o, w)
        return bytes(buf)


def _layout(pools):
    """``({biome: first row}, rows used)`` for *pools*: Forest, Lake, Desert, Mountain in
    that order (:data:`ORDER`), each after the first on a 16-byte boundary as the program's own arrays are
    (so the stock pools give the stock block back byte for byte)."""
    n13 = max(len(pools[1]), len(pools[3]))
    first, row = {}, 0
    for b, n in ((2, len(pools[2])), (0, len(pools[0])), (1, n13), (3, n13)):
        row += row & 1
        first[b] = row
        row += n
    return first, row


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
            "used": _layout(pools)[1], "room": TOTAL_ROWS, "species": d.stock_n,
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

def patch(pools, log=None, added=()):
    """A ``patch(raw, rel, first)`` callback for :func:`.spike3_settings._patch_in_place`
    that puts *pools* into each game program (the title's and a modes card's copy).
    *added*: the species the card's runtime adds (:func:`load_new`), which pools may name."""
    log = log or (lambda *a, **k: None)

    def run(raw, _rel, first):
        try:
            d = Dex(raw)
            d.add_species(added)
            new = d.patched(pools)
        except DexError as e:
            if first:
                raise
            return raw
        if first:
            log("Encounter pools: %s." % ", ".join(
                "%s %d" % (BIOMES[b], len(pools[b])) for b in ORDER))
        return new

    return run


def write(card, assets_dir, log=None, key_source=None, vol=None, whole=None):
    """Put the project's staged pools into the built card *card*; True when it did."""
    pools = load(assets_dir)
    if not pools:
        return False
    from . import spike3_settings
    run = patch(pools, log, load_new(assets_dir))
    if vol is not None:
        spike3_settings._patch_programs(vol, run, log or (lambda *a, **k: None), whole=whole)
    else:
        spike3_settings._patch_in_place(card, run, log=log, key_source=key_source)
    return True
