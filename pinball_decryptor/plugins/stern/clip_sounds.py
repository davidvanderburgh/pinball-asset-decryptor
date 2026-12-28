"""Which SOUNDS the game plays with each in-game clip, read off the game program (PAD-455).

A Spike 2 card stores no link between a clip and a sound file: Extract names a clip after the
scene element that references it and a sound after its master-directory record (``idxNNNN``).
The links are in the game program, three ways:

* ``record`` - the game's data keeps the clip and its sound together: a record holding the
  clip name's pointer and, 4 bytes on, the request (:func:`records`: ``clip_play(rec->name);
  sound_play(rec->sound)``, rampage1..22 -> 675..696), or a display effect's class whose
  virtuals answer the name and, three slots on, the sound (:func:`getters`);
* ``next`` - the code that names the clip asks for the sound right there: the last clip named
  before a constant-request call in the same function, within :data:`NEAR` instructions, else
  the first named after it. The sound calls are every call of a SOUND ENTRY with a constant
  request (:func:`sound_calls`), the entries every function that hands one of its own
  arguments on as the request a sound plays (:func:`sound_entries`): seeded from the build's
  port (``sound_worker``, ``sound_play``, ``sound_nth``, ``callout``, ``callout_nth``) when
  there is one, else from the request table's one reader no game code hands a request (the
  worker, :func:`table_readers`), then every function that passes one of its arguments on to
  an entry on some path (:func:`_flow`), close to its start (:data:`WRAPPER_MAX`), whose
  callers' constants there are request ids (:data:`IN_RANGE`). On all five port builds read
  (Godzilla Pro 1.15/1.16 and LE 1.16, Beatles, Deadpool) the request table alone finds every
  sound site the port names and the same calls;
* ``name`` - the one sound whose Sound Test name ends with the clip's name (:func:`named`: "SE
  GZ FX DE BRIDGEATTACK 1" for BridgeAttack_1);

and ``function`` (the call is in that function, nearer another clip's name). A clip with none of
the first three gets the sounds that MAY be its (PAD-592, the Video tab lists them as such):
``function``, ``names`` (several Sound Test names end with the clip's name: 6 of 16 played with
it) and ``part`` (the clip's name less its first parts names a few sounds: 5 of 5, :func:`maybe`).
A name holding the clip's name elsewhere was tried and dropped: 0 of 6 (a Japanese twin, a radio
line the game picks at random). A
clip a PAD build added as a random copy of another (``<name>__PadVar<k>``,
:mod:`.clip_variants`) plays in that clip's place, so it gets that clip's sounds. EMULATOR-PROVEN on Godzilla Premium/LE 1.16 (``docs/architecture/stern.md``):
pairs whose clip showed and whose request fired within a second of it, record 38 of 38, next 16
of 18, name 56 of 59; function 6 of 28, and the two kinds dropped here, a table's loader 1 of 23
and the same mode's code 17 of 478. PAD-624, on the clips handed a surface (``sound_census.c``'s V
lines): Uncanny X-Men Pro 0.98 record 5 of 5, next 11 of 14, function 9 of 42; Godzilla Pro 1.16
record 7 of 9, name 4 of 4, and the Xilien broadcast's scene clips (no video bank) 2 of 2, their
voice 2.5-3.2 s into the clip.

A request is named by the Sound Test (the menu's node id IS the request id, MODE_API.md item 150:
:func:`menu_names`) and, once Extract has written :data:`REQUESTS_TSV`, by the ``idx`` records
its sound ids resolve to (:func:`resolve_requests`, driven on the codec emulator the extract
boots anyway).

NOT FOUND: a request the code computes from parallel tables or a random pick (Godzilla's
BridgeAttack_N, fighter_awardN, Monster Zero's lock loops: about half of the display-effect
sounds that played with their clip), a sound played by a function the clip's code calls, a
request queued for later (``play_delayed``), and a clip's own audio track (7 of Deadpool's 99
clips carry one).
"""
from __future__ import annotations

import os
import re
import struct
from dataclasses import dataclass, field

#: bumped when what :func:`analyse` reads changes (a cached :class:`.clip_modes.CardClips` is
#: read again; 6: the sounds each mode's own code asks for, :attr:`SoundReading.modes`, PAD-1064;
#: 7: a table that numbers its clips and lists their sounds before the name, PAD-2661)
READ_REV = 7
#: the port sites that play a sound by request, its id in r0 (MODE_API.md)
SOUND_SITES = ("sound_worker", "sound_play", "sound_nth", "callout", "callout_nth")
#: how many wrappers deep the entries are followed past the seeds: a port names the game's own
#: sound functions, so one or two more (a title's helpers) are left; from the request table it
#: takes the worker -> sound_request_play -> callout chain
DEPTH_PORT = 2
DEPTH_LOCATED = 3
#: a wrapper hands its argument on within this many instructions of its start
WRAPPER_MAX = 200
#: how many instructions a function's prologue may run before its ``push``
PROLOGUE = 4
#: of a wrapper's callers with a constant in the request's register, how many must be a request id
IN_RANGE = 0.9
#: a call this many instructions from a clip's name, nearer it than any other clip's, is ``next``
NEAR = 48
#: passes of the per-function argument flow before it gives up on a fixed point
FLOW_PASSES = 16
#: where a clip's record holds the request played with it (bytes past the name's pointer)
REC_OFF = 4
#: clip pointers no further apart than this (bytes) are one table of records
REC_GAP = 64
#: the fewest letters and digits of a clip's name :func:`named` matches to a Sound Test name
NAME_MIN = 6
#: :func:`maybe`'s ``part``: the fewest letters and digits of what is left of a clip's name, and
#: the most sounds it may name
PART_MIN = 11
PART_MAX = 3
#: a table's numbers are taken for its records' own numbering only from this many records on
SERIAL_MIN = 5
#: how many vtable slots either side of a clip's name getter are tried for its sound's
GETTER_SLOTS = 4
HOWS = ("record", "next", "name", "function", "names", "part")
#: the kinds the emulator proved; a clip with one of them gets no ``names`` / ``part``
SURE = ("record", "next", "name")
_RANK = {h: i for i, h in enumerate(HOWS)}
#: Extract's sidecar: every request, the ``idx`` records it plays, its sound ids and Sound Test name
REQUESTS_TSV = "sound_requests.tsv"
_IDX_RE = re.compile(r"\bidx(\d{4,})\b")
#: a clip a PAD build added as a random copy of another (:data:`.clip_variants.NAME_FORMAT`)
_VARIANT_RE = re.compile(r"^(?P<base>.+)__PadVar\d+$")


# ---- the request table -----------------------------------------------------------------------
def request_table(raw, fragments):
    """``(count, [[sid, ...] per request], table VA, registry VA)`` of the game program *raw*,
    or ``(0, [], None, None)``. *fragments* is ``image.bin``'s fragment count
    (:func:`..info.container_counts`), which :func:`.spike2.sound_requests.locate_sound_requests`
    needs to tell the table from its look-alikes. The registry VA is where the build's
    ``{data_va, count, 20}`` triple for the table sits (None when it is not found)."""
    from .spike2.elf import parse_elf
    from .spike2.sound_requests import LIST_MAX, locate_sound_requests
    count, table = locate_sound_requests(raw, fragments)
    if not count:
        return 0, [], None, None
    segs, _r = parse_elf(raw)

    def off2va(o):
        for vaddr, foff, fsz, _m in segs:
            if foff <= o < foff + fsz:
                return vaddr + o - foff
        return None

    def va2off(va):
        for vaddr, foff, fsz, _m in segs:
            if vaddr <= va < vaddr + fsz:
                return foff + va - vaddr
        return None

    end = table + count * 20
    lists = []
    for req in range(count):
        sids = []
        # the sid list is the field that points past the record array (sound_requests.py)
        for w in struct.unpack_from("<5I", raw, table + req * 20):
            o = va2off(w) if w else None
            if o is None or o < end:
                continue
            for i in range(LIST_MAX):
                if o + 4 * i + 4 > len(raw):
                    break
                s = struct.unpack_from("<I", raw, o + 4 * i)[0]
                if s == 0:
                    break
                sids.append(s)
            break
        lists.append(sids)
    tva = off2va(table)
    reg = None
    key = struct.pack("<III", tva, count, 20)
    o = raw.find(key)
    while o >= 0:
        if o % 4 == 0:
            reg = off2va(o)
            break
        o = raw.find(key, o + 1)
    return count, lists, tva, reg


def menu_names(raw, lists):
    """``{request: Sound Test name}``: the menu's node id is the request id; a name is kept only
    where the menu's sid list is the request's own, list for list (``sound_map.py``), and never
    where the title left the entry on a placeholder sound (PAD-823, ``_placeholder_sids``)."""
    from .spike2 import sfx_names as SN
    t = SN._walk_menu_table(raw)
    if t is None:
        return {}
    ml, nl = t["lists"], len(t["lists"])
    found = []
    for p, name in enumerate(t["names"]):
        if not SN._is_sound_entry(name):
            continue
        nid = t["node_ids"].get(p)
        if nid is None or not 0 <= nid < len(lists):
            continue
        li = (nl - 1) - nid
        if 0 <= li < nl and ml[li] == lists[nid]:
            found.append((nid, ml[li][-1] if ml[li] else None, name.strip()))
    parked = SN._placeholder_sids([(sid, name) for _nid, sid, name in found if sid is not None])
    return {nid: name for nid, sid, name in found if sid not in parked}


# ---- where the sound functions are -----------------------------------------------------------
def port_seeds(prog, game, version):
    """``({VA: name}, port path)``: the build's port's sound sites whose two instruction words
    are this program's (a port made on another build names nothing here)."""
    try:
        from . import mode_runtime as MR
        path = MR.port_file(game, version)
    except Exception:                                       # noqa: BLE001 - no port, no seeds
        path = None
    seeds = {}
    if not path:
        return seeds, ""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return seeds, ""
    for line in lines:
        p = line.split()
        if len(p) < 5 or p[0] != "site" or p[1] not in SOUND_SITES:
            continue
        try:
            va, w0, w1 = int(p[2], 0), int(p[3], 0), int(p[4], 0)
        except ValueError:
            continue
        if prog.in_text(va) and prog.word(va) == w0 and prog.word(va + 4) == w1:
            seeds[va] = seeds[va] + "/" + p[1] if va in seeds else p[1]
    return seeds, path


def table_readers(prog, table_va, registry_va=None):
    """``{function VA: "request table"}``: the functions whose code makes the request table's
    address (a field of it, or its registry triple's), the sound worker among them."""
    vals = {table_va + 4 * k for k in range(5)}
    if registry_va is not None:
        vals |= {registry_va + 4 * k for k in range(3)}
    out = {}
    for v in sorted(vals):
        for site in prog.references(v):
            if prog.in_text(site):
                out.setdefault(_start_of(prog, site), "request table")
    return out


def _start_of(prog, va):
    """The start of the function holding *va*: the nearer of the last ``push {..., lr}`` and the
    last ``bl`` target at or before it (a leaf wrapper such as ``sound_request_play`` pushes
    nothing); a ``bl`` target up to :data:`PROLOGUE` instructions before the push, with nothing
    ending a function between, when the push is the nearer (``callout`` makes and reads a global
    before its push: Godzilla Pro 1.16 0x187f44, push at +12)."""
    import numpy as np
    from . import stock_scan as S
    prog._ensure()
    a = prog.func_start(va)
    k = int(np.searchsorted(prog._bl_tgt, va, "right")) - 1
    b = int(prog._bl_tgt[k]) if k >= 0 else 0
    if a < b <= va and prog.in_text(b):
        return b
    k = int(np.searchsorted(prog._bl_tgt, a, "left")) - 1
    b = int(prog._bl_tgt[k]) if k >= 0 else 0
    if a - 4 * PROLOGUE <= b < a and prog.in_text(b) and not any(
            S.ends_flow(S.decode(prog.word(v), v)) for v in range(b, a, 4)):
        return b
    return a


class _Calls:
    """Every ``bl`` and leaving ``b`` to a function, indexed once."""

    def __init__(self, prog):
        import numpy as np
        prog._ensure()
        w = prog.tw
        isb = ((w & 0x0F000000) == 0x0A000000) & ((w >> 28) != 0xF)
        sites = np.nonzero(isb)[0]
        tg = prog._tgt[sites]
        order = np.argsort(tg, kind="stable")
        self.prog, self.np = prog, np
        self._b_tgt, self._b_site = tg[order], sites[order]

    def to(self, target):
        """VAs of every call of *target*: its ``bl`` sites, and the ``b`` sites outside it."""
        prog, np = self.prog, self.np
        out = list(prog.callers(target))
        lo = np.searchsorted(self._b_tgt, target, "left")
        hi = np.searchsorted(self._b_tgt, target, "right")
        for i in self._b_site[lo:hi].tolist():
            site = prog.tlo + 4 * i
            if _start_of(prog, site) != target:
                out.append(site)
        return sorted(out)


# ---- which argument a function hands on --------------------------------------------------------
_EMPTY = frozenset()
_EXTEND = {0x6A, 0x6B, 0x6E, 0x6F}          # sxtb sxth uxtb uxth


def _move_of(w, d):
    """``(rd, rm)`` when the instruction copies a register into another (mov, a shift by an
    immediate, an add or sub of 0, a zero or sign extension), else None. A request id is a u16
    (a channel holds it at +184), so the copies a compiler makes of one are these."""
    if d[0] == "movr":
        return d[1], d[2]
    if d[0] in ("addi", "subi") and d[3] == 0 and d[2] != 15:
        return d[1], d[2]
    if d[0] == "other" and w is not None:
        if (w & 0x0FEF0010) == 0x01A00000:                   # mov rd, rm, <shift> #imm
            return (w >> 12) & 0xF, w & 0xF
        if (w >> 20) & 0xFF in _EXTEND and (w >> 16) & 0xF == 0xF and (w & 0xFF0) == 0x070:
            return (w >> 12) & 0xF, w & 0xF
    return None


def _step(st, w, d):
    """The state after one instruction: ``{register or ("sp", offset): the entry arguments it
    may hold}``. A conditional write keeps what was there too (the other path)."""
    kind, cond = d[0], d[-1] != 0xE
    new = dict(st)

    def put(k, v):
        if cond:
            v = v | st.get(k, _EMPTY)
        if v:
            new[k] = v
        else:
            new.pop(k, None)

    mv = _move_of(w, d)
    if mv is not None:
        put(mv[0], st.get(mv[1], _EMPTY))
    elif kind == "stri" and d[2] == 13:
        put(("sp", d[3]), st.get(d[1], _EMPTY))
    elif kind == "ldri" and d[2] == 13:
        put(d[1], st.get(("sp", d[3]), _EMPTY))
    elif kind in ("bl", "blx"):
        if not cond:
            for r in (0, 1, 2, 3, 12, 14):
                new.pop(r, None)
    elif kind in ("movw", "movt", "mov", "mvn", "ldrlit", "andsi", "addi", "subi", "ldri"):
        put(d[1], _EMPTY)
    elif kind == "strd" and d[4]:
        put(d[2], _EMPTY)
    elif kind == "other":
        for r in d[1]:
            put(r, _EMPTY)
    return new


def _join(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, _EMPTY) | v
    return out


def _extent(prog, start):
    """:func:`.stock_scan.function_extent`, read on past a ``push`` that ends a prologue (it
    stops at a push after the start: the next function's, as a rule)."""
    from . import stock_scan as S
    end, lits = S.function_extent(prog, start)
    if end - start <= 4 * PROLOGUE and S.decode(prog.word(end), end)[0] == "pushlr":
        end, more = S.function_extent(prog, end)
        lits = lits | more
    return end, lits


def _flow(prog, start, upto=None):
    """``{call VA: {r0..r3: the function's own arguments (0..3) the register may hold there}}``
    for every call (``bl``, ``blx``, a ``b`` that leaves) in the function at *start*, read no
    further than *upto*. A MAY reading: a value one path changes and another does not is still
    the argument, so ``callout``'s swap of an English request for its Japanese sibling, on one
    path, still hands the request on."""
    from . import stock_scan as S
    end, lits = _extent(prog, start)
    stop = end if upto is None else min(end, upto + 4)
    vas = [va for va in range(start, stop, 4) if va not in lits]
    ins, succ, leaves = {}, {}, set()
    for i, va in enumerate(vas):
        w = prog.word(va)
        d = S.decode(w, va)
        ins[va] = (w, d)
        inside = d[0] == "b" and start <= d[1] < end and not (
            d[-1] == 0xE and S.tail_branch(prog, start, va, d[1]))
        nxt = []
        if not S.ends_flow(d) and i + 1 < len(vas):
            nxt.append(vas[i + 1])
        if inside:
            nxt.append(d[1])
        succ[va] = nxt
        if d[0] in ("bl", "blx") or (d[0] == "b" and not inside):
            leaves.add(va)
    state = {start: {r: frozenset((r,)) for r in range(4)}}
    calls = {}
    for _n in range(FLOW_PASSES):
        changed = False
        for va in vas:
            st = state.get(va)
            if st is None:
                continue
            w, d = ins[va]
            if va in leaves:
                calls[va] = {r: st.get(r, _EMPTY) for r in range(4)}
            out = _step(st, w, d)
            for n in succ[va]:
                cur = state.get(n)
                new = out if cur is None else _join(cur, out)
                if new != cur:
                    state[n] = new
                    changed = True
        if not changed:
            break
    return calls


def _const(prog, site, reg):
    """The constant in *reg* at the call *site*, or None: the few instructions before it, then
    the function's own tracker (:func:`.stock_scan.track`) for one made further back."""
    from . import stock_scan as S
    n = min(12, (site - _start_of(prog, site)) // 4)       # never into the function before
    v = prog.const_before(site, reg, n=n) if n > 0 else None
    if v is not None:
        return v
    try:
        facts = prog.facts(prog.func_start(site))
    except Exception:                                       # noqa: BLE001 - unreadable: unknown
        return None
    for c in facts.calls:
        if c["va"] == site:
            a = c["args"].get(S.REG[reg])
            return a.v if isinstance(a, S.Val) else None
    return None


# ---- the sound entries and their calls ---------------------------------------------------------
@dataclass
class Entry:
    """A function that plays the sound request in one of its argument registers."""
    name: str                 # the port's name for it, or how it was found
    reg: int = 0              # the register the request is in
    sites: int = 0            # its calls
    const: int = 0            # ... with a constant in that register
    requests: int = 0         # ... that is a request id

    def plausible(self):
        return not self.const or self.requests >= IN_RANGE * self.const

    def to_json(self):
        return [self.name, self.reg, self.sites, self.const, self.requests]


def _tally(prog, calls, va, entry, count):
    sites = calls.to(va)
    vals = [_const(prog, s, entry.reg) for s in sites]
    vals = [v for v in vals if v is not None]
    entry.sites, entry.const = len(sites), len(vals)
    entry.requests = sum(1 for v in vals if 0 <= v < count)
    return entry


def sound_entries(prog, seeds, count, depth=DEPTH_PORT, trust=True):
    """``{function VA: Entry}``: the *seeds* (``{VA: name}``, each taking its request in r0;
    kept as they are when *trust*, else only the ones no caller hands a constant: the sound
    worker is reached only through the request functions (MODE_API.md: its 9 callers are every
    ``sound_request_*`` and ``callout_*``), and a reader of the request table that game code
    hands a request is a query (``sound_request_variants``: Godzilla Pro 1.16 0x2ad4e0 counts
    1285's variants before ``callout_nth`` plays one) - or, when that leaves none, the ones
    whose callers' constants look like requests), and every function that hands one of its
    arguments on to an entry, *depth* wrappers deep."""
    calls = _Calls(prog)
    flows = {}
    entries = {}
    tallied = {va: _tally(prog, calls, va, Entry(name, 0), count) for va, name in seeds.items()}
    for va, e in tallied.items():
        if trust or not e.const:
            entries[va] = e
    if not entries:
        entries = {va: e for va, e in tallied.items() if e.plausible()}
    frontier = list(entries)
    for _d in range(depth):
        cand = {}
        for va in frontier:
            k = entries[va].reg
            for site in calls.to(va):
                f = _start_of(prog, site)
                if f in entries or f in cand or site - f > 4 * WRAPPER_MAX:
                    continue
                n = min(12, (site - f) // 4)
                if n > 0 and prog.const_before(site, k, n=n) is not None:
                    continue                    # game code asking for one sound: no wrapper
                if f not in flows:
                    try:
                        flows[f] = _flow(prog, f, upto=f + 4 * WRAPPER_MAX)
                    except Exception:                       # noqa: BLE001 - unreadable code
                        flows[f] = {}
                args = (flows[f].get(site) or {}).get(k, _EMPTY)
                if len(args) == 1:
                    cand[f] = Entry("0x%x > %s" % (f, entries[va].name.split(" > ")[-1]),
                                    next(iter(args)))
        new = {}
        for f, e in cand.items():
            _tally(prog, calls, f, e, count)
            if e.plausible():
                new[f] = e
        entries.update(new)
        frontier = list(new)
        if not frontier:
            break
    return entries


@dataclass
class Call:
    """One place the game asks for a sound by a constant request."""
    at: int                   # VA of the call
    fn: int                   # the function it is in
    request: int
    entry: str                # the sound function it calls


def sound_calls(prog, entries, count):
    """Every :class:`Call` of an entry with a constant request id, in address order."""
    calls = _Calls(prog)
    out = []
    for va, e in entries.items():
        for site in calls.to(va):
            v = _const(prog, site, e.reg)
            if v is not None and 0 <= v < count:
                out.append(Call(site, _start_of(prog, site), v, e.name))
    out.sort(key=lambda c: (c.at, c.request))
    return out


# ---- a clip's places and its sounds ------------------------------------------------------------
def _places(prog, ref):
    """``[(function VA, VA of the instruction naming the clip)]`` for one
    :class:`.clip_modes.Ref` in the code: the ``movw`` of a pair, the ``ldr`` of a literal. A
    pointer in a data table is :func:`records`' (the code that merely loads the table plays
    the clip's sound 1 time in 23: PAD-455's emulator census)."""
    from . import progreloc
    if ref.kind in (progreloc.KIND_A32, progreloc.KIND_T32):
        return [(_start_of(prog, ref.at), ref.at)]
    if prog.in_text(ref.at):
        return [(_start_of(prog, v), v) for v in prog.literal_loads(ref.at)]
    return []


def _nearest(at, places):
    """The clip of *places* (``[(VA, clip)]``, one function's) a call at *at* goes with: the
    last one named before the call within :data:`NEAR` instructions, else the first one named
    after it within that. Before wins because the code that plays a clip then its sound names
    the NEXT clip right after the sound (``clip("A"); callout(3); clip("B")``: 3 is A's, though
    B's name is the nearer)."""
    before = [p for p in places if at - 4 * NEAR <= p[0] <= at]
    if before:
        return max(before, key=lambda p: (p[0], p[1]))[1]
    after = [p for p in places if at < p[0] <= at + 4 * NEAR]
    if after:
        return min(after, key=lambda p: (p[0], p[1]))[1]
    return None


def _column(pairs):
    """Whether ``[(clip, number)]`` read off one column of the game's data are sounds: a number
    per clip, at least 3 numbers for every 4 clips (two of Jaws' FishFinder clips share 1003; a
    flag column holds 1 for all of them)."""
    clips = {c for c, _v in pairs}
    return bool(clips) and 4 * len({v for _c, v in pairs}) >= 3 * len(clips)


def _returns(prog, va):
    """The constant a leaf function at *va* returns (``mov``/``movw r0`` [+ ``movt r0``],
    ``bx lr``), or None."""
    from . import stock_scan as S
    w = [prog.word(va + 4 * k) for k in range(3)]
    if None in w:
        return None
    d0 = S.decode(w[0], va)
    if d0[0] not in ("mov", "movw") or d0[1] != 0 or d0[-1] != 0xE:
        return None
    if w[1] == _BX_LR:
        return d0[2]
    d1 = S.decode(w[1], va + 4)
    if d1[0] == "movt" and d1[1] == 0 and d1[-1] == 0xE and w[2] == _BX_LR:
        return d1[2] << 16 | d0[2]
    return None


_BX_LR = 0xE12FFF1E


def getters(prog, raw, refs, count):
    """``{clip: [(request, getter VA)]}``: a display effect's class answers its clip and its
    sound through virtuals, ``name() { return "adv_fighter2"; }`` and, :data:`GETTER_SLOTS` on in
    the class's vtable, ``sound() { return 538; }`` (Godzilla LE 1.16 0x159940, played through
    0x41bcc). Every vtable slot near the name's getter is tried; one whose constant getters
    are request ids for at least 3 clips and :func:`_column` takes is the sound's (slot +3 on
    Godzilla and Jaws: 28 and 22 clips; slot +2 holds a flag)."""
    import numpy as np
    from . import progreloc
    named = {}
    for clip, rs in refs.items():
        for r in rs:
            if r.kind == progreloc.KIND_A32 and _returns(prog, r.at) is not None:
                named[r.at] = clip
    if not named:
        return {}
    words = np.frombuffer(raw, dtype="<u4", count=len(raw) // 4)
    hits = np.nonzero(np.isin(words, np.array(sorted(named), dtype=np.uint32)))[0].tolist()
    by_slot = {}
    for i in hits:
        clip = named[int(words[i])]
        for k in range(-GETTER_SLOTS, GETTER_SLOTS + 1):
            if k == 0 or not 0 <= i + k < len(words):
                continue
            f = int(words[i + k])
            v = _returns(prog, f) if prog.in_text(f) else None
            if v is not None and 0 < v < count:
                by_slot.setdefault(k, []).append((clip, v, f))
    out = {}
    for k, got in by_slot.items():
        if len({c for c, _v, _f in got}) >= 3 and _column([(c, v) for c, v, _f in got]):
            for clip, v, f in got:
                if (v, f) not in out.get(clip, ()):
                    out.setdefault(clip, []).append((v, f))
    return out


def _serial(values):
    """Whether *values* (a column's, one per record) only NUMBER the records: all different,
    starting at 0-2 with next to no holes. Dungeons and Dragons Pro 1.11's scene table numbers
    its 122 scenes 0-121, in no order; Deadpool Pro 1.16's jukebox its loops 1-7. A build's
    first few requests are its test tones, so sounds never look like this."""
    vals = set(values)
    return (len(values) >= SERIAL_MIN and len(vals) == len(values) and min(vals) <= 2
            and 5 * len(vals) >= 4 * (max(vals) - min(vals) + 1))


def _scene_lists(prog, run, count, off):
    """``[(clip, [(request, VA), ...])]`` of a table numbered by :func:`_serial`'s column, in the
    order the game plays them, or ``[]``. Its record is ``{number; u16 request[]; name}`` (Dungeons
    and Dragons Pro 1.11 0x6392a0, four requests each, 0 = none; the code at 0x6f3ec loads all
    four into the scene), so the number after a name is the NEXT record's and the sounds are
    before the name. *run* is ``[(name VA, clip)]``."""
    if len(run) < 2:
        return []
    size = min(b[0] - a[0] for a, b in zip(run, run[1:]))
    if size <= off + 4:                             # a number and a name: no room for sounds
        return []
    if not _serial([(prog.word(at - size + off) or 0) for at, _c in run]):
        return []
    out, bad = [], 0
    for at, clip in run:
        got = []
        for va in range(at - size + off + 4, at, 2):
            w = prog.word(va & ~3)
            v = ((w or 0) >> (8 * (va & 2))) & 0xFFFF
            if not v:
                continue
            if v >= count:
                bad += 1
                break
            if v not in [r for r, _va in got]:
                got.append((v, va))
        else:
            if got:
                out.append((clip, got))
    if bad * 10 > len(run) or 2 * len(out) < len(run):
        return []
    return out


def records(prog, refs, count, off=REC_OFF):
    """``{clip: [(request, record VA)]}``: the data records that hold a clip's name and, at
    :data:`REC_OFF`, the request the code plays with it (Godzilla LE 1.16 0x1260d0:
    ``clip_play(rec->name)`` then ``sound_play(rec->sound)``, the Xilien table at 0x642828;
    rampage1..22 hold 675..696, "DE RAMPAGE1..22"). The word there is no address and its low
    half a request id. A table (clip pointers no more than :data:`REC_GAP` bytes apart, each gap
    a multiple of the first: Deadpool's Megakrakolodonus table skips a record) is a column of
    sounds only where most of its records hold one and :func:`_column` takes it
    (``ATTRACT_LOOP_IC`` and ``_BW`` both hold 1: a flag). A column that numbers the records
    (:func:`_serial`) is no sounds either: such a table's are read by :func:`_scene_lists`, each
    ``(request, VA, its place in the scene's list)``."""
    from . import progreloc
    rows = sorted((r.at, clip) for clip, rs in refs.items() for r in rs
                  if r.kind not in (progreloc.KIND_A32, progreloc.KIND_T32)
                  and not prog.in_text(r.at))
    out = {}
    i = 0
    while i < len(rows):
        j = i + 1
        stride = rows[j][0] - rows[i][0] if j < len(rows) else 0
        while j < len(rows) and 0 < rows[j][0] - rows[j - 1][0] <= REC_GAP and stride and (
                rows[j][0] - rows[j - 1][0]) % stride == 0:
            j += 1
        got = []
        for at, clip in rows[i:j]:
            w = prog.word(at + off)
            if w is None or prog.is_address(w) or not 0 < (w & 0xFFFF) < count:
                continue
            got.append((at, clip, w & 0xFFFF))
        nums = [v for _a, _c, v in got]
        if _serial(nums) or _serial(nums[:-1]):     # the word after the last record is not the table's
            for clip, lst in _scene_lists(prog, rows[i:j], count, off):
                have = out.setdefault(clip, [])
                have.extend((v, va, k) for k, (v, va) in enumerate(lst))
        elif 2 * len(got) >= j - i and _column([(c, v) for _a, c, v in got]):
            for at, clip, v in got:
                if (v, at) not in out.get(clip, ()):
                    out.setdefault(clip, []).append((v, at))
        i = j
    return out


def named(names, menu):
    """``{clip: [request]}``: the sound whose Sound Test name (*menu*, :func:`menu_names`) ends
    with the clip's name, from a word start, letters and digits only: "SE GZ FX DE BRIDGEATTACK
    1" for BridgeAttack_1, "SE JAWS BOUNTYHUNT LOOP 1" for bountyhunt_loop_1. Only a name ONE
    sound ends with (the emulator census: 56 of 59 such pairs played with their clip, 4 of 13
    where several did - intro3's "...INTRO 3" voice lines of other rules), and none shorter
    than :data:`NAME_MIN`."""
    ends = {}
    for r, n in menu.items():
        words = re.findall(r"[A-Za-z0-9]+", n)
        for k in range(len(words)):
            tail = _norm("".join(words[k:]))
            if len(tail) >= NAME_MIN:
                ends.setdefault(tail, set()).add(r)
    out = {}
    for c in names:
        got = ends.get(_norm(c))
        if got and len(got) == 1:
            out[c] = sorted(got)
    return out


def maybe(names, menu):
    """``{clip: [(request, how)]}``, the sounds that MAY be a clip's (the Video tab says so):
    ``names`` where several Sound Test names end with the clip's name (:func:`named` takes only
    one: "SE GZ FX DE SHOOT AGAIN" and "SE GZ VO GAME SHOOT AGAIN" for shoot_again), letters and
    digits only and none shorter than :data:`NAME_MIN`; and, for a clip whose whole name no
    Sound Test name holds, ``part``: the clip's name less its first parts names at most
    :data:`PART_MAX` sounds, as whole words of at least :data:`PART_MIN` letters ("SE GZ FX DE
    MONSTER ZERO JACKPOTBUILD1" for m0_jackpotbuild1; a short rest such as "attack2" names
    sounds of every mode)."""
    ends, runs = {}, {}
    for r, n in menu.items():
        words = re.findall(r"[A-Za-z0-9]+", n)
        for i in range(len(words)):
            for j in range(i + 1, len(words) + 1):
                key = _norm("".join(words[i:j]))
                if len(key) >= NAME_MIN:
                    (ends if j == len(words) else runs).setdefault(key, set()).add(r)
    out = {}
    for c in names:
        key = _norm(c)
        end = ends.get(key) or set()
        got = [(r, "names") for r in sorted(end)] if len(end) > 1 else []
        if not end and not runs.get(key):
            parts = [p for p in re.split(r"[^A-Za-z0-9]+", c) if p]
            for k in range(1, len(parts)):
                rest = _norm("".join(parts[k:]))
                if len(rest) < PART_MIN:
                    break
                hit = (ends.get(rest) or set()) | (runs.get(rest) or set())
                if hit:
                    if len(hit) <= PART_MAX:
                        got = [(r, "part") for r in sorted(hit)]
                    break
        if got:
            out[c] = got
    return out


def base_clip(name):
    """The clip a PAD build's random copy ``<name>__PadVar<k>`` stands in for, else None."""
    m = _VARIANT_RE.match(name or "")
    return m.group("base") if m else None


def _norm(s):
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def pair(prog, refs, calls, count=0, raw=None, extra=None, maybes=None):
    """``{clip name: [[request, how, gap, VA], ...]}``, best first (:data:`HOWS`; *gap* in
    instructions, for a scene's list of sounds the place in it, -1 where there is none; VA = the call's, the record's or the getter's, 0 for
    ``name``). *refs* is :func:`.clip_modes.clip_refs`' reading, *calls* :func:`sound_calls`';
    *count* (the build's requests) adds ``record``: the clip's data records (:func:`records`)
    and, with the program's bytes *raw*, its class's sound getter (:func:`getters`); *extra*
    (``{clip: [request]}``, :func:`named`'s) adds ``name``; *maybes* (:func:`maybe`'s) adds
    ``names`` and ``part`` to a clip with none of :data:`SURE`."""
    places_of, records_of = _places, records
    if getattr(prog, "a64", False):                 # PAD-2000: a Spike 3 program
        from . import clip_sounds64 as C64
        places_of, records_of = C64.places, C64.records
    by_fn = {}
    for c in calls:
        by_fn.setdefault(c.fn, []).append(c)
    places, fn_places = {}, {}
    for clip, rs in refs.items():
        pl = []
        for r in rs:
            for fn, va in places_of(prog, r):
                pl.append((fn, va))
                fn_places.setdefault(fn, []).append((va, clip))
        places[clip] = pl
    nearest = {}
    for fn, cs in by_fn.items():
        ps = fn_places.get(fn)
        if not ps:
            continue
        for c in cs:
            got = _nearest(c.at, ps)
            if got is not None:
                nearest[c.at] = got
    recs = records_of(prog, refs, count) if count else {}
    if count and raw is not None:
        got_of = (C64.getters(prog, refs, count) if getattr(prog, "a64", False)
                  else getters(prog, raw, refs, count))
        for clip, got in got_of.items():
            recs.setdefault(clip, []).extend(got)
    extra = extra or {}
    maybes = maybes or {}
    out = {}
    for clip in sorted(set(places) | set(recs) | set(extra) | set(maybes)):
        got = {}

        def keep(req, how, gap, at):
            cur = got.get(req)
            key = (_RANK[how], gap if gap >= 0 else 1 << 30)
            if cur is None or key < (_RANK[cur[1]], cur[2] if cur[2] >= 0 else 1 << 30):
                got[req] = [req, how, gap, at]

        for req, at, *place in recs.get(clip, ()):
            keep(req, "record", place[0] if place else -1, at)
        for fn, va in places.get(clip, ()):
            for c in by_fn.get(fn, ()):
                keep(c.request, "next" if nearest.get(c.at) == clip else "function",
                     abs(c.at - va) // 4, c.at)
        for req in extra.get(clip, ()):
            keep(req, "name", -1, 0)
        if not any(p[1] in SURE for p in got.values()):
            for req, how in maybes.get(clip, ()):
                keep(req, how, -1, 0)
        if got:
            out[clip] = sorted(got.values(), key=lambda p: (
                _RANK[p[1]], p[2] if p[2] >= 0 else 1 << 30, p[0]))
    return out


# ---- the reading -------------------------------------------------------------------------------
@dataclass
class SoundReading:
    """What :func:`analyse` read: each clip's sounds, and how the sound functions were found."""
    origin: str = ""          # "port" (the build's port named them), "located", "" (not found)
    port: str = ""            # the port file, for "port"
    count: int = 0            # the build's sound requests
    entries: dict = field(default_factory=dict)   # function VA -> Entry.to_json()
    calls: int = 0            # calls with a constant request
    pairs: dict = field(default_factory=dict)     # clip -> [[request, how, gap, call VA]]
    names: dict = field(default_factory=dict)     # request -> Sound Test name (paired ones)
    sids: dict = field(default_factory=dict)      # request -> [sid] (paired ones)
    note: str = ""            # why there is nothing, in words
    #: PAD-1064: mode -> [[request, call VA, calls]], the sounds the mode's own code asks for by a fixed
    #: number (:func:`mode_calls`), first call first; the Modes tab's How it works lists them
    modes: dict = field(default_factory=dict)

    def sounds_of(self, clip):
        """``[{request, how, gap, at, name, sids}]`` for *clip*, best first."""
        return [{"request": r, "how": how, "gap": gap, "at": at,
                 "name": self.names.get(r, ""), "sids": list(self.sids.get(r, ()))}
                for r, how, gap, at in self.pairs.get(clip, ())]

    def to_json(self):
        return {"rev": READ_REV, "origin": self.origin, "port": self.port, "count": self.count,
                "entries": {"%d" % k: v for k, v in self.entries.items()}, "calls": self.calls,
                "pairs": self.pairs, "names": {"%d" % k: v for k, v in self.names.items()},
                "sids": {"%d" % k: v for k, v in self.sids.items()}, "note": self.note,
                "modes": self.modes}

    @classmethod
    def from_json(cls, d):
        d = d or {}
        return cls(d.get("origin", ""), d.get("port", ""), int(d.get("count") or 0),
                   {int(k): list(v) for k, v in (d.get("entries") or {}).items()},
                   int(d.get("calls") or 0),
                   {k: [list(p) for p in v] for k, v in (d.get("pairs") or {}).items()},
                   {int(k): v for k, v in (d.get("names") or {}).items()},
                   {int(k): list(v) for k, v in (d.get("sids") or {}).items()},
                   d.get("note", ""),
                   {k: [list(p) for p in v] for k, v in (d.get("modes") or {}).items()})


def analyse(elf, names, fragments, game="", version="", refs=None, ctx=None):
    """:class:`SoundReading` of the game program *elf* (bytes) for the clip *names*.

    *fragments* is ``image.bin``'s fragment count; *game* and *version* find the build's port.
    *refs* (``{clip: [Ref]}``) and *ctx* (its ``prog``, :func:`.clip_modes.analyse`'s) are
    reused when given. Read-only; never raises on a program it can't read."""
    from . import clip_modes as CM
    from . import stock_scan as S
    raw = bytes(elf)
    out = SoundReading()
    ctx = ctx or {}
    prog = ctx.get("prog")
    if prog is None:
        try:
            prog = S.Program(raw)
        except S.ScanError as e:
            out.note = "the game program could not be read (%s)" % e
            return out
    count, lists, tva, rva = request_table(raw, fragments) if fragments else (0, [], None, None)
    if not count:
        out.note = "the game's table of sound requests was not found"
        return out
    out.count = count
    seeds, port = port_seeds(prog, game, version) if game and version else ({}, "")
    if seeds:
        out.origin, out.port, depth, trust = "port", port, DEPTH_PORT, True
    else:
        seeds = table_readers(prog, tva, rva)
        out.origin, depth, trust = "located", DEPTH_LOCATED, False
    entries = sound_entries(prog, seeds, count, depth=depth, trust=trust) if seeds else {}
    if not entries:
        out.origin = out.port = ""
    out.entries = {va: e.to_json() for va, e in entries.items()}
    calls = sound_calls(prog, entries, count) if entries else []
    out.calls = len(calls)
    if refs is None:
        refs = CM.clip_refs(prog, raw, names)
    menu = menu_names(raw, lists)
    out.pairs = pair(prog, refs, calls, count, raw, named(names, menu), maybe(names, menu))
    # a PAD build's random copy plays in its clip's place (:func:`base_clip`)
    for clip in names:
        base = base_clip(clip)
        if base in out.pairs and not any(p[1] in SURE for p in out.pairs.get(clip, ())):
            out.pairs[clip] = [list(p) for p in out.pairs[base]]
    if ctx.get("owners") is not None:
        out.modes = mode_calls(calls, ctx["owners"])
    paired = sorted({p[0] for ps in out.pairs.values() for p in ps}
                    | {p[0] for ps in out.modes.values() for p in ps})
    out.names = {r: menu[r] for r in paired if r in menu}
    out.sids = {r: list(lists[r]) for r in paired}
    if not out.pairs:
        out.note = ("the game's sound functions were not found in its program" if not entries
                    else "no clip's code asks for a sound by a fixed number")
    return out


def mode_calls(calls, owners):
    """``{mode: [[request, call VA, calls]]}``: each :class:`Call` given the mode whose code it is in by
    *owners* (:class:`.clip_modes._Owners`, :class:`.clip_files.FileOwners`), one row per request in the
    order the mode's code first asks for it, with how many calls ask for it. A call that is no one mode's
    (main play, attract, code several modes share) is left out."""
    out = {}
    for c in calls:
        mode = owners.of_code(c.at)[0]
        if not mode:
            continue
        rows = out.setdefault(mode, {})
        if c.request in rows:
            rows[c.request][2] += 1
        else:
            rows[c.request] = [c.request, c.at, 1]
    return {m: sorted(rows.values(), key=lambda r: r[1]) for m, rows in out.items()}


# ---- a request's sounds ------------------------------------------------------------------------
def resolve_requests(emu, params, lists, fw=None, also=None, ceiling=None):
    """``{request: [idx, ...]}``: the master-directory records (Extract's ``idxNNNN.wav``) each
    request's sound ids resolve to, through the firmware's own ``get_asset_descriptor`` on the
    booted codec emulator *emu* (the chain :mod:`.spike2.sfx_names` names the Sound Test's
    sounds by). *params* is ``derive_params``' (rows carry ``key0``). A sound id of another
    category's bank (a licensed song) names no cat-0 record and is left out.

    Each sound id counts by its descriptor's primary record. A dict *also* is filled with
    ``{request: [idx, ...]}`` of the records the request plays as a LATER part of a multi-part
    descriptor (:func:`.spike2.sfx_names._part_idxs`), which the Audio tab needs to tell a
    sound the game never asks for (PAD-635).

    With *ceiling* (the bank's fragment count) every sound id up to it is resolved first, so
    each descriptor is read only as far as the next one starts: the resolver's window runs on
    into it, and its records are not this request's (PAD-636: on Led Zeppelin Pro 1.22 sid
    470's window carries sid 471's record)."""
    from .spike2 import sfx_names as SN
    from .engine import _descriptor_extents
    key0 = {p["key0"]: p["idx"] for p in params if p.get("key0") is not None}
    if not key0:
        return {}
    resolver, buf = SN._find_resolver(emu, fw)
    if resolver is None:
        return {}
    seen = {}
    if ceiling:
        for sid in range(int(ceiling) + 1):
            r = SN.resolve_descriptor(emu, resolver, buf, sid)
            if r is not None:
                seen[sid] = (r[0], r[2])
    extents = _descriptor_extents([d0 for d0, _d in seen.values()], SN.DESC_WINDOW)
    by_sid, out = {}, {}
    for req, sids in enumerate(lists):
        got, more = [], []
        for sid in sids:
            if sid not in by_sid:
                if sid in seen:
                    d0, desc = seen[sid]
                    by_sid[sid] = SN._part_idxs(desc, key0, extents[d0])
                else:
                    desc = SN._try_resolve(emu, resolver, buf, sid)
                    by_sid[sid] = SN._part_idxs(desc, key0) if desc else []
            parts = by_sid[sid]
            if parts and parts[0] not in got:
                got.append(parts[0])
            more.extend(i for i in parts[1:] if i not in more)
        if got:
            out[req] = got
        more = [i for i in more if i not in got]
        if more and also is not None:
            also[req] = more
    return out


def write_requests(path, lists, idx_of, names, also=None):
    """Write :data:`REQUESTS_TSV`: one row per request, ``request idx sids name also``
    (*also*: :func:`resolve_requests`' later parts; ``None`` writes the column-less file of an
    extract that did not resolve them)."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("# The game's sound requests (what its code asks for by number) and the sounds\n"
                "# each plays: idx = audio/idxNNNN.wav, sids = its sound ids, name = its Sound\n"
                "# Test name, also = the sounds it plays as later parts of a multi-part sound.\n"
                "# Written by Extract; the Video and Audio tabs read it.\n")
        f.write("request\tidx\tsids\tname%s\n" % ("\talso" if also is not None else ""))
        for req, sids in enumerate(lists):
            f.write("%d\t%s\t%s\t%s" % (req, ",".join("%d" % i for i in idx_of.get(req, ())),
                                        ",".join("%d" % s for s in sids),
                                        (names.get(req) or "").replace("\t", " ")))
            if also is not None:
                f.write("\t" + ",".join("%d" % i for i in also.get(req, ())))
            f.write("\n")
    os.replace(tmp, path)


def read_requests(project):
    """``{request: {"idx": [...], "name": str, "also": [...] or None}}`` from the project's
    :data:`REQUESTS_TSV` (``{}`` when the extract predates it; ``also`` is ``None`` when the
    file predates that column)."""
    out = {}
    has_also = False
    try:
        with open(os.path.join(project, REQUESTS_TSV), encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                if line.startswith("request\t"):
                    has_also = "also" in line.rstrip("\r\n").split("\t")[4:]
                    continue
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) < 4 or not cols[0].isdigit():
                    continue
                out[int(cols[0])] = {
                    "idx": [int(x) for x in cols[1].split(",") if x.isdigit()],
                    "name": cols[3],
                    "also": ([int(x) for x in cols[4].split(",") if x.isdigit()]
                             if has_also and len(cols) > 4 else [] if has_also else None)}
    except OSError:
        pass
    return out


#: Extract's list of the decoded sounds that are several VARIANTS of one sound (PAD-637:
#: multi-band records), ``{"<idx>": variant count}``; absent when the card has none.
VARIANTS_JSON = "sound_variants.json"


def write_variants(project, params):
    """Write (or, with none on the card, remove) :data:`VARIANTS_JSON` for *params*."""
    import json
    from .spike2.emulator import bands_of
    got = {str(p["idx"]): bands_of(p) for p in params if bands_of(p) > 1}
    path = os.path.join(project, VARIANTS_JSON)
    if not got:
        if os.path.exists(path):
            os.remove(path)
        return 0
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(got, f, indent=1, sort_keys=True)
    os.replace(tmp, path)
    return len(got)


def sound_variants(project):
    """``{idx: variant count}`` from :data:`VARIANTS_JSON` (``{}`` when there is none)."""
    import json
    try:
        with open(os.path.join(project, VARIANTS_JSON), encoding="utf-8") as f:
            return {int(k): int(v) for k, v in json.load(f).items() if int(v) > 1}
    except (OSError, ValueError, AttributeError):
        return {}


#: PAD-1071: each decoded sound's record key - the 8 bytes the game's engine looks a recording up by
#: (a param's ``findkey``) - one ``idx<TAB>16 hex digits`` line each. The Emulate tab's Sound and video
#: log reads the key the runtime saw looked up after a request and names the very file it played.
KEYS_TSV = "sound_keys.tsv"


def write_keys(project, params):
    """Write :data:`KEYS_TSV` for *params* (the extract's records); how many it names."""
    rows = sorted((int(p["idx"]), bytes(p["findkey"]).hex()) for p in params
                  if p.get("findkey") is not None and p.get("idx") is not None)
    path = os.path.join(project, KEYS_TSV)
    if not rows:
        return 0
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write("# Each sound's record key (what the game looks it up by): idx, 16 hex digits.\n"
                "# Written by Extract; the Emulate tab's Sound and video log reads it.\n")
        for idx, key in rows:
            f.write("%d\t%s\n" % (idx, key))
    os.replace(tmp, path)
    return len(rows)


def read_keys(project):
    """``{16 hex digits: idx}`` from :data:`KEYS_TSV` (``{}`` when the extract predates it)."""
    out = {}
    try:
        with open(os.path.join(project, KEYS_TSV), encoding="utf-8") as f:
            for line in f:
                cols = line.split("\t")
                if len(cols) == 2 and cols[0].isdigit():
                    out[cols[1].strip().lower()] = int(cols[0])
    except OSError:
        pass
    return out


def sound_uses(project):
    """``{idx: [(request, Sound Test name), ...]}`` of every request that plays each decoded
    sound, as the first sound of a sound id or a later part of one; a sound no request plays
    is absent (PAD-635: the Audio tab's Requests column). ``None`` when the project's
    :data:`REQUESTS_TSV` is missing or predates its ``also`` column, so the answer would miss
    the later parts and call them unplayed, or names no sound at all (the resolver was not
    found, which says nothing about the sounds)."""
    req = read_requests(project)
    if (not req or any(v["also"] is None for v in req.values())
            or not any(v["idx"] for v in req.values())):
        return None
    out = {}
    for r, v in sorted(req.items()):
        for i in v["idx"] + v["also"]:
            uses = out.setdefault(i, [])
            if not uses or uses[-1][0] != r:
                uses.append((r, v["name"]))
    return out


#: PAD-1542: a record at least this long is a song's music; the others a song plays with it are
#: its pieces (the engine's ``_SONG_PART_SECONDS``)
SONG_MUSIC_SECONDS = 20.0


def song_pieces(project, seconds):
    """PAD-1542: ``{idx: {"pieces": [idx, ...], "kept": [idx, ...], "music": [idx, ...]}}`` -
    the songs the game plays in parts, off the project's :data:`REQUESTS_TSV` and *seconds*
    ``{idx: length}``.  A record of music (:data:`SONG_MUSIC_SECONDS` or longer) that a request
    plays with others has them as ``pieces``: a replacement for it plays in place of the whole
    song, so those drop out, except ``kept``, the ones the game also plays without it.  A piece
    has ``music``, the songs' music it is a piece of.  ``{}`` when the project's map predates
    the later parts or there are none.  Iron Maiden LE 1.18: idx 950 (Flight of Icarus, 219 s)
    has pieces 471 (0.6 s, its opening) and 941 (10.5 s, its ending).  *seconds* may be a
    function of an idx instead, asked only for the records a request plays with others."""
    req = read_requests(project)
    if not req or any(v["also"] is None for v in req.values()):
        return {}
    if callable(seconds):
        ask, seconds = seconds, {}
        for v in req.values():
            if len(v["idx"]) == 1 and v["also"]:
                for i in v["idx"] + v["also"]:
                    if i not in seconds:
                        seconds[i] = ask(i)
    every = [set(v["idx"]) | set(v["also"]) for v in req.values()]
    seqs = [[v["idx"][0]] + [i for i in v["also"] if i != v["idx"][0]]
            for v in req.values() if len(v["idx"]) == 1 and v["also"]]
    out = {}
    for seq in seqs:
        for m in seq:
            if (seconds.get(m) or 0.0) < SONG_MUSIC_SECONDS:
                continue
            got = out.setdefault(m, {"pieces": [], "kept": [], "music": []})
            for j in seq:
                if j != m and j not in got["pieces"]:
                    got["pieces"].append(j)
    for m in [m for m, v in out.items() if v["pieces"]]:
        got = out[m]
        got["kept"] = [j for j in got["pieces"] if any(j in e and m not in e for e in every)]
        for j in got["pieces"]:
            mus = out.setdefault(j, {"pieces": [], "kept": [], "music": []})["music"]
            if m not in mus:
                mus.append(m)
    return {i: v for i, v in out.items() if v["pieces"] or v["music"]}


#: Why the Audio tab shows no Requests column on a project with decoded sounds
#: (:func:`sound_uses_why`)
WHY_EXTRACT_AGAIN = ("No Requests column: this project's extract did not record which sounds "
                     "the game's code asks for. Extract the card into it again to see it.")
WHY_NOT_READ = ("No Requests column: the sounds the game's code asks for could not be read "
                "from this card.")


def sound_uses_why(project):
    """Why :func:`sound_uses` gives ``None`` for *project*, for the Audio tab to say (PAD-635:
    a tester saw no column on a project extracted before Extract wrote the full map). ``""``
    when the column is there, or when the project has no decoded sounds to show it for."""
    if not audio_files(project):
        return ""
    req = read_requests(project)
    if not req or any(v["also"] is None for v in req.values()):
        return WHY_EXTRACT_AGAIN
    if not any(v["idx"] for v in req.values()):
        return WHY_NOT_READ
    return ""


def audio_files(project):
    """``{idx: "audio/<file>"}`` for the project's decoded sounds, whatever names the extract
    and the renames gave them (``idx0123.wav``, ``idx0123 - SE FX ROAR.wav``,
    ``00m01s200 - idx0123.wav``)."""
    out = {}
    d = os.path.join(project, "audio")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for n in names:
        if not n.lower().endswith(".wav"):
            continue
        m = _IDX_RE.search(n)
        if m:
            out.setdefault(int(m.group(1)), "audio/" + n)
    return out


def name_key(name):
    """A Sound Test name as :func:`audio_names` keys it (letters and digits only)."""
    return _norm(name or "")


def audio_names(files):
    """``{name_key(Sound Test name): "audio/<file>"}`` from :func:`audio_files`' *files*, for
    the files Extract named after their sound (``idx0491 - SE GZ FX DE BUILDINGSMASH BREATH
    NEW.wav``): an extract made before :data:`REQUESTS_TSV` still finds a sound's file by its
    name (PAD-592). A name two files share names neither."""
    out, twice = {}, set()
    for _i, rel in sorted(files.items()):
        stem = os.path.splitext(rel.rsplit("/", 1)[-1])[0]
        m = re.match(r"^idx\d{4,} - (.+)$", stem)
        if not m:
            continue
        k = name_key(m.group(1))
        if not k:
            continue
        if k in out:
            twice.add(k)
        out[k] = rel
    for k in twice:
        out.pop(k, None)
    return out


def card_fragments(img, part, game):
    """``image.bin``'s fragment count read off an open :class:`.explorer.CardImage`, or None."""
    from .info import container_counts
    try:
        reader = img._reader(part)
        res = img._resolve(reader, "/%s/image.bin" % game)
        if res is None:
            return None
        head = reader.read_range(res[1], 0, 0x100)
        return container_counts(bytes(head))[0]
    except Exception:                                       # noqa: BLE001 - unreadable: unknown
        return None
