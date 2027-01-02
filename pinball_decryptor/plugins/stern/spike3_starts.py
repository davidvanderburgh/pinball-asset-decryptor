"""PAD-2826: what starts each of a Spike 3 (64-bit) C++ rule title's own modes, read off the game program.

START is a virtual of the mode (:func:`.spike3_rules.start_slots` finds its slot). This module finds every call of it and
works out WHICH mode it is called on, by following values through the calling function (:class:`Flow`, a data-flow
pass over its blocks). A call counts only when its object is provably one of the game's rules:

* the manager's getter was asked for it (``mgr->get(id)``, a plain ``get(id)`` helper, or the getter inlined: a load
  from the rule table), or
* it is the mode's own static object (the titles without a rule table, and any call the compiler aimed directly).

The mode's id is then a constant, one of two or three the code picks between (``csel``, a branch), an argument (read at
each caller), an entry of a constant list, or a field of an object, whose values are the constants the same class
stores there. An id that is none of these is left out: nothing here goes by a mode's name.

The caller is named by the class whose own virtual the call sits in, or the nearest one that calls that code.
"""
import bisect
import collections
import heapq
import re

import numpy as np

from . import stock_scan as S
from . import stock_scan64 as S64

#: a register's alternatives past this many are no longer followed
_ALTS = 24
_NO = frozenset()

#: a connector of the game's switch table
_CONNECTOR = re.compile(r"CN\d+$")


def _sext(v, bits):
    return v - (1 << bits) if v >> (bits - 1) & 1 else v


def const(n):
    return ("c", n & 0xFFFFFFFFFFFFFFFF)


class Flow:
    """One function's values: ``calls`` ``[(va, target, regs)]`` (*target* an address, or the alternatives of the
    register a ``blr`` / ``br`` jumps through), ``stores`` ``[(va, address alternatives, value alternatives, bytes)]``,
    ``lists`` the lists of numbers it hands on, and ``ret``, what x0 holds at a return. A value is a tuple:

    ``("c", n)`` a number; ``("arg", k)`` the k-th argument; ``("sp", n)``; ``("add", v, n)``; ``("ix", v, shift, i)``
    *v* plus ``i << shift`` (*i* None: not known); ``("ld", address)`` what is stored there; ``("ret", f, args, va)`` what
    the call at *va* returned; ``("vret", target, args)`` the same of a call through a register."""

    #: registers a call leaves unknown
    KILLED = tuple(range(19)) + (30,)

    def __init__(self, prog, start, end=None):
        self.prog, self.start = prog, start
        self.end = end or S64.function_extent(prog, start)[0]
        self.calls, self.stores, self.lists = [], [], []
        self.ret = frozenset()
        self._run()

    # -- values
    def _add(self, vals, n):
        if vals is None:
            return None
        out = set()
        for v in vals:
            if v[0] in ("c", "sp"):
                out.add(const(v[1] + n) if v[0] == "c" else ("sp", v[1] + n))
            elif v[0] == "add":
                out.add(("add", v[1], v[2] + n) if v[2] + n else v[1])
            else:
                out.add(("add", v, n) if n else v)
        return frozenset(out)

    @staticmethod
    def _below(vals, cmp_, incl):
        """*vals* picked only when the number just compared is under the limit: ``n + k`` with ``n < 4`` is one of
        the four numbers from *k* up (Pokemon's battles: the area's number plus 41)."""
        if not vals or not cmp_ or len(vals) != 1 or len(cmp_) != 1:
            return vals
        (v,), (_c, n, top) = vals, next(iter(cmp_))
        top += bool(incl)
        k = 0
        if v != n and v[0] == "add" and v[1] == n:
            k = v[2]
        elif v != n:
            return vals
        return frozenset(const(k + i) for i in range(top)) if 0 < top <= 16 and n[0] != "c" else vals

    def _index(self, base, idx, shift):
        if base is None:
            return None
        out = set()
        for b in base:
            for i in (idx or (None,)):
                if i is not None and i[0] == "c":
                    out |= self._add((b,), _sext(i[1] & 0xFFFFFFFF, 32) << shift)
                else:
                    out.add(("ix", b, shift, i))
        return frozenset(out) if len(out) <= _ALTS else None

    def _load(self, addrs, size, st):
        if addrs is None:
            return None
        out = set()
        for a in addrs:
            if a[0] == "sp":
                got = st.get(("s", a[1]))
                if got is None:
                    return None
                out |= got
            elif a[0] == "c":
                v = self.prog.ptrs.get(a[1]) if size == 8 else None
                if v is None and not self.prog.writable_file(a[1]):
                    v = self._word(a[1], size)
                out.add(const(v) if v is not None else ("ld", a))
            else:
                out.add(("ld", a))
        return frozenset(out) if len(out) <= _ALTS else None

    def _word(self, va, size):
        off = self.prog.va2off(va)
        if off is None or off + size > len(self.prog.b):
            return None
        return int.from_bytes(self.prog.b[off:off + size], "little")

    # -- the walk
    def _run(self):
        prog, entry = self.prog, self._entry()
        states, todo, seen = {self.start: entry}, [self.start], collections.Counter()
        joins = self._joins = self._targets()
        while todo:
            # lowest address first, so a join waits for the branches above it
            va = heapq.heappop(todo)
            while todo and todo[0] == va:
                heapq.heappop(todo)
            seen[va] += 1
            if seen[va] > 40:
                continue
            st = dict(states[va])
            while va is not None and va < self.end:
                w = prog.word(va)
                if w is None:
                    break
                outs = self._step(va, w, st)
                nxt = None
                for t in outs:
                    if not self.start <= t < self.end:
                        continue
                    if t == va + 4 and len(outs) == 1 and t not in joins:
                        nxt = t
                        continue
                    if self._merge(states, t, st, seen[t] > 10):
                        heapq.heappush(todo, t)
                va = nxt
        # a second walk over the settled states records the calls and stores
        rec, self._rec = set(), True
        heads = sorted(states)
        for h in heads:
            st, va = dict(states[h]), h
            while va < self.end and va not in rec:
                rec.add(va)
                w = prog.word(va)
                if w is None:
                    break
                outs = self._step(va, w, st)
                if va + 4 not in outs or va + 4 in states:
                    break
                va += 4

    _rec = False

    def _entry(self):
        """The registers a function starts with."""
        out = {k: frozenset([("arg", k)]) for k in range(8)}
        out[31] = frozenset([("sp", 0)])
        return out

    def _targets(self):
        """Every address a branch of the function goes to."""
        ds = (S64.decode(self.prog.word(va) or 0, va) for va in range(self.start, self.end, 4))
        return {d[1] for d in ds if d[0] in ("b", "bcc")}

    def _merge(self, states, t, st, widen):
        """Add *st* to what is known at *t*; True when that changes it. *widen*: a loop is still adding
        alternatives, so the ones it changes are given up."""
        old = states.get(t)
        if old is None:
            states[t] = dict(st)
            return True
        changed = False
        for k in list(old):
            new = st.get(k)
            if new is None:
                del old[k]
                changed = True
            elif not new <= old[k]:
                u = old[k] | new
                if widen or len(u) > _ALTS:
                    del old[k]
                else:
                    old[k] = u
                changed = True
        return changed

    def _args(self, st):
        """The first four arguments as one hashable tuple, each its alternatives or None."""
        return tuple(st.get(k) for k in range(4))

    def _call(self, va, target, st, tail=False):
        args = self._args(st)
        if isinstance(target, int):
            res = frozenset([("ret", target, args, va)])
        else:
            res = frozenset(("vret", t, args) for t in target) if target else None
        if self._rec:
            self.calls.append((va, target, args))
            self._literal(st, args)
            if tail and res:
                self.ret |= res
        if tail:
            return ()
        # a local whose address the callee was handed may be another value now
        for a in args:
            for v in a or ():
                if v[0] == "sp":
                    for k in [k for k in st if isinstance(k, tuple) and v[1] <= k[1] < v[1] + 64]:
                        del st[k]
        for k in self.KILLED + ("cmp",):
            st.pop(k, None)
        if res is not None and _depth(res) < 12:
            st[0] = res
        return (va + 4,)

    def _literal(self, st, args):
        """Note a list of numbers built on the stack and handed on as ``(what, list, how many)`` (``lists``)."""
        at, n = args[1], args[2]
        if not (at and n and len(at) == len(n) == 1):
            return
        (at,), (n,) = at, n
        if at[0] != "sp" or n[0] != "c" or not 1 < n[1] <= 64:
            return
        out = []
        for k in range(n[1]):
            lo, hi = st.get(("s", at[1] + 4 * k)), st.get(("s", at[1] + 4 * k - 4))
            if lo and len(lo) == 1 and next(iter(lo))[0] == "c":
                out.append(next(iter(lo))[1] & 0xFFFFFFFF)
            elif hi and len(hi) == 1 and next(iter(hi))[0] == "c":
                out.append(next(iter(hi))[1] >> 32)
            else:
                return
        self.lists.append(out)

    def _step(self, va, w, st):
        """Apply the instruction at *va* to *st*; the addresses it goes on to."""
        d = S64.decode(w, va)
        k = d[0]
        nxt = (va + 4,)
        if w >> 24 in (0x71, 0xF1, 0x6B, 0xEB, 0x31, 0xB1, 0x2B, 0xAB, 0x6A, 0xEA, 0x72, 0xF2, 0x7A, 0xFA):   # flags set
            st.pop("cmp", None)
            n = st.get(w >> 5 & 31)
            if (w & 0xFFC0001F) == 0x7100001F and n and len(n) == 1:      # cmp Wn, #imm
                st["cmp"] = frozenset([("cmp", next(iter(n)), w >> 10 & 0xFFF)])

        def get(r):
            return frozenset([const(0)]) if r == 31 else st.get(r)

        def put(r, v):
            if r == 31 and v is not None and not all(x[0] == "sp" for x in v):
                return
            if v is None or not v:
                st.pop(r, None)
            else:
                st[r] = v

        if k == "b":
            if self.start <= d[1] < self.end:
                return (d[1],)
            return self._call(va, d[1], st, tail=True)
        if k == "bcc":
            return (va + 4, d[1])
        if k == "bl":
            return self._call(va, d[1], st)
        if k == "blr":
            return self._call(va, st.get(d[1]) or _NO, st)
        if k == "br":
            return self._call(va, st.get(d[1]) or _NO, st, tail=True)
        if k == "ret":
            if self._rec:
                self.ret |= st.get(0) or frozenset([("?",)])
            return ()
        if k in ("adrp", "adr", "movz", "movn", "movi"):
            put(d[1], frozenset([const(d[2])]))
        elif k == "movk":
            old = st.get(d[1])
            put(d[1], frozenset(const((v[1] & ~(0xFFFF << d[3])) | d[2] << d[3]) for v in old)
                if old and all(v[0] == "c" for v in old) else None)
        elif k in ("addi", "subi"):
            put(d[1], self._add(st.get(d[2]), d[3] if k == "addi" else -d[3]))
        elif k == "movr":
            put(d[1], st.get(31) if d[2] == 31 and (w & 0x7FFFFC00) == 0x11000000 else get(d[2]))
        elif k == "ldr" and d[3] is not None:
            put(d[1], self._load(self._add(st.get(d[2]), d[3]), d[4], st))
        elif k == "str" and d[3] is not None:
            self._store(va, self._add(st.get(d[2]), d[3]), get(d[1]), st, d[4])
        elif (w & 0x3F200400) == 0x38000400:                             # ldr/str Rt, [Xn], #n / [Xn, #n]!
            rt, rn, off = w & 31, w >> 5 & 31, _sext(w >> 12 & 0x1FF, 9)
            base = st.get(rn)
            at = self._add(base, off if w >> 11 & 1 else 0)
            val = get(rt)
            put(rn, self._add(base, off))
            if w >> 22 & 3:
                put(rt, self._load(at, 1 << (w >> 30), st))
            else:
                self._store(va, at, val, st, 1 << (w >> 30))
        elif k in ("stp", "ldp"):
            r1, r2, rn, off, mode = d[1:6]
            sc = 8 if w >> 31 else 4
            base = st.get(rn)
            at = self._add(base, 0 if mode == 1 else off)
            if k == "stp":
                self._store(va, at, get(r1), st, sc)
                self._store(va, self._add(at, sc), get(r2), st, sc)
            if mode in (1, 3):
                put(rn, self._add(base, off))
            if k == "ldp":
                v1, v2 = self._load(at, sc, st), self._load(self._add(at, sc), sc, st)
                put(r1, v1)
                put(r2, v2)
        elif k == "other" and (w & 0x7FE00800) == 0x1A800000:            # csel, csinc (cset)
            a, b = get(w >> 5 & 31), get(w >> 16 & 31)
            cond = w >> 12 & 15
            if not w >> 10 & 1 and cond in (2, 3, 8, 9):                 # hs, lo, hi, ls
                if cond in (3, 9):
                    a = self._below(a, st.get("cmp"), cond == 9)
                else:
                    b = self._below(b, st.get("cmp"), cond == 8)
            if w >> 10 & 1:
                b = self._add(b, 1)
            put(w & 31, a | b if a and b else None)
        elif k == "other" and (w & 0x7FC00000) in (0x53000000, 0x13000000):   # ubfm / sbfm: lsl, uxtb, sxtw
            immr, imms = w >> 16 & 63, w >> 10 & 63
            src = get(w >> 5 & 31)
            put(w & 31, src if immr == 0 and imms in (7, 15, 31) else None)
        elif k == "other" and (w & 0xFF200000) in (0x8B000000, 0x8B200000):   # add Xd, Xn, Xm/Wm {ext|lsl} #s
            sh = (w >> 10 & 7) if w >> 21 & 1 else (w >> 10 & 63) if not w >> 22 & 3 else None
            a, b = st.get(w >> 5 & 31), get(w >> 16 & 31)
            if sh is None:
                put(w & 31, None)
            else:
                if not sh and a is not None and b and not _addresses(a) and _addresses(b):
                    a, b = b, a
                put(w & 31, self._index(a, b, sh))
        elif k == "other" and (w & 0x3F200C00) == 0x38200800:            # ldr/str Rt, [Xn, Rm{, ext #s}]
            size = w >> 30
            at = self._index(st.get(w >> 5 & 31), get(w >> 16 & 31), size if w >> 12 & 1 else 0)
            if w >> 22 & 3:
                put(w & 31, self._load(at, 1 << size, st))
            else:
                self._store(va, at, get(w & 31), st, 1 << size)
        else:
            for r in S64.written(w):
                st.pop(r, None)
        return nxt

    def _store(self, va, at, val, st, size):
        if at is None:
            return
        if all(a[0] == "sp" for a in at):
            for a in at:
                if len(at) == 1 and val:
                    st["s", a[1]] = val
                else:
                    st.pop(("s", a[1]), None)
        elif self._rec:
            self.stores.append((va, at, val, size))


def _depth(vals, n=0):
    """How deeply nested the alternatives are (a loop that keeps wrapping a value must settle)."""
    if n > 14:
        return n
    got = n
    for v in vals or ():
        for x in v[1:]:
            if isinstance(x, tuple):
                for y in (x if x and not isinstance(x[0], str) else (x,)):
                    got = max(got, _depth(y if isinstance(y, frozenset) else (y,) if y else (), n + 1))
            elif isinstance(x, frozenset):
                got = max(got, _depth(x, n + 1))
    return got


def _addresses(vals):
    return all(v[0] in ("c", "sp") and (v[0] == "sp" or v[1] > 0x10000) for v in vals)


def _slot_call(target, size=8):
    """``(slot, object value)`` of a call target that is a virtual: ``[[obj] + size * slot]``; None for any other."""
    if isinstance(target, tuple) and target[0] == "ld":
        at = target[1]
        n = 0
        if at[0] == "add":
            at, n = at[1], at[2]
        if at[0] == "ld" and n >= 0 and n % size == 0:
            return n // size, at[1]
    return None


def _subst(v, args):
    """*v* of a callee, its arguments replaced by the caller's alternatives: ``[values]`` ([] when one is not known)."""
    if v is None or v[0] != "arg":
        return [v]
    got = args[v[1]] if v[1] < len(args) else None
    return sorted(got, key=str) if got else []


class Finder:
    """The START calls of one program. *objs*: :func:`.stock_scan_cpp.init_objects`. ``table`` is the address of the
    manager's list of rules (entry *id* = rule *id*'s object; some titles fill it as they start up), read off the
    manager's own getter; None when there is none."""

    #: a pointer's size, and the shift that makes an index one of a list of pointers
    P, SHIFT = 8, 3
    FLOW = Flow

    def __init__(self, prog, model, objs, start_slot, check=None):
        self.prog, self.model, self.slot = prog, model, start_slot
        self.check = check or (lambda: None)
        self.rule_at = {o["obj"]: o for o in objs if o.get("obj")}
        self.nulls = {a for a, o in self.rule_at.items() if (o.get("class") or "").endswith("_null")}
        self.classes = sorted({o["class"] for o in objs if o.get("class")} | self._rule_classes())
        self._fdes = self._functions()
        self._heads = [a for a, _b in self._fdes]
        self._flows, self._sums = {}, {}
        self._owners, self._tails, self._this, self._writes, self._boot, self._statics = None, None, {}, {}, None, None
        self._lists = self._handlers = None
        self._several = set()                                 # functions that start several modes, each at its own call
        n = collections.Counter(o["id"] for o in self.rule_at.values() if o.get("id") is not None)
        self.by_id = {o["id"]: o for o in self.rule_at.values() if n[o.get("id")] == 1}
        self.typeinfos = {c["typeinfo"]: n for n, c in model.items() if c and c.get("typeinfo")}
        self.table, self.managers, self.get_slots = self._manager()

    def flow(self, f):
        got = self._flows.get(f)
        if got is None:
            self.check()
            i = bisect.bisect_left(self._heads, f)
            end = self._fdes[i][1] if i < len(self._heads) and self._heads[i] == f else None
            got = self._flows[f] = self.FLOW(self.prog, f, end)
        return got

    def _functions(self):
        """``[(start, end)]`` of the program's functions, sorted."""
        return sorted({a: b for a, b in self.prog.unwind_records()}.items())

    def _slots(self, cls):
        return S.vslots(self.prog, self.model, cls)

    def fn(self, va):
        """The start of the function *va* is in, by the program's own unwind table where that covers it."""
        i = bisect.bisect_right(self._heads, va) - 1
        if i >= 0 and va < self._fdes[i][1]:
            return self._heads[i]
        return self.prog.func_start(va)

    def _rule_classes(self):
        """The classes that come down from the game's rule classes, a mode's or not (``RuleMission``)."""
        out, todo = set(), ["crule", "cmode", "Rule"]
        kids = collections.defaultdict(list)
        for c, m in self.model.items():
            for b in (m or {}).get("bases") or ():
                kids[b if isinstance(b, str) else b[0]].append(c)
        while todo:
            for c in kids[todo.pop()]:
                if c not in out:
                    out.add(c)
                    if (self.model[c] or {}).get("vtable"):
                        todo.append(c)
        return {c for c in out if (self.model[c] or {}).get("vtable")}

    # -- what the start-up code fills in
    def _booted(self):
        """``(cells, blocks)`` the static initialisers leave behind: ``cells`` ``{address: values stored there}``
        (0 left out), ``blocks`` ``{the value a block from operator new has: {offset: word}}``, each value with the
        function it is in."""
        if self._boot is None:
            p = self.prog
            cells, blocks, fns = collections.defaultdict(set), collections.defaultdict(dict), set()
            for v in p.init_functions():
                w = p.word(v)
                fns.add(v + 4 * _sext(w & 0x3FFFFFF, 26) if self.P == 8 and w is not None and w >> 26 == 5 else v)
            todo, seen = [(f, None) for f in sorted(fns)], set()
            while todo:
                f, this = todo.pop()
                if (f, this) in seen:
                    continue
                seen.add((f, this))
                flow = self.flow(f)
                if this is None:                              # a constructor is handed the object it fills
                    todo += [(t, next(iter(args[0]))[1]) for _va, t, args in flow.calls
                             if isinstance(t, int) and args[0] and len(args[0]) == 1
                             and next(iter(args[0]))[0] == "c" and p.writable_file(next(iter(args[0]))[1])]
                for _va, addr, vals, n in flow.stores:
                    for x in addr:
                        b, off = (x[1], x[2]) if x[0] == "add" else (x, 0)
                        if b == ("arg", 0) and this is not None:
                            b, off = const(this + off), 0
                        if b[0] == "c" and vals:
                            cells[b[1] + off] |= {(f, v) for v in vals if v != const(0)}
                        elif b[0] == "ret" and len(addr) == 1 and vals and len(vals) == 1:
                            (x,) = vals
                            if x[0] == "c" and n in (4, 8):
                                for k in range(0, n, 4):
                                    blocks[f, b][off + k] = x[1] >> 8 * k & 0xFFFFFFFF
            self._boot = dict(cells), dict(blocks)
        return self._boot

    def _filled(self, base):
        """The numbers of a list start-up code fills: *base* is where a pointer to it is kept (a ``vector``)."""
        cells, blocks = self._booted()
        out = []
        for b in sorted(cells.get(base, ()), key=str):
            words = blocks.get(b) or {}
            k = 0
            while k in words:
                out.append(words[k])
                k += 4
        return out

    # -- the rules' manager
    def _getter_table(self, f):
        """The table a getter ``f(mgr, id)`` reads: what it returns is an entry of it at *id* (or the same object cast
        to a class of its own), else a fixed object, the framework's null rule. None for any other function."""
        at = set()
        for v in [x for y in self.flow(f).ret for x in self._uncast(y)[0]]:
            if v[0] == "ld" and v[1][0] == "ix" and v[1][1][0] == "c" and v[1][2] == self.SHIFT \
                    and v[1][3] == ("arg", 1):
                at.add(v[1][1][1])
            elif v[0] != "c" and not (v[0] == "ld" and v[1][0] == "c"):
                return None
        return at.pop() if len(at) == 1 else None

    def _uncast(self, v):
        """``(the object's alternatives, the class or "")`` of a ``dynamic_cast<mode*>(object)``: a call handed two
        of the program's own typeinfos. Any other value is its own object."""
        if v[0] == "ret" and len(v[2]) > 2 and v[2][1] and v[2][2] \
                and all(len(a) == 1 and x[0] == "c" and x[1] in self.typeinfos for a in v[2][1:3] for x in a):
            return v[2][0] or (("?",),), self.typeinfos[next(iter(v[2][2]))[1]]
        return frozenset([v]), ""

    def _fixed(self, cls):
        """The addresses of the fixed objects of class *cls*: where its table is stored, by its constructor or not."""
        p = self.prog
        vptr = const(self.model[cls]["vtable"] + 2 * self.P)
        ctors, at = set(), set()
        for _a, site, _k in self._named(vptr[1]):
            f = self.fn(site)
            for _va, addr, val, _n in self.flow(f).stores:
                if val and vptr in val:
                    if addr == frozenset([("arg", 0)]):
                        ctors.add(f)
                    at |= {a[1] for a in addr if a[0] == "c"}
        for f in ctors:
            for va in p.callers(f):
                for c, _tg, args in self.flow(self.fn(va)).calls:
                    if c == va and args[0]:
                        at |= {a[1] for a in args[0] if a[0] == "c"}
        return at

    def _fixed_class(self, va):
        """The rule class the fixed object at *va* is of; None for any other address."""
        if self._statics is None:
            self._statics = {}
            modes = {o.get("class") for o in self.rule_at.values()}
            for c in self.classes:
                if c not in modes:
                    for a in self._fixed(c):
                        # a parent's table is stored first, the object's own last
                        if a not in self._statics or self._is_a(c, self._statics[a]):
                            self._statics[a] = c
        return self._statics.get(va)

    def _manager(self):
        """``(the rule table, addresses of the manager object, the slots of its get(id))``."""
        p = self.prog
        cls = next((c for c in ("crule_manager", "cmode_manager") if (self.model.get(c) or {}).get("vtable")), None)
        if cls is None:
            return None, frozenset(), {}
        at = self._fixed(cls)
        # its getters: virtuals of it, or the plain functions it is handed to (Fallout)
        got = {}
        for k, f in enumerate(self._slots(cls)):
            t = self._getter_table(f) if f else None
            if t is not None:
                got[k] = t, f
        tabs = collections.Counter(t for t, _f in got.values())
        if not tabs:
            for f in self._plain_getters():
                sites = p.callers(f)
                mine = 0
                for va in sites[:12]:
                    for c, _tg, args in self.flow(self.fn(va)).calls:
                        if c == va and args[0] and all(self._is_manager(a, 0, at) for a in args[0]):
                            mine += 1
                if mine:
                    tabs[self._getter_table(f)] += mine
        if not tabs:
            return None, frozenset(at), {}
        table = tabs.most_common(1)[0][0]
        for v in [v for t, f in got.values() if t == table for y in self.flow(f).ret for v in self._uncast(y)[0]]:
            if v[0] == "c":
                self.nulls.add(v[1])
        return table, frozenset(at), {k for k, (t, _f) in got.items() if t == table}

    def _plain_getters(self):
        """The functions with a getter's shape: an entry of a fixed table at the second argument, read near the
        start (``ldr x0, [x0, w1, uxtw #3]``)."""
        p = self.prog
        p._ensure()
        # ldr Xt, [Xn, W1/X1, ext #3]
        hit = np.nonzero((p.tw & np.uint32(0xFFFF1C00)) == np.uint32(0xF8611800 & 0xFFFF1C00))[0]
        fns = {self.fn(va) for va in (p.tlo + 4 * hit).tolist() if va - self.fn(va) < 64}
        return sorted(f for f in fns if self._getter_table(f) is not None)

    def _in_table(self, v):
        """The id value of a load from the rule table, ``("?",)`` when the index is not followed; else None."""
        if self.table is None or v[0] != "ld" or v[1][0] != "ix" or v[1][1] != const(self.table) \
                or v[1][2] != self.SHIFT:
            return None
        return v[1][3] or ("?",)

    # -- is it a rule?
    def rules_of(self, v, depth=0):
        """What rule the object *v* is: ``[("obj", address) | ("id", value)]``; [] for a null pointer; None when it is
        not provably a rule."""
        if v[0] == "c":
            return [] if v[1] == 0 or v[1] in self.nulls else [("obj", v[1])] if v[1] in self.rule_at else None
        i = self._in_table(v)
        if i is not None:
            return [("id", i)]
        if v[0] == "vret":
            s = _slot_call(v[1], self.P)
            if s and s[0] in self.get_slots and self._is_manager(s[1]):
                return [("id", i) for i in v[2][1] or (("?",),)]
            return None
        if v[0] == "ld" and v[1][0] == "c" and self.table is not None and 0 <= v[1][1] - self.table < self.P * 256:
            return [("id", const((v[1][1] - self.table) // self.P))]
        if v[0] == "ret" and depth < 4:
            out = []
            objs, cast = self._uncast(v)
            if cast:
                for x in objs:
                    one = [("id", x)] if x[0] == "?" else self.rules_of(x, depth + 1)
                    if one is None:
                        return None
                    # which one is not followed: any the cast lets through
                    out += [(k, ("any", cast) if k == "id" and y[0] == "?" else y) for k, y in one]
                return out
            got = self._summary(v[1], depth)
            if not got:
                return got
            for kind, x in got:
                if kind == "obj":
                    out.append((kind, x))
                else:
                    out.extend(("id", y) for y in _subst(x, v[2]) or (("?",),))
            return out
        return None

    def _summary(self, f, depth):
        if f not in self._sums:
            self._sums[f] = None                          # a function that calls itself is not followed
            out = []
            for v in self.flow(f).ret:
                got = self.rules_of(v, depth + 1)
                if got is None:
                    out = None
                    break
                out += got
            self._sums[f] = out
        return self._sums[f]

    def _is_manager(self, v, depth=0, at=None):
        at = self.managers if at is None else at
        if v[0] == "c":
            return v[1] in at
        if v[0] == "ld" and v[1][0] == "c" and depth < 3:             # a pointer to it start-up code sets
            got = self._booted()[0].get(v[1][1])
            return bool(got) and all(self._is_manager(x, depth + 1, at) for _f, x in got)
        if v[0] == "ret" and depth < 3:
            got = self.flow(v[1]).ret
            return bool(got) and all(self._is_manager(x, depth + 1, at) for x in got)
        return False

    # -- the START calls
    def sites(self, slot=None):
        """``[(call VA, function, object value, what rules_of says)]`` of every call through the START slot (or
        straight to a mode's START). *slot*: another virtual's calls instead; [] where that is too common a one."""
        p, other = self.prog, slot is not None
        slot = self.slot if slot is None else slot
        fns = self._slot_callers(slot)
        if other and len(fns) > 300:
            return []
        starts = self._overrides(slot)
        for f in starts:
            fns |= {self.fn(va) for va in p.callers(f)}
        out = []
        for f in sorted(fns):
            for va, target, args in self.flow(f).calls:
                if isinstance(target, int):
                    objs = args[0] if target in starts else None
                else:
                    objs = {s[1] for s in (_slot_call(t, self.P) for t in target) if s and s[0] == slot}
                for v in sorted(objs or (), key=str):
                    out.append((va, f, v, self.rules_of(v)))
        return out

    def _slot_callers(self, slot):
        """The functions that load a pointer at a virtual table's entry *slot* and soon call through a register."""
        p = self.prog
        p._ensure()
        tw, fns = p.tw, set()
        for i in np.nonzero((tw & np.uint32(0xFFFFFC00)) == np.uint32(0xF9400000 | slot << 10))[0].tolist():
            rt = int(tw[i]) & 31
            jumps = {0xD63F0000 | rt << 5, 0xD61F0000 | rt << 5, 0xD61F0200}        # blr, br, br x16
            if any(int(w) in jumps for w in tw[i + 1:i + 24]):
                fns.add(self.fn(p.tlo + 4 * i))
        return fns

    def _named(self, va):
        """``[(address, the site that makes it, how)]`` of the code that names *va*."""
        return self.prog.address_sites(va)

    def _overrides(self, slot):
        out = set()
        for c in self.classes:
            vs = self._slots(c)
            if slot < len(vs) and vs[slot]:
                out.add(vs[slot])
        return out

    # -- who calls, and on what
    def callers(self, f):
        """``[(VA, function)]`` of every ``bl`` to *f* and every ``b`` out of another function into its start."""
        p = self.prog
        if self._tails is None:
            self._tails = collections.defaultdict(list)
            for a, t in self._branches():
                self._tails[t].append(a)
        out = [(va, self.fn(va)) for va in p.callers(f)]
        return out + [(va, g) for va in self._tails.get(f, ()) for g in (self.fn(va),) if g != f]

    def _branches(self):
        """``(address, target)`` of every plain branch."""
        p = self.prog
        p._ensure()
        i = np.nonzero((p.tw & np.uint32(0xFC000000)) == np.uint32(0x14000000))[0]
        d = (p.tw[i] & np.uint32(0x3FFFFFF)).astype(np.int64)
        d = np.where(d >> 25, d - (1 << 26), d)
        return zip((p.tlo + 4 * i).tolist(), (p.tlo + 4 * (i + d)).tolist())

    def args_at(self, f, va):
        return next((args for a, _t, args in self.flow(f).calls if a == va), None)

    def owned(self, f):
        """``[(class, slot)]`` of the rules whose own virtual *f* is."""
        if self._owners is None:
            self._owners = collections.defaultdict(list)
            for c in self.classes:
                for k, g in S.own_slots(self.prog, self.model, c)[1]:
                    self._owners[g].append((c, k))
        return self._owners.get(f) or []

    def owners(self, f, depth=6):
        """``[(class, slot)]`` of the rules' virtuals *f* is reached from: its own, else the first one met on each way
        back through its callers and the code that names it (a callback handed on). Code reached from more than
        eight rules is every mode's: only the nearest of them are kept. [] where several rules share code that
        starts one mode here and another there (Transformers' "next stage"): which of them starts which is not
        known."""
        seen, level, out, near = {f}, [f], set(), None
        for _n in range(depth):
            nxt = []
            for g in level:
                mine = self.owned(g)[:1]
                if mine:
                    out.update(mine)
                    continue
                up = [h for _va, h in self.callers(g)]
                up += [self.fn(r) for r in self.prog.references(g) if self.prog.in_text(r)]
                nxt += [h for h in up if h not in seen and not seen.add(h)]
            near = near or sorted(out)
            level = nxt[:64]
        if len(out) > 1 and any(g in self._several and not self.owned(g) for g in seen):
            return []
        return near if len(out) > 8 and near else sorted(out)

    def this_of(self, f, depth=0):
        """What object *f* works on (its first argument): ``{("cls", a rule's class) | ("at", a fixed object)}``."""
        got = self._this.get(f)
        if got is not None:
            return got
        self._this[f] = set()                                 # a loop of calls adds nothing
        out = {("cls", c) for c, _k in self.owned(f)}
        if not out and depth < 5:
            for va, g in self.callers(f)[:24]:
                args = self.args_at(g, va)
                for v in (args[0] if args and args[0] else ()):
                    out |= self._object(v, g, depth)
        self._this[f] = out
        return out

    def _object(self, v, f, depth=0):
        """:meth:`this_of`'s keys of the object *v* as *f* has it."""
        if v == ("arg", 0):
            return self.this_of(f, depth + 1)
        got = self.rules_of(v)
        if got:
            out = set()
            for kind, x in got:
                if kind == "obj":
                    out.add(("cls", self.rule_at[x]["class"]))
                elif x[0] == "c" and x[1] in self.by_id:
                    out.add(("cls", self.by_id[x[1]]["class"]))
            return out
        if v[0] == "c" and v[1] > 0x10000:
            c = self._fixed_class(v[1])
            return {("cls", c) if c else ("at", v[1])}
        return set()

    # -- the mode's number
    def ids(self, v, f, depth=0):
        """``{(mode id, the function that settles it, the class that keeps it or "")}`` of the id value *v* as *f*
        has it: see the module's words."""
        if depth > 6:
            return set()
        if v[0] == "c":
            n = v[1] & 0xFFFFFFFF
            return {(n, f, "")} if n in self.by_id else set()
        out = set()
        if v[0] == "add" and v[1][0] == "ret":                     # the first of a run of modes plus a random number
            lim = v[1][2][1]
            if lim and len(lim) == 1 and next(iter(lim))[0] == "c" and self._random(v[1][1]):
                got = range(v[2], v[2] + min(next(iter(lim))[1], 64))
                return {(n, f, "") for n in got} if all(n in self.by_id for n in got) else out
            return out
        if v[0] == "any":
            got = {n for n, o in self.by_id.items() if self._is_a(o["class"], v[1])}
            return {(n, f, "") for n in got} if 2 * len(got) < len(self.by_id) else out
        if v[0] == "arg":
            for va, g in self.callers(f)[:64]:
                args = self.args_at(g, va)
                for x in (args[v[1]] if args and args[v[1]] else ()):
                    out |= self.ids(x, g, depth + 1)
            return out
        if v[0] == "ret":
            for x in self.flow(v[1]).ret:
                if x[0] == "arg":
                    for y in _subst(x, v[2]):
                        out |= self.ids(y, f, depth + 1)
                elif x[0] == "c":
                    # the rule asked for the number (``areas->battle()``) is the one that picks it
                    on = {c for o in _subst(("arg", 0), v[2]) for k, c in self._object(o, f) if k == "cls"}
                    out |= {(n, f, next(iter(on)) if len(on) == 1 else "") for n, _f, _c in self.ids(x, f, depth + 1)}
                elif x[0] == "ld":
                    at = self._place(x[1])
                    if at is None:
                        out |= self.ids(x, v[1], depth + 1)
                    elif at[0] == ("arg", 0):
                        for o in _subst(at[0], v[2]):
                            out |= self._field_ids(self._object(o, f), at, f, depth)
            return out
        if v[0] != "ld":
            return out
        if v[1][0] == "ix" and v[1][1][0] == "c" and v[1][2] == 2:
            return {(n, f, "") for n in self._list(v[1][1][1])}
        if v[1][0] == "ix" and v[1][1][0] == "ld" and v[1][1][1][0] == "c" and v[1][2] == 2:
            got = self._filled(v[1][1][1][1])
            # a list made as the game runs: a shuffled copy of the one the same code names
            return {(n, f, "") for n in (got if all(n in self.by_id for n in got) else ()) or self._named_lists(f)}
        at = self._place(v[1])
        return self._field_ids(self._object(at[0], f), at, f, depth) if at else out

    def _is_a(self, cls, base):
        todo = [cls]
        while todo:
            c = todo.pop()
            if c == base:
                return True
            todo += [b if isinstance(b, str) else b[0] for b in (self.model.get(c) or {}).get("bases") or ()]
        return False

    @staticmethod
    def _place(a):
        """``(object, offset, one a player?)`` of a field's address; None for anything else."""
        many = a[0] == "ix"
        if many:
            if a[2] != 2:
                return None
            a = a[1]
        return (a[1], a[2], many) if a[0] == "add" else None

    def _list(self, va):
        """The mode ids of a constant list at *va*: up to the first word that is none, or that other code names."""
        out = []
        while len(out) < 32:
            n = None if self.prog.writable_file(va) else self._word(va)
            if n not in self.by_id or n in out or (out and self.prog.references(va)):
                break
            out.append(n)
            va += 4
        return out if len(out) > 1 else []

    def _word(self, va):
        off = self.prog.va2off(va)
        return None if off is None else int.from_bytes(self.prog.b[off:off + 4], "little")

    def _field_ids(self, objs, at, f, depth):
        """The ids code stores in the field *at* of the objects *objs*. 0 is what an unset field holds, so it is
        never read as mode 0."""
        out = set()
        for g, vals in self.writes(objs, at[1], at[2]):
            for x in vals:
                if x == const(0):
                    continue
                for n, _g, c in self.ids(x, g, depth + 1):
                    cls = {o[1] for o in objs if o[0] == "cls"}
                    out.add((n, f, c or (next(iter(cls)) if len(cls) == 1 else "")))
        return out

    def writes(self, objs, off, many):
        """``[(function, the alternatives)]`` of every store into field *off* (*many*: one word a player) of *objs*."""
        key = frozenset(objs), off, many
        if key in self._writes:
            return self._writes[key]
        out = self._writes[key] = []
        if not objs:
            return out
        for g in self._near(objs, off):
            # (a little helper handed the field's address and the value stores it as well)
            sets = [(va, args[0], args[1]) for va, t, args in self.flow(g).calls
                    if isinstance(t, int) and args[0] and args[1] and any(a[0] in ("add", "ix") for a in args[0])
                    and self._setter(t)]
            for _va, addr, val in [x[:3] for x in self.flow(g).stores] + sets:
                if not val:
                    continue
                for a in addr:
                    pl = self._place(a) or ((("c", a[1] - off), off, False) if a[0] == "c" else None)
                    if pl is None or not (off <= pl[1] < off + 16 if many else pl[1] == off and not pl[2]):
                        continue
                    if self._object(pl[0], g) & objs:
                        out.append((g, val))
                        break
        return out

    def _setter(self, f):
        """*f* stores its second argument where its first one points (one word a player, or the word itself)."""
        return any(val == frozenset([("arg", 1)]) and any((a[1] if a[0] in ("add", "ix") else a) == ("arg", 0)
                                                          for a in addr) for _va, addr, val, _n in self.flow(f).stores)

    def _named_lists(self, f):
        """The modes on the lists of modes that start-up code fills and *f* reads: one list, or one of several (each
        put together from a literal)."""
        if self._lists is None:
            self._lists = {}
            for at, vals in self._booted()[0].items():
                got = self._filled(at)
                if not got:
                    got = [n for g, v in vals if v[0] == "ret" for one in self.flow(g).lists
                           if 2 * sum(n in self.by_id for n in one) > len(one) for n in one if n in self.by_id]
                if len(got) > 1 and all(n in self.by_id for n in got):
                    for k in range(0, 6 * self.P, self.P):
                        for _a, u, _k in self._named(at - k):
                            self._lists.setdefault(self.fn(u), set()).update(got)
        return self._lists.get(f, set())

    def _random(self, f):
        """*f* returns a number below its second argument: the top half of a 32-bit product with it."""
        p = self.prog
        ws = [p.word(va) or 0 for va in range(f, f + 0x100, 4)]
        ws = ws[:ws.index(S64.RET, 5)] if S64.RET in ws[5:] else ws
        return any(w & 0xFFFFFC00 == 0x9BA17C00 for w in ws) and any(w & 0xFFFFFC1F == 0xD360FC00 for w in ws)

    def _near(self, objs, off):
        """The functions worth reading for a store into field *off* of *objs*: the class's own, the ones those hand
        the object on to, the ones that make the field's address, and the ones a fixed object is handed to."""
        p = self.prog
        todo = [(g, 0) for k, c in objs if k == "cls" for g in self._slots(c) if g]
        todo += [(o["ctor"], 0) for o in self.rule_at.values() if ("cls", o.get("class")) in objs and o.get("ctor")]
        seen = {}
        for k, at in objs:
            if k == "at":
                for _a, u, _k in self._named(at):
                    g = self.fn(u)
                    seen[g] = 9
                    todo += [(t, 1) for _va, t, args in self.flow(g).calls
                             if isinstance(t, int) and args[0] == frozenset([const(at)])]
        while todo:
            g, d = todo.pop()
            if seen.get(g, 9) <= d:
                continue
            seen[g] = d
            if d < 3:
                todo += [(t, d + 1) for _va, t, args in self.flow(g).calls
                         if isinstance(t, int) and args[0] == frozenset([("arg", 0)])]
        fns = self._adds(off)
        return sorted(set(seen) | (fns if len(fns) <= 400 else set()))

    def _adds(self, off):
        """The functions that make a field's address, *off* past a register."""
        p = self.prog
        p._ensure()
        hit = np.nonzero((p.tw & np.uint32(0xFFFFFC00)) == np.uint32(0x91000000 | (off & 0xFFF) << 10))[0]
        return {self.fn(va) for va in (p.tlo + 4 * hit).tolist()}

    # -- all of it
    def starts(self):
        """``{mode id: [(call VA, class, slot or None)]}``: every place that starts each mode, with the rule it is
        in (*slot*: in that virtual of it, or in code it calls; None: the rule that keeps which mode it is)."""
        out = collections.defaultdict(list)
        sites = self.sites()
        found = collections.defaultdict(set)
        for _va, f, _v, rules in sites:
            for kind, x in rules or ():
                if kind == "obj" or kind == "id" and x[0] == "c":
                    found[f].add((kind, x))
        self._several = {f for f, got in found.items() if len(got) > 1}
        for va, f, v, rules in sites + self._wrapped():
            self.check()
            if rules is None:
                rules = self._kept(v, f) or self._picker(v)
            for kind, x in rules:
                if kind == "obj":
                    got = {(self.rule_at[x]["id"], f, "")}
                elif kind == "got":
                    got = {x}
                else:
                    got = self.ids(x, f)
                    if x[0] == "?":
                        got = {y for _k, y in self._picker(v)}
                for n, g, keeper in got:
                    if n not in self.by_id:
                        continue
                    by = self.owners(f) or (self.owners(g) if g != f else [])
                    if len(by) > 1:                    # a stage's own code starts the next stage, not itself
                        by = [o for o in by if o[0] != self.by_id[n]["class"]]
                    row = [(va, c, k) for c, k in by] or [(va, keeper, None)]
                    out[n] += [r for r in row if r not in out[n]]
        return dict(out)

    def from_switch(self, va):
        """Is the code at *va* called, a few calls down, by the handler of one of the playfield's switches (an entry
        of the game's switch table: the handler, then its connector, ``CN11``)?"""
        seen, level = set(), [self.fn(va)]
        for _n in range(7):
            seen.update(level)
            if any(self._handles_switch(f) for f in level):
                return True
            level = sorted({g for f in level for _va, g in self.callers(f)} - seen)[:32]
        return False

    def _handles_switch(self, f):
        if self._handlers is None:
            p = self.prog
            self._handlers = set()
            for at, to in p.ptrs.items():
                if p.in_text(to):
                    name = p.cstring(p.ptrs.get(at + 16) or 0) or ""
                    if _CONNECTOR.match(name):
                        self._handlers.add(to)
        return f in self._handlers

    def _wrapped(self):
        """:meth:`sites` rows for the modes another virtual of their own starts (it calls START on itself): the calls
        of that virtual, else that virtual itself, the mode being what starts it."""
        out, slots, supers = [], {}, self._overrides(self.slot)
        ids = {o["class"]: n for n, o in self.by_id.items() if o.get("class")}
        for va, f, v, rules in self.sites():
            if v != ("arg", 0) or rules is not None or f in supers \
                    or any(k == self.slot for _c, k in self.owners(f)):       # START handing on to its parent's
                continue
            mine = sorted(c for k, c in self.this_of(f) if k == "cls" and c in ids)
            by = None
            for c, k in self.owned(f):
                if c in ids and k not in slots:
                    slots[k] = self.sites(k)
                by = by or [x for x in slots.get(k, ()) if x[1] != f and any(
                    kind == "id" and (ids[c], x[1], "") in self.ids(y, x[1]) or kind == "obj" and self.rule_at[y]["id"]
                    == ids[c] for kind, y in x[3] or ())]
            out += by or [(va, f, v, [("id", const(ids[c])) for c in mine])]
        return out

    def _picker(self, v):
        """The modes of a START on what a helper returned, when the helper reads a list of modes and asks the
        manager for one (``force_missions``' next mission)."""
        if v[0] != "ret" or not self._named_lists(v[1]):
            return []
        asks = any(self.rules_of(("ret", t, args, va)) for va, t, args in self.flow(v[1]).calls
                   if isinstance(t, int))
        return [("got", (n, v[1], "")) for n in self._named_lists(v[1])] if asks else []

    def _kept(self, v, f):
        """The rules of an object *f* finds in a field (a screen that is given the mode it is to start)."""
        at = self._place(v[1]) if v[0] == "ld" else None
        out = []
        if at is None or at[2]:
            return out
        for g, vals in self.writes(self._object(at[0], f), at[1], False):
            for x in vals:
                for kind, y in self.rules_of(x) or ():
                    out += [("got", r) for r in self.ids(y, g)] if kind == "id" else [(kind, y)]
        return out


def start_facts(prog, model, objs, check=None):
    """``({mode id: [the table's start lines]}, START slot)`` of a 64-bit program. A start whose rule or switch is not
    known is left out."""
    from . import spike3_rules
    slot = spike3_rules.start_slots(prog, model, objs)[0]
    if slot is None:
        return {}, None
    return start_lines(Finder(prog, model, objs, slot, check)), slot


def start_lines(finder):
    """``{mode id: [the table's start lines]}`` of what *finder* finds."""
    out, slot = {}, finder.slot
    for mid, rows in sorted(finder.starts().items()):
        by = collections.OrderedDict()
        for va, cls, k in rows:
            if cls and k is not None:
                by.setdefault((0, "in %s::v[%d]" % (cls, k)), []).append(va)
            elif cls:
                by.setdefault((1, "picked by %s" % cls), []).append(va)
            elif finder.from_switch(va):
                by.setdefault((2, "from a switch"), []).append(va)
        lines = ["start start: v[%d] of this mode called at %s, %s" % (
            slot, ",".join("0x%x" % v for v in sorted(set(vas))[:4]), who) for (_n, who), vas in sorted(by.items())]
        if lines:
            out[mid] = lines
    return out


def setting_slots(facts, adj):
    """The virtuals that hand the mode's ball save setting to the code every mode shares: most of the classes that
    have their own return a constant, and it is the number of a ``..BALL_SAVE..`` setting. *facts*: ``{class: (base,
    [(slot, function, facts, constant returned)])}``; *adj*: the settings by number."""
    got = collections.defaultdict(list)
    for _b, fs in facts.values():
        for k, _f, _t, cr in fs:
            got[k].append(bool(cr) and "BALL_SAVE" in ((adj.get(cr[0]) or {}).get("name") or ""))
    return {k for k, hits in got.items() if sum(hits) >= 3 and sum(hits) * 2 > len(hits)}


def setting_rows(prog, m, fs, roles, get_adj, adj, save_slots, held, mode_classes):
    """The settings of a mode its own virtuals do not ask for themselves: the one a *save_slots* virtual returns, and
    those read in code only that virtual reaches."""
    for k, f, t, cr in fs:
        n = len(held.get(f, set()) & mode_classes)
        shared = n if n > 1 else 0
        key = "%s.adjustment" % (roles.get(k) or "v%d" % k)
        e = adj.get(cr[0]) if cr and k in save_slots else None
        if e and "BALL_SAVE" in e["name"]:
            m.add(key, e["default"], ("adj", e["name"], cr[0]), cr[2], "adjustment",
                  "v[%d] returns its number, range %s..%s" % (k, e["min"], e["max"]), shared)
        for g, call in _below_only(prog, f, t, get_adj):
            v = call["args"].get("r0")
            e = adj.get(v.v) if isinstance(v, S.Val) else None
            if e:
                kd, words = S.kind_of(v)
                m.add(key, e["default"], ("adj", e["name"], v.v), words, "adjustment",
                      "v[%d] -> 0x%x call 0x%x; the id is %s, range %s..%s" % (
                          k, g, call["va"], S.fmt_kind(kd), e["min"], e["max"]), shared)


def _below_only(prog, f, t, get_adj, depth=3):
    """``[(function, call)]``: the calls of *get_adj* in the functions only *f* reaches, up to *depth* calls down."""
    mine, level, out = {f}, [t], []
    for _n in range(depth):
        nxt = []
        for g in sorted({c["target"] for x in level for c in x.calls if isinstance(c["target"], int)} - mine):
            if g == get_adj or not prog.in_text(g) or prog.references(g) \
                    or not {prog.func_start(va) for va in prog.callers(g)} <= mine:
                continue
            mine.add(g)
            gt = prog.facts(g)
            nxt.append(gt)
            out += [(g, c) for c in gt.calls if c["target"] == get_adj]
        level = nxt
    return out
