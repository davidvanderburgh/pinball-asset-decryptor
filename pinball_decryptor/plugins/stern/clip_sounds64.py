"""Which sounds a Spike 3 game plays with each clip: :mod:`.clip_sounds` on a 64-bit program (PAD-2000).

A Spike 3 game program is Spike 2's code built for 64-bit ARM (a position-independent program,
:mod:`.stock_scan64`), so the links are the same three (``record``, ``next``, ``name``) and are
read the same way (:func:`.clip_sounds.pair`); what differs is how the code is read:

* **The request table and its names** are :mod:`.spike3_requests`' (the Audio tab's Requests
  column reads them already). Its count of sound ids is ``image.bin``'s, beside the game.
* **The sound worker** is found as on Spike 2, as the reader of the request table no game code
  hands a request, but the address reaches it through a pointer slot: every pointer of a PIE
  is relocated, so the worker loads the table's address from a slot whose relocation names it
  (Fallout LE 0.82: 0x7f9920 loads it from 0x18a5740), where Spike 2's makes it by ``movw``/``movt``.
  The request is in ``w0``.
* **The wrappers** (``play(request)`` handing it on: Fallout's 0x7fa2a0, 296 callers) are each
  function that passes one of its argument registers ``x0``-``x7`` on to an entry
  (:func:`flow`): register copies (``mov``, ``add #0``, a zero or sign extension), spills to
  and reloads from the stack (``sp`` or the frame pointer), a call clobbering ``x0``-``x18``.
* **A record's request** is the word one pointer (8 bytes) past the clip name's pointer, and a
  display effect's sound getter is ``mov w0, #request; ret``, its vtable slots 8 bytes apart.

Best-effort, like the 32-bit reader: a program it can't read gives a :class:`.clip_sounds.SoundReading`
whose note says why, never an exception.
"""
from __future__ import annotations

import struct

from . import clip_sounds as CS

#: the register a sound worker takes its request in
WORKER_REG = 0
#: argument registers a wrapper may take the request in
ARGS = 8
#: what a call clobbers (x0-x18 and the link register)
_CLOBBER = tuple(range(19)) + (30,)
#: frame registers whose slots a value is spilled to and reloaded from
_FRAME = (31, 29)
_EMPTY = frozenset()


def table_readers(prog, rel, table_va, registry_va=None):
    """``{function VA: "request table"}``: the functions whose code makes the request table's
    address (a field of it, or of its registry triple), or loads it from a pointer slot (*rel*,
    ``{slot VA: relocated value}``)."""
    vals = {table_va + 8 * k for k in range(4)}
    if registry_va is not None:
        vals |= {registry_va + 8 * k for k in range(3)}
    slots = {a for a, v in rel.items() if v in vals}
    out = {}
    for v in sorted(vals | slots):
        for site in prog.references(v):
            if prog.in_text(site):
                out.setdefault(prog.func_start(site), "request table")
    return out


class Calls:
    """Every ``bl`` and every ``b`` that leaves its function, indexed once."""

    def __init__(self, prog):
        import numpy as np
        prog._ensure()
        w = prog.tw.astype(np.int64)
        sites = np.nonzero((w & 0xFC000000) == 0x14000000)[0]
        imm = w[sites] & 0x3FFFFFF
        imm = np.where(imm >= 1 << 25, imm - (1 << 26), imm)
        tg = prog.tlo + 4 * (sites + imm)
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
            if prog.func_start(site) != target:
                out.append(site)
        return sorted(out)


def start_of(prog, va):
    """The function holding *va* (the unwind table's starts are exact on 64-bit)."""
    return prog.func_start(va)


def _copy_of(w, d):
    """``(rd, rm)`` when the instruction copies a register into another (``mov``, ``add #0``,
    ``uxtb``/``uxth``/``sxth``/``sxtw`` and the like, an ``and`` with 0xffff), else None."""
    if d[0] == "movr":
        return d[1], d[2]
    if d[0] in ("addi", "subi") and d[3] == 0 and d[2] != 31:
        return d[1], d[2]
    if (w & 0x1F800000) == 0x13000000 and (w >> 16) & 0x3F == 0:       # sbfm/ubfm #0, #n: extend
        return w & 31, (w >> 5) & 31
    if (w & 0x1F800000) == 0x12000000 and (w >> 29) & 3 in (0, 3) and (w & 31) != 31:
        from . import stock_scan64 as S64                                # and/ands #0xff, #0xffff
        m = S64._bitmask((w >> 22) & 1, (w >> 10) & 0x3F, (w >> 16) & 0x3F, w >> 31)
        if m in _MASKS:
            return w & 31, (w >> 5) & 31
    return None


#: the masks an ``and`` keeps a request whole through (a request id is a u16)
_MASKS = (0xFF, 0xFFFF, 0xFFFFFFFF)


def _step(st, w, d):
    """The state after one instruction: ``{register or ("f", base, offset): the entry arguments
    it may hold}``."""
    new = dict(st)

    def put(k, v):
        if v:
            new[k] = v
        else:
            new.pop(k, None)

    kind = d[0]
    cp = _copy_of(w, d)
    if cp is not None:
        put(cp[0], st.get(cp[1], _EMPTY))
        return new
    if kind == "str" and d[2] in _FRAME and d[3] is not None:
        put(("f", d[2], d[3]), st.get(d[1], _EMPTY))
        return new
    if kind == "stp" and d[3] in _FRAME and d[5] == 2:
        put(("f", d[3], d[4]), st.get(d[1], _EMPTY))
        put(("f", d[3], d[4] + d[6]), st.get(d[2], _EMPTY))
        return new
    if kind == "ldr" and d[2] in _FRAME and d[3] is not None:
        put(d[1], st.get(("f", d[2], d[3]), _EMPTY))
        return new
    if kind == "ldp" and d[3] in _FRAME and d[5] == 2:
        sc = 8 if (w >> 31) & 1 else 4
        put(d[1], st.get(("f", d[3], d[4]), _EMPTY))
        put(d[2], st.get(("f", d[3], d[4] + sc), _EMPTY))
        return new
    if kind in ("bl", "blr"):
        for r in _CLOBBER:
            new.pop(r, None)
        return new
    from . import stock_scan64 as S64
    for r in S64.written(w):
        new.pop(r, None)
    return new


def _join(a, b):
    out = dict(a)
    for k, v in b.items():
        out[k] = out.get(k, _EMPTY) | v
    return out


def flow(prog, start, upto=None):
    """``{call VA: {x0..x7: the function's own arguments (0..7) the register may hold there}}``
    for every call (``bl``, ``blr``, a ``b`` that leaves) in the function at *start*, read no
    further than *upto*: :func:`.clip_sounds._flow` on 64-bit code (a MAY reading)."""
    from . import stock_scan64 as S64
    end = prog.next_start(start)
    stop = end if upto is None else min(end, upto + 4)
    vas = list(range(start, stop, 4))
    ins, succ, leaves = {}, {}, set()
    for i, va in enumerate(vas):
        w = prog.word(va)
        if w is None:
            break
        d = S64.decode(w, va)
        ins[va] = (w, d)
        nxt = []
        k = d[0]
        if k == "b":
            if start < d[1] < end:
                nxt.append(d[1])
            else:
                leaves.add(va)
        elif k == "bcc":
            if i + 1 < len(vas):
                nxt.append(vas[i + 1])
            if start <= d[1] < end:
                nxt.append(d[1])
        elif k in ("ret", "br"):
            pass
        else:
            if k in ("bl", "blr"):
                leaves.add(va)
            if i + 1 < len(vas):
                nxt.append(vas[i + 1])
        succ[va] = nxt
    state = {start: {r: frozenset((r,)) for r in range(ARGS)}}
    calls = {}
    for _n in range(CS.FLOW_PASSES):
        changed = False
        for va in vas:
            st = state.get(va)
            if st is None or va not in ins:
                continue
            w, d = ins[va]
            if va in leaves:
                calls[va] = {r: st.get(r, _EMPTY) for r in range(ARGS)}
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


def const(prog, site, reg):
    """The constant in ``w<reg>`` at the call *site*, or None: the few instructions before
    it, then the function's own tracker for one made further back."""
    from . import stock_scan as S
    n = min(12, (site - start_of(prog, site)) // 4)
    v = prog.const_before(site, reg, n=n) if n > 0 else None
    if v is not None:
        return v
    try:
        facts = prog.facts(prog.func_start(site))
    except Exception:                                       # noqa: BLE001 - unreadable: unknown
        return None
    for c in facts.calls:
        if c["va"] == site:
            a = c["args"].get(S.REG[reg]) if reg < len(S.REG) else None
            return a.v & 0xFFFFFFFF if isinstance(a, S.Val) and a.v is not None else None
    return None


def _tally(prog, calls, va, entry, count):
    sites = calls.to(va)
    vals = [const(prog, s, entry.reg) for s in sites]
    vals = [v for v in vals if v is not None]
    entry.sites, entry.const = len(sites), len(vals)
    entry.requests = sum(1 for v in vals if 0 <= v < count)
    return entry


def sound_entries(prog, seeds, count, depth=CS.DEPTH_LOCATED):
    """``{function VA: Entry}``: :func:`.clip_sounds.sound_entries` (its *trust* False: the
    seeds are the request table's readers) on 64-bit code."""
    calls = Calls(prog)
    flows, entries = {}, {}
    tallied = {va: _tally(prog, calls, va, CS.Entry(name, WORKER_REG), count)
               for va, name in seeds.items()}
    for va, e in tallied.items():
        if not e.const:
            entries[va] = e
    if not entries:
        entries = {va: e for va, e in tallied.items() if e.plausible()}
    frontier = list(entries)
    for _d in range(depth):
        cand = {}
        for va in frontier:
            k = entries[va].reg
            for site in calls.to(va):
                f = start_of(prog, site)
                if f in entries or f in cand or site - f > 4 * CS.WRAPPER_MAX:
                    continue
                n = min(12, (site - f) // 4)
                if n > 0 and prog.const_before(site, k, n=n) is not None:
                    continue                    # game code asking for one sound: no wrapper
                if f not in flows:
                    try:
                        flows[f] = flow(prog, f, upto=f + 4 * CS.WRAPPER_MAX)
                    except Exception:                       # noqa: BLE001 - unreadable code
                        flows[f] = {}
                args = (flows[f].get(site) or {}).get(k, _EMPTY)
                if len(args) == 1:
                    cand[f] = CS.Entry("0x%x > %s" % (f, entries[va].name.split(" > ")[-1]),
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


def sound_calls(prog, entries, count):
    """Every :class:`.clip_sounds.Call` of an entry with a constant request id, in address order."""
    calls = Calls(prog)
    out = []
    for va, e in entries.items():
        for site in calls.to(va):
            v = const(prog, site, e.reg)
            if v is not None and 0 <= v < count:
                out.append(CS.Call(site, start_of(prog, site), v, e.name))
    out.sort(key=lambda c: (c.at, c.request))
    return out


def places(prog, ref):
    """``[(function VA, VA of the adrp naming the clip)]`` for one reference in the code; a
    pointer in a data table is :func:`records`'."""
    if prog.in_text(ref.at):
        return [(start_of(prog, ref.at), ref.at)]
    return []


def records(prog, refs, count):
    """:func:`.clip_sounds.records` with the request one pointer past the name's."""
    return CS.records(prog, refs, count, off=prog.P)


def _returns(prog, va):
    """The constant a leaf function at *va* returns (``mov w0, #v`` [``movk``], ``ret``), or None."""
    from . import stock_scan64 as S64
    w = [prog.word(va + 4 * k) for k in range(3)]
    if None in w:
        return None
    d0 = S64.decode(w[0], va)
    if d0[0] not in ("movz", "movi") or d0[1] != 0:
        return None
    if w[1] == S64.RET:
        return d0[2]
    d1 = S64.decode(w[1], va + 4)
    if d1[0] == "movk" and d1[1] == 0 and w[2] == S64.RET:
        return d0[2] | d1[2] << d1[3]
    return None


def getters(prog, refs, count):
    """:func:`.clip_sounds.getters` on 64-bit code: a name getter is the clip name's ``adrp``
    + ``add x0`` then ``ret``, its vtable slots 8 bytes apart."""
    from . import stock_scan64 as S64
    named = {}
    for clip, rs in refs.items():
        for r in rs:
            if not prog.in_text(r.at):
                continue
            w = [prog.word(r.at + 4 * k) for k in range(3)]
            if None in w or w[2] != S64.RET:
                continue
            d0, d1 = S64.decode(w[0], r.at), S64.decode(w[1], r.at + 4)
            if d0[0] == "adrp" and d0[1] == 0 and d1[0] == "addi" and d1[1] == 0:
                named[r.at] = clip
    if not named:
        return {}
    by_target = {}
    for slot, v in prog.ptrs.items():
        if v in named:
            by_target.setdefault(v, []).append(slot)
    by_slot = {}
    for fva, clip in named.items():
        for slot in by_target.get(fva, ()):
            for k in range(-CS.GETTER_SLOTS, CS.GETTER_SLOTS + 1):
                if k == 0:
                    continue
                f = prog.ptrs.get(slot + prog.P * k)
                v = _returns(prog, f) if f is not None and prog.in_text(f) else None
                if v is not None and 0 < v < count:
                    by_slot.setdefault(k, []).append((clip, v, f))
    out = {}
    for k, got in by_slot.items():
        if len({c for c, _v, _f in got}) >= 3 and CS._column([(c, v) for c, v, _f in got]):
            for clip, v, f in got:
                if (v, f) not in out.get(clip, ()):
                    out.setdefault(clip, []).append((v, f))
    return out


def sound_ids(head):
    """The count of sound ids of a Spike 3 ``image.bin`` whose first 0x100 bytes are *head*, or 0."""
    from .info import container_counts
    try:
        return int(container_counts(bytes(head))[0] or 0)
    except (ValueError, IndexError, struct.error, TypeError):
        return 0


def analyse(elf, names, fragments, refs=None, ctx=None):
    """:class:`.clip_sounds.SoundReading` of the 64-bit game program *elf* (bytes) for the clip
    *names*; *fragments* is ``image.bin``'s count of sound ids. *refs* and *ctx* (its ``prog``
    and ``owners``) are :func:`.clip_modes.analyse`'s, reused when given."""
    from . import clip_modes as CM
    from . import spike3_requests as R
    from . import stock_scan64 as S64
    raw = bytes(elf)
    out = CS.SoundReading()
    ctx = ctx or {}
    prog = ctx.get("prog")
    try:
        if prog is None or not getattr(prog, "a64", False):
            prog = S64.Program64(raw)
        rp = R.Program(raw)
    except (ValueError, struct.error) as e:
        out.note = "the game program could not be read (%s)" % e
        return out
    lists, tva, rva = R.request_table_at(rp, fragments) if fragments else ([], None, None)
    count = len(lists)
    if not count:
        out.note = "the game's table of sound requests was not found"
        return out
    out.count = count
    seeds = table_readers(prog, rp.rel, tva, rva)
    out.origin = "located"
    entries = sound_entries(prog, seeds, count) if seeds else {}
    if not entries:
        out.origin = ""
    out.entries = {va: e.to_json() for va, e in entries.items()}
    calls = sound_calls(prog, entries, count) if entries else []
    out.calls = len(calls)
    if refs is None:
        refs = CM.clip_refs(prog, raw, names)
    menu = R.menu_names(rp, lists)
    out.pairs = CS.pair(prog, refs, calls, count, raw, CS.named(names, menu), CS.maybe(names, menu))
    for clip in names:
        base = CS.base_clip(clip)
        if base in out.pairs and not any(p[1] in CS.SURE for p in out.pairs.get(clip, ())):
            out.pairs[clip] = [list(p) for p in out.pairs[base]]
    if ctx.get("owners") is not None:
        out.modes = CS.mode_calls(calls, ctx["owners"])
    paired = sorted({p[0] for ps in out.pairs.values() for p in ps}
                    | {p[0] for ps in out.modes.values() for p in ps})
    out.names = {r: menu[r] for r in paired if r in menu}
    out.sids = {r: list(lists[r]) for r in paired}
    if not out.pairs:
        out.note = ("the game's sound functions were not found in its program" if not entries
                    else "no clip's code asks for a sound by a fixed number")
    return out


def card_sound_ids(reader, game):
    """``image.bin``'s count of sound ids beside the game *game* on the Spike 3 games volume
    *reader*, or 0."""
    from .mode_write import lookup
    node = lookup(reader, "/%s/image.bin" % game) if game else None
    if node is None or (node["mode"] & 0xF000) != 0x8000:
        return 0
    try:
        return sound_ids(reader.read_range(node, 0, 0x100))
    except (OSError, ValueError):
        return 0


__all__ = ["analyse", "card_sound_ids", "flow", "sound_entries", "sound_calls", "table_readers"]
