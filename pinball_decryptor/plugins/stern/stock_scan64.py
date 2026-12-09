"""What a Spike 3 game program is made of, read off its code: :mod:`.stock_scan` for 64-bit ARM.

PAD-2000. A Spike 3 game program is a stripped, position-independent AArch64 ELF. It differs from
Spike 2's 32-bit one in the ways the readers care about:

* an address is made by ``adrp`` (its 4 KB page) and an ``add``, ``ldr`` or ``str`` on that
  register (the offset in the page), not a ``movw``/``movt`` pair or a literal-pool word;
* every pointer the program holds in its data (a vtable's functions, a typeinfo's name and bases,
  a table's string pointers, ``.init_array``) is 0 in the file and filled at load time by an
  ``R_AARCH64_RELATIVE`` relocation: :meth:`Program64.ptr` reads it from ``.rela.dyn``;
* pointers are 8 bytes (:attr:`Program64.P`), so a vtable's functions start 16 bytes in;
* functions have no single prologue (``stp x29, x30``, ``stp x19, x20``, ``sub sp``, none at
  all), but every one is 16-byte aligned (99.6% of the called ones on Star Wars ELG and Fallout):
  :meth:`Program64.func_start` uses the known entries (calls, vtables, pointers, initialisers)
  and aligned code right after a return or a branch.

:class:`Program64` answers the questions :class:`.stock_scan.Program` does, under the same names,
so the readers built on it (:mod:`.clip_modes`, :mod:`.clip_files`, :func:`.stock_scan_cpp.
init_objects`) read either. Its tracker (:func:`track`) fills the same :class:`.stock_scan.Facts`;
a call's argument registers ``x0``..``x7`` keep Spike 2's names ``r0``..``r7`` there, so a
reader asks for ``r1`` on either program. :func:`.stock_scan.program` opens either kind.

Everything is read-only.
"""

import bisect
import hashlib
import re
import struct

import numpy as np

from .stock_scan import Facts, ScanError, Sym, THIS, Val

#: R_AARCH64_RELATIVE
R_RELATIVE = 1027
NOP = 0xD503201F
RET = 0xD65F03C0
#: how many instructions after an ``adrp`` its register is looked at for the offset
ADRP_REACH = 24
#: a function is walked this many instructions at most
FUNC_CAP = 6000


def _sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


class Program64:
    """A 64-bit little-endian AArch64 ELF held in memory, with its code indexed once."""

    a64 = True
    #: a pointer's size
    P = 8

    def __init__(self, data):
        self.b = bytes(data)
        b = self.b
        if len(b) < 0x40 or b[:4] != b"\x7fELF" or b[4] != 2 or b[5] != 1:
            raise ScanError("not a 64-bit little-endian ELF")
        if struct.unpack_from("<H", b, 0x12)[0] != 183:
            raise ScanError("not an AArch64 program")
        phoff = struct.unpack_from("<Q", b, 0x20)[0]
        phent, phnum = struct.unpack_from("<HH", b, 0x36)
        loads = []
        for i in range(phnum):
            o = phoff + i * phent
            if o + 56 > len(b):
                break
            typ, flg, off, va, _pa, fsz, msz, _al = struct.unpack_from("<IIQQQQQQ", b, o)
            if typ == 1:
                loads.append((off, va, fsz, msz, flg))
        if not loads:
            raise ScanError("the ELF has no loadable segments")
        self.loads = sorted(loads, key=lambda s: s[1])
        self._va_starts = [s[1] for s in self.loads]
        self._off_sorted = sorted(self.loads, key=lambda s: s[0])
        self._off_starts = [s[0] for s in self._off_sorted]
        self.sha1 = hashlib.sha1(b).hexdigest()
        self.sections = self._sections()
        sec = self.sections.get(".text")
        if not sec:
            raise ScanError("the ELF has no .text section")
        self.tlo, self.code_end = sec[0], sec[0] + sec[2]
        if sec[1] + sec[2] > len(b):
            raise ScanError("the file is shorter than its code (a cut-off copy?)")
        seg = [s for s in self.loads if s[1] <= self.tlo < s[1] + s[2]]
        self.thi = seg[0][1] + seg[0][2] if seg else self.code_end
        self.tw = np.frombuffer(b, dtype="<u4", count=sec[2] // 4, offset=sec[1])
        self._relocs()
        self._index = None
        self._pairs = None
        self._facts = {}
        self._vslots = {}
        self._callconst = {}
        self._movwt = {}

    def _sections(self):
        out = {}
        b = self.b
        try:
            shoff = struct.unpack_from("<Q", b, 0x28)[0]
            shent, shnum, shstr = struct.unpack_from("<HHH", b, 0x3A)
            if not shoff or not shnum or shoff + shnum * shent > len(b):
                return out
            raw = [struct.unpack_from("<IIQQQQIIQQ", b, shoff + i * shent) for i in range(shnum)]
            stroff = raw[shstr][4]
            for s in raw:
                e = b.find(b"\0", stroff + s[0])
                out[b[stroff + s[0]:e].decode("latin1")] = (s[3], s[4], s[5])
        except (struct.error, IndexError):
            pass
        return out

    def _relocs(self):
        """``.rela.dyn``: the RELATIVE ones as sorted arrays (where, the address it holds), the
        others (an import's address: a typeinfo's vptr, a pure virtual) as :attr:`holes`."""
        sec = self.sections.get(".rela.dyn")
        if not sec or sec[1] + sec[2] > len(self.b):
            raise ScanError("the program has no relocations to read its pointers from")
        n = sec[2] // 24
        r = np.frombuffer(self.b, dtype=np.dtype([("o", "<u8"), ("i", "<u8"), ("a", "<i8")]),
                          count=n, offset=sec[1])
        rel = (r["i"] & 0xFFFFFFFF) == R_RELATIVE
        o, a = r["o"][rel].astype(np.int64), r["a"][rel].astype(np.int64)
        order = np.argsort(o, kind="stable")
        self.rel_at, self.rel_to = o[order], a[order]
        self.holes = set(r["o"][~rel].astype(np.int64).tolist())
        self._ptr = None

    # -- addresses --
    def va2off(self, va):
        i = bisect.bisect_right(self._va_starts, va) - 1
        if i < 0:
            return None
        off, v, fsz, _msz, _flg = self.loads[i]
        return off + (va - v) if va < v + fsz else None

    def off2va(self, off):
        i = bisect.bisect_right(self._off_starts, off) - 1
        if i < 0:
            return None
        o, v, fsz, _msz, _flg = self._off_sorted[i]
        return v + (off - o) if off < o + fsz else None

    def word(self, va):
        """The 32-bit word at *va* (an instruction in the code)."""
        if va is None:
            return None
        o = self.va2off(va)
        if o is None or o + 4 > len(self.b):
            return None
        return struct.unpack_from("<I", self.b, o)[0]

    def u16(self, va):
        o = self.va2off(va)
        if o is None or o + 2 > len(self.b):
            return None
        return struct.unpack_from("<H", self.b, o)[0]

    def u64(self, va):
        o = self.va2off(va)
        if o is None or o + 8 > len(self.b):
            return None
        return struct.unpack_from("<Q", self.b, o)[0]

    @property
    def ptrs(self):
        """``{VA: address}`` of every RELATIVE relocation (built on first use)."""
        if self._ptr is None:
            self._ptr = dict(zip(self.rel_at.tolist(), self.rel_to.tolist()))
        return self._ptr

    def ptr(self, va):
        """The address the pointer at *va* holds once loaded: its relocation's, else the file's
        8 bytes when they are an address (a few are stored whole), else None."""
        v = self.ptrs.get(va)
        if v is not None:
            return v
        if va in self.holes:
            return None
        x = self.u64(va)
        return x if x and self.is_address(x) else None

    def pointers_by_target(self):
        """``(addresses, where)``: the RELATIVE relocations sorted by the address they hold."""
        if getattr(self, "_by_to", None) is None:
            order = np.argsort(self.rel_to, kind="stable")
            self._by_to = (self.rel_to[order], self.rel_at[order])
        return self._by_to

    def in_text(self, va):
        return self.tlo <= va < self.code_end

    def is_address(self, v):
        i = bisect.bisect_right(self._va_starts, v) - 1
        return i >= 0 and v < self.loads[i][1] + self.loads[i][3]

    def writable_file(self, va):
        i = bisect.bisect_right(self._va_starts, va) - 1
        if i < 0:
            return False
        _off, v, fsz, _msz, flg = self.loads[i]
        return va < v + fsz and bool(flg & 2)

    def cstring(self, va, cap=120):
        o = self.va2off(va) if va else None
        if o is None:
            return None
        end = self.b.find(b"\0", o, o + cap)
        if end <= o:
            return None
        s = self.b[o:end]
        if len(s) < 2 or any(c < 0x20 or c > 0x7E for c in s):
            return None
        return s.decode("latin1")

    def asset_blob(self):
        """``(file offset, end)`` of a ``.data`` of more than 16 MB (AC/DC Remastered and Fallout
        carry their assets there, 64 and 80 MB), which no class data is in."""
        sec = self.sections.get(".data")
        if sec and sec[2] > 16 << 20 and sec[1] + sec[2] <= len(self.b):
            return sec[1], sec[1] + sec[2]
        return None

    def scan_ranges(self):
        blob = self.asset_blob()
        return [(0, len(self.b))] if not blob else [(0, blob[0]), (blob[1], len(self.b))]

    def unwind_records(self):
        """``[(start, end)]`` of every function ``.eh_frame`` describes, in its order - the
        link order, object file by object file, each file's functions as it emitted them (its
        static initialiser last, wherever the linker put that code). Cached."""
        got = getattr(self, "_fdes", None)
        if got is not None:
            return got
        got = []
        sec = self.sections.get(".eh_frame")
        off = self.va2off(sec[0]) if sec else None
        if off is not None:
            end, enc = off + sec[2], {}
            p = off
            while p + 8 <= end:
                n = struct.unpack_from("<I", self.b, p)[0]
                if n == 0:
                    break
                if n == 0xFFFFFFFF:
                    break                                   # 64-bit length: none written
                body = p + 4
                cid = struct.unpack_from("<I", self.b, body)[0]
                if cid == 0:
                    enc[p] = _cie_encoding(self.b, body + 4, body + n)
                else:
                    e = enc.get(body - cid, 0x1B)
                    q = body + 4
                    if (e & 0x0F) == 0x0B:                  # sdata4
                        v = struct.unpack_from("<i", self.b, q)[0]
                        rng = struct.unpack_from("<I", self.b, q + 4)[0]
                    elif (e & 0x0F) in (0x00, 0x04, 0x0C):  # absptr / udata8 / sdata8
                        v = struct.unpack_from("<q", self.b, q)[0]
                        rng = struct.unpack_from("<Q", self.b, q + 8)[0]
                    else:
                        v = rng = None
                    if v is not None:
                        if (e & 0x70) == 0x10:              # pc-relative
                            v += self.off2va(q)
                        got.append((v, v + rng))
                p = body + n
        self._fdes = got
        return got

    def init_functions(self):
        """The VAs ``.init_array`` lists, in order."""
        sec = self.sections.get(".init_array")
        if not sec:
            return []
        out = []
        for k in range(min(sec[2], 1 << 17) // 8):
            v = self.ptr(sec[0] + 8 * k)
            if v is not None and self.in_text(v):
                out.append(v)
        return out

    # -- the code index (built on first use) --
    def _build_index(self):
        w = self.tw
        n = len(w)
        vas = self.tlo + 4 * np.arange(n, dtype=np.int64)
        imm26 = (w & 0x3FFFFFF).astype(np.int64)
        imm26 = np.where(imm26 & 0x2000000, imm26 - 0x4000000, imm26)
        isbl = (w & 0xFC000000) == 0x94000000
        isb = (w & 0xFC000000) == 0x14000000
        tgt = vas + 4 * imm26
        bl_sites = np.nonzero(isbl)[0]
        bl_tgt = tgt[bl_sites]
        order = np.argsort(bl_tgt, kind="stable")
        self._bl_tgt, self._bl_site = bl_tgt[order], bl_sites[order]
        self._isbl, self._tgt = isbl, tgt
        # conditional branches (b.cond, cbz/cbnz, tbz/tbnz): their targets are inside a function
        imm19 = ((w >> 5) & 0x7FFFF).astype(np.int64)
        imm19 = np.where(imm19 & 0x40000, imm19 - 0x80000, imm19)
        imm14 = ((w >> 5) & 0x3FFF).astype(np.int64)
        imm14 = np.where(imm14 & 0x2000, imm14 - 0x4000, imm14)
        isbc = ((w & 0xFF000010) == 0x54000000) | ((w & 0x7E000000) == 0x34000000)
        istb = (w & 0x7E000000) == 0x36000000
        # (a plain b's target too: a tail call's is called from elsewhere as well, a join's is not)
        inner = np.concatenate([(vas + 4 * imm19)[isbc], (vas + 4 * imm14)[istb], tgt[isb]])
        # the function starts
        term = isb | (w == RET) | ((w & 0xFFFFFC1F) == 0xD61F0000)      # b, ret, br xN
        known = [bl_tgt]
        known.append(self.rel_to[(self.rel_to >= self.tlo) & (self.rel_to < self.code_end)])
        pairs = self._addr_pairs()
        known.append(pairs[2][(pairs[2] >= self.tlo) & (pairs[2] < self.code_end)])
        self._ref_code = np.unique(np.concatenate(known[1:]))
        # a static initialiser .init_array reaches by a b stub (the b's target is no join)
        stubs = []
        for v in self.init_functions():
            x = self.word(v)
            known.append(np.array([v], dtype=vas.dtype))
            if x is not None and (x & 0xFC000000) == 0x14000000:
                stubs.append(v + 4 * (((x & 0x3FFFFFF) ^ 0x2000000) - 0x2000000))
        known.append(np.array(stubs, dtype=vas.dtype))
        prev = np.concatenate([[True], term[:-1]])
        # nop padding after the last function's end
        pad = w == NOP
        last = np.where(~pad, np.arange(n), -1)
        last = np.maximum.accumulate(last)
        before = np.concatenate([[-1], last[:-1]])
        # (padding after a bl too: a call that never returns, _Unwind_Resume's, ends a function)
        ends = term | ((w & 0xFC000000) == 0x94000000)
        after_term = np.where(before >= 0, ends[np.maximum(before, 0)], True)
        aligned = (vas & 15) == 0
        cand = aligned & ~pad & (prev | (np.concatenate([[False], pad[:-1]]) & after_term))
        starts = np.concatenate(known + [vas[cand]])
        starts = starts[(starts >= self.tlo) & (starts < self.code_end) & ((starts & 3) == 0)]
        starts = np.unique(starts)
        # an aligned place a branch inside a function goes to is no start unless something
        # calls it or points at it
        sure = np.unique(np.concatenate(known))
        maybe = np.setdiff1d(starts, sure)
        maybe = maybe[~np.isin(maybe, inner)]
        self._starts = np.union1d(sure[(sure >= self.tlo) & (sure < self.code_end)], maybe)
        self._index = True

    def _ensure(self):
        if self._index is None:
            self._build_index()

    def _addr_pairs(self):
        """``(adrp index, use index, address, destination register, kind)`` numpy arrays: each
        ``adrp`` and the ``add`` (kind 0), ``ldr`` (1) or ``str`` (2) with an unsigned offset
        that uses its register before anything writes it, up to :data:`ADRP_REACH` on; and each
        ``adr`` (as its own use, kind 3). The address is the page plus the offset."""
        if self._pairs is not None:
            return self._pairs
        w = self.tw
        n = len(w)
        vas = self.tlo + 4 * np.arange(n, dtype=np.int64)
        isadrp = (w & 0x9F000000) == 0x90000000
        idx = np.nonzero(isadrp)[0]
        aw = w[idx].astype(np.int64)
        imm = ((aw >> 3) & 0x1FFFFC) | ((aw >> 29) & 3)
        imm = np.where(imm & 0x100000, imm - 0x200000, imm)
        page = (vas[idx] & ~0xFFF) + (imm << 12)
        rd = aw & 31
        outs = ([], [], [], [], [])
        alive = np.ones(len(idx), dtype=bool)
        for j in range(1, ADRP_REACH + 1):
            k = idx + j
            ok = alive & (k < n)
            if not ok.any():
                break
            x = w[np.where(ok, k, 0)].astype(np.int64)
            rn, rt = (x >> 5) & 31, x & 31
            add = ok & ((x & 0x7F800000) == 0x11000000) & (rn == rd)      # add Rd, Rn, #imm (w/x)
            sh = np.where((x >> 22) & 1, 12, 0)
            aval = page + (((x >> 10) & 0xFFF) << sh)
            # ldr/str (unsigned offset) of any size, integer or vector
            ls = ok & ((x & 0x3B000000) == 0x39000000) & (rn == rd)
            size = (x >> 30) & 3
            vec = (x >> 26) & 1
            opc = (x >> 22) & 3
            scale = np.where(vec.astype(bool) & (opc >= 2), 4, size)
            lval = page + (((x >> 10) & 0xFFF) << scale)
            load = ls & (opc != 0)
            store = ls & (opc == 0)
            for m, val, kind in ((add, aval, 0), (load, lval, 1), (store, lval, 2)):
                s = np.nonzero(m)[0]
                if len(s):
                    outs[0].append(idx[s])
                    outs[1].append(k[s])
                    outs[2].append(val[s])
                    outs[3].append(np.where(kind == 0, x[s] & 31, np.where(kind == 1, rt[s], -1)))
                    outs[4].append(np.full(len(s), kind))
            # what ends the register's life: a write to it (the destination of a data-processing
            # instruction, a load's register(s)), a call, a branch, another adrp
            cls = (x >> 25) & 0xF
            data = ((cls & 0b1110) == 0b1000) | ((cls & 0b0111) == 0b0101)
            loads = ((cls & 0b0101) == 0b0100) & ((x >> 22) & 1).astype(bool)
            pair = loads & ((x & 0x3A000000) == 0x28000000) & (((x >> 10) & 31) == rd)
            writes = ((data | loads) & (rt == rd)) | pair
            branch = ((x & 0x7C000000) == 0x14000000) | (x == RET) | ((x & 0xFE1F0000) == 0xD61F0000)
            alive &= ok & ~(writes | branch | ((x & 0x9F000000) == 0x90000000))
        isadr = (w & 0x9F000000) == 0x10000000
        s = np.nonzero(isadr)[0]
        if len(s):
            x = w[s].astype(np.int64)
            im = ((x >> 3) & 0x1FFFFC) | ((x >> 29) & 3)
            im = np.where(im & 0x100000, im - 0x200000, im)
            outs[0].append(s)
            outs[1].append(s)
            outs[2].append(vas[s] + im)
            outs[3].append(x & 31)
            outs[4].append(np.full(len(s), 3))
        cat = [np.concatenate(o) if o else np.zeros(0, dtype=np.int64) for o in outs]
        order = np.argsort(cat[2], kind="stable")
        self._pairs = tuple(c[order].astype(np.int64) for c in cat)
        return self._pairs

    def callers(self, target):
        """VAs of every ``bl target``."""
        self._ensure()
        lo = np.searchsorted(self._bl_tgt, target, "left")
        hi = np.searchsorted(self._bl_tgt, target, "right")
        return sorted((self.tlo + 4 * self._bl_site[lo:hi]).tolist())

    def referenced(self, va):
        """Whether any pointer or address pair names the code at *va* (a vtable's slot, a
        callback): code reached without a call."""
        self._ensure()
        k = np.searchsorted(self._ref_code, va)
        return bool(k < len(self._ref_code) and self._ref_code[k] == va)

    def caller_functions(self, target):
        """The starts of the functions that ``bl target``."""
        self._ensure()
        lo = np.searchsorted(self._bl_tgt, target, "left")
        hi = np.searchsorted(self._bl_tgt, target, "right")
        sites = self.tlo + 4 * self._bl_site[lo:hi]
        k = np.searchsorted(self._starts, sites, "right") - 1
        return {int(x) for x in self._starts[np.maximum(k, 0)]}

    def bl_targets(self):
        """``(sites, targets)`` numpy arrays of every ``bl`` (site as a word index)."""
        self._ensure()
        s = np.nonzero(self._isbl)[0]
        return s, self._tgt[s]

    def func_start(self, va):
        """The nearest function start at or before *va*."""
        self._ensure()
        k = np.searchsorted(self._starts, va, "right") - 1
        return int(self._starts[k]) if k >= 0 else self.tlo

    def next_start(self, va):
        """The first function start after *va* (the end of the code when none)."""
        self._ensure()
        k = np.searchsorted(self._starts, va, "right")
        return int(self._starts[k]) if k < len(self._starts) else self.code_end

    def starts_in(self, lo, hi):
        """The function starts in ``[lo, hi)``."""
        self._ensure()
        return [int(x) for x in self._starts[np.searchsorted(self._starts, lo):np.searchsorted(self._starts, hi)]]

    def starts_between(self, lo, hi):
        """Whether a function starts in ``(lo, hi]``."""
        self._ensure()
        return bool(np.searchsorted(self._starts, hi, "right") > np.searchsorted(self._starts, lo, "right"))

    def address_sites(self, value):
        """``[(adrp VA, use VA, kind)]`` of the code that makes the address *value*."""
        p = self._addr_pairs()
        lo = np.searchsorted(p[2], value, "left")
        hi = np.searchsorted(p[2], value, "right")
        return [(self.tlo + 4 * int(a), self.tlo + 4 * int(u), int(k))
                for a, u, k in zip(p[0][lo:hi], p[1][lo:hi], p[4][lo:hi])]

    def address_range(self, lo, hi):
        """``[(address, adrp VA, use VA, kind)]`` of the code making any address in ``[lo, hi)``."""
        p = self._addr_pairs()
        a = np.searchsorted(p[2], lo, "left")
        b = np.searchsorted(p[2], hi, "left")
        return [(int(v), self.tlo + 4 * int(x), self.tlo + 4 * int(u), int(k))
                for v, x, u, k in zip(p[2][a:b], p[0][a:b], p[1][a:b], p[4][a:b])]

    def references(self, value):
        """VAs (each pair's ``adrp``) in the code that make *value*, or load or store the word at
        it."""
        return sorted({s[0] for s in self.address_sites(value)})

    def movwt_values(self, reg):
        """``{address: [VA of the adrp]}`` for every ``adrp`` + ``add`` (or ``adr``) that leaves
        the address in ``x<reg>``: :meth:`.stock_scan.Program.movwt_values` on 64-bit ARM."""
        got = self._movwt.get(reg)
        if got is not None:
            return got
        p = self._addr_pairs()
        m = ((p[4] == 0) | (p[4] == 3)) & (p[3] == reg)
        out = {}
        for v, a in zip(p[2][m].tolist(), p[0][m].tolist()):
            out.setdefault(v, []).append(self.tlo + 4 * a)
        self._movwt[reg] = out
        return out

    def movwt_sites(self, value):
        out = []
        for s in self.address_sites(value):
            if s[2] in (0, 3):
                out.append(s[0])
        return sorted(out)

    def literal_loads(self, pool_va):
        """VAs of every ``ldr Xt, <label>`` (a literal load) of the word at *pool_va*."""
        pi = (pool_va - self.tlo) // 4
        if not 0 <= pi < len(self.tw) + 0x40000:
            return []
        lo = max(0, pi - 0x40000)
        seg = self.tw[lo:min(len(self.tw), pi + 0x40000)]
        cand = np.nonzero((seg & 0x3B000000) == 0x18000000)[0]
        out = []
        for j in cand.tolist():
            x = int(seg[j])
            va = self.tlo + 4 * (lo + j)
            if va + 4 * _sext((x >> 5) & 0x7FFFF, 19) == pool_va:
                out.append(va)
        return out

    def call_constants(self, reg):
        """``(sites, targets, values)`` over every ``bl``: the constant a ``movz``/``movn`` (or
        ``mov wN, #imm``) puts in ``x<reg>``/``w<reg>`` within four instructions before the call
        (-1 when none, or when another call comes first)."""
        got = self._callconst.get(reg)
        if got is not None:
            return got
        sites, tgts = self.bl_targets()
        w = self.tw
        vals = np.full(len(sites), -1, dtype=np.int64)
        done = np.zeros(len(sites), dtype=bool)
        for k in range(1, 5):
            j = sites - k
            ok = j >= 0
            x = np.where(ok, w[np.where(ok, j, 0)], 0).astype(np.int64)
            call = (x & 0xFC000000) == 0x94000000
            movz = ((x & 0x7F800000) == 0x52800000) & ((x & 31) == reg)
            v = ((x >> 5) & 0xFFFF) << (16 * ((x >> 21) & 3))
            hit = ~done & ok & movz
            vals = np.where(hit, v, vals)
            done |= hit | call
        got = self._callconst[reg] = (sites, tgts, vals)
        return got

    def const_before(self, site, reg, n=8):
        """The constant ``movz``/``movk``/``movn``/``mov`` put in ``x<reg>`` within *n*
        instructions before the call at *site*, or None (a call or another write in between
        means unknown)."""
        i = (site - self.tlo) // 4
        parts = {}
        for k in range(1, n + 1):
            if i - k < 0:
                return None
            x = int(self.tw[i - k])
            if (x & 0x7C000000) == 0x14000000 or (x & 0xFFFFFC1F) == 0xD63F0000:
                return None                                         # b / bl / blr
            d = decode(x, site - 4 * k)
            if d[0] == "movk" and d[1] == reg:
                parts.setdefault(d[3], d[2])
                continue
            if d[0] in ("movz", "movn") and d[1] == reg:
                v = d[2]
                for sh, h in parts.items():
                    v = (v & ~(0xFFFF << sh)) | (h << sh)
                return v & 0xFFFFFFFF
            if d[0] == "movi" and d[1] == reg and not parts:
                return d[2] & 0xFFFFFFFF
            if reg in written(x):
                return None
        return None

    def facts(self, start, entry_args=False):
        key = (start, entry_args)
        f = self._facts.get(key)
        if f is None:
            f = self._facts[key] = track(self, start, entry_args)
        return f

    def vslot(self, vtable, k):
        """The function in slot *k* of the vtable at *vtable* (its offset-to-top word): 0 for a
        pure virtual, None past the end."""
        a = vtable + 2 * self.P + self.P * k
        v = self.ptrs.get(a)
        if v is not None:
            return v if self.in_text(v) else None
        return 0 if a in self.holes else None


# ---- instruction words ------------------------------------------------------------------------
def _bitmask(n, imms, immr, sf):
    """The value an AArch64 logical immediate encodes, or None."""
    size = 64 if n else 32
    if not n:
        x = (~imms) & 0x3F
        if x == 0:
            return None
        size = 1 << (x.bit_length() - 1)
        imms &= size - 1
        immr &= size - 1
    if imms == size - 1:
        return None
    el = (1 << (imms + 1)) - 1
    el = ((el >> immr) | (el << (size - immr))) & ((1 << size) - 1)
    width = 64 if sf else 32
    v = 0
    for i in range(0, width, size):
        v |= el << i
    return v


def decode(w, va):
    """The few instruction shapes the tracker reads: a tuple whose first item is the kind."""
    rd, rn = w & 31, (w >> 5) & 31
    if (w & 0x9F000000) == 0x90000000:
        imm = _sext(((w >> 3) & 0x1FFFFC) | ((w >> 29) & 3), 21)
        return ("adrp", rd, (va & ~0xFFF) + (imm << 12))
    if (w & 0x9F000000) == 0x10000000:
        imm = _sext(((w >> 3) & 0x1FFFFC) | ((w >> 29) & 3), 21)
        return ("adr", rd, va + imm)
    if (w & 0x1F800000) == 0x11000000:                   # add/sub immediate (S or not)
        imm = ((w >> 10) & 0xFFF) << (12 if (w >> 22) & 1 else 0)
        sub = (w >> 30) & 1
        if (w >> 29) & 1 and rd == 31:
            return ("cmp", rn)
        return ("subi" if sub else "addi", rd, rn, imm, (w >> 31) & 1)
    if (w & 0x7F800000) == 0x52800000:
        hw = (w >> 21) & 3
        return ("movz", rd, ((w >> 5) & 0xFFFF) << (16 * hw), 16 * hw)
    if (w & 0x7F800000) == 0x12800000:
        hw = (w >> 21) & 3
        v = ~(((w >> 5) & 0xFFFF) << (16 * hw))
        return ("movn", rd, v & (0xFFFFFFFFFFFFFFFF if w >> 31 else 0xFFFFFFFF), 16 * hw)
    if (w & 0x7F800000) == 0x72800000:
        hw = (w >> 21) & 3
        return ("movk", rd, (w >> 5) & 0xFFFF, 16 * hw)
    if (w & 0x7F800000) == 0x32000000 and rn == 31:      # orr Rd, zr, #bitmask (mov)
        v = _bitmask((w >> 22) & 1, (w >> 10) & 0x3F, (w >> 16) & 0x3F, w >> 31)
        return ("movi", rd, v) if v is not None else ("other",)
    if (w & 0x7FE0FFE0) == 0x2A0003E0:                   # orr Rd, zr, Rm (mov)
        return ("movr", rd, (w >> 16) & 31)
    if (w & 0x7FFFFC00) == 0x11000000 and (rn == 31 or rd == 31):
        return ("movr", rd, rn)                          # mov to/from sp
    if (w & 0xFC000000) == 0x94000000:
        return ("bl", va + 4 * _sext(w & 0x3FFFFFF, 26))
    if (w & 0xFC000000) == 0x14000000:
        return ("b", va + 4 * _sext(w & 0x3FFFFFF, 26))
    if (w & 0xFF000010) == 0x54000000:
        return ("bcc", va + 4 * _sext((w >> 5) & 0x7FFFF, 19), w & 15)
    if (w & 0x7E000000) == 0x34000000:
        return ("bcc", va + 4 * _sext((w >> 5) & 0x7FFFF, 19), 16)
    if (w & 0x7E000000) == 0x36000000:
        return ("bcc", va + 4 * _sext((w >> 5) & 0x3FFF, 14), 17)
    if w == RET or (w & 0xFFFFFC1F) == 0xD65F0000:
        return ("ret",)
    if (w & 0xFFFFFC1F) == 0xD61F0000:
        return ("br", rn)
    if (w & 0xFFFFFC1F) == 0xD63F0000:
        return ("blr", rn)
    if (w & 0x3B000000) == 0x39000000:                   # ldr/str unsigned offset
        size = (w >> 30) & 3
        opc = (w >> 22) & 3
        vec = (w >> 26) & 1
        scale = 4 if vec and opc >= 2 else size
        off = ((w >> 10) & 0xFFF) << scale
        if vec:
            return ("vldst", rd, rn, off, opc & 1)
        if opc == 0:
            return ("str", rd, rn, off, 1 << size)
        if opc == 1:
            return ("ldr", rd, rn, off, 1 << size, False)
        return ("ldr", rd, rn, off, 1 << size, True)    # sign-extending loads
    if (w & 0x3B200C00) == 0x38000000 and not (w >> 26) & 1:   # unscaled ldur/stur, pre/post
        size = (w >> 30) & 3
        opc = (w >> 22) & 3
        off = _sext((w >> 12) & 0x1FF, 9)
        mode = (w >> 10) & 3                              # 0 unscaled, 1 post, 3 pre
        if opc == 0:
            return ("str", rd, rn, off if mode == 0 else None, 1 << size, mode)
        return ("ldr", rd, rn, off if mode == 0 else None, 1 << size, opc != 1, mode)
    if (w & 0x3A000000) == 0x28000000 and not (w >> 26) & 1:   # ldp/stp
        sf = (w >> 31) & 1
        sc = 8 if sf else 4
        off = _sext((w >> 15) & 0x7F, 7) * sc
        mode = (w >> 23) & 3                              # 1 post, 2 offset, 3 pre
        rt2 = (w >> 10) & 31
        if (w >> 22) & 1:
            return ("ldp", rd, rt2, rn, off, mode)
        return ("stp", rd, rt2, rn, off, mode, sc)
    if (w & 0x18000000) == 0x18000000 and (w & 0x3B000000) == 0x18000000:
        return ("ldrlit", rd, va + 4 * _sext((w >> 5) & 0x7FFFF, 19), (w >> 30) & 3)
    return ("other",)


def written(w):
    """The general registers (0..30) the instruction *w* writes, read structurally: the
    destination field of a data-processing instruction, the register(s) a load fills, a base
    a pre/post index writes back, the link register a call writes and the scratch registers it
    clobbers."""
    cls = (w >> 25) & 0xF
    rd = w & 31
    if (w & 0xFC000000) == 0x94000000 or (w & 0xFFFFFC1F) == 0xD63F0000:
        return set(range(19)) | {30}
    if (cls & 0b1110) == 0b1000 or (cls & 0b0111) == 0b0101:      # data processing
        if (w & 0x1F000000) == 0x11000000 and (w >> 29) & 1 and rd == 31:
            return set()                                            # cmp/cmn
        if (w & 0x1F000000) in (0x0B000000, 0x0A000000) and (w >> 29) & 1 and rd == 31:
            return set()                                            # cmp/tst register
        if (w & 0x7F800000) == 0x72000000 and rd == 31:
            return set()                                            # tst immediate
        return {rd} if rd != 31 else set()
    if (cls & 0b0101) == 0b0100:                                    # loads and stores
        d = decode(w, 0)
        out = set()
        if d[0] == "ldr":
            out.add(d[1])
            if len(d) > 6 and d[6] in (1, 3):
                out.add(d[2])
        elif d[0] == "str" and len(d) > 5 and d[5] in (1, 3):
            out.add(d[2])
        elif d[0] == "ldp":
            out |= {d[1], d[2]}
            if d[5] in (1, 3):
                out.add(d[3])
        elif d[0] == "stp" and d[5] in (1, 3):
            out.add(d[3])
        elif d[0] == "ldrlit":
            out.add(d[1])
        elif d[0] == "vldst":
            pass
        elif (w >> 22) & 1 and not (w >> 26) & 1:                    # other loads (ldxr, ...)
            out.add(rd)
        out.discard(31)
        return out
    return set()


# ---- one function -------------------------------------------------------------------------------
def function_extent(prog, start, cap=FUNC_CAP):
    """``(end VA, set())``: the function at *start* runs to the next function start."""
    return min(prog.next_start(start), start + 4 * cap), set()


class Facts64(Facts):
    """:class:`.stock_scan.Facts`, and ``gstores``: ``[(VA, address, value)]`` - each store
    to a constant address (value a Val, or None when unknown) (a global the function fills: a static initialiser's)."""
    __slots__ = ("gstores",)

    def __init__(self, start):
        super().__init__(start)
        self.gstores = []


def _uleb(b, p):
    v = sh = 0
    while True:
        x = b[p]
        p += 1
        v |= (x & 0x7F) << sh
        sh += 7
        if not x & 0x80:
            return v, p


def _cie_encoding(b, p, end):
    """The FDE pointer encoding a CIE (its body from the version byte) gives (``R`` in its
    augmentation; absolute when none)."""
    p += 1                                              # version
    z = p
    while b[p]:
        p += 1
    aug = bytes(b[z:p]).decode("latin1")
    p += 1
    _v, p = _uleb(b, p)                                 # code alignment
    _v, p = _uleb(b, p)                                 # data alignment (sleb; skipped alike)
    _v, p = _uleb(b, p)                                 # return register
    if not aug.startswith("z"):
        return 0
    _n, p = _uleb(b, p)
    for ch in aug[1:]:
        if ch == "R":
            return b[p]
        if ch == "P":
            pe = b[p]
            p += 1 + {0x0B: 4, 0x03: 4, 0x1B: 4, 0x9B: 4}.get(pe, 8)
        elif ch == "L":
            p += 1
    return 0


def _reg(i):
    return "r%d" % i


def track(prog, start, entry_args=False):
    """Walk one function linearly with x0 = ``this`` at entry (and x1..x7 = its arguments when
    *entry_args*): :func:`.stock_scan.track` on 64-bit ARM, into the same :class:`.stock_scan.
    Facts`. A branch target's state is what every path into it agrees on; at the target of a
    backward branch (a loop head) that is less every register the loop writes (PAD-2001: a
    guarded static's base register, set before the loop, lives through it); code no branch
    reaches after a return or an unconditional branch starts from nothing."""
    end, _lits = function_extent(prog, start)
    out = Facts64(start)
    out.end = end
    state = {0: THIS}
    if entry_args:
        for k in range(1, 8):
            state[k] = Sym("arg", k)
    stack = {}
    preds = {}
    back = {}                        # loop head -> the last branch back to it
    va = start
    while va < end:
        w = prog.word(va)
        if w is None:
            break
        d = decode(w, va)
        if d[0] in ("b", "bcc") and start <= d[1] <= va:
            back[d[1]] = max(back.get(d[1], va), va)
        va += 4
    loop_writes = {}
    flow = {}

    def succ(a):
        got = flow.get(a)
        if got is None:
            x = prog.word(a)
            dd = decode(x, a) if x is not None else ("ret",)
            if dd[0] == "b":
                got = (dd[1],) if start <= dd[1] < end else ()
            elif dd[0] == "bcc":
                got = (a + 4, dd[1]) if start <= dd[1] < end else (a + 4,)
            elif dd[0] in ("ret", "br"):
                got = ()
            else:
                got = (a + 4,)
            flow[a] = got = tuple(t for t in got if t < end)
        return got

    def written_in(head, src):
        """The registers written on a path from the loop head back to the branch at *src*:
        the code both reachable from the head and reaching *src* (a cold block placed after the
        function's main path jumps back to it, PAD-2001's guarded statics)."""
        fwd, todo = {head}, [head]
        while todo:
            a = todo.pop()
            for t in succ(a):
                if t not in fwd and t >= start:
                    fwd.add(t)
                    todo.append(t)
        pred = {}
        for a in fwd:
            for t in succ(a):
                pred.setdefault(t, []).append(a)
        body, todo = {src}, [src]
        while todo:
            a = todo.pop()
            for f in pred.get(a, ()):
                if f not in body:
                    body.add(f)
                    todo.append(f)
        regs = set()
        for a in body:
            x = prog.word(a)
            if x is None:
                continue
            if (x & 0xFC000000) == 0x94000000 or (x & 0xFFFFFC1F) == 0xD63F0000:
                regs.update(range(19))
                regs.add(30)
            else:
                regs.update(written(x))
        return regs
    falls = True
    va = start
    while va < end:
        w = prog.word(va)
        if w is None:
            break
        if va in back:
            ps = preds.pop(va, [])
            if falls:
                ps.append((state, stack))
            if ps:
                kill = loop_writes.get(va)
                if kill is None:
                    kill = loop_writes[va] = written_in(va, back[va])
                st0 = ps[0][0]
                state = {r: v for r, v in st0.items() if r not in kill
                         and all(p[0].get(r) == v for p in ps[1:])}
            else:
                state = {}
            stack = {}
        elif va in preds:
            ps = preds.pop(va)
            if falls:
                ps.append((state, stack))
            st0, sk0 = ps[0]
            state = {r: v for r, v in st0.items() if all(p[0].get(r) == v for p in ps[1:])}
            stack = {o: v for o, v in sk0.items() if all(p[1].get(o) == v for p in ps[1:])}
        elif not falls:
            state, stack = {}, {}
        falls = True
        d = decode(w, va)
        kind = d[0]
        if kind == "adrp":
            state[d[1]] = Val(d[2], [(va, w, "adrp")])
        elif kind == "adr":
            state[d[1]] = Val(d[2], [(va, w, "adr")])
        elif kind in ("movz", "movn"):
            state[d[1]] = Val(d[2], [(va, w, "a64imm" if kind == "movz" else "a64mvn")])
        elif kind == "movk":
            lo = state.get(d[1])
            if isinstance(lo, Val):
                v = (lo.v & ~(0xFFFF << d[3])) | (d[2] << d[3])
                state[d[1]] = Val(v, list(lo.sites) + [(va, w, "movk")], lo.cond)
            else:
                state.pop(d[1], None)
        elif kind == "movi":
            state[d[1]] = Val(d[2], [(va, w, "a64imm")])
        elif kind == "movr":
            src = state.get(d[2]) if d[2] != 31 else None
            if d[1] == 31:
                pass
            elif src is None:
                state.pop(d[1], None)
            else:
                state[d[1]] = src
        elif kind in ("addi", "subi"):
            src = state.get(d[2]) if d[2] != 31 else None
            if d[1] == 31:
                pass
            elif isinstance(src, Val):
                nv = src.v + d[3] if kind == "addi" else src.v - d[3]
                state[d[1]] = Val(nv, list(src.sites) + [(va, w, "add" if kind == "addi" else "sub")],
                                  src.cond, src.lit)
            else:
                state.pop(d[1], None)
        elif kind == "ldr":
            rt, rn, off = d[1], d[2], d[3]
            base = state.get(rn) if rn != 31 else None
            got = None
            if off is not None and isinstance(base, Val) and d[4] in (4, 8):
                a = base.v + off
                v = prog.ptr(a) if d[4] == 8 else None
                if v is None and not prog.writable_file(a):
                    o = prog.va2off(a)
                    if o is not None and o + d[4] <= len(prog.b):
                        v = int.from_bytes(prog.b[o:o + d[4]], "little")
                        if d[5] and d[4] == 4 and v & 0x80000000:
                            v -= 1 << 32
                elif v is None and a in prog.ptrs:
                    v = prog.ptrs[a]
                if v is not None:
                    got = Val(v, list(base.sites) + [(va, w, "data")], base.cond, lit=a)
            elif off is not None and rn == 31 and d[4] == 8:
                got = stack.get(off)
            elif off == 0 and isinstance(base, Sym) and d[4] == 8:
                got = Sym("vptr", base)
            elif off is not None and isinstance(base, Sym) and base.t[0] == "vptr" and d[4] == 8:
                got = Sym("vfn", base.t[1], off // 8)
                if base.t[1] == THIS:
                    out.vloads.add(off // 8)
            elif off is not None and base == THIS and d[4] == 8:
                got = Sym("field", off)
            if len(d) > 6 and d[6] in (1, 3) and rn != 31:
                state.pop(rn, None)
            if got is None:
                state.pop(rt, None)
            else:
                state[rt] = got
        elif kind == "str":
            rt, rn, off = d[1], d[2], d[3]
            src = state.get(rt) if rt != 31 else Val(0, [(va, w, "zr")])
            if rn == 31 and off is not None:
                if src is not None:
                    stack[off] = src
                else:
                    stack.pop(off, None)
            elif off is not None and state.get(rn) == THIS and isinstance(src, Val) and off >= 0:
                out.stores[off] = src
                out.store_at[off] = va
            elif off is not None and isinstance(state.get(rn), Val):
                out.gstores.append((va, state[rn].v + off, src))
            if len(d) > 5 and d[5] in (1, 3) and rn != 31:
                state.pop(rn, None)
        elif kind == "stp":
            rt, rt2, rn, off, mode, sc = d[1], d[2], d[3], d[4], d[5], d[6]
            if mode == 2:
                for r, o in ((rt, off), (rt2, off + sc)):
                    src = state.get(r) if r != 31 else Val(0, [(va, w, "zr")])
                    if rn == 31:
                        if src is not None:
                            stack[o] = src
                        else:
                            stack.pop(o, None)
                    elif state.get(rn) == THIS and isinstance(src, Val) and o >= 0:
                        out.stores[o] = src
                        out.store_at[o] = va
                    elif isinstance(state.get(rn), Val):
                        out.gstores.append((va, state[rn].v + o, src))
            elif rn == 31:
                stack = {}                      # the frame moves: the offsets change
            else:
                state.pop(rn, None)
        elif kind == "ldp":
            for r in (d[1], d[2]):
                state.pop(r, None)
            if d[3] == 31 and d[4] is not None and d[5] == 2:
                for r, o in ((d[1], d[4]), (d[2], d[4] + 8)):
                    if o in stack:
                        state[r] = stack[o]
            if d[5] in (1, 3) and d[3] != 31:
                state.pop(d[3], None)
        elif kind == "bl":
            args = {_reg(k): state[k] for k in range(8) if k in state}
            for o, v in stack.items():
                args["sp%d" % o] = v
            out.calls.append({"va": va, "target": d[1], "args": args, "tail": False})
            for k in range(19):
                state.pop(k, None)
            state.pop(30, None)
            state[0] = Sym("ret", d[1])
        elif kind == "blr":
            fn = state.get(d[1])
            args = {_reg(k): state[k] for k in range(1, 8) if k in state}
            if isinstance(fn, Sym) and fn.t[0] == "vfn":
                out.vcalls.append({"va": va, "obj": fn.t[1] if isinstance(fn.t[1], Sym) else None,
                                   "slot": fn.t[2], "args": args})
                ret = Sym("vret", fn.t[1], fn.t[2])
            else:
                ret = None
            for k in range(19):
                state.pop(k, None)
            state.pop(30, None)
            if ret is not None:
                state[0] = ret
        elif kind == "b":
            if d[1] < start or d[1] >= end or prog.starts_between(va, d[1]) and d[1] > va:
                args = {_reg(k): state[k] for k in range(8) if k in state}
                out.calls.append({"va": va, "target": d[1], "args": args, "tail": True})
            elif d[1] > va:
                preds.setdefault(d[1], []).append((dict(state), dict(stack)))
            falls = False
        elif kind == "bcc":
            if va < d[1] < end:
                preds.setdefault(d[1], []).append((dict(state), dict(stack)))
        elif kind in ("ret", "br"):
            falls = False
        elif kind == "cmp":
            pass
        else:
            for r in written(w):
                state.pop(r, None)
        va += 4
    return out


# ---- the C++ class model ------------------------------------------------------------------------
_MANGLED_RE = re.compile(rb"(?:N|St)?(?:\d+[A-Za-z_][A-Za-z0-9_]*)+E?")


def class_model(prog):
    """``{class name: {"mangled", "typeinfo", "base", "bases", "vtable", "nvirt"}}`` from the
    program's RTTI: :func:`.stock_scan.class_model` on 64-bit ARM, where every pointer is a
    relocation. A typeinfo is ``[vptr (an import), name, base]`` (single inheritance) or
    ``[vptr, name, flags, count, (base, offset) * count]``; a vtable ``[offset to top, typeinfo,
    functions...]``; ``vtable`` is the address of its first word, as on Spike 2."""
    from .stock_scan import demangle_simple
    P = prog.P
    ptrs = prog.ptrs
    at, to = prog.rel_at, prog.rel_to
    names = {}

    def mangled(va):
        if va in names:
            return names[va]
        o = prog.va2off(va)
        s = None
        if o is not None:
            e = prog.b.find(b"\0", o, o + 256)
            raw = prog.b[o:e] if e > o else b""
            if raw and _MANGLED_RE.fullmatch(raw) and re.search(rb"[A-Za-z]{3,}", raw):
                s = raw.decode()
        names[va] = s
        return s

    def is_ti(tva):
        return (tva - 0 in prog.holes or tva in ptrs) and (tva + P) in ptrs \
            and mangled(ptrs[tva + P]) is not None

    ti = {}
    holes = prog.holes
    for a, v in zip(at.tolist(), to.tolist()):
        if (a - P in holes or a - P in ptrs) and mangled(v) is not None:
            ti[a - P] = {"mangled": names[v]}

    def adopt(tva):
        if tva in ti:
            return True
        if tva is None or not is_ti(tva):
            return False
        ti[tva] = {"mangled": names[ptrs[tva + P]]}
        return True

    pending = list(ti)
    while pending:
        tva = pending.pop()
        rec = ti[tva]
        if "bases" in rec:
            continue
        bases = []
        b1 = ptrs.get(tva + 2 * P)
        if b1 is not None and adopt(b1):
            bases = [b1]
        else:
            o = prog.va2off(tva + 2 * P)
            if o is not None and o + 8 <= len(prog.b):
                _flags, count = struct.unpack_from("<II", prog.b, o)
                if 1 <= count <= 8:
                    cand = [ptrs.get(tva + 3 * P + 2 * P * i) for i in range(count)]
                    if all(adopt(c) for c in cand):
                        bases = cand
        rec["bases"] = bases
        pending.extend(x for x in bases if "bases" not in ti[x])
    vt = {}
    for a, v in zip(at.tolist(), to.tolist()):
        if v not in ti or (a - P) in ptrs or (a - P) in holes:
            continue
        k = 0
        while True:
            s = a + P + P * k
            f = ptrs.get(s)
            if f is not None and prog.in_text(f):
                k += 1
            elif f is None and s in holes:
                k += 1
            else:
                break
            if k >= 4096:
                break
        if k:
            vt.setdefault(v, []).append((a - P, k))
    model = {}
    for va, rec in ti.items():
        name = demangle_simple(rec["mangled"])
        bases = [demangle_simple(ti[bv]["mangled"]) for bv in rec.get("bases", ())]
        vts = sorted(vt.get(va, []), key=lambda x: -x[1])
        model[name] = {"mangled": rec["mangled"], "typeinfo": va,
                       "base": bases[0] if bases else None, "bases": bases,
                       "vtable": vts[0][0] if vts else None, "nvirt": vts[0][1] if vts else None}
    return model


def vslots(prog, model, cls):
    """The class's virtual functions (0 for a pure virtual), :func:`.stock_scan.vslots`."""
    m = model.get(cls)
    if not m or not m.get("vtable"):
        return []
    got = prog._vslots.get(cls)
    if got is None:
        got = []
        for k in range(m["nvirt"]):
            f = prog.vslot(m["vtable"], k)
            if f is None:
                break
            got.append(f)
        prog._vslots[cls] = got
    return got


# ---- where a program names a string -------------------------------------------------------------
#: a reference census's kinds (:func:`.progreloc.reference_census`'s shape)
KIND_ADRP = "adrp_a64"
KIND_REL = "rel_a64"


def reference_census(prog, spans):
    """``{host file offset: [{"kind", "delta", "offs", "va"}]}`` for each ``(file offset, text)``
    of *spans*: every ``adrp`` + ``add`` (or ``adr``) in the code making an address inside the
    string (``offs`` the two instructions' file offsets), and every pointer in the data a
    relocation fills with one (``offs`` the pointer's file offset). ``delta`` is how far into
    the string the address is. The 64-bit program's pointers are all relocations, so no
    guessing at which data words are addresses."""
    out = {}
    for off, text in spans:
        va = prog.off2va(off)
        if va is None:
            continue
        hi = va + len(text.encode("latin1")) + 1
        refs = []
        for v, a, u, k in prog.address_range(va, hi):
            if k not in (0, 3):
                continue
            oa, ou = prog.va2off(a), prog.va2off(u)
            refs.append({"kind": KIND_ADRP, "delta": v - va, "offs": [oa] if a == u else [oa, ou],
                         "va": v})
        by_to, by_at = prog.pointers_by_target()
        i, j = np.searchsorted(by_to, va, "left"), np.searchsorted(by_to, hi, "left")
        for a, v in zip(by_at[i:j].tolist(), by_to[i:j].tolist()):
            o = prog.va2off(a)
            if o is not None:
                refs.append({"kind": KIND_REL, "delta": v - va, "offs": [o], "va": v})
        if refs:
            out[off] = refs
    return out


# ---- pointing a reference somewhere else (PAD-2000: a mode's own clip on a Spike 3 card) --------
def _elf64(raw):
    """``([(file offset, VA, file size)] of the PT_LOADs, (offset, size) of .rela.dyn or None)``."""
    phoff = struct.unpack_from("<Q", raw, 0x20)[0]
    phent, phnum = struct.unpack_from("<HH", raw, 0x36)
    loads = []
    for i in range(phnum):
        typ, _f, off, va, _pa, fsz = struct.unpack_from("<IIQQQQ", raw, phoff + i * phent)
        if typ == 1:
            loads.append((off, va, fsz))
    rela = None
    shoff = struct.unpack_from("<Q", raw, 0x28)[0]
    shent, shnum, shstr = struct.unpack_from("<HHH", raw, 0x3A)
    if shoff and shnum and shoff + shnum * shent <= len(raw):
        hs = [struct.unpack_from("<IIQQQQ", raw, shoff + i * shent) for i in range(shnum)]
        stroff = hs[shstr][4]
        for h in hs:
            if raw[stroff + h[0]:stroff + h[0] + 10] == b".rela.dyn\0":
                rela = (h[4], h[5])
    return loads, rela


def file_off2va(raw):
    """A function from a file offset of the 64-bit program *raw* to its VA (None outside)."""
    loads, _r = _elf64(raw)

    def off2va(off):
        for o, v, n in loads:
            if o <= off < o + n:
                return v + off - o
        return None
    return off2va


def _rela_entry(raw, va):
    """The file offset of the RELATIVE relocation that fills the pointer at *va*."""
    _l, rela = _elf64(raw)
    if rela is None:
        raise ValueError("the game program has no relocations")
    off, size = rela
    r = np.frombuffer(raw, dtype=np.dtype([("o", "<u8"), ("i", "<u8"), ("a", "<i8")]),
                      count=size // 24, offset=off)
    hit = np.nonzero((r["o"] == va) & ((r["i"] & 0xFFFFFFFF) == R_RELATIVE))[0]
    if not len(hit):
        raise ValueError("no relocation fills the pointer at 0x%x" % va)
    return off + 24 * int(hit[0])


def _reads(w, reg):
    """Whether the instruction *w* may read (or write) register *reg*: any register field
    holding it. Errs on yes."""
    return reg in (w & 31, (w >> 5) & 31, (w >> 10) & 31, (w >> 16) & 31)


def retarget_check(raw, ref, prog=None):
    """Why *ref* (``kind``, ``offs``, ``at``) cannot be moved to a new address, or "". An
    ``adr`` reaches only 1 MB; an ``adrp`` whose page another instruction also uses (a second
    ``add``, or a read before its own) would move that one too."""
    if ref["kind"] == KIND_REL:
        _rela_entry(raw, ref["at"])
        return ""
    if len(ref["offs"]) != 2:
        return "the game program makes that address with an adr, which can't reach the new name"
    oa, ou = ref["offs"]
    a = struct.unpack_from("<I", raw, oa)[0]
    u = struct.unpack_from("<I", raw, ou)[0]
    rd = a & 31
    if (u & 0x7FC00000) != 0x11000000 or (u >> 5) & 31 != rd or u & 31 != rd:
        return "the game program makes that address in a way the app can't move"
    for o in range(oa + 4, ou, 4):
        if _reads(struct.unpack_from("<I", raw, o)[0], rd):
            return "the game program uses that address's page for something else too"
    if prog is not None:
        p = prog._addr_pairs()
        idx = (prog.va2off(ref["at"]) - prog.va2off(prog.tlo)) // 4
        if int(np.count_nonzero(p[0] == idx)) > 1:
            return "the game program uses that address's page for something else too"
    return ""


def retarget_writes(raw, ref, new_va):
    """``[(file offset, bytes)]`` that make *ref* (``kind``, ``offs``, ``at`` its first
    instruction's or the pointer's VA) give *new_va*: an ``adrp`` + ``add`` pair re-encoded, or
    a relocated pointer's addend (and its stored copy, when it holds one). Raises ValueError
    when it can't (:func:`retarget_check`)."""
    why = retarget_check(raw, ref)
    if why:
        raise ValueError(why)
    if ref["kind"] == KIND_REL:
        e = _rela_entry(raw, ref["at"])
        old = struct.unpack_from("<q", raw, e + 16)[0]
        out = [(e + 16, struct.pack("<q", new_va))]
        if struct.unpack_from("<q", raw, ref["offs"][0])[0] == old:
            out.append((ref["offs"][0], struct.pack("<q", new_va)))
        return out
    oa, ou = ref["offs"]
    pages = (new_va >> 12) - (ref["at"] >> 12)
    if not -(1 << 20) <= pages < (1 << 20):
        raise ValueError("the new name is out of an adrp's reach")
    a = struct.unpack_from("<I", raw, oa)[0]
    u = struct.unpack_from("<I", raw, ou)[0]
    a = (a & 0x9F00001F) | ((pages & 3) << 29) | (((pages >> 2) & 0x7FFFF) << 5)
    u = (u & ~(0xFFF << 10)) | ((new_va & 0xFFF) << 10)
    return [(oa, struct.pack("<I", a)), (ou, struct.pack("<I", u))]


def reference_value(raw, ref):
    """The address *ref* gives in *raw*, read back (:func:`retarget_writes`'s check)."""
    if ref["kind"] == KIND_REL:
        return struct.unpack_from("<q", raw, _rela_entry(raw, ref["at"]) + 16)[0]
    oa, ou = ref["offs"]
    a = struct.unpack_from("<I", raw, oa)[0]
    u = struct.unpack_from("<I", raw, ou)[0]
    pages = (((a >> 5) & 0x7FFFF) << 2) | ((a >> 29) & 3)
    if pages & (1 << 20):
        pages -= 1 << 21
    return ((ref["at"] >> 12) + pages << 12) + ((u >> 10) & 0xFFF)


# ---- constants the stock-mode tables edit (PAD-2001) -------------------------------------------
def is_mov_imm(w):
    """``movz`` / ``movn`` / ``orr Rd, zr, #bitmask`` (the three ``mov Rd, #imm`` forms)."""
    op = w & 0x7F800000
    return op in (0x52800000, 0x12800000) or (op == 0x32000000 and (w >> 5) & 31 == 31)


def is_movk(w):
    return (w & 0x7F800000) == 0x72800000


def const_return(prog, fn):
    """A function that only returns a constant (``mov w0, #v; ret``, or a ``movz``+``movk`` pair
    then ``ret``): ``(value, kind tuple, [word hex])`` as :func:`.stock_scan.const_return`."""
    from .stock_scan import kind_of
    ws = [prog.word(fn + 4 * k) for k in range(3)]
    if None in ws[:2]:
        return None
    if ws[1] == RET and is_mov_imm(ws[0]) and ws[0] & 31 == 0:
        d = decode(ws[0], fn)
        v = Val(d[2], [(fn, ws[0], "a64mvn" if d[0] == "movn" else "a64imm")])
    elif ws[2] == RET and (ws[0] & 0x7F800000) == 0x52800000 and is_movk(ws[1]) \
            and ws[0] & 31 == 0 and ws[1] & 31 == 0:
        d0, d1 = decode(ws[0], fn), decode(ws[1], fn + 4)
        v = Val(d0[2] | d1[2] << d1[3], [(fn, ws[0], "a64imm"), (fn + 4, ws[1], "movk")])
    else:
        return None
    kd, words = kind_of(v)
    return v.v, kd, words


def find_get_adjustment(prog, table):
    """``get_adjustment`` on a 64-bit program: the callee handed the most distinct constant
    setting ids (``mov w0, #id`` before the call) that checks the id against a count it loads
    in its first instructions. A Spike 3 settings record's table pointer is made at load time,
    so the address route of the 32-bit finder doesn't reach it."""
    import collections
    sites, tgts, vals = prog.call_constants(0)
    ok = (vals > 0) & (vals < table.count)
    ids = collections.defaultdict(set)
    for t, v in zip(tgts[ok].tolist(), vals[ok].tolist()):
        ids[t].add(v)
    for f in sorted(ids, key=lambda t: -len(ids[t]))[:8]:
        if len(ids[f]) < max(5, table.count // 5):
            break
        for k in range(8):
            w = prog.word(f + 4 * k)
            if w is not None and (w & 0x7F20001F) == 0x6B20001F:      # cmp Xn, Wm, uxt*
                return f
            if w is not None and (w & 0x7F20001F) == 0x6B00001F:      # cmp Wn, Wm
                return f
    return None


_CS64 = []


def _regs_at64(prog, va):
    """``(registers read, registers written)`` (0..30; w and x alike) of the instruction at *va*,
    None for a word capstone can't read. Disassembled once per program."""
    cache = prog.__dict__.setdefault("_regs64", {})
    if va in cache:
        return cache[va]
    if not _CS64:
        import capstone
        cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
        cs.detail = True
        _CS64.append(cs)
    cs = _CS64[0]

    def num(r):
        n = cs.reg_name(r)
        if n in ("lr", "x30", "w30"):
            return 30
        if n in ("fp", "x29", "w29"):
            return 29
        if n and n[0] in "xw" and n[1:].isdigit():
            return int(n[1:])
        return None

    o = prog.va2off(va)
    if o is not None:
        for i in cs.disasm(prog.b[o:o + 256], va):
            try:
                r, w = i.regs_access()
            except Exception:
                cache[i.address] = None
                continue
            cache[i.address] = (frozenset(x for x in map(num, r) if x is not None),
                                frozenset(x for x in map(num, w) if x is not None))
    return cache.setdefault(va, None)


def other_uses(prog, val, facts, consumer):
    """:func:`.stock_scan.other_uses` on AArch64: where else the register *val*'s instruction
    sets is read in *facts*' function, besides at *consumer*. A call may take x0-x7 as
    arguments and clobbers x0-x18; ``ret`` reads x0; a backward branch while the register is
    live, an indirect branch or an unreadable word count as reads (unknown is not "only one")."""
    if not val.sites:
        return []
    va0 = val.sites[-1][0]
    try:
        got = _regs_at64(prog, va0)
    except ImportError:
        return [va0]
    if not got or len(got[1]) != 1:
        return [va0]
    reg = next(iter(got[1]))
    mine = {consumer} if isinstance(consumer, int) else set(consumer)
    start, end = facts.start, facts.end
    uses, pending, live = [], set(), True
    va = va0 + 4
    while va < end:
        if va in pending:
            pending.discard(va)
            live = True
        if not live:
            nxt = [t for t in pending if t > va]
            if not nxt:
                break
            va = min(nxt)
            continue
        w = prog.word(va)
        rw = _regs_at64(prog, va) if w is not None else None
        if rw is None:
            uses.append(va)
            va += 4
            continue
        reads, writes = rw
        d = decode(w, va)
        if reg in reads and va not in mine:
            uses.append(va)
        k = d[0]
        if k in ("bl", "blr"):
            if reg <= 7 and va not in mine:
                uses.append(va)                       # it may be an argument
            if reg <= 18 or reg == 30:
                live = False                          # the callee may overwrite it
        elif k in ("b", "bcc"):
            tgt = d[1]
            if not start <= tgt < end:
                if reg <= 7 and va not in mine:
                    uses.append(va)                   # a tail call may take it
            elif tgt <= va:
                uses.append(va)                       # a loop: it comes round again
            else:
                pending.add(tgt)
            if k == "b":
                live = False
        elif k == "ret":
            if reg == 0 and va not in mine:
                uses.append(va)
            live = False
        elif k == "br":
            if va not in mine:
                uses.append(va)                       # a switch or tail call: unknown
            live = False
        elif reg in writes:
            live = False                              # replaced (a read was counted above)
        va += 4
    return sorted(set(uses))
