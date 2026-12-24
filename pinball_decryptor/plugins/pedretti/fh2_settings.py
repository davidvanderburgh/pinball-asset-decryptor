"""PAD-2424: the factory settings in Funhouse 2.0's game program.

``update/pinball/pinterface`` is a 32-bit ARM program.  Its ``eeprom_init()``
registers every setting with ``connect(index, value, name)``, which keeps the
file ``/tmp/pinsound/eeprom/<index>`` when there is one and writes *value*
otherwise.  The operator menu's factory reset deletes those files and calls
``eeprom_init()`` again, so *value* is the default in both cases.

The values are texts built by the code (in 1.0.10 the short ones are written
inside instructions), so they are read by running ``eeprom_init()`` here with
``connect`` caught, and changed by a hook: ``connect`` starts with a jump to a
few instructions in the spare bytes after the program's code, which look the
index up in a small table and put the wanted text in *value*'s place.  Nothing
in the program moves, and a program that is already hooked gets its table made
again.

The menu's ranges are the arguments of
``set_global_eeprom_values(min, max, step, index, kind)``.  An index with no
name there is one the menu shows without a caption, and is left out.
"""
from __future__ import annotations

import struct

from ...core import adj_records as AR

INIT = "_Z11eeprom_initv"
CONNECT = "_ZN6eeprom7connectE"
RANGES = "_Z24set_global_eeprom_valuesiiiii"
STORE = b"/tmp/pinsound/eeprom/\0"
MARK = b"PAD2424\0"
REPLAY = 18 * 4                 # where the hook does connect's own first step
ENTRY = struct.Struct("<I16sI")         # index, the text, its length
END = 0xFFFFFFFF
TEXT_MAX = 15                   # what a std::string holds in itself

# the kinds of row the menu knows, by set_global_eeprom_values' last argument
OFF_ON, NO_YES, SECONDS, PERCENT, SPECIAL, SELECT, PRICING = 1, 2, 4, 5, 6, 7, 8
CHOICES = {SPECIAL: ["Off", "Credit", "Extra ball", "Points"],
           SELECT: ["Off", "1.0", "2.0"]}
HELP = {SECONDS: "In seconds.", PERCENT: "In percent."}
PRICING_NAMES = {"ENABLE FREE PLAY", "ENABLE 1.0"}  # 1.0.10 sets these inline

SCORES = 5                      # name at 2n, points at 2n + 1
SCORE_MAX = 999999990
INITIALS_MAX = 6                # the longest name the game comes with
BASE = 0x10000000


def _sym(prog, start):
    for va, name in prog.functions.items():
        if name.startswith(start):
            return va
    return None


def _u32(prog, va):
    return struct.unpack_from("<I", prog.data, prog.offset(va, 4))[0]


def _target(w, va):
    """Where the branch *w* at *va* goes."""
    return (va + 8 + ((w & 0xFFFFFF ^ 0x800000) - 0x800000) * 4) & 0xFFFFFFFF


def _branch(at, to):
    return 0xEA000000 | (to - at - 8 >> 2) & 0xFFFFFF


def _size(prog, name):
    for typ, off, size, link in _sections(prog.data):
        if typ == 11:
            for rec in struct.iter_unpack("<IIIBBH", prog.data[off:off + size]):
                at = _sections(prog.data)[link][1] + rec[0]
                if prog.data.startswith(name.encode() + b"\0", at):
                    return rec[2]
    return 0


def _sections(d):
    shoff, = struct.unpack_from("<I", d, 0x20)
    size, num = struct.unpack_from("<2H", d, 0x2E)
    return [struct.unpack_from("<4xI8x3I", d, shoff + i * size)
            for i in range(num)]


def _connect(prog):
    """``(address, first)``: the connect function, and the register its index
    comes in (a class member has its object before it)."""
    va = _sym(prog, CONNECT)
    if va:
        return va, 1
    init = _sym(prog, INIT)
    seen = set()
    for at in range(init, init + _size(prog, INIT), 4):
        w = _u32(prog, at)
        to = _target(w, at)
        if w >> 24 != 0xEB or to in seen:
            continue
        seen.add(to)
        if _names(prog, to, STORE):
            return to, 0
    raise AR.AdjError("The settings in this Funhouse 2.0 program couldn't "
                      "be found.")


def _names(prog, va, text, count=64):
    """True when the code at *va* loads the address of *text*."""
    regs = {}
    for at in range(va, va + 4 * count, 4):
        try:
            w = _u32(prog, at)
            if w == 0xE49DF004 or w & 0xFFFF8000 == 0xE8BD8000:
                return False                        # the function's return
            if w & 0xFFFF0000 == 0xE59F0000:        # ldr rd, [pc, #n]
                regs[w >> 12 & 15] = _u32(prog, at + 8 + (w & 0xFFF))
            elif w & 0xFFFF0FF0 == 0xE08F0000 and w & 15 in regs:
                to = regs[w & 15] + at + 8 & 0xFFFFFFFF     # add rd, pc, rm
                if prog.data.startswith(text, prog.offset(to)):
                    return True
        except AR.AdjError:
            continue
    return False


def _ranges(prog):
    """``{index: (min, max, step, kind)}`` from the menu's code."""
    to = _sym(prog, RANGES)
    if to is None:
        return {}
    out = {}
    va, off, size = prog.segs[0]
    words = struct.unpack_from("<%dI" % (size // 4), prog.data, off)
    for i, w in enumerate(words):
        if w >> 24 != 0xEB or _target(w, va + i * 4) != to:
            continue
        r = {}
        for w in words[max(0, i - 13):i]:
            rd = w >> 12 & 15
            if w & 0xFFFF0000 == 0xE3A00000:            # mov rd, #n
                turn, n = (w >> 8 & 15) * 2, w & 0xFF
                r[rd] = (n >> turn | n << 32 - turn) & 0xFFFFFFFF
            elif w & 0xFFF00000 == 0xE3000000:          # movw rd, #n
                r[rd] = w >> 4 & 0xF000 | w & 0xFFF
            elif w & 0xFFFF0FF0 == 0xE1A00000:          # mov rd, rm
                r[rd] = r.get(w & 15)
            elif w & 0xFFFF0FFF == 0xE58D0000:          # str rd, [sp]
                r["kind"] = r.get(rd)
        got = [r.get(k) for k in (0, 1, 2, "kind")]
        if r.get(3) is not None and None not in got:
            out[r[3]] = tuple(got)
    return out


# ---------------------------------------------------------------------------
# running eeprom_init()
# ---------------------------------------------------------------------------
def _registered(prog, connect, first):
    """``{index: (value, name)}``: what ``eeprom_init()`` registers.  Only that
    function and what it calls inside the program runs, with stand-ins for the
    C++ library; no file, screen or network is within its reach."""
    try:
        from unicorn import (UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM, Uc,
                             UcError)
        from unicorn import arm_const as A
    except ImportError:
        raise AR.AdjError("Reading Funhouse 2.0's settings needs the "
                          "'unicorn' package, and it isn't installed.")
    d = prog.data
    heap, stack, lib, stop = 0x30000000, 0x50000000, 0x60000000, 0x6000FFF0
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.ctl_set_cpu_model(A.UC_CPU_ARM_MAX)       # the program uses ARMv8 loads
    top = max(va + size for va, _o, size in prog.segs) + 0x10000
    u.mem_map(BASE, top + 0xFFFF & ~0xFFFF)
    u.mem_map(heap, 0x400000)
    u.mem_map(stack, 0x100000)
    u.mem_map(lib, 0x10000)
    u.reg_write(A.UC_ARM_REG_FPEXC, 0x40000000)
    for va, off, size in prog.segs:
        u.mem_write(BASE + va, d[off:off + size])
    calls = {}
    secs = _sections(d)
    for typ, off, size, link in secs:
        if typ != 9:                                    # SHT_REL
            continue
        for at, info in struct.iter_unpack("<2I", d[off:off + size]):
            kind = info & 0xFF
            if kind == 23:                              # R_ARM_RELATIVE
                v = BASE + _u32(prog, at)
            elif kind in (2, 21, 22):
                _t, syms, _s, strs = secs[link]
                name, v = struct.unpack_from("<2I", d, syms + (info >> 8) * 16)
                if v:
                    v += BASE
                else:
                    v = lib + 4 * len(calls)
                    s = secs[strs][1] + name
                    calls[v] = d[s:d.index(b"\0", s)].decode("latin1")
            else:
                continue
            u.mem_write(BASE + at, struct.pack("<I", v))

    def reg(n):
        return u.reg_read(A.UC_ARM_REG_R0 + n)

    def word(at):
        return struct.unpack("<I", u.mem_read(at, 4))[0]

    free = [heap + 16]

    def alloc(n):
        at = free[0]
        free[0] += n + 31 & ~15
        return at

    def c_text(at):
        out = bytearray()
        while len(out) < 4096:
            c = u.mem_read(at + len(out), 1)[0]
            if not c:
                break
            out.append(c)
        return bytes(out)

    def back(value):
        u.reg_write(A.UC_ARM_REG_R0, value)
        u.reg_write(A.UC_ARM_REG_PC, u.reg_read(A.UC_ARM_REG_LR))

    def library(_u, at, _n, _x):
        if at == stop:
            u.emu_stop()
            return
        name, r = calls.get(at, ""), 0
        if name.endswith(("C1EPKcRKS3_", "C2EPKcRKS3_")):   # string(char *)
            r, z = reg(0), c_text(reg(1))
            buf = r + 8 if len(z) <= TEXT_MAX else alloc(len(z) + 1)
            u.mem_write(buf, z + b"\0")
            u.mem_write(r, struct.pack("<2I", buf, len(z)))
        elif name.endswith("9_M_createERjj"):
            r = alloc(word(reg(1)) + 1)
        elif name in ("_Znwj", "malloc"):
            r = alloc(reg(0))
        elif name in ("memcpy", "memmove"):
            r = reg(0)
            u.mem_write(r, bytes(u.mem_read(reg(1), reg(2))))
        elif name == "memset":
            r = reg(0)
            u.mem_write(r, bytes([reg(1) & 255]) * reg(2))
        elif name == "strlen":
            r = len(c_text(reg(0)))
        elif name == "__cxa_guard_acquire":
            r = 1
        back(r)

    got = {}

    def text(at):
        buf, n = struct.unpack("<2I", u.mem_read(at, 8))
        return bytes(u.mem_read(buf, min(n, 256))).decode("latin1")

    def caught(_u, _at, _n, _x):
        got[reg(first)] = (text(reg(first + 1)), text(reg(first + 2)))
        back(0)

    u.hook_add(UC_HOOK_CODE, library, None, lib, lib + 0xFFFF)
    u.hook_add(UC_HOOK_CODE, caught, None, BASE + connect, BASE + connect)
    u.reg_write(A.UC_ARM_REG_SP, stack + 0xF0000)
    u.reg_write(A.UC_ARM_REG_LR, stop)
    try:
        u.emu_start(BASE + _sym(prog, INIT), 0, timeout=20 * 1000000,
                    count=20000000)
    except UcError:
        pass    # after the last setting it starts using them, which needs more
    return got


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------
class Fh2Settings:
    def __init__(self, data):
        self.data = bytes(data)
        self.prog = AR.Program(self.data)
        if self.prog.wide or not _sym(self.prog, INIT):
            raise AR.AdjError("This isn't a Funhouse 2.0 game program the "
                              "app knows.")
        self.connect, self.first = _connect(self.prog)
        self.cave, self.old, self.table = self._hooked()
        # a hooked program is caught after the hook: what the game really gets
        self.settings = _registered(
            self.prog, self.cave + 16 + REPLAY if self.table else self.connect,
            self.first)

    # -- the hook ----------------------------------------------------------
    def _hooked(self):
        """``(cave, connect's own first instruction, {index: text})``."""
        w = _u32(self.prog, self.connect)
        va, _off, size = self.prog.segs[0]
        if w >> 24 != 0xEA:
            return (va + size + 15) & ~15, w, {}
        code = _target(w, self.connect)
        at = self.prog.offset(code)
        if self.data[at - 16:at - 8] != MARK:
            raise AR.AdjError("This Funhouse 2.0 program was changed by "
                              "something the app doesn't know.")
        old, table = struct.unpack_from("<2I", self.data, at - 8)
        out = {}
        at = self.prog.offset(code + table)
        while True:
            i, text, n = ENTRY.unpack_from(self.data, at)
            if i == END:
                return code - 16, old, out
            out[i] = text[:n].decode("latin1")
            at += ENTRY.size

    def _hook(self, table):
        """The program with *table* (``{index: text}``) as its defaults."""
        # push, strd or str of registers to the stack: works anywhere
        if self.old >> 16 not in (0xE92D, 0xE16D, 0xE52D):
            raise AR.AdjError("This Funhouse 2.0 program's settings code is "
                              "not one the app knows.")
        ri, rv = self.first, self.first + 1
        code = self.cave + 16
        words = [
            0xE92D4070,                         # push {r4, r5, r6, lr}
            0,                                  # add r12, pc, #table
            0xE49C4004,                         # loop: ldr r4, [r12], #4
            0xE3740001,                         # cmn r4, #1
            0x0A00000B,                         # beq done
            0xE1540000 | ri,                    # cmp r4, index
            0x128CC014,                         # addne r12, r12, #20
            0x1AFFFFF9,                         # bne loop
            0xE59C5010,                         # ldr r5, [r12, #16]
            0xE5805004 | rv << 16,              # str r5, [value, #4]
            0xE5906000 | rv << 16,              # ldr r6, [value]
            0xE3A05004,                         # mov r5, #4
            0xE49C4004,                         # copy: ldr r4, [r12], #4
            0xE4864004,                         # str r4, [r6], #4
            0xE2555001,                         # subs r5, r5, #1
            0x1AFFFFFB,                         # bne copy
            0xE320F000,                         # nop
            0xE8BD4070,                         # done: pop {r4, r5, r6, lr}
            self.old,
            0]                                  # b connect + 4
        words[4] = 0x0A000000 | 17 - 4 - 2
        size = 4 * len(words)
        words[1] = 0xE28FC000 | size - 4 - 8
        words[-1] = _branch(code + size - 4, self.connect + 4)
        body = MARK + struct.pack("<2I", self.old, size)
        body += struct.pack("<%dI" % len(words), *words)
        for i, text in sorted(table.items()):
            raw = text.encode("latin1")
            if len(raw) > TEXT_MAX:
                raise AR.AdjError("The value %s is too long." % text)
            body += ENTRY.pack(i, raw, len(raw))
        body += ENTRY.pack(END, b"", 0)

        out = bytearray(self.data)
        seg_va, seg_off, seg_size = self.prog.segs[0]
        at = self.cave - seg_va + seg_off
        # the rest of the last page the program's code is loaded in
        room = min([seg_off + seg_size + 0xFFF & ~0xFFF]
                   + [off for _v, off, _s in self.prog.segs[1:]])
        was = seg_off + seg_size
        if not self.table and any(self.data[was:room]) \
                or at + len(body) > room:
            raise AR.AdjError("This Funhouse 2.0 program has no room for "
                              "changed settings.")
        out[at:room] = body.ljust(room - at, b"\0")
        struct.pack_into("<I", out, self.prog.offset(self.connect),
                         _branch(self.connect, code))
        self._grow(out, at + len(body) - seg_off)
        return bytes(out)

    def _grow(self, out, size):
        """The code's segment takes the hook in."""
        phoff, = struct.unpack_from("<I", out, 0x1C)
        step, num = struct.unpack_from("<2H", out, 0x2A)
        va, off, old = self.prog.segs[0]
        for i in range(num):
            at = phoff + i * step
            if struct.unpack_from("<3I", out, at) == (1, off, va):
                struct.pack_into("<2I", out, at + 16, max(size, old),
                                 max(size, old))
                return
        raise AR.AdjError("The game program is damaged.")

    # -- what the tab shows ------------------------------------------------
    def rows(self):
        ranges = _ranges(self.prog)
        out = []
        for i, (value, name) in sorted(self.settings.items()):
            name = name.strip()
            if not name:
                continue
            got = ranges.get(i)
            if got is None and name in PRICING_NAMES:
                got = (0, 1, 1, NO_YES)
            if got is None or got[3] == PRICING or not value.isdigit():
                continue
            lo, hi, step, kind = got
            labels = CHOICES.get(kind)
            if labels and (lo, hi) != (0, len(labels) - 1):
                labels = None
            if kind in (OFF_ON, NO_YES) and (lo, hi) == (0, 1):
                labels = ["No", "Yes"]
            row = {"label": name, "group": "Adjustments",
                   "help": HELP.get(kind, ""), "_index": i}
            if AR.shape(row, (int(value), lo, hi, step), labels):
                out.append(row)
        for n in range(SCORES):
            value = self.settings.get(2 * n + 1, ("",))[0]
            if value.isdigit():
                out.append({"label": "HIGH SCORE %d" % (n + 1),
                            "group": "High scores", "help": "",
                            "kind": "number", "default": int(value), "min": 0,
                            "max": SCORE_MAX, "step": 10, "labels": None,
                            "_index": 2 * n + 1})
        return AR.unique_names(out)

    def slots(self):
        out = []
        for n in range(SCORES):
            if 2 * n not in self.settings:
                continue
            shown = self.settings[2 * n][0].strip()
            out.append({
                "label": "high_score_%d" % (n + 1),
                "display": "High score %d" % (n + 1),
                "initials": shown, "initials_max": INITIALS_MAX,
                "name": "", "name_max": 0, "adjustment": None,
                "initials_tip": "The name a fresh machine shows here. The "
                                "game comes with %s. Up to %d letters."
                                % (shown or "blank", INITIALS_MAX)})
        return out

    def patched(self, values, names=None, log=None):
        """``(n, bytes)``: the program with *values* and the high-score
        *names* as its factory defaults."""
        table = dict(self.table)
        picks = AR.wanted(self.rows(), values or {}, log)
        n = 0
        for row, value in picks:
            table[row["_index"]] = str(AR.encode(row, value))
            n += 1
        for slot in self.slots():
            want = str(((names or {}).get(slot["label"]) or {})
                       .get("initials") or "")
            want = "".join(c for c in want.upper() if " " <= c <= "Z")
            want = want.strip()[:INITIALS_MAX]
            if want and want != slot["initials"]:
                i = 2 * (int(slot["label"].rsplit("_", 1)[1]) - 1)
                table[i] = want
                n += 1
                if log:
                    log("  %s: %s" % (slot["display"], want), "info")
        return (n, self._hook(table)) if n else (0, self.data)


def read(data):
    s = Fh2Settings(data)
    return s.rows(), s.slots()


def bake(data, values, names=None, log=None):
    return Fh2Settings(data).patched(values, names, log)
