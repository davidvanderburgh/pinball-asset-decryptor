"""PAD-2826: what starts each of a Spike 2 (32-bit) C++ rule title's own modes, read off the game program.

The search is :mod:`.spike3_starts`'s: every call of the mode START virtual, followed back to the modes it can be made on.
This module holds what differs on a 32-bit ARM program: its instructions (most of them can be conditional), its
pointers' size, how its functions are told apart, and how its START slot is found. :func:`.stock_scan_cpp.read` uses it
for the modes its own reading, a ``getter(number)`` with the call right behind it, does not cover.
"""
import collections
import struct

import numpy as np

from . import stock_scan as S
from .spike3_starts import _ALTS, Finder, Flow, _addresses, _slot_call, const, start_lines

_UNKNOWN = frozenset([("?",)])

#: the numbers of the modes the program gives none, or one it gives another too, start here
NO_ID = 100000


def _sets_flags(w):
    op = w >> 25 & 7
    if op in (0, 1):
        if op == 0 and w & 0x90 == 0x90 and w & 0x60:             # ldrh and its like
            return False
        return bool(w >> 20 & 1)
    return w & 0x0FFFFFFF == 0x0EF1FA10                           # vmrs APSR_nzcv, fpscr


def _deep(v, args):
    """*v*, as a function returns it, with what it was handed (*args*) put in, calls inside it too."""
    if isinstance(v, frozenset):
        out = set()
        for x in v:
            if x[0] == "arg" and x[1] < len(args):
                if not args[x[1]]:
                    return None
                out |= args[x[1]]
            else:
                out.add(_deep(x, args))
        return frozenset(out)
    if not isinstance(v, tuple):
        return v
    if v and v[0] == "arg":
        a = args[v[1]] if v[1] < len(args) else None
        return next(iter(a)) if a and len(a) == 1 else ("?",)
    return tuple(_deep(x, args) for x in v)


class Flow32(Flow):
    """:class:`.spike3_starts.Flow` of a 32-bit ARM function. A register a conditional instruction writes holds both
    its values after it; a pair of opposite ones (``moveq`` / ``movne``) leaves just theirs."""

    KILLED = (0, 1, 2, 3, 12, 14, "k")

    def __init__(self, prog, start, end=None):
        # (only code outside the functions known has no end: a library call's stub, a few instructions long)
        super().__init__(prog, start, end or start + 0x40)

    def _entry(self):
        out = {k: frozenset([("arg", k)]) for k in range(4)}
        out[13] = frozenset([("sp", 0)])
        return out

    def _targets(self):
        out = set()
        for va in range(self.start, self.end, 4):
            w = self.prog.word(va) or 0
            d = S.decode(w, va)
            if d[0] == "b":
                out.add(d[1])
            else:
                out.update(self._table_jump(va, w, None) or ())
        return out

    def _table_jump(self, va, w, st):
        """The targets of a ``switch``: ``ldrls pc, [pc, rX, lsl #2]`` or ``addls pc, pc, rX, lsl #2``, as many as the
        ``cmp`` before it lets through; None for any other instruction."""
        load = w & 0x0FFFFFF0 == 0x079FF100
        if not load and w & 0x0FFFFFF0 != 0x008FF100:
            return None
        n = None
        for k in range(1, 6):
            c = self.prog.word(va - 4 * k) or 0
            if c & 0x0FF0F000 == 0x03500000 and c >> 16 & 15 == w & 15:
                n = S.rot_imm(c) + (1 if w >> 28 == 9 else 0)
                break
        if n is None or n > 512:
            return []
        out = [self.prog.word(va + 8 + 4 * k) if load else va + 8 + 4 * k for k in range(n)]
        return [t for t in out if t and self.start <= t < self.end]

    def _add(self, vals, n):
        if vals is None:
            return None
        out = set()
        for v in super()._add(vals, n):
            if v[0] == "add" and v[1][0] == "ix" and v[1][1][0] == "c":     # a list's base and an offset past it
                v = ("ix", const(v[1][1][1] + v[2] & 0xFFFFFFFF), v[1][2], v[1][3])
            elif v[0] == "c":
                v = const(v[1] & 0xFFFFFFFF)
            out.add(v)
        return frozenset(out)

    def _load(self, addrs, size, st):
        got = super()._load(addrs, size, st)
        if size != 4 or not got:
            return got
        out = set()
        for v in got:
            if v[0] == "ld" and v[1][0] == "c":              # a pointer the program's data starts out with
                at = self._word(v[1][1], 4)
                if at and at > 0x8000 and self.prog.is_address(at):
                    v = const(at)
            out.add(v)
        return frozenset(out)

    def _step(self, va, w, st):
        if va in self._joins:
            st.pop("k", None)
        cond = w >> 28
        if cond == 15:                                            # NEON and the like: at most the address moves on
            if w >> 24 == 0xF4 and w & 15 != 15:
                st.pop(w >> 16 & 15, None)
            return (va + 4,)
        if cond == 14:
            before = {r: st.get(r) for r in range(15)} if "k" in st else None
            outs = self._do(va, w, st)
            if before and "k" in st:
                left = frozenset() if _sets_flags(w) else frozenset(
                    x for x in st["k"] if st.get(x[1]) is before.get(x[1]))
                if left:
                    st["k"] = left
                else:
                    del st["k"]
            return outs
        d = S.decode(w, va)
        if d[0] == "b" and self.start <= d[1] < self.end:
            return (va + 4, d[1])
        known, taken = st.get("k", frozenset()), dict(st)
        for c, r, v in known:
            if c == cond:
                taken[r] = v
        flags = _sets_flags(w)
        outs = self._do(va, w, taken)
        if va + 4 not in outs:
            return (va + 4,) + tuple(outs)
        limit = st.get("cmp")
        other = {r: v for c, r, v in known if c == cond ^ 1}
        for r in set(st) | set(taken):
            new, old = taken.get(r), st.get(r)
            if new is old or r == "k":
                continue
            if r == "cmp" or not new:
                st.pop(r, None)
                continue
            if isinstance(r, int):
                known = frozenset(x for x in known if x[:2] != (cond, r)) | {(cond, r, new)}
                old = other.get(r, old)
            if cond in (3, 9):                                    # lo, ls
                new = self._below(new, limit, cond == 9)
            elif cond in (2, 8):                                  # hs, hi
                old = self._below(old, limit, cond == 8)
            if old and len(new | old) <= _ALTS:
                st[r] = new | old
            else:
                st.pop(r, None)
        if known and not flags:
            st["k"] = known
        else:
            st.pop("k", None)
        return outs

    def _do(self, va, w, st):
        """The instruction at *va*, its condition met."""
        d = S.decode(w & 0x0FFFFFFF | 0xE0000000, va)
        k = d[0]
        nxt = (va + 4,)
        if _sets_flags(w):
            st.pop("cmp", None)
            n = st.get(w >> 16 & 15)
            if w & 0x0FF0F000 == 0x03500000 and n and len(n) == 1:       # cmp rn, #imm
                st["cmp"] = frozenset([("cmp", next(iter(n)), S.rot_imm(w))])

        def put(r, v):
            if v:
                st[r] = v
            else:
                st.pop(r, None)

        def done():
            if self._rec:
                self.ret |= st.get(0) or _UNKNOWN
            return ()

        rd, rn, rm = w >> 12 & 15, w >> 16 & 15, w & 15
        up = 1 if w >> 23 & 1 else -1
        if k == "b":
            return (d[1],) if self.start <= d[1] < self.end else self._call(va, d[1], st, tail=True)
        if k == "bl":
            return self._call(va, d[1], st)
        if k == "blx":
            return self._call(va, st.get(d[1]) or frozenset(), st)
        if k == "bx":
            return self._call(va, st.get(d[1]) or frozenset(), st, tail=True)
        if k == "bxlr":
            return done()
        jump = self._table_jump(va, w, st)
        if jump is not None:
            return tuple(jump)
        if k in ("movw", "mov", "mvn"):
            put(d[1], frozenset([const(d[2])]))
        elif k == "movt":
            old = st.get(d[1])
            put(d[1], frozenset(const(v[1] & 0xFFFF | d[2] << 16) for v in old)
                if old and all(v[0] == "c" for v in old) else None)
        elif k == "ldrlit" and d[1] != 15:
            put(d[1], self._load(frozenset([const(d[2])]), 4, st))
        elif k == "movr":
            put(d[1], st.get(d[2]))
        elif k in ("addi", "subi") and rd != 15:
            if d[2] == 15:
                put(d[1], frozenset([const(va + 8 + (d[3] if k == "addi" else -d[3]))]))
            else:
                put(d[1], self._add(st.get(d[2]), d[3] if k == "addi" else -d[3]))
        elif w & 0x0FE00070 == 0x00800000 and rd != 15 and rn != 15:      # add rd, rn, rm{, lsl #n}
            a, b, sh = st.get(rn), st.get(rm), w >> 7 & 31
            if not sh and a is not None and b and not _addresses(a) and _addresses(b):
                a, b = b, a
            put(rd, self._index(a, b, sh))
        elif w & 0x0FFF03F0 in (0x06EF0070, 0x06FF0070, 0x06AF0070, 0x06BF0070):   # uxtb, uxth, sxtb, sxth
            put(rd, st.get(rm))
        elif w & 0x0E000000 in (0x04000000, 0x06000000) and not (w & 0x02000010 == 0x02000010):   # ldr / str {b}
            size = 1 if w >> 22 & 1 else 4
            pre, base = w >> 24 & 1, st.get(rn)
            if w >> 25 & 1:
                moved = self._index(base, st.get(rm), w >> 7 & 31) if up == 1 and not w >> 5 & 3 else None
            else:
                moved = self._add(base, up * (w & 0xFFF))
            return self._memory(va, st, put, done, rd, rn, moved if pre else base, moved, size, w >> 20 & 1,
                                not pre or w >> 21 & 1)
        elif w & 0x0E000090 == 0x00000090 and w & 0x60:                   # ldrh / strh / ldrd / strd
            pre, base = w >> 24 & 1, st.get(rn)
            moved = self._add(base, up * (w >> 4 & 0xF0 | w & 15)) if w >> 22 & 1 else \
                self._index(base, st.get(rm), 0) if up == 1 else None
            at, two = moved if pre else base, not w >> 20 & 1 and w & 0x40
            load = bool(w >> 20 & 1) or w & 0xF0 == 0xD0
            vals = (st.get(rd), st.get(rd + 1)) if two and not load else None
            if not pre or w >> 21 & 1:
                put(rn, moved)
            if two and load:
                got = self._load(at, 4, st), self._load(self._add(at, 4), 4, st)
                put(rd, got[0])
                put(rd + 1, got[1])
            elif two:
                self._store(va, at, vals[0], st, 4)
                self._store(va, self._add(at, 4), vals[1], st, 4)
            elif load:
                put(rd, self._load(at, 2, st))
            else:
                self._store(va, at, st.get(rd), st, 2)
        elif w & 0x0E000000 == 0x08000000:                                # ldm / stm, push and pop
            regs = [r for r in range(16) if w >> r & 1]
            base = st.get(rn)
            at = self._add(base, 0 if up == 1 else -4 * len(regs))
            at = self._add(at, 4 if (w >> 24 & 1) == (up == 1) else 0)
            load, got = w >> 20 & 1, {}
            for i, r in enumerate(regs):
                if load:
                    got[r] = self._load(self._add(at, 4 * i), 4, st)
                else:
                    self._store(va, self._add(at, 4 * i), st.get(r), st, 4)
            if w >> 21 & 1:
                put(rn, self._add(base, up * 4 * len(regs)))
            for r, v in got.items():
                if r != 15:
                    put(r, v)
            if 15 in got:
                return done()
        elif w >> 25 & 7 == 7:                                            # VFP: only a move to a core register
            if w >> 4 & 1 and w >> 20 & 1 and rd != 15:
                st.pop(rd, None)
        elif w >> 25 & 7 == 6:
            if w & 0x0FE00000 == 0x0C400000:
                if w >> 20 & 1:
                    st.pop(rd, None)
                    st.pop(rn, None)
            elif w >> 21 & 1:
                n = 4 * (w & 0xFF)
                put(rn, self._add(st.get(rn), up * n))
        else:
            for r in S.written(w):
                st.pop(r, None)
        return nxt

    def _memory(self, va, st, put, done, rt, rn, at, moved, size, load, writeback):
        if load:
            got = self._load(at, size, st)
            if writeback:
                put(rn, moved)
            if rt == 15:
                # popped off the stack it is a return, read out of a table a call
                return done() if rn == 13 else self._call(va, got or frozenset(), st, tail=True)
            put(rt, got)
        else:
            self._store(va, at, st.get(rt), st, size)
            if writeback:
                put(rn, moved)
        return (va + 4,)


class Finder32(Finder):
    """:class:`.spike3_starts.Finder` on a 32-bit program. *getter*: ``(function, register of the number)`` of the
    manager's getter as :func:`.stock_scan_cpp.find_mode_getter` finds it."""

    P, SHIFT = 4, 2
    FLOW = Flow32

    def __init__(self, prog, model, objs, start_slot, check=None, getter=(None, None)):
        self.getter = getter
        super().__init__(prog, model, objs, start_slot, check)

    def _functions(self):
        """The starts the exception table and the calls name, and the virtuals (a run of functions that unwind alike
        has one entry in that table); each ends where the next begins."""
        p = self.prog
        p._ensure()
        heads = set(p.bl_targets()[1].tolist())
        addr, off, size = p.sections.get(".ARM.exidx") or (0, 0, 0)
        for i in range(size // 8):
            w = p.word(addr + 8 * i) or 0
            heads.add((addr + 8 * i + (w & 0x7FFFFFFF) - ((w & 0x40000000) << 1)) & 0xFFFFFFFF)
        for c, m in self.model.items():
            if (m or {}).get("vtable"):
                heads.update(f for f in self._slots(c) if f)
        heads = sorted(h for h in heads if p.in_text(h) and not h & 3)
        return list(zip(heads, heads[1:] + [p.code_end]))

    def _named(self, va):
        # (every site is asked for once more: the two halves of an address need not stand together)
        return [(va, at, "") for at in self.prog.references(va) if self.prog.in_text(at)]

    def _manager(self):
        p, f, reg = self.prog, *self.getter
        cls = next((c for c in ("crule_manager", "cmode_manager") if (self.model.get(c) or {}).get("vtable")), None)
        self.manager_slots = self._slots(cls) if cls else []
        self.tables = self._pointer_tables()
        p._ensure()
        hit = np.nonzero((p.tw & np.uint32(0x0FF00FF0)) == np.uint32(0x07900100))[0]          # ldr rt, [rn, rm, lsl #2]
        fns = {self.fn(va) for va in (p.tlo + 4 * hit).tolist() if va - self.fn(va) < 64} | ({f} - {None})
        for g in sorted(fns):
            at = {v[1][1][1] for v in self.flow(g).ret if v[0] == "ld" and v[1][0] == "ix" and v[1][1][0] == "c"
                  and v[1][2] == 2 and (v[1][3] or "?")[0] == "arg"}
            if len(at) != 1:
                continue
            t = at.pop()
            if t not in self.tables:
                cells = collections.defaultdict(set)              # what the manager's constructor fills it with
                for h in {self.fn(u) for u in p.references(t) if p.in_text(u)}:
                    for _va, addr, vals, _n in self.flow(h).stores:
                        for a in addr:
                            if a[0] == "c" and t <= a[1] < t + 4 * 256 and len(addr) == 1:
                                cells[(a[1] - t) // 4].update(v[1] for v in vals or () if v[0] == "c"
                                                              and v[1] in self.rule_at)
                got = {k: o.pop() for k, o in cells.items() if len(o) == 1}
                if g != f and len(got) < 8:
                    continue
                self.tables[t] = got
            self.nulls.update(v[1] for v in self.flow(g).ret if v[0] == "c" and v[1]
                              and v[1] not in self.tables[t].values())
        for got in self.tables.values():                          # a mode no constructor numbers: its place is its number
            for k, o in got.items():
                o = self.rule_at[o]
                if o["id"] >= NO_ID and k not in self.by_id:
                    self.by_id.pop(o["id"], None)
                    o["id"] = k
                    self.by_id[k] = o
        return None, frozenset(self._fixed(cls)) if cls else frozenset(), set()

    def _pointer_tables(self):
        """``{address: {number: rule object}}`` of the lists of rules in the program's data: eight or more, with at
        most a few null rules between them."""
        p, out = self.prog, {}
        addr, off, size = p.sections.get(".data") or (0, 0, 0)
        w = np.frombuffer(p.b[off:off + size // 4 * 4], "<u4")
        at = np.nonzero(np.isin(w, np.array(sorted(set(self.rule_at) | self.nulls), dtype=np.uint32)))[0].tolist()
        run = []
        for i in at + [None]:
            if run and (i is None or i - run[-1] > 4):
                while run and int(w[run[0]]) in self.nulls:
                    run.pop(0)
                if len({int(w[k]) for k in run} - self.nulls) >= 8:
                    got = {k: int(w[k]) for k in run if int(w[k]) in self.rule_at and int(w[k]) not in self.nulls}
                    # the first entry may be a rule not in the list (none): a number the constructors agree on tells
                    n = collections.Counter(k - self.rule_at[o]["id"] for k, o in got.items()
                                            if self.rule_at[o]["id"] < NO_ID)
                    base = n.most_common(1)[0][0] if n else run[0]
                    out[addr + 4 * base] = {k - base: o for k, o in got.items()}
                run = []
            if i is not None:
                run.append(i)
        return out

    def _in_table(self, v):
        if v[0] != "ld" or v[1][0] != "ix" or v[1][1][0] != "c" or v[1][1][1] not in self.tables or v[1][2] != 2:
            return None
        return v[1][3] or ("?",)

    def _entry(self, v):
        """The rule a load of a fixed entry of a rule table gets; None for any other value."""
        if v[0] == "ld" and v[1][0] == "c":
            for t, got in self.tables.items():
                if v[1][1] >= t and v[1][1] - t < 4 * 256 and (v[1][1] - t) // 4 in (got or self.by_id):
                    k = (v[1][1] - t) // 4
                    return [("obj", got[k])] if got else [("id", const(k))]
        return None

    def rules_of(self, v, depth=0):
        got = self._entry(v)
        if got:
            return got
        if v[0] == "c" and v[1] > 0x10000 and v[1] not in self.rule_at and (self._fixed_class(v[1]) or "").endswith("_null"):
            return []
        if v[0] == "vret":
            s = _slot_call(v[1], self.P)
            if s and s[0] < len(self.manager_slots) and self.manager_slots[s[0]] and self._is_manager(s[1]):
                v = ("ret", self.manager_slots[s[0]], v[2])
        got = super().rules_of(v, depth)
        if got is None and v[0] == "ret" and depth < 4:           # told only by what it is handed
            got = []
            for y in sorted({z for x in self.flow(v[1]).ret for z in (_deep(x, v[2]),)}, key=str):
                one = self.rules_of(y, depth + 1)
                if one is None:
                    return None
                got += one
            return got or None
        return got

    def _slot_callers(self, slot):
        p = self.prog
        p._ensure()
        tw, fns = p.tw, set()
        for i in np.nonzero((tw & np.uint32(0x0FF00FFF)) == np.uint32(0x05900000 | 4 * slot))[0].tolist():
            rt = int(tw[i]) >> 12 & 15
            if rt == 15 or any(int(w) & 0x0FFFFFDF == 0x012FFF10 | rt for w in tw[i + 1:i + 24]):   # blx rt, bx rt
                fns.add(self.fn(p.tlo + 4 * i))
        return fns

    def _branches(self):
        p = self.prog
        p._ensure()
        i = np.nonzero(((p.tw >> 24) & 15 == 10) & (p.tw >> 28 != 15))[0]
        heads = set(self._heads)
        return [(a, t) for a, t in zip((p.tlo + 4 * i).tolist(), p._tgt[i].tolist()) if t in heads]

    def _adds(self, off):
        p = self.prog
        p._ensure()
        if off > 0xFF:                                            # an address made with a rotated number: rare
            return set()
        hit = np.nonzero((p.tw & np.uint32(0x0FE00FFF)) == np.uint32(0x02800000 | off))[0]
        return {self.fn(va) for va in (p.tlo + 4 * hit).tolist()}

    def _random(self, f):
        ws = [self.prog.word(va) or 0 for va in range(f, f + 0x80, 4)]
        return any(w & 0x0FE000F0 == 0x00800090 for w in ws)      # umull: the top half of the product

    def _handles_switch(self, f):
        if self._handlers is None:
            from . import portgen, portswitch
            try:
                got = portswitch.switches(portgen.Elf(self.prog.b))
            except (ValueError, IndexError, struct.error, SystemExit):
                got = []                                          # a switch table of another layout: no switch is named
            self._handlers = {s["handler"] for s in got if s["handler"]}
        return f in self._handlers

    def _rule_classes(self):
        out = super()._rule_classes()                             # and the older games' ``RuleAvengerThorCaptiveBall``
        return out | {c for c, m in self.model.items() if c.startswith("Rule") and (m or {}).get("vtable")}

    def ids(self, v, f, depth=0):
        if v[0] == "ld" and v[1][0] == "ix" and v[1][1][0] == "c" and 2 <= v[1][2] <= 6:
            k = v[1][3]                                           # a field of a list of records, a size like 12 or 20
            twice = k and k[0] == "ix" and k[3] is not None and k[3] == k[1]
            got = self._list(v[1][1][1], (1 + (1 << k[2]) if twice else 1) << v[1][2])
            return {(n, f, "") for n in got}
        return super().ids(v, f, depth)

    def _list(self, va, step=4):
        """The mode numbers of a constant list at *va*, one every *step* bytes; a list of records may repeat one."""
        out = []
        while len(out) < 32:
            n = None if self.prog.writable_file(va) else self._word(va)
            if n not in self.by_id or n >= NO_ID or (n in out and step == 4) or (out and self.prog.references(va)):
                break
            out.append(n)
            va += step
        return out if len(out) > 1 else []


def start_slot(prog, model):
    """The START virtual's slot: the one most mode classes hold a function of START's shape at (it counts the player's
    starts of the mode), among those just ahead of the STOP; None where no slot has one. It is the slot every shipped
    mode port of these games names."""
    from . import mode_framework as MF
    classes = MF._mode_classes(prog, model)
    votes, shapes = collections.Counter(), {}
    for c in classes:
        for k, f in enumerate(S.vslots(prog, model, c)[:MF.MAX_SLOTS]):
            if f not in shapes:
                shapes[f] = MF.stop_shape(prog, f)
            s = shapes[f]
            if s:
                votes[k, s["stopped"], s["player"], s.get("player_at")] += 1
    if not votes:
        return None
    (stop, _at, player, player_at), _n = votes.most_common(1)[0]
    hits = collections.Counter()
    for k in range(max(0, stop - 5), stop):
        for c in classes:
            if k < len(S.vslots(prog, model, c)):
                hits[k] += bool(MF._start_scan(prog, model, [c], k, player, player_at)[0])
    got = hits.most_common(1)
    return got[0][0] if got and got[0][1] >= 2 else None


def start_facts(prog, model, objs, getter=(None, None), check=None):
    """``{a mode object's address: [the table's start lines]}`` of a 32-bit program. A start whose rule is not known is
    left out. An object with no number of its own, or one it shares, is told by its address."""
    slot = start_slot(prog, model)
    if slot is None:
        return {}
    n = collections.Counter(o["id"] for o in objs)
    mine = [dict(o, id=o["id"] if o["id"] is not None and n[o["id"]] == 1 else NO_ID + k) for k, o in enumerate(objs)]
    finder = Finder32(prog, model, mine, slot, check, getter)
    at = {o["id"]: o.get("obj") for o in mine}
    return {at[i]: lines for i, lines in start_lines(finder).items()}
