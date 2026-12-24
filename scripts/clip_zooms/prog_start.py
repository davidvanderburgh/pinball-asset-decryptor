"""What a Spike 2 game program's memory holds once its start-up code has run (PAD-2440).

A C++ program fills many of its tables before ``main``: the functions in its ``.init_array``
build vectors and records the file only has the parts of. :func:`run` runs those functions on the
program in unicorn, with the C library calls they make answered here (memory, strings), and gives
the memory back. Nothing of the machine is touched and nothing is written.
"""

from __future__ import annotations

import struct

HEAP, HEAP_SIZE = 0x50000000, 0x1000000
STACK, STACK_SIZE = 0x60000000, 0x100000
STOP, TLS = 0x61000000, 0x61100000
#: instructions one start-up function may take, and all of them together
STEPS, TOTAL = 3_000_000, 60_000_000


class Memory:
    """Readable memory: the program's loads as they stand after start-up, and the heap."""

    def __init__(self, parts, ran=0, stopped=0, sizes=None):
        #: [(va, bytes, writable)]
        self.parts = parts
        self.ran, self.stopped = ran, stopped
        #: heap block address -> its size
        self.sizes = sizes or {}

    def _at(self, va):
        for base, data, writable in self.parts:
            if base <= va < base + len(data):
                return data, va - base, writable
        return None, 0, False

    def word(self, va):
        data, o, _w = self._at(va)
        return struct.unpack_from("<I", data, o)[0] if data is not None and o + 4 <= len(data) else None

    def byte(self, va):
        data, o, _w = self._at(va)
        return data[o] if data is not None else None

    def writable(self, va):
        return self._at(va)[2]

    def text(self, va, cap=120):
        """The printable C string at *va*, or ``None``."""
        data, o, _w = self._at(va)
        if data is None:
            return None
        e = data.find(b"\0", o, o + cap)
        got = data[o:e] if e > o else b""
        return got.decode("latin1") if got and all(32 <= c < 127 for c in got) else None


def still(elf):
    """The program's memory as its file has it (no start-up code run)."""
    from pinball_decryptor.plugins.stern import progreloc
    parts = []
    for off, va, fsz, msz, flg in _loads(elf, progreloc):
        parts.append((va, bytes(elf[off:off + fsz]) + bytes(max(0, msz - fsz)), bool(flg & 2)))
    return Memory(parts)


def _loads(elf, _progreloc=None):
    phoff, = struct.unpack_from("<I", elf, 0x1C)
    phent, phnum = struct.unpack_from("<HH", elf, 0x2A)
    for i in range(phnum):
        typ, off, va, _pa, fsz, msz, flg, _al = struct.unpack_from("<8I", elf, phoff + i * phent)
        if typ == 1:
            yield off, va, fsz, msz, flg


def _dynamic(elf):
    phoff, = struct.unpack_from("<I", elf, 0x1C)
    phent, phnum = struct.unpack_from("<HH", elf, 0x2A)
    out = {}
    for i in range(phnum):
        typ, off, _va, _pa, fsz = struct.unpack_from("<5I", elf, phoff + i * phent)
        if typ == 2:
            for o in range(off, off + fsz, 8):
                tag, val = struct.unpack_from("<II", elf, o)
                out.setdefault(tag, val)
    return out


def imports(elf, mem):
    """``[(slot VA, name, relocation type)]`` of the program's dynamic relocations."""
    dyn = _dynamic(elf)
    sym, st = dyn.get(6), dyn.get(5)
    out = []
    for tab, size in ((dyn.get(23), dyn.get(2)), (dyn.get(17), dyn.get(18))):
        for a in range(tab or 0, (tab or 0) + (size or 0), 8):
            slot, info = mem.word(a), mem.word(a + 4)
            name = mem.text(st + mem.word(sym + 16 * (info >> 8)), 400) if info >> 8 else ""
            out.append((slot, name or "", info & 0xFF, mem.word(sym + 16 * (info >> 8) + 4) if info >> 8 else 0))
    return out


def stubs(elf, mem, lo, hi):
    """``{address in lo..hi: name}`` of the stubs the program calls other libraries' functions through."""
    from pinball_decryptor.plugins.stern.stock_scan import rot_imm
    names = {slot: name for slot, name, _t, _v in imports(elf, mem)}
    out = {}
    for a in range(lo & ~3, hi - 8, 4):
        x, y, z = mem.word(a), mem.word(a + 4), mem.word(a + 8)
        if x >> 12 == 0xE28FC and y >> 12 == 0xE28CC and z >> 12 == 0xE5BCF:
            slot = a + 8 + rot_imm(x) + rot_imm(y) + (z & 0xFFF)
            if slot & 0xFFFFFFFF in names:
                out[a] = names[slot & 0xFFFFFFFF]
        elif out and a - max(out) > 0x4000:
            break
    return out


def run(elf, makers=()):
    """:class:`Memory` of the program *elf* after its start-up functions, and after *makers*: functions that
    make one object the first time they are asked for it."""
    from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc, UcError
    from unicorn import arm_const as A
    elf = bytes(elf)
    mem = still(elf)
    dyn = _dynamic(elf)
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    pages = set()
    for va, data, _w in mem.parts:
        pages.update(range(va >> 12, (va + len(data) + 0xFFF) >> 12))
    pages = sorted(pages)
    i = 0
    while i < len(pages):
        j = i
        while j + 1 < len(pages) and pages[j + 1] == pages[j] + 1:
            j += 1
        mu.mem_map(pages[i] << 12, (j - i + 1) << 12)
        i = j + 1
    for va, data, _w in mem.parts:
        mu.mem_write(va, data)
    mu.mem_map(HEAP, HEAP_SIZE)
    mu.mem_map(STACK, STACK_SIZE)
    mu.mem_map(STOP, 0x10000)
    mu.mem_map(TLS, 0x1000)
    mu.reg_write(A.UC_ARM_REG_C1_C0_2, mu.reg_read(A.UC_ARM_REG_C1_C0_2) | (0xF << 20))
    mu.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
    # one word a function: the import's place in *names*
    names = [n for _s, n, _t, _v in imports(elf, mem)]
    top = [HEAP + 16]
    sizes = {}

    def alloc(n):
        a = top[0]
        n = max(int(n), 4)
        if a + n + 16 > HEAP + HEAP_SIZE:
            raise MemoryError
        sizes[a] = n
        top[0] = (a + n + 31) & ~15
        return a
    empty_rep = alloc(16)
    for k, (slot, name, typ, value) in enumerate(imports(elf, mem)):
        if typ == 22:
            mu.mem_write(slot, struct.pack("<I", STOP + 0x100 + 4 * k))
        elif typ == 21 or typ == 2:
            data = "GLOB" if value == 0 else ""
            if value or not data:
                mu.mem_write(slot, struct.pack("<I", value))
            else:
                mu.mem_write(slot, struct.pack("<I", STOP + 0x100 + 4 * k))
    regs = (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)
    seen = {}

    def cstr(a):
        out = b""
        while len(out) < 4096:
            b = bytes(mu.mem_read(a, 1))
            if b == b"\0":
                break
            out += b
            a += 1
        return out

    def new_string(at, data):
        """An old-ABI std::string: a pointer to its text, its length, room and share count before it."""
        rep = alloc(12 + len(data) + 1)
        mu.mem_write(rep, struct.pack("<III", len(data), len(data), 0) + data + b"\0")
        mu.mem_write(at, struct.pack("<I", rep + 12))

    def insert_node(left, node, parent, header):
        """``_Rb_tree_insert_and_rebalance`` without the balancing: the order is what is read."""
        w = lambda a, v: mu.mem_write(a, struct.pack("<I", v))
        r = lambda a: struct.unpack("<I", mu.mem_read(a, 4))[0]
        w(node, 0), w(node + 4, parent), w(node + 8, 0), w(node + 12, 0)
        if left:
            w(parent + 8, node)
            if parent == header:
                w(header + 4, node), w(header + 12, node)
            elif parent == r(header + 8):
                w(header + 8, node)
        else:
            w(parent + 12, node)
            if parent == r(header + 12):
                w(header + 12, node)

    def answer(uc, addr, _size, _data):
        k = (addr - STOP - 0x100) // 4
        if not 0 <= k < len(names):
            return
        n = names[k]
        seen[n] = seen.get(n, 0) + 1
        a, b, c, d = (uc.reg_read(r) for r in regs)
        ret = a
        if n in ("malloc", "_Znwj", "_Znaj", "__cxa_allocate_exception"):
            ret = alloc(a)
        elif n == "calloc":
            ret = alloc(a * b)
        elif n in ("memcpy", "memmove"):
            if c and c < HEAP_SIZE:
                uc.mem_write(a, bytes(uc.mem_read(b, c)))
        elif n == "memset":
            if c and c < HEAP_SIZE:
                uc.mem_write(a, bytes([b & 255]) * c)
        elif n == "strlen":
            ret = len(cstr(a))
        elif n in ("strcmp", "strcasecmp"):
            x, y = cstr(a), cstr(b)
            if n == "strcasecmp":
                x, y = x.lower(), y.lower()
            ret = (x > y) - (x < y) & 0xFFFFFFFF
        elif n == "memcmp":
            x, y = bytes(uc.mem_read(a, c)) if c else b"", bytes(uc.mem_read(b, c)) if c else b""
            ret = (x > y) - (x < y) & 0xFFFFFFFF
        elif n in ("strcpy", "strncpy"):
            s = cstr(b) + b"\0"
            uc.mem_write(a, s if n == "strcpy" else s[:c].ljust(min(c, 4096), b"\0"))
        elif n == "strdup":
            s = cstr(a) + b"\0"
            ret = alloc(len(s))
            uc.mem_write(ret, s)
        elif n in ("_ZNSsC1EPKcRKSaIcE", "_ZNSsC2EPKcRKSaIcE"):
            new_string(a, cstr(b))
        elif n in ("_ZNSsC1ERKSs", "_ZNSsC2ERKSs", "_ZNSsaSERKSs", "_ZNSs6assignERKSs"):
            new_string(a, cstr(struct.unpack("<I", uc.mem_read(b, 4))[0]))
        elif n in ("_ZNSsaSEPKc", "_ZNSs6assignEPKc"):
            new_string(a, cstr(b))
        elif n == "_ZNSs6assignEPKcj":
            new_string(a, bytes(uc.mem_read(b, c)) if c else b"")
        elif n in ("_ZNSsC1Ev", "_ZNSsC2Ev"):
            new_string(a, b"")
        elif n == "_ZNKSs7compareEPKc":
            x, y = cstr(struct.unpack("<I", uc.mem_read(a, 4))[0]), cstr(b)
            ret = (x > y) - (x < y) & 0xFFFFFFFF
        elif n == "_ZNKSs7compareERKSs":
            x, y = (cstr(struct.unpack("<I", uc.mem_read(q, 4))[0]) for q in (a, b))
            ret = (x > y) - (x < y) & 0xFFFFFFFF
        elif n.startswith("_ZSt29_Rb_tree_insert_and_rebalance"):
            insert_node(a & 255, b, c, d)
        elif n == "__aeabi_read_tp":
            ret = TLS
        elif n in ("__cxa_guard_acquire",):
            ret = 0 if uc.mem_read(a, 1) != b"\0" else 1
        elif n == "__cxa_guard_release":
            uc.mem_write(a, b"\1")
        elif n in ("__cxa_atexit", "atexit", "free", "_ZdlPv", "_ZdaPv", "__aeabi_atexit"):
            ret = 0
        elif n in ("abort", "exit", "_exit") or n.startswith(("_ZSt20__throw", "_ZSt17__throw", "_ZSt19__throw",
                                                             "__cxa_throw", "_ZSt9terminate")):
            uc.emu_stop()
            return
        uc.reg_write(A.UC_ARM_REG_R0, ret & 0xFFFFFFFF)
        uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR))

    mu.hook_add(UC_HOOK_CODE, answer, begin=STOP + 0x100, end=STOP + 0x100 + 4 * len(names))
    ran = stopped = 0
    array, size = dyn.get(25), dyn.get(27) or 0
    fns = [mem.word(array + 4 * k) for k in range(size // 4)] if array else []
    fns += list(makers)
    for fn in fns:
        if not fn or fn == 0xFFFFFFFF:
            continue
        mu.reg_write(A.UC_ARM_REG_SP, STACK + STACK_SIZE - 0x1000)
        mu.reg_write(A.UC_ARM_REG_LR, STOP)
        try:
            mu.emu_start(fn, STOP, count=STEPS)
        except (UcError, MemoryError):
            stopped += 1
            continue
        if mu.reg_read(A.UC_ARM_REG_PC) != STOP:
            stopped += 1
        ran += 1
    parts = []
    for va, data, w in mem.parts:
        parts.append((va, bytes(mu.mem_read(va, len(data))) if w else data, w))
    parts.append((HEAP, bytes(mu.mem_read(HEAP, top[0] - HEAP)), True))
    out = Memory(parts, ran, stopped, sizes)
    out.calls = seen
    return out
