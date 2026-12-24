"""What a Spike 2 game program passes to a function, path by path (PAD-2440).

:class:`Paths` walks an ARM function the way the machine could: each branch both ways, with what a
compare settled kept for the rest of the path, so two values picked by the same test stay a pair.
A value is a number, or an expression over what isn't known (a field of an object, a counter):

* ``int``
* ``("s", key)``: something unknown, the same thing wherever the same key shows up
* ``("+", const, ((scale, expr), ...))``: a sum
* ``("m", expr)`` / ``("b", expr)`` / ``("h", expr)``: the word, byte or halfword at an address

The function's own stack is the unknown :data:`SP`, so a place on it is a sum like any other.

:meth:`Paths.expand` turns an expression into the numbers it can be, by going through the table it
reads. Nothing is guessed: what stays unknown is said to be.
"""

from __future__ import annotations

import bisect
import struct

U = 0xFFFFFFFF
SP = ("s", "sp")
#: states kept at one instruction before the walk gives up telling them apart, and in one function
AT, ALL = 64, 20000
_MOVT = 108                               # capstone's ARM_INS_MOVT
#: how deep calls are followed for the value they return, and how long such a function may be
DEEP, LEAF = 3, 90


def plus(a, b, sign=1):
    if isinstance(a, int) and isinstance(b, int):
        return (a + sign * b) & U
    ca, ta = _parts(a)
    cb, tb = _parts(b)
    terms = dict((e, s) for s, e in ta)
    for s, e in tb:
        terms[e] = terms.get(e, 0) + sign * s
    return _sum(ca + sign * cb, terms)


def _signed(v):
    return v - (1 << 32) if v & 0x80000000 else v


def _parts(a):
    if isinstance(a, int):
        return a, ()
    return (a[1], a[2]) if a[0] == "+" else (0, ((1, a),))


def _sum(c, terms):
    t = tuple(sorted(((s, e) for e, s in terms.items() if s), key=repr))
    c &= U
    if not t:
        return c
    return t[0][1] if not c and len(t) == 1 and t[0][0] == 1 else ("+", c, t)


def times(a, k):
    if isinstance(a, int):
        return (a * k) & U
    c, t = _parts(a)
    return _sum(c * k, {e: s * k for s, e in t})


def _on(e, base=None):
    """``(base, offset)`` when *e* is one unknown and an offset, else ``(None, 0)``."""
    if not isinstance(e, tuple) or e[0] not in ("s", "+"):
        return None, 0
    c, t = _parts(e)
    if len(t) == 1 and t[0][0] == 1 and t[0][1][0] == "s" and base in (None, t[0][1]):
        return t[0][1], _signed(c)
    return None, 0


def replace(e, atom, value):
    """*e* with *atom* known to be *value*."""
    if e == atom:
        return value
    if not isinstance(e, tuple) or e[0] == "s":
        return e
    if e[0] == "+":
        out = e[1]
        for s, x in e[2]:
            out = plus(out, times(replace(x, atom, value), s))
        return out
    return (e[0], replace(e[1], atom, value))


def _has(e, atom):
    if e == atom:
        return True
    if not isinstance(e, tuple) or e[0] == "s":
        return False
    return any(_has(x, atom) for _s, x in e[2]) if e[0] == "+" else _has(e[1], atom)


def _atoms(e):
    if isinstance(e, tuple):
        if e[0] == "s":
            yield e
        elif e[0] == "+":
            for _s, x in e[2]:
                yield from _atoms(x)
        else:
            yield from _atoms(e[1])


def depth(e):
    if not isinstance(e, tuple) or e[0] == "s":
        return 0
    return 1 + (max(depth(x) for _s, x in e[2]) if e[0] == "+" else depth(e[1]))


# ---- flags: 16 bits, one for each NZCV ---------------------------------------------------------
def _mask(test):
    return sum(1 << f for f in range(16) if test(f >> 3 & 1, f >> 2 & 1, f >> 1 & 1, f & 1))


CC = (_mask(lambda n, z, c, v: z), _mask(lambda n, z, c, v: not z), _mask(lambda n, z, c, v: c),
      _mask(lambda n, z, c, v: not c), _mask(lambda n, z, c, v: n), _mask(lambda n, z, c, v: not n),
      _mask(lambda n, z, c, v: v), _mask(lambda n, z, c, v: not v), _mask(lambda n, z, c, v: c and not z),
      _mask(lambda n, z, c, v: not c or z), _mask(lambda n, z, c, v: n == v), _mask(lambda n, z, c, v: n != v),
      _mask(lambda n, z, c, v: not z and n == v), _mask(lambda n, z, c, v: z or n != v), 0xFFFF)
ANY = 0xFFFF
EQ, NE, HS, LO, HI, LS, GE, LT, GT, LE = 0, 1, 2, 3, 8, 9, 10, 11, 12, 13
_INV = {LS: 0, LO: -1, LE: 0, LT: -1}
_NOT = {EQ: NE, NE: EQ, HS: LO, LO: HS, HI: LS, LS: HI, GE: LT, LT: GE, GT: LE, LE: GT}


def _compare(a, b):
    r = (a - b) & U
    n, z, c = r >> 31, r == 0, a >= b
    v = ((a ^ b) & (a ^ r)) >> 31 & 1
    return 1 << (n << 3 | z << 2 | c << 1 | v)


class _Shift:
    __slots__ = ("type", "value")


class _Mem:
    __slots__ = ("base", "index", "disp")


class _Operand:
    __slots__ = ("type", "reg", "imm", "mem", "shift", "subtracted", "access")


class _Ins:
    """What the walk needs of one instruction (capstone's own objects are slow to ask again)."""
    __slots__ = ("id", "cc", "operands", "writeback", "post_index", "update_flags", "reads", "writes", "size")

    def __init__(self, I, num):
        self.id, self.cc, self.writeback = I.id, I.cc, bool(I.writeback)
        self.post_index, self.update_flags = bool(getattr(I, "post_index", False)), bool(I.update_flags)
        self.operands = []
        for o in I.operands:
            x = _Operand()
            x.type, x.reg, x.imm, x.subtracted, x.access = o.type, o.reg, o.imm, bool(o.subtracted), o.access
            x.shift = _Shift()
            x.shift.type, x.shift.value = o.shift.type, o.shift.value
            x.mem = _Mem()
            if o.type == 3:
                x.mem.base, x.mem.index, x.mem.disp = o.mem.base, o.mem.index, o.mem.disp
            else:
                x.mem.base = x.mem.index = x.mem.disp = 0
            self.operands.append(x)
        r, w = I.regs_access()
        self.reads = tuple(num(x) for x in r if num(x) is not None)
        self.writes = tuple(w)
        if self.id == _MOVT:            # capstone doesn't say it keeps the low half
            self.reads += (num(self.operands[0].reg),)


class State:
    """Where a path stands: registers, its stack slots, the flags and what they compared, limits."""

    __slots__ = ("regs", "stack", "flags", "cmp", "top")

    def __init__(self, regs, stack, flags=ANY, cmp=None, top=()):
        self.regs, self.stack, self.flags, self.cmp, self.top = regs, stack, flags, cmp, top

    def key(self):
        return (tuple(self.regs), frozenset(self.stack.items()), self.flags,
                self.cmp if self.flags not in (0xFFFF,) or self.cmp else None, self.top)

    def copy(self):
        return State(list(self.regs), dict(self.stack), self.flags, self.cmp, self.top)

    def know(self, atom, value):
        self.regs = [replace(r, atom, value) for r in self.regs]
        self.stack = {o: replace(v, atom, value) for o, v in self.stack.items()}
        if self.cmp:
            self.cmp = (replace(self.cmp[0], atom, value), self.cmp[1])
        self.top = tuple(t for t in self.top if t[0] != atom)


class Paths:
    """The walks of one program. *mem* is its memory (:class:`.prog_start.Memory`), *lo*..*hi* its code."""

    def __init__(self, mem, lo, hi):
        from capstone import CS_ARCH_ARM, CS_MODE_ARM, Cs
        self.mem, self.lo, self.hi = mem, lo, hi
        self.md = Cs(CS_ARCH_ARM, CS_MODE_ARM)
        self.md.detail = True
        self._ins = {}
        self._needs = {}
        self._ret = {}
        self._blind = {}
        self._flow = {}
        self._opening = {}
        #: every call a walk makes itself, ``(pc, function, r0-r3)``, while this is a set
        self.heard = None
        self._this, self._minds = None, set()
        #: words known at an unknown address: an object's class
        self.given = {}
        #: functions whose walk was cut short
        self.cut = set()

    # -- code --
    def ins(self, a):
        got = self._ins.get(a)
        if got is None:
            w = self.mem.word(a)
            got = next(self.md.disasm(struct.pack("<I", w), a), None) if w is not None else None
            self._ins[a] = got = _Ins(got, self._num) if got else False
        return got

    def load(self, kind, addr, table=False):
        """The value at *addr*. A word that isn't a constant of the program stays an expression:
        what start-up left in a variable is only taken when it points at something."""
        if kind == "m" and addr in self.given:
            return self.given[addr]
        if not isinstance(addr, int):
            return self.given.get(addr, (kind, addr)) if kind == "m" else (kind, addr)
        if kind == "m":
            w = self.mem.word(addr)
            if w is None:
                return ("m", addr)
            if self.mem.writable(addr) and not table and self.mem.word(w) is None:
                return ("m", addr)
            return w
        if self.mem.writable(addr) and not table:
            return (kind, addr)
        b = self.mem.byte(addr)
        if b is None:
            return (kind, addr)
        return b if kind == "b" else b | (self.mem.byte(addr + 1) or 0) << 8

    # -- the walk --
    def calls_of(self, start, targets, this):
        """:meth:`calls` for a method run on the object at *this* (a class known by :attr:`given`). What
        happens before the class first matters is walked once for all of them."""
        k, atom = (start, targets), ("s", ("this", 0))
        if k not in self._opening:
            self._this, self._minds = atom, set()
            found, _back = self.calls(start, targets, [atom])
            minds, self._this = self._minds, None
            nexts, prev = self._flow[start, targets, None, False]
            need = self._needs[start, targets, None, False]
            over = self._above(start, nexts, prev)

            def chain(a):
                out = [a]
                while over.get(out[-1], out[-1]) != out[-1]:
                    out.append(over[out[-1]])
                return out
            # the last place every way to a call goes through before the class matters
            ways = [chain(a) for a in minds | {f[0] for f in found}]
            same = [a for a in (ways[0] if ways else ()) if all(a in w for w in ways[1:])
                    and not need.get(a, 0) >> 16 & 1]
            at = same[0] if same else start
            grab = []
            if at != start:
                self.calls(start, targets, [atom], grab=(at, grab))
            self._opening[k] = at, grab
        at, grab = self._opening[k]
        if at == start:
            return self.calls(start, targets, [this])[0]

        def fill(e):
            if not isinstance(e, tuple) or not _has(e, atom):
                return e
            if e == atom:
                return this
            if e[0] == "+":
                out = e[1]
                for s, x in e[2]:
                    out = plus(out, times(fill(x), s))
                return out
            return self.load(e[0], fill(e[1]))
        begin = [State([fill(r) for r in st.regs], {fill(o): fill(v) for o, v in st.stack.items()}, ANY, None,
                       tuple((fill(x), n) for x, n in st.top)) for st in grab]
        return self.calls(start, targets, begin=(at, begin))[0]

    def calls(self, start, targets, args=None, level=0, spots=None, stored=None, begin=None, grab=None):
        """``([(site, target, regs, limits)], [what it returns])`` for every path from *start*: each call of
        one of *targets* with its registers there. *args* are r0.. at the start."""
        regs = [("s", ("a", i)) for i in range(13)] + [SP, ("s", "lr"), 0]
        for i, v in enumerate(args or ()):
            regs[i] = v
        found, back = {}, []
        need = self.needs(start, targets, spots, level)
        blind = self._blind[start, targets if isinstance(targets, frozenset) else frozenset(targets), spots,
                            bool(level)]
        at, n = {}, 0
        work = [(start, State(regs, {}))] if begin is None else [(begin[0], st) for st in begin[1]]
        wide = {}
        while work:
            a, st = work.pop()
            keep = need.get(a)
            I = self.ins(a)
            if keep is None or not I:
                continue
            for i in range(13):
                if not keep >> i & 1:
                    st.regs[i] = 0
            if keep >> 16 & 1 == 0:
                st.flags, st.cmp = ANY, None
            if st.top:
                st.top = tuple(t for t in st.top if any(_has(r, t[0]) for r in st.regs)
                               or any(_has(v, t[0]) for v in st.stack.values()))
            seen = at.setdefault(a, set())
            if len(seen) > 3 and st.stack:
                self._forget(st)
            if a in wide:
                self._widen(a, st, wide[a])
            k = st.key()
            if k in seen:
                continue
            seen.add(k)
            n += 1
            if grab and a == grab[0]:
                grab[1].append(st)
                continue
            if len(seen) % AT == 0:
                wide[a] = self._varied(seen, max(1, 8 >> len(seen) // AT - 1))
                self.cut.add(start)
            if n > ALL or (level and n > 1500):
                self.cut.add(start)
                if level:
                    return [], None
                break
            cc = I.cc - 1 if I.cc else 14
            if cc > 13:
                self._step(a, I, st, work, targets, found, back, level, stored, a in blind)
                continue
            yes, no = st.flags & CC[cc], st.flags & ~CC[cc] & ANY
            if no:
                s = st.copy()
                s.flags = no
                self._learn(s, _NOT.get(cc))
                work.append((a + 4, s))
            if yes:
                st.flags = yes
                self._learn(st, cc)
                self._step(a, I, st, work, targets, found, back, level, stored, a in blind)
        return list(found.values()), back

    def needs(self, start, targets, spots, level):
        """``{pc: registers still of use there}`` (bit 16: the flags) for the instructions on the way to a
        call of *targets*, to one of *spots*, or (following a call, *level*) to the function's end."""
        from capstone import arm_const as C
        k = (start, targets if isinstance(targets, frozenset) else frozenset(targets), spots, bool(level))
        got = self._needs.get(k)
        if got is not None:
            return got
        nexts, work = {}, [start]
        ends, prev = {}, {}
        while work:
            a = work.pop()
            if a in nexts or not self.lo <= a < self.hi or len(nexts) > 12000:
                continue
            I = self.ins(a)
            nexts[a] = ()
            if not I:
                continue
            m, ops, out, always = I.id, I.operands, [a + 4], I.cc in (0, 15)
            pc = 15 in [self._num(x) for x in I.writes]
            if spots and a in spots:
                ends[a] = 0xFFFF
            if m in (C.ARM_INS_BL, C.ARM_INS_BLX):
                if ops[0].type != C.ARM_OP_IMM and any(t < 0 or True for t in targets) and self._virtual:
                    ends[a] = 0xF
                if ops[0].type == C.ARM_OP_IMM and ops[0].imm & U in targets:
                    ends[a] = 0xF
            elif m in (C.ARM_INS_B, C.ARM_INS_BX):
                out = [] if always else out
                t = ops[0].imm & U if m == C.ARM_INS_B else None
                if t is not None and t not in targets and not self._starts(t):
                    out.append(t)
                elif t in targets:
                    ends[a] = 0xF
                elif level:
                    ends[a] = 0xF
            elif pc:
                out = [] if always else out
                if m == C.ARM_INS_LDR and ops[1].mem.base and self._num(ops[1].mem.base) == 15:
                    for i in range(256):
                        t = self.mem.word(a + 8 + 4 * i)
                        if t is None or t & 3 or abs(t - a) > 0x8000 or not self.lo <= t < self.hi:
                            break
                        out.append(t)
                elif level:
                    ends[a] = 1
            nexts[a] = out
            work += out
        for a, out in nexts.items():
            for t in out:
                prev.setdefault(t, []).append(a)
        loads, was, hot, side = (frozenset(), False), None, set(), {}
        while (loads, len(hot)) != was:
            was = loads, len(hot)
            need, blind, does = self._relevant(nexts, prev, ends, spots, loads, hot)
            if not side:
                side = self._sides(nexts, prev)
            hot |= {a for a, part in side.items() if a not in hot and a in need and not does.isdisjoint(part)}
            offs, on = set(), False
            for a in need:
                I = self.ins(a)
                if not I or not need[a]:
                    continue
                if I.id in (C.ARM_INS_LDR, C.ARM_INS_LDRB, C.ARM_INS_LDRH):
                    m = I.operands[1].mem
                    after = 0
                    for t in nexts.get(a, ()):
                        after |= need.get(t, 0)
                    if not after >> (self._num(I.operands[0].reg) or 0) & 1:
                        continue
                    offs.add(None if m.index else m.disp)
                    on = on or bool(m.index) and self._num(m.base) == 13
                elif I.id in (C.ARM_INS_LDM, C.ARM_INS_LDMDB, C.ARM_INS_LDMIB, C.ARM_INS_LDMDA):
                    offs.add(None)
                    on = True
                elif not on and 13 in I.reads and not I.id == C.ARM_INS_PUSH:
                    # an address on the stack is taken, and used
                    after = 0
                    for t in nexts.get(a, ()):
                        after |= need.get(t, 0)
                    on = any(after >> (self._num(x) or 0) & 1 for x in I.writes if self._num(x) not in (None, 13))
            loads = (frozenset(offs) | loads[0], on or loads[1])
        self._needs[k] = need
        self._blind[k] = blind
        self._flow[k] = nexts, prev
        return need

    @staticmethod
    def _above(root, down, up):
        """``{node: the last node every way from *root* to it goes through}``, following *down*."""
        order, seen, stack = [], {root}, [(root, iter(down.get(root, ())))]
        while stack:
            a, it = stack[-1]
            for t in it:
                if t not in seen:
                    seen.add(t)
                    stack.append((t, iter(down.get(t, ()))))
                    break
            else:
                order.append(a)
                stack.pop()
        rank = {a: i for i, a in enumerate(order)}
        got, change = {root: root}, True
        while change:
            change = False
            for a in reversed(order[:-1]):
                new = None
                for t in up.get(a, ()):
                    if t not in got:
                        continue
                    while new is not None and new != t:
                        while rank[new] < rank[t]:
                            new = got[new]
                        while rank[t] < rank[new]:
                            t = got[t]
                    new = t
                if got.get(a) != new:
                    got[a], change = new, True
        return got

    def _sides(self, nexts, prev):
        """``{branch: the instructions run on one side of it only}`` (up to where its sides meet again)."""
        out, last = {}, -1
        after = {a: [x for x in t if x in nexts] or [last] for a, t in nexts.items()}
        before = {**prev, last: [a for a, t in after.items() if t == [last]]}
        meet = self._above(last, before, after)
        for a, t in nexts.items():
            if len(t) < 2:
                continue
            part, work, end = set(), list(t), meet.get(a)
            while work:
                x = work.pop()
                if x == end or x in part or x not in nexts:
                    continue
                part.add(x)
                work += nexts[x]
            out[a] = part
        return out

    def _relevant(self, nexts, prev, ends, spots, loads, hot):
        """``(registers still of use at each instruction, the stores nothing looks at again, the instructions
        that matter)`` when only what is at one of the offsets *loads* is ever read back and only the
        branches *hot* decide anything."""
        from capstone import arm_const as C
        need, work, blind, does = {}, list(ends), set(), set(ends)
        for a in ends:
            need[a] = 0
        while work:
            a = work.pop()
            I = self.ins(a)
            if not I:
                continue
            after = 0
            for t in nexts.get(a, ()):
                after |= need.get(t, 0)
            m, cond = I.id, I.cc not in (0, 15)
            now = after | ends.get(a, 0)
            if m in (C.ARM_INS_BL, C.ARM_INS_BLX):
                acts = after & 0x500F or a in ends
                now = (after & ~0x1500F) | (0xF if after & 1 else 0) | ends.get(a, 0)
                if I.operands[0].type == C.ARM_OP_REG and (after & 1 or a in ends):
                    now |= 1 << self._num(I.operands[0].reg)
            else:
                acts = False
                writes = 0
                for x in I.writes:
                    if self._num(x) is not None:
                        writes |= 1 << self._num(x)
                stores = m in (C.ARM_INS_STR, C.ARM_INS_STRB, C.ARM_INS_STRH, C.ARM_INS_PUSH, C.ARM_INS_STM,
                               C.ARM_INS_STMDB, C.ARM_INS_STMIB, C.ARM_INS_STMDA)
                sets = I.update_flags or m in (C.ARM_INS_CMP, C.ARM_INS_CMN, C.ARM_INS_TST, C.ARM_INS_TEQ)
                if stores and spots and a not in spots and 13 not in I.reads:
                    stores = False
                if stores and m in (C.ARM_INS_STR, C.ARM_INS_STRB, C.ARM_INS_STRH) and not (spots and a in spots):
                    x = I.operands[1].mem
                    if x.disp not in loads[0] and None not in loads[0] and not (
                            loads[1] and self._num(x.base) == 13):
                        blind.add(a)            # nobody reads it back
                        stores = False
                if after & writes & 0x3FFF or stores or a in ends or writes >> 15 & 1:
                    acts = True
                if acts or sets and after >> 16 & 1:
                    if not cond:
                        now &= ~(writes & 0x1FFF)
                        if sets:
                            now &= ~0x10000
                    for i in I.reads:
                        now |= 1 << i
                elif sets and not cond:
                    now &= ~0x10000
            if acts:
                does.add(a)
            if cond and (a in hot if m == C.ARM_INS_B else acts):
                now |= 0x10000
            if a not in need or now | need[a] != need[a] or a in ends and not need[a]:
                need[a] = now | need.get(a, 0)
                work += prev.get(a, ())
        return need, blind, does

    #: whether calls through a pointer can be a target too
    _virtual = False

    @staticmethod
    def _learn(st, cc):
        """What the compare settled now that condition *cc* holds."""
        if not st.cmp or cc is None:
            return
        x, c = st.cmp
        if isinstance(x, int):
            return
        k, terms = _parts(x)
        if len(terms) != 1 or terms[0][0] != 1:
            return
        atom = terms[0][1]
        if cc == EQ:
            st.know(atom, (c - k) & U)
        elif cc in _INV:
            top = c + _INV[cc] - _signed(k)
            if 0 <= top < 4096:
                st.top = tuple(sorted([t for t in st.top if t[0] != atom] + [(atom, top)], key=repr))

    @staticmethod
    def _forget(st):
        """Drop what was written to places the path can't reach any more."""
        live = {x for v in st.regs for x in _atoms(v)}
        live.add(SP)
        more = [o for o in st.stack if _on(o)[0] in live]
        kept = {}
        while more:
            for o in more:
                kept[o] = st.stack[o]
                live.update(_atoms(st.stack[o]))
            more = [o for o in st.stack if o not in kept and _on(o)[0] in live]
        if len(kept) < len(st.stack):
            st.stack = kept

    @staticmethod
    def _varied(seen, most):
        """The registers and places that had more than *most* values in the states *seen*."""
        got = {}
        for regs, stack, _f, _c, _t in seen:
            for i, v in enumerate(regs):
                got.setdefault(i, set()).add(v)
            for o, v in stack:
                got.setdefault(o, set()).add(v)
        return {o for o, v in got.items() if len(v) > most}

    @staticmethod
    def _widen(a, st, wide):
        """Too many states here: what kept changing is just unknown from now on."""
        for i in range(13):
            if i in wide:
                st.regs[i] = ("s", (a, i))
        for o in st.stack:
            if o in wide:
                st.stack[o] = ("s", ("sp", a, o))
        st.cmp, st.top = None, ()

    def _step(self, a, I, st, work, targets, found, back, level, stored=None, blind=False):
        from capstone import arm_const as C
        ops, m, r = I.operands, I.id, st.regs
        num = self._num

        def reg(o):
            i = num(o)
            return a + 8 if i == 15 else r[i]

        def fresh(tag=0):
            return ("s", (a, tag))

        def val(o):
            if o.type == C.ARM_OP_IMM:
                return o.imm & U
            if o.type != C.ARM_OP_REG or num(o.reg) is None:
                return None
            v = reg(o.reg)
            t, k = o.shift.type, o.shift.value
            if not t:
                return v
            if t == C.ARM_SFT_LSL:
                return times(v, 1 << k)
            if isinstance(v, int) and t == C.ARM_SFT_LSR:
                return v >> k
            if isinstance(v, int) and t == C.ARM_SFT_ASR:
                return (_signed(v) >> k) & U
            return None

        def put(i, v, tag=0):
            r[i] = fresh(tag) if v is None or depth(v) > 7 else v

        def ea(o):
            b = reg(o.mem.base)
            if o.mem.index:
                x = r[num(o.mem.index)]
                if o.shift.type:
                    x = times(x, 1 << o.shift.value) if o.shift.type == C.ARM_SFT_LSL else None
                return None if x is None else plus(b, x, -1 if o.subtracted else 1)
            return plus(b, o.mem.disp & U)

        def read(kind, e):
            if e is None:
                return None
            if e in st.stack:
                return st.stack[e] if kind == "m" else None
            return None if _on(e, SP)[0] else self.load(kind, e)

        def go(to):
            work.append((to, st))

        def call(t, tail=False):
            if t in targets:
                own = frozenset((p, v) for p, v in st.stack.items()
                                if any(_has(x, _on(p)[0]) for x in r[:4]))
                found[a, t, tuple(r[:4]), st.top, own] = (a, t, tuple(r[:4]), st.top, own)
            if self.heard is not None and not level:
                self.heard.add((a, t, tuple(r[:4])))
            outs = None
            if isinstance(t, int) and t not in targets:
                outs = self._returns(t, tuple(r[:4]), level, a)
            if self._this and not level and outs is None and any(_has(x, self._this) for x in (t, *r[:4])):
                self._minds.add(a)
            for v in r[:4]:                      # a stack place handed over may be written by the call
                base, off = _on(v, SP)
                if base:
                    for o in [o for o in st.stack if _on(o, SP)[0] and off <= _on(o)[1] < off + 64]:
                        del st.stack[o]
            for i in (0, 1, 2, 3, 12, 14):
                r[i] = fresh(i)
            st.flags, st.cmp = ANY, None
            for v in outs or (r[0],):
                s = st.copy()
                s.regs[0] = v
                if tail:
                    back.append(v)
                else:
                    work.append((a + 4, s))

        if m in (C.ARM_INS_BL, C.ARM_INS_BLX):
            o = ops[0]
            return call(o.imm & U if o.type == C.ARM_OP_IMM else reg(o.reg))
        if m == C.ARM_INS_B:
            t = ops[0].imm & U
            if t in targets or self._starts(t):
                return call(t, tail=True)
            return go(t)
        if m == C.ARM_INS_BX:
            v = reg(ops[0].reg)
            if num(ops[0].reg) == 14:
                return back.append(r[0])
            return call(v, tail=True)
        if m == C.ARM_INS_PUSH or (m in (C.ARM_INS_STMDB, C.ARM_INS_STMIB, C.ARM_INS_STM, C.ARM_INS_STMDA)):
            regs, base, wb = (ops, 13, True) if m == C.ARM_INS_PUSH else (ops[1:], num(ops[0].reg), I.writeback)
            b = r[base]
            size = 4 * len(regs)
            down = m in (C.ARM_INS_PUSH, C.ARM_INS_STMDB)
            lo = plus(b, size, -1) if down else b
            if _on(lo)[0]:
                for k, o in enumerate(regs):
                    st.stack[plus(lo, 4 * k)] = r[num(o.reg)] if num(o.reg) is not None else fresh(k)
            if wb:
                put(base, lo if down else plus(b, size))
            return go(a + 4)
        if m == C.ARM_INS_POP or m in (C.ARM_INS_LDM, C.ARM_INS_LDMDB, C.ARM_INS_LDMIB, C.ARM_INS_LDMDA):
            regs, base, wb = (ops, 13, True) if m == C.ARM_INS_POP else (ops[1:], num(ops[0].reg), I.writeback)
            b = r[base]
            lo = plus(b, 4 * len(regs), -1) if m == C.ARM_INS_LDMDB else b
            done = False
            for k, o in enumerate(regs):
                i = num(o.reg)
                if i == 15:
                    done = True
                    continue
                put(i, read("m", None if lo is None else plus(lo, 4 * k)), i)
            if wb and base not in [num(o.reg) for o in regs]:
                put(base, lo if m == C.ARM_INS_LDMDB else (plus(b, 4 * len(regs)) if b is not None else None))
            if done:
                return back.append(r[0])
            return go(a + 4)
        if m in (C.ARM_INS_LDR, C.ARM_INS_LDRB, C.ARM_INS_LDRH):
            mem = ops[1]
            if mem.type != C.ARM_OP_MEM:
                return None
            i = num(ops[0].reg)
            e = reg(mem.mem.base) if I.post_index else ea(mem)
            if i == 15:
                return self._switch(a, I, st, e, work)
            v = read({C.ARM_INS_LDR: "m", C.ARM_INS_LDRB: "b", C.ARM_INS_LDRH: "h"}[m], e)
            if I.writeback:
                put(num(mem.mem.base), plus(e, val(ops[2])) if I.post_index and len(ops) > 2 and val(ops[2]) is not None
                    else ea(mem), "w")
            put(i, v)
            return go(a + 4)
        if m in (C.ARM_INS_STR, C.ARM_INS_STRB, C.ARM_INS_STRH):
            mem = ops[1]
            e = reg(mem.mem.base) if I.post_index else ea(mem)
            if stored is not None and a in stored[0]:
                stored[1].add((a, e, r[num(ops[0].reg)], st.top))
            if _on(e)[0] and not blind:
                if m == C.ARM_INS_STR:
                    st.stack[e] = r[num(ops[0].reg)]
                else:
                    st.stack.pop(e, None)
            if I.writeback:
                put(num(mem.mem.base), plus(e, val(ops[2])) if I.post_index and len(ops) > 2 and val(ops[2]) is not None
                    else ea(mem), "w")
            return go(a + 4)
        if m in (C.ARM_INS_CMP, C.ARM_INS_CMN, C.ARM_INS_TST, C.ARM_INS_TEQ):
            x, y = reg(ops[0].reg), val(ops[1])
            st.flags, st.cmp = ANY, None
            if self._this and not level and any(_has(e, ("m", self._this)) for e in (x, y)):
                self._minds.add(a)
            if m == C.ARM_INS_CMP and y is not None:
                if isinstance(x, int) and isinstance(y, int):
                    st.flags = _compare(x, y)
                elif isinstance(y, int):
                    st.cmp = (x, y)
            return go(a + 4)
        if not ops or ops[0].type != C.ARM_OP_REG or num(ops[0].reg) is None or not (
                ops[0].access & 2):
            for x in I.writes:
                if num(x) is not None and num(x) != 15:
                    put(num(x), None, num(x))
            return go(a + 4)
        i, v = num(ops[0].reg), None
        if m in (C.ARM_INS_MOV, C.ARM_INS_MOVW) and len(ops) == 2:
            v = val(ops[1])
        elif m == C.ARM_INS_MOVT:
            v = r[i] & 0xFFFF | (ops[1].imm & 0xFFFF) << 16 if isinstance(r[i], int) else None
        elif m == C.ARM_INS_MVN:
            v = val(ops[1])
            v = ~v & U if isinstance(v, int) else None
        elif m in (C.ARM_INS_ADD, C.ARM_INS_SUB, C.ARM_INS_RSB):
            x, y = (ops[1], ops[2]) if len(ops) > 2 else (ops[0], ops[1])
            x, y = val(x), val(y)
            if m == C.ARM_INS_RSB:
                x, y = y, x
            v = None if x is None or y is None else plus(x, y, 1 if m == C.ARM_INS_ADD else -1)
        elif m in (C.ARM_INS_LSL, C.ARM_INS_LSR, C.ARM_INS_ASR) and len(ops) > 2 and ops[2].type == C.ARM_OP_IMM:
            x, k = val(ops[1]), ops[2].imm
            if m == C.ARM_INS_LSL and x is not None:
                v = times(x, 1 << k)
            elif isinstance(x, int):
                v = x >> k if m == C.ARM_INS_LSR else (_signed(x) >> k) & U
        elif m in (C.ARM_INS_MUL, C.ARM_INS_MLA):
            x, y = val(ops[1]), val(ops[2])
            v = times(x, y) if isinstance(y, int) else times(y, x) if isinstance(x, int) else None
            if m == C.ARM_INS_MLA and v is not None:
                z = val(ops[3])
                v = None if z is None else plus(v, z)
        elif m in (C.ARM_INS_AND, C.ARM_INS_ORR, C.ARM_INS_EOR, C.ARM_INS_BIC) and len(ops) > 1:
            x, y = (val(ops[1]), val(ops[2])) if len(ops) > 2 else (val(ops[0]), val(ops[1]))
            if isinstance(x, int) and isinstance(y, int):
                v = {C.ARM_INS_AND: x & y, C.ARM_INS_ORR: x | y, C.ARM_INS_EOR: x ^ y, C.ARM_INS_BIC: x & ~y & U}[m]
        elif m in (C.ARM_INS_UXTB, C.ARM_INS_UXTH):
            v = val(ops[1])
            if isinstance(v, int):
                v &= 0xFF if m == C.ARM_INS_UXTB else 0xFFFF
        else:
            for x in I.writes:
                if num(x) is not None and num(x) != 15:
                    put(num(x), None, num(x))
            if i == 15:
                return None
            if I.update_flags:
                st.flags, st.cmp = ANY, None
            return go(a + 4)
        if i == 15:
            return go(v) if isinstance(v, int) else None
        if I.update_flags:
            st.flags, st.cmp = ANY, None
            if isinstance(v, int):
                n, z = v >> 31, v == 0
                st.flags = sum(1 << (n << 3 | z << 2 | c) for c in range(4))
            elif v is not None and m in (C.ARM_INS_SUB, C.ARM_INS_MOV):
                st.cmp = (v, 0)
        put(i, v)
        return go(a + 4)

    def _switch(self, a, I, st, e, work):
        """``ldr pc, [table, x, lsl #2]``: a path for each entry."""
        if isinstance(e, int):
            t = self.mem.word(e)
            return work.append((t, st)) if t and self.lo <= t < self.hi else None
        c, terms = _parts(e) if e is not None else (0, ())
        if len(terms) != 1 or terms[0][0] != 4:
            return None
        k, x = _parts(terms[0][1])
        atom = terms[0][1]
        top = dict(st.top).get(atom, 255)
        for i in range(top + 1):
            t = self.mem.word(c + 4 * i)
            if t is None or t & 3 or abs(t - a) > 0x8000 or not self.lo <= t < self.hi:
                break
            s = st.copy()
            s.know(atom, i)
            work.append((t, s))
        return None

    _NUMS = None

    @classmethod
    def _num(cls, reg):
        if cls._NUMS is None:
            from capstone import arm_const as C
            cls._NUMS = {getattr(C, "ARM_REG_R%d" % i): i for i in range(13)}
            cls._NUMS.update({C.ARM_REG_SP: 13, C.ARM_REG_LR: 14, C.ARM_REG_PC: 15})
        return cls._NUMS.get(reg)

    #: a function start test, set by the reader (``Program.func_start``)
    starts = None

    def _starts(self, t):
        return bool(self.starts and self.starts(t) == t)

    def _returns(self, t, args, level, at=0):
        """What the function at *t* can return for *args*, or ``None`` when that isn't known in few steps.
        Values that aren't places in memory are left as one unknown: a yes or no doesn't pick a path here."""
        if level >= DEEP or not self.lo <= t < self.hi:
            return None
        known = tuple(v if isinstance(v, int) or v in self.given else ("s", ("a", i)) for i, v in enumerate(args))
        k = (t, known)
        if k not in self._ret:
            self._ret[k] = None
            _f, back = self.calls(t, frozenset(), known, level + 1)
            uniq = list(dict.fromkeys(back or ()))
            if len(uniq) > 1 and not all(isinstance(v, int) and self.mem.word(v) is not None for v in uniq if v):
                uniq = []
            self._ret[k] = uniq if 0 < len(uniq) <= 24 and None not in uniq and not any(
                _has(v, SP) for v in uniq) else None
        out = self._ret[k]
        return out and [self._bring(v, args, at) for v in out]

    def _bring(self, e, args, at):
        """A returned *e* in the caller's terms: what it was handed, and unknowns of this call only."""
        if not isinstance(e, tuple) or e in self.given:
            return e
        if e[0] == "s":
            if isinstance(e[1], tuple) and e[1][0] == "a":
                return args[e[1][1]] if e[1][1] < 4 else ("s", (at, e[1]))
            return ("s", (at, e[1])) if isinstance(e[1], tuple) and len(repr(e[1])) < 80 else ("s", (at, 0))
        if e[0] == "+":
            out = e[1]
            for s, x in e[2]:
                out = plus(out, times(self._bring(x, args, at), s))
            return out
        return self.load(e[0], self._bring(e[1], args, at))

    # -- from expressions to numbers --
    def value(self, e, env, own=None):
        """*e* as a number with each unknown of it in *env*, else ``None``. *own* is what the function
        wrote itself: ``{address: value}``."""
        v = self.told(e, env, own or {})
        return v if isinstance(v, int) else None

    def told(self, e, env, own, later=False):
        """*e* with what *env* knows filled in; *later* leaves a word the start-up left at 0 as it is, for what
        the program stores there afterwards."""
        if e is None or isinstance(e, int):
            return e
        if e in env:
            return env[e]
        if e[0] == "s":
            return e
        if e[0] == "+":
            out = e[1]
            for s, x in e[2]:
                v = self.told(x, env, own, later)
                if v is None:
                    return None
                out = plus(out, times(v, s))
            return out
        a = self.told(e[1], env, own, later)
        if a is None:
            return None
        if not isinstance(a, int):
            return self.told(own[a], env, own, later) if a in own else (e[0], a)
        c, terms = _parts(e[1])
        if terms and self.mem.word(c & ~3) is not None and not c <= a < self.end(c, min(abs(s) for s, _x in terms)):
            return None
        got = self.load(e[0], a, table=True)
        return (e[0], a) if later and got == 0 and self.mem.writable(a) else got

    #: every address the program mentions, in order (set by the reader)
    marks = ()

    def end(self, base, step):
        """Where the table at *base*, of entries *step* long, has to stop: at the next thing the program
        mentions by address."""
        size = self.mem.sizes.get(base)
        if size:
            return base + size
        i = bisect.bisect_left(self.marks, base + max(step, 1))
        return self.marks[i] if i < len(self.marks) else U

    def _table(self, base):
        """Whether what is read from *base* on is a table of the program, not a player's counters."""
        w = self.mem.word(base & ~3)
        return w is not None and (not self.mem.writable(base) or any(
            self.mem.word(self.mem.word((base & ~3) + 4 * i) or 0) is not None for i in range(2)))

    def unknowns(self, e, out=None, own=None):
        """What *e* needs told: the indexes of the tables it reads, or itself."""
        own = own or {}
        out = [] if out is None else out
        if isinstance(e, int) or e is None or e == SP:
            return out
        if e[0] == "+":
            for _s, x in e[2]:
                self.unknowns(x, out, own)
        elif isinstance(e[1], int) and e[0] != "s":
            out += [e] if e not in out else []
        elif e[0] == "s":
            if e not in out:
                out.append(e)
        else:
            c, terms = _parts(e[1])
            mine = [x for s, x in terms if s == 1 and any(_on(p)[0] == x for p in own)]
            if mine:
                self.unknowns(_sum(0, {x: s for s, x in terms if x not in mine}), out, own)
            elif self._table(c) or any(x[0] == "m" and self.unknowns(x, None, own) != [x] for _s, x in terms):
                self.unknowns(e[1], out, own)
            elif e not in out:
                out.append(e)
        return out
