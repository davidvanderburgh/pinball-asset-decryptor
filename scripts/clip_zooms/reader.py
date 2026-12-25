"""How far each clip is zoomed, every time the game plays it (PAD-2440).

Spike 2 Godzilla plays most clips through one shared player, and the zoom isn't the clip's: each call
hands over a crop label with the clip's name. :class:`Reader` finds those calls in the game program and
reads, path by path (:mod:`.prog_paths`), the clip and crop pairs each one can pass. A crop that can't be
read is said to be unknown, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass

#: most entries read from one table
MANY = 400
#: how far up the callers a clip or crop handed in is followed
UP = 4
#: how far past a setting's place in the block a screen reads it a starting process is handed it
SETTINGS = 0x30
#: where a process that shows a screen is handed the screen's number
SCREEN = 0xA0


def prog_base(addr):
    """``(what it is relative to, offset)`` of an address; ``(None, 0)`` for a plain number."""
    from .prog_paths import _parts, _signed
    if isinstance(addr, int):
        return None, 0
    c, terms = _parts(addr)
    if len(terms) == 1 and terms[0][0] == 1:
        return terms[0][1], _signed(c)
    return ("?",), 0


@dataclass(frozen=True)
class Use:
    """One clip, played by one call."""
    name: str
    crop: str | None        # the crop label, None = not known
    loop: int | None        # 1 = plays over and over, None = not known
    fn: int                 # the function that picked the clip
    site: int
    cls: str = ""           # the class whose code it ran as


def _words(e):
    """The words of memory in *e* that aren't known, innermost first."""
    if not isinstance(e, tuple) or e[0] == "s":
        return []
    if e[0] == "+":
        return [w for _s, x in e[2] for w in _words(x)]
    return _words(e[1]) + ([e] if e[0] == "m" else [])


class Reader:
    def __init__(self, elf, names, labels, play, prog=None, model=None):
        from pinball_decryptor.plugins.stern import stock_scan as S
        from . import prog_paths, prog_start
        self.S, self.names, self.play = S, set(names), play
        self.labels = set(labels)
        self.prog = prog or S.program(elf)
        self.model = model or S.class_model(self.prog)
        self.mem = prog_start.still(elf)
        lo = self.prog.tlo
        hi = lo + 4
        for a, b, _w in self.mem.parts:
            if a <= lo < a + len(b):
                hi = a + len(b)
        self._fn = {}
        self.slots = {}
        for cls, m in self.model.items():
            if not m.get("vtable"):
                continue
            # every entry that is code: stock_scan.vslots stops at the first one with no push up front
            for k in range(m["nvirt"]):
                f = self.prog.word(m["vtable"] + 8 + 4 * k)
                if f and not f & 3 and lo <= f < hi and self.prog.in_text(f):
                    self.slots.setdefault(f, []).append((cls, m["vtable"] + 8, k))
        _sites, to = self.prog.bl_targets()
        self.targets = set(to.tolist())
        self.mem = prog_start.run(elf, self.makers(prog_start.stubs(elf, self.mem, lo, hi)))
        self.paths = prog_paths.Paths(self.mem, lo, hi)
        self.paths.starts = self.start
        self.paths.marks = self.marks()
        self.uses, self.unknown = {}, {}
        self._runs, self._done, self._made, self._kept, self._strs = {}, set(), {}, {}, {}
        #: {object's address: the functions that hand it out}
        self.getters = {}
        self._table, self._rows, self._screen, self.show = 0, 0, None, None
        self._showers = self._firsts = self._tables = None

    def start(self, va):
        """Where the function holding *va* starts: its push, or the little before it that callers enter at."""
        entries = self._entries()
        for p in range(va + 4, va + 24, 4):
            if p in entries:
                if self._begin(p) <= va:
                    return self._begin(p)
                break
        return self._begin(self.prog.func_start(va))

    def _begin(self, p):
        if p not in self._fn:
            self._fn[p] = next((a for a in range(p, p - 24, -4) if a in self.targets or a in self.slots), p)
        return self._fn[p]

    def makers(self, stubs):
        """The functions that make a screen object the first time they are asked for it."""
        once = {self.start(x) for a, n in stubs.items() if n == "__cxa_guard_acquire"
                for x in self.prog.callers(a)}
        near, now = set(), {self.play}
        for _up in range(UP + 1):
            now = {self.start(x) for f in now for x in self.prog.callers(f)} - near
            near |= now
        classes = {v for f in near for _c, v, _k in self.slots.get(f, ())}
        out = set()
        for v in classes:
            named = {self.start(x) for x in self.prog.references(v)} - set(self.slots)
            out |= named | {self.start(x) for f in named for x in self.prog.callers(f)}
        return sorted(out & once)

    def marks(self):
        """Every address of data the program names, in its code or its data."""
        import numpy as np
        parts = [(a, a + len(b)) for a, b, w in self.mem.parts]
        got = [np.frombuffer(self.prog.b[:len(self.prog.b) & ~3], "<u4")]
        for r in range(15):
            got.append(np.fromiter((v for v in self.prog.movwt_values(r)), np.uint32))
        words = np.unique(np.concatenate(got))
        keep = np.zeros(len(words), bool)
        for a, b in parts:
            keep |= (words >= a) & (words < b)
        return words[keep & (words & 3 == 0)].tolist()

    def objects(self, vptr):
        """The objects of a class that the program's start-up made."""
        if not hasattr(self, "_objs"):
            import numpy as np
            want = {v for hits in self.slots.values() for _c, v, _k in hits}
            self._objs = {}
            for a, b, w in self.mem.parts:
                if not w:
                    continue
                arr = np.frombuffer(bytes(b[:len(b) & ~3]), "<u4")
                for i in np.nonzero(np.isin(arr, np.fromiter(want, np.uint32)))[0].tolist():
                    self._objs.setdefault(int(arr[i]), []).append(a + 4 * i)
        return self._objs.get(vptr, [])

    def contexts(self, fn):
        """``[(class, this)]`` the function can run for; ``("", None)`` for a plain function."""
        seen, out = set(), []
        for cls, vptr, _k in self.slots.get(fn, ()):
            if vptr in seen:
                continue
            seen.add(vptr)
            objs = list(dict.fromkeys(self.objects(vptr) + self.made(vptr)))
            self.paths.given.update({o: vptr for o in objs[:40]})
            out += [(cls, o) for o in objs[:40]] or [(cls, ("s", ("this", vptr)))]
            self.paths.given[("s", ("this", vptr))] = vptr
        return out or [("", None)]

    def made(self, vptr):
        """The objects of a class the program makes in a fixed place the first time it wants them."""
        if vptr in self._made:
            return self._made[vptr]
        out = self._made[vptr] = []
        for fn in sorted({self.start(x) for x in self.prog.references(vptr)}):
            if fn in self.slots:            # a destructor
                continue
            for _a, addr, value, _top in self.writes(fn, None):
                if value != vptr:
                    continue
                if isinstance(addr, int):
                    out.append(addr)
                    self.getters.setdefault(addr, set()).add(fn)
                elif addr == ("s", ("a", 0)):
                    for caller in sorted({self.start(x) for x in self.prog.callers(fn)}):
                        for _s, _t, regs, _top2, _own in self.run(caller, frozenset((fn,)), []):
                            if isinstance(regs[0], int) and self.mem.word(regs[0]) is not None:
                                out.append(regs[0])
                                self.getters.setdefault(regs[0], set()).add(caller)
        out[:] = list(dict.fromkeys(out))
        return out

    def writes(self, fn, off, args=()):
        """``[(pc, address, value, limits)]`` of the words *fn* stores at an offset of *off* (None: any)."""
        k = (fn, off, tuple(args))
        if k not in self._kept:
            spots = frozenset(a for a, o in self.strs(fn) if off is None or o == off)
            got = set()
            if spots:
                self.paths.calls(fn, frozenset(), args, spots=spots, stored=(spots, got))
            self._kept[k] = sorted(got, key=repr)
        return self._kept[k]

    def strs(self, fn):
        """``[(pc, offset)]`` of the ``str`` instructions of *fn*."""
        if not self._strs:
            import numpy as np
            w = self.prog.tw
            for i in np.nonzero((w & np.uint32(0x0FF00000)) == 0x05800000)[0].tolist():
                a = self.prog.tlo + 4 * i
                self._strs.setdefault(self.start(a), []).append((a, int(w[i]) & 0xFFF))
        return self._strs.get(fn, ())

    def writers(self, addr):
        """``[(function, offset)]`` that may store a word at *addr*."""
        prog, out = self.prog, set()
        base, off = prog_base(addr)
        if base is None:
            for v in self.marks_near(addr):
                fns = {self.start(x) for x in prog.references(v)}
                for g in self.getters.get(v, ()):
                    fns |= {self.start(x) for x in prog.callers(g)}
                out |= {(f, addr - v) for f in fns}
                if v in self.paths.given:
                    out |= {(f, addr - v) for f, hits in self.slots.items()
                            if any(w == self.paths.given[v] for _c, w, _k in hits)}
        elif base[0] == "m" and isinstance(base[1], int):
            for v in self.marks_near(base[1]):
                out |= {(self.start(x), off) for x in prog.references(v)}
        elif base[0] == "s" and base in self.paths.given:
            vptr = self.paths.given[base]
            out |= {(self.start(x), off) for x in prog.references(vptr)}
            out |= {(f, off) for f, hits in self.slots.items() if any(v == vptr for _c, v, _k in hits)}
        return sorted(f for f in out if any(o == f[1] for _a, o in self.strs(f[0])))

    def marks_near(self, addr):
        """The addresses the program names that an offset can reach *addr* from."""
        import bisect
        m = self.paths.marks
        near = m[bisect.bisect_left(m, addr - 0x400):bisect.bisect_right(m, addr)]
        return near + [a for a in {**self.getters, **self.paths.given} if isinstance(a, int) and addr - 0x400 <= a <= addr and a not in near]

    def kept(self, atom, at=None, obj=None):
        """``{(value, function that stored it)}`` for the word a field or variable holds, read by function
        *at* running for the screen object *obj*."""
        if atom[0] != "m":
            return set()
        base, off = prog_base(atom[1])
        if base == ("?",):
            return self._memo(("row", atom), lambda: self.row(atom[1]))
        proc = base is not None and base[0] == "m" and isinstance(base[1], int)
        if proc and self.many(base[1]):
            return self._memo(("launch", at, off), lambda: self.launched(at, off))
        if proc:
            return self._memo(("shared", atom, obj), lambda: self.shared(atom, off, base[1], obj))
        if base is not None and base[0] == "s" and base not in self.paths.given:
            if self.from_block(base):
                return self._memo(("screen", off, obj), lambda: self.shown(off + SETTINGS, obj))
            return self._memo(("made", atom), lambda: self.listed(atom[1], base))
        return self._memo(("kept", atom), lambda: self.stored(atom[1], self.writers(atom[1])) | self.first(atom[1]))

    def first(self, addr):
        """What the start-up code left at *addr*, as :meth:`kept` gives it."""
        v = self.mem.word(addr) if isinstance(addr, int) and not addr & 3 else None
        return {(v, 0)} if v and self.mem.word(v & ~3) is not None else set()

    def _memo(self, k, work):
        if k not in self._kept:
            self._kept[k] = set()
            self._kept[k] = work()
        return self._kept[k]

    def stored(self, addr, writers):
        out = set()
        for fn, off in writers:
            for cls, this in self.contexts(fn):
                self._handed(fn, off, [] if this is None else [this], addr, out, 0, fn)
        return out

    def many(self, addr):
        """Whether the program uses the variable at *addr* all over: the running process."""
        return self._memo(("many", addr), lambda: len({self.start(x) for x in self.prog.references(addr)}) > 300)

    def from_block(self, base):
        """Whether *base* is what the function that hands out the shared settings block gave back."""
        pc = base[1][0] if isinstance(base[1], tuple) else None
        w = self.prog.word(pc) if isinstance(pc, int) else None
        if not w or w >> 24 != 0xEB:
            return False
        off = (w & 0xFFFFFF) - ((w & 0x800000) << 1)
        return self._memo(("block", pc + 8 + 4 * off), lambda: self._is_block(pc + 8 + 4 * off))

    def _is_block(self, fn):
        # a function of no arguments that nearly every screen class asks first thing
        asks = {self.start(x) for x in self.prog.callers(fn)}
        return len([f for f in asks if f in self.slots]) > 20

    def numbers(self, obj):
        """The numbers the game's own table knows the screen object *obj* by."""
        out = set()
        for fn in {self.start(x) for x in self.prog.references(obj)} if isinstance(obj, int) else ():
            for at in self.words(fn):
                lo = self._screens(at)
                if lo:
                    out.add((at - 8 - lo) // 16)
        return out

    def _screens(self, at):
        """Where the table of screens starts, when the word at *at* is a row of it (16 byte rows: flags,
        a function or 0, the function that makes the screen, its rank)."""
        def row(a):
            w = [self.mem.word(a + 4 * k) for k in range(4)]
            return None not in w and w[0] < 0x10000 and w[3] < 0x10000 and all(
                not x or bool(self.prog.in_text(x) and not x & 3) for x in w[1:3])
        if self._screen and self._screen[0] <= at < self._screen[1]:
            return self._screen[0]
        lo = hi = at - 8
        while row(lo - 16):
            lo -= 16
        while row(hi + 16):
            hi += 16
        if not row(at - 8) or hi - lo < 16 * 60:
            return None
        named = [a for a in self.paths.marks if lo <= a <= at - 8 and not (at - 8 - a) & 15]
        if not named:
            return None
        self._screen = (named[0], hi + 16)
        return named[0]

    def shown(self, off, obj):
        """What a process that shows *obj* was handed at *off* when it was started."""
        want, out = self.numbers(obj), set()
        for fn in self.showers() if want else ():
            out |= {(v, by) for v, by, _n, _f, screen in self.walk(fn, off) if screen in want}
        return out

    def showers(self):
        """The functions that start the process that shows a screen: the one that many functions name."""
        if self._showers is None:
            import collections
            import numpy as np
            names = collections.Counter()
            own = np.unique(np.concatenate([np.asarray(list(self.prog.movwt_values(r)), np.uint32)
                                            for r in range(1, 3)]))
            for v in own.tolist():
                if self.prog.in_text(v) and not v & 3 and v in self._entries():
                    fns = {self.start(x) for x in self.prog.references(v)}
                    names[v] = len([f for f in fns if any(o == SCREEN for _a, o in self.strs(f))])
            self.show = names.most_common(1)[0][0] if names else None
            self._showers = sorted({self.start(x) for x in self.prog.references(self.show)}) if self.show else []
        return self._showers

    def _entries(self):
        """Where the program's functions start (a push, or a leaf's first instruction)."""
        import numpy as np
        if not hasattr(self, "_pushes"):
            w = self.prog.tw
            self._pushes = {self.prog.tlo + 4 * i for i in np.nonzero(
                (w & np.uint32(0xFFFF0000)) == 0xE92D0000)[0].tolist()}
        return self._pushes

    def users(self, addr):
        """The functions that use a variable or object, by its address or through a function that hands it
        out."""
        fns = {self.start(x) for x in self.prog.references(addr)} | set(self.getters.get(addr, ()))
        return fns | {self.start(x) for f in fns if f not in self.slots for x in self.prog.callers(f)}

    def shared(self, atom, off, var, obj):
        """A word of the block a screen's settings are handed over in: what the functions that show *obj*
        put there."""
        fns = self.users(var)
        if len(fns) > 20:
            return set()
        return self.stored(atom[1], [(f, off) for f in sorted(fns) if any(o == off for _a, o in self.strs(f))])

    def listed(self, addr, base):
        """The words the program copied into memory it asked for (a list of names)."""
        out = set()
        if not isinstance(base[1], tuple) or not isinstance(base[1][0], int):
            return out
        fn = self.start(base[1][0])
        if not fn:
            return out
        for cls, this in self.contexts(fn)[:4]:
            for _a, where, value, _top in self.writes(fn, None, [] if this is None else [this]):
                if prog_base(where)[0] == base and isinstance(value, int) and value:
                    out.add((value, fn))
        return out or self.copied({fn})

    def row(self, addr):
        """The names in a list the program keeps in memory it asked for, read at a place that isn't known."""
        from .prog_paths import _parts
        terms = _parts(addr)[1]
        apart = next((k for k, _t in terms if 4 <= k <= 64), None)
        for scale, term in terms:
            if scale == 1 and term[0] == "s" and term not in self.paths.given:
                got = self.listed(addr, term)
                if got:
                    return got
            elif scale == 1 and term[0] == "m" and isinstance(term[1], int) and not any(isinstance(v, int) for v, _f in self.kept(term)):
                return self.copied(self.near_users(term[1]), apart)
        return set()

    def near_users(self, addr):
        return {self.start(x) for v in self.marks_near(addr) if addr - v < 0x80 for x in self.prog.references(v)}

    def copied(self, fns, apart=None):
        """The clips in the one table of names the functions *fns* take names from; none when they use two (*apart*: how far apart its
        names must be, when that is known)."""
        tables = {}
        for fn in fns:
            for at in self.tables().get(fn, ()):
                tables.setdefault(at, fn)
        if len(tables) > 1 and apart:
            tables = {at: fn for at, fn in tables.items() if self._apart(at) == apart}
        if len(tables) != 1:
            return set()
        (at, fn), = tables.items()
        return {(v, fn) for v in self._rows_at(at)}

    def _rows_at(self, at):
        """The clip names in the table at *at*: evenly spaced words, up to the next thing the program names."""
        end = min(self.paths.end(at, 4), at + 4 * MANY)
        hits = [(a, v) for a in range(at, end, 4) for v in [self.mem.word(a)] if v and self.clip(v)]
        gaps = {b[0] - a[0] for a, b in zip(hits, hits[1:])}
        return [v for _a, v in hits] if hits and hits[0][0] - at < 16 and len(gaps) < 2 else []

    def _apart(self, at):
        rows = self._rows_at(at)
        return next((a - at for a in range(at + 4, at + 256, 4) if self.mem.word(a) == rows[1]), None) if len(rows) > 1 else None

    def tables(self):
        """``{function: the tables of clip names it uses}``."""
        if self._tables is None:
            self._tables = {}
            for at in self.paths.marks:
                if len(self._rows_at(at)) > 1:
                    for x in self.prog.references(at):
                        self._tables.setdefault(self.start(x), set()).add(at)
        return self._tables

    def launched(self, at, off):
        """What the functions that start the process *at* runs in hand it at *off*."""
        out, now, seen = set(), {at}, set()
        for _up in range(3):
            for entry in sorted(now):
                numbers = self._numbered(entry)
                self.showers()
                fns = {self.start(x) for x in self.prog.references(entry)}
                for n in numbers:
                    fns |= self._naming(n)
                for fn in sorted(fns):
                    if any(o == off for _a, o in self.strs(fn)):
                        # started by its function, by its number, or by a middleman handed the number
                        out |= {(v, by) for v, by, number, given, screen in self.walk(fn, off)
                                if entry in given or number in numbers
                                or given and self.show not in given and screen in numbers}
            seen |= now
            now = {self.start(x) for f in now for x in self.prog.callers(f)} - seen
            if out or not now or len(now) > 20:
                break
        return out

    def _naming(self, number):
        """The functions that use the constant *number*."""
        if self._firsts is None:
            import numpy as np
            self._firsts, w = {}, self.prog.tw & np.uint32(0x0FFF0000)
            for i in np.nonzero(((w & np.uint32(0x0FFF0000)) == 0x03A00000) | ((w & np.uint32(0x0FF00000)) == 0x03000000))[0].tolist():
                x = int(self.prog.tw[i])
                v = x & 0xFFF if x >> 20 & 0xF == 0xA else x >> 4 & 0xF000 | x & 0xFFF
                if v < 0x200:
                    self._firsts.setdefault(v, set()).add(self.start(self.prog.tlo + 4 * i))
        return self._firsts.get(number, set())

    def _numbered(self, entry):
        """The numbers the game's own table knows the process *entry* by."""
        if not self._table:
            self._find_table(entry)
        return {(a - self._table) // 8 for a in self.words(entry)
                if self._table and 0 < a - self._table < 8 * self._rows}

    def _find_table(self, entry):
        """Find the table of processes from a function it lists."""
        def row(a):
            f, group = self.mem.word(a), self.mem.word(a + 4)
            return f is not None and group is not None and not group & 0xFF00FF00 and (
                not f or bool(self.prog.in_text(f) and not f & 3))
        for at in self.words(entry):
            lo = hi = at
            while row(lo - 8):
                lo -= 8
            while row(hi + 8):
                hi += 8
            if (hi - lo) // 8 > 40:
                self._table, self._rows = lo, (hi - lo) // 8 + 1
                return

    def words(self, value):
        """The data addresses holding *value*."""
        import numpy as np
        return [a + 4 * i for a, b, _w in self.mem.parts if not self.prog.in_text(a)
                for i in np.nonzero(np.frombuffer(b[:len(b) & ~3], "<u4") == np.uint32(value))[0].tolist()]

    def walk(self, fn, off):
        """``{(value, function that stored it, number, functions, screen)}``: every word *fn* stores at *off*
        of a process it has just started, with what the start was given and the screen it was told."""
        return self._memo(("walk", fn, off), lambda: self._walk(fn, off))

    def _walk(self, fn, off, args=None, up=0, by=None):
        out, spots = set(), frozenset(a for a, o in self.strs(fn) if o in (off, SCREEN))
        for this in [None] if args else [t for _c, t in self.contexts(fn)[:12]]:
            got, self.paths.heard = set(), set()
            self.paths.calls(fn, frozenset(), args or ([] if this is None else [this]), spots=spots,
                             stored=(spots, got))
            heard, self.paths.heard = self.paths.heard, None
            rows = {}
            for _a, where, value, _top in got:
                base, o = prog_base(where)
                if base and base[0] == "s" and isinstance(base[1], tuple):
                    rows.setdefault(base[1][0], {}).setdefault(o, set()).add(value)
            asks = set()
            for pc, t, regs in heard:
                had = rows.get(pc, {})
                screens = had.get(SCREEN, {None})
                for value in had.get(off, ()):
                    if not value:
                        continue
                    asks |= {a[1][1] for x in (value, regs[0], regs[1], *screens) if x is not None
                             for a in self._args(x) if a[1][0] == "a"}
                    given = tuple(x for x in regs[:3] if isinstance(x, int) and self.prog.in_text(x))
                    out |= {(value, by or fn, regs[0] if isinstance(regs[0], int) else None, given, s)
                            for s in screens}
            if asks and up < 2 and this is None:
                more, tried = set(), set()
                for caller in sorted({self.start(x) for x in self.prog.callers(fn)} - {fn})[:40]:
                    for _c, own in self.contexts(caller)[:12]:
                        for _s, _t, regs, _top, _o in self.run(caller, frozenset((fn,)), [] if own is None else [own]):
                            # only what it uses of what it is handed matters
                            given = tuple(r if k in asks else ("s", ("a", k)) for k, r in enumerate(regs[:4]))
                            if (given, caller) not in tried and given not in [g for g, _c in tried]:
                                more |= self._walk(fn, off, list(given), up + 1, caller)
                            tried.add((given, caller))
                out = {x for x in out if not self._args(x[0])} | more
        return out

    def _handed(self, fn, off, args, addr, out, up, who):
        for _a, where, value, _top in self.writes(fn, off, args):
            if where != addr or value == 0:
                continue
            if isinstance(value, int):
                out.add((value, who))
            elif up < 2 and any(x[1][0] == "a" for x in self._args(value)):
                for caller in sorted({self.start(x) for x in self.prog.callers(fn)} - {fn}):
                    for _s, _t, regs, _top2, _own in self.run(caller, frozenset((fn,)), []):
                        self._handed(fn, off, regs[:4], addr, out, up + 1, caller)
            else:
                out.add((value, who))

    @staticmethod
    def _args(e):
        from .prog_paths import _atoms
        return [x for x in _atoms(e) if isinstance(x[1], tuple) and len(x[1]) == 2]

    def run(self, fn, targets, args):
        k = (fn, tuple(sorted(targets)), tuple(args or ()))
        if k not in self._runs:
            if len(args or ()) == 1 and len(self.slots.get(fn, ())) > 3:
                self._runs[k] = self.paths.calls_of(fn, targets, args[0])
            else:
                self._runs[k] = self.paths.calls(fn, targets, args)[0]
        return self._runs[k]

    # -- one call --
    def pairs(self, name, crop, loop, top, own):
        """``({(clip, crop, loop)}, clip known, crop known)`` the three expressions can be together."""
        P, out, own = self.paths, set(), dict(own)
        if not P.unknowns(name, None, own):
            t = self.clip(P.value(name, {}, own))
            if t is None:
                return out, name == 0 or P.value(name, {}, own) == 0
        idx = P.unknowns(name, None, own)
        extra = [x for x in P.unknowns(crop, None, own) if x not in idx]
        limits = dict(top)

        def crops(env, clip):
            got = set()
            lp = P.value(loop, env, own)
            lp = lp if lp in (0, 1) else None
            if not [x for x in extra]:
                got.add((clip, self.label(P.value(crop, env, own)), lp))
            else:
                self._each(extra, env, limits, lambda e: self.label(P.value(crop, e, own)),
                           lambda e, v: got.add((clip, v, lp)), crop)
            return got or {(clip, None, lp)}

        self._each(idx, {}, limits, lambda e: self.clip(P.value(name, e, own)),
                   lambda e, v: out.update(crops(e, v)), name)
        return out, bool(out)

    def through(self, name, crop, loop, top, own, at, obj, deep=0):
        """What :meth:`pairs` finds when the fields and variables *name* goes through hold what the program
        stores there: ``[(pair, function that stored it)]``."""
        from .prog_paths import replace
        out = {}
        for atom in _words(name) if deep < 7 else ():
            for value, by in sorted(self.kept(atom, at, obj), key=repr):
                n, c = replace(name, atom, value), replace(crop, atom, value)
                if n == name:
                    continue
                if isinstance(atom[1], tuple) and atom[1][0] == "+" and any(
                        isinstance(t[1], tuple) and t[1][0] == "s" and t[1] not in self.paths.given
                        for t in atom[1][2]):
                    n = value if name == atom else n
                raw = n, c
                n, c = (self.paths.told(x, {}, dict(own)) for x in raw)
                pairs, ok = self.pairs(n, c, loop, top, own)
                if ok:
                    out.update({(p, by): 1 for p in pairs})
                    continue
                got = self.through(n, c, loop, top, own, by, obj, deep + 1)
                if not got and deep < 2:
                    # a list the start-up left empty and the program fills later
                    late = [self.paths.told(x, {}, dict(own), True) for x in raw]
                    if late != [n, c]:
                        got = self.through(*late, loop, top, own, by, obj, 5)
                out.update({x: 1 for x in got})
            if out:
                break
        return list(out)

    def _each(self, idx, env, limits, get, put, expr):
        """Each value of the unknowns *idx* that makes *get* answer, handed to *put*."""
        if not idx:
            v = get(env)
            if v is not None:
                put(env, v)
                return True
            return False
        head, rest = idx[0], idx[1:]
        limit = limits.get(head)
        any_, miss = False, 0
        if limit is None and not rest and self._bytes(expr, head):
            # how far apart the rows are isn't known: take the names only when they are evenly spaced
            hits = [(i, v) for i in range(0, 4 * MANY, 4) for v in [get({**env, head: i})] if v is not None]
            gaps = {b[0] - a[0] for a, b in zip(hits, hits[1:])}
            if hits and hits[0][0] == 0 and len(gaps) < 2:
                for i, v in hits:
                    put({**env, head: i}, v)
                return True
            return False
        for i in range((limit + 1) if limit is not None else MANY):
            if self._each(rest, {**env, head: i}, limits, get, put, expr):
                any_, miss = True, 0
            else:
                miss += 1
                if limit is None and miss > 1:
                    break
        return any_

    def _bytes(self, e, head):
        """Whether *head* is added to an address just as it is: already times the size of a row."""
        if not isinstance(e, tuple) or e[0] == "s":
            return False
        if e[0] == "+":
            return any(self._bytes(x, head) for _s, x in e[2])
        at = e[1]
        return isinstance(at, tuple) and (at[0] == "+" and (1, head) in at[2] or self._bytes(at, head))

    def clip(self, va):
        t = self.mem.text(va) if va else None
        return t if t in self.names else None

    def label(self, va):
        if va == 0:
            return "Normal"
        t = self.mem.text(va) if va else None
        return t if t in self.labels else None

    # -- the program --
    def jumps(self):
        """The places that end by going straight on into the player (``b``, not ``bl``)."""
        import numpy as np
        w = self.prog.tw
        at = np.nonzero((w >> np.uint32(24) & np.uint32(15)) == 10)[0]
        to = (w[at] & np.uint32(0xFFFFFF)).astype(np.int64)
        to = self.prog.tlo + 4 * at + 8 + 4 * np.where(to >> 23, to - (1 << 24), to)
        return (self.prog.tlo + 4 * at[to == self.play]).tolist()

    def jobs(self):
        """``[(function that plays clips, class, this)]``: what :meth:`read` goes through, one by one."""
        fns = dict.fromkeys(self.start(site) for site in sorted([*self.prog.callers(self.play), *self.jumps()]))
        return [(fn, cls, this) for fn in fns for cls, this in self.contexts(fn)]

    def read(self, only=None):
        """Read every place that plays a clip; *only* picks some of :meth:`jobs` by their number."""
        jobs = self.jobs()
        for i in range(len(jobs)) if only is None else only:
            fn, cls, this = jobs[i]
            self.follow(fn, cls, [] if this is None else [this], 0)
        return self

    def follow(self, fn, cls, args, up, chain=()):
        """Every pair the calls in *fn* can pass when it is handed *args*; what it can't tell is asked of
        the functions that call *fn*, *up* the callers so far."""
        done = (fn, cls, tuple(args))
        if done in self._done:
            return
        self._done.add(done)
        callers = [] if up >= UP else sorted({self.start(s) for s in self.prog.callers(fn)} - {fn})
        ask = bool(callers) and fn in self.slots
        for site, _t, regs, top, own in self.run(fn, frozenset((self.play,)), args):
            name, loop, crop = regs[:3]
            got, ok = self.pairs(name, crop, loop, top, own)
            who = (chain[-1][0], chain[-1][1]) if chain else (fn, cls)
            if callers and (not ok or any(g[1] is None for g in got)):
                ask = True
                continue
            if not ok:
                more = self.through(name, crop, loop, top, own, fn, args[0] if args else None)
                for (clip, label, lp), by in more:
                    self.uses.setdefault(Use(clip, label, lp, by, site, who[1]))
                    if label is None:
                        self.unknown.setdefault((site, fn), set()).add(("crop", clip, crop, who))
                if more:
                    continue
                self.unknown.setdefault((site, fn), set()).add(("name", name, crop, who))
            for clip, label, lp in got:
                if label is None:
                    self.unknown.setdefault((site, fn), set()).add(("crop", clip, crop, who))
                self.uses.setdefault(Use(clip, label, lp, who[0], site, who[1]))
        if not ask:
            return
        for caller in callers:
            for c2, this in self.contexts(caller):
                for _s, _t, regs, _top, _own in self.run(caller, frozenset((fn,)), [] if this is None else [this]):
                    self.follow(fn, c2, regs[:4], up + 1, chain + ((caller, c2),))

