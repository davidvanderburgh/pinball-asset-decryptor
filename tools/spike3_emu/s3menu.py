#!/usr/bin/env python3
"""Find the start menu's port lines in a Spike 3 game program (PAD-2371).

    python -I s3menu.py <game program> [...]          print the lines
    python -I s3menu.py <game program> --port <file>  write them into that port

The game's start menu keeps its countdown in an object on its own stack. One function opens it and another starts it
again when a flipper is pressed; both do `movz x, #9` / `str x, [obj, #0xb0]`, 0x670 bytes apart in every build so far.
From those two the rest follows: who calls the first is the menu, who calls the second is its loop, and the loop's head
is the one point where this turn's buttons are read and the cursor has not moved yet.

  start_menu_open          the menu function's `sub sp, sp, #N`: the seconds are put before it opens
  start_menu_count(_press) the two `movz x, #9`
  start_menu_secs_at       where the seconds are, from that function's sp
  challenge_menu_frame     the loop's head (and comp_menu_frame, the same point)
  .._buttons_reg           the register with the buttons (bit 2 left, bit 1 right, as Spike 2)

It only reads the program; the words it prints are the two the runtime checks before it hooks anything.
"""
import argparse
import re
import struct
import sys

COUNT_AT = 0xB0          # the seconds in the countdown object
APART = 0x670            # the opening's put to the press's
REACH = 8 << 20          # callers further off than this are data that reads as a `bl`


class Program:
    """The executable parts of an arm64 ELF, by address."""

    def __init__(self, data):
        if data[:5] != b"\x7fELF\x02":
            raise ValueError("not a 64-bit program")
        off, = struct.unpack_from("<Q", data, 32)
        n, = struct.unpack_from("<H", data, 56)
        self.parts = []
        for i in range(n):
            kind, flags, at, va, _pa, size = struct.unpack_from("<IIQQQQ", data, off + 56 * i)
            if kind == 1 and flags & 1:
                self.parts.append((va, data[at:at + size]))

    def word(self, va):
        for base, part in self.parts:
            if base <= va and va + 4 <= base + len(part):
                return struct.unpack_from("<I", part, va - base)[0]
        return 0

    def callers(self, lo, hi):
        """{target: [address of each `bl`]} for the targets in lo..hi, near callers only."""
        out = {}
        for base, part in self.parts:
            for m in re.finditer(rb"(?s)(?=...[\x94-\x97])", part):
                if (m.start() + base) & 3:
                    continue
                va = base + m.start()
                to = branch_target(va, struct.unpack_from("<I", part, m.start())[0])
                if lo <= to <= hi and abs(va - to) < REACH:
                    out.setdefault(to, []).append(va)
        return out


def _signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def branch_target(va, w):
    """Where a direct branch at `va` goes, or None."""
    if w & 0x7C000000 == 0x14000000:                                   # b, bl
        return va + 4 * _signed(w & 0x3FFFFFF, 26)
    if w & 0xFF000010 == 0x54000000 or w & 0x7E000000 == 0x34000000:    # b.cond, cbz/cbnz
        return va + 4 * _signed(w >> 5 & 0x7FFFF, 19)
    if w & 0x7E000000 == 0x36000000:                                   # tbz/tbnz
        return va + 4 * _signed(w >> 5 & 0x3FFF, 14)
    return None


def _puts(prog):
    """The addresses of `movz x, #9` whose register goes to [obj, #0xb0] within five words."""
    out = []
    for base, part in prog.parts:
        for m in re.finditer(rb"(?s)(?=[\x20-\x3f]\x01\x80[\x52\xd2])", part):
            va = base + m.start()
            if va & 3:
                continue
            reg = prog.word(va) & 31
            for k in range(1, 6):
                w = prog.word(va + 4 * k)
                if (w & 0xBFC00000 == 0xB9000000 and w & 31 == reg and w >> 5 & 31 != 31
                        and (w >> 10 & 0xFFF) * (8 if w >> 30 == 3 else 4) == COUNT_AT):
                    out.append(va)
                    break
    return out


def _is_test(w, bit, nonzero):
    """The register of `tbz/tbnz w, #bit`, or None."""
    return w & 31 if w & 0xFFF80000 == (0x37000000 if nonzero else 0x36000000) | bit << 19 else None


def _loop(prog, call):
    """(head, buttons register) of the menu's loop, from a call its press handling makes; None when it is not one."""
    span = range(call - 0x200, call + 0x900, 4)
    for done in span:
        reg = _is_test(prog.word(done), 7, True)
        if reg is None:
            continue
        tests = [va for va in range(done, done + 0x800, 4)
                 if _is_test(prog.word(va), 1, False) == reg or _is_test(prog.word(va), 2, False) == reg]
        if not tests:
            continue
        for head in range(tests[0], tests[0] - 0x200, -4):
            w = prog.word(head)
            if w & 0xFFC003FF == 0xF94003E0 and prog.word(head + 4) >> 26 == 0x25:       # ldr x0, [sp, #n]; bl
                if any(branch_target(va, prog.word(va)) == head for va in range(head - 0x400, head + 0x1000, 4)
                       if prog.word(va) >> 26 != 0x25):
                    return head, reg
    return None


def find(prog):
    """{name: value} of the lines, or None when this program's menu is not of this shape."""
    puts = _puts(prog)
    pair = next(((a, a + APART) for a in puts if a + APART in puts), None)
    if not pair:
        return None
    opens, presses = (prog.callers(at - 0x200, at) for at in pair)
    for target in sorted(opens, reverse=True):
        for call in opens[target]:
            obj = sub = None
            for va in range(call - 4, call - 0x200, -4):
                w = prog.word(va)
                if obj is None and w & 0xFFC003FF == 0x910003E0:         # add x0, sp, #n
                    obj = w >> 10 & 0xFFF
                elif obj is None and w & 0xFFC003E0 == 0x910003E0 and any(
                        prog.word(x) == 0xAA0003E0 | (w & 31) << 16 for x in range(va, call + 1, 4)):
                    obj = w >> 10 & 0xFFF                                # add xN, sp, #n .. mov x0, xN
                elif w & 0xFFC003FF == 0xD10003FF:                       # sub sp, sp, #n
                    sub = va
                    break
            if obj is None or sub is None:
                continue
            out = {"open": sub, "count": pair[0], "count_press": pair[1], "secs_at": obj + COUNT_AT, "head": None}
            for callers in presses.values():
                for at in callers:
                    loop = _loop(prog, at)
                    if loop:
                        out["head"], out["buttons"] = loop
                        return out
            return out
    return None


def lines(prog, got):
    """The countdown's port lines."""
    def site(name, va):
        return f"site  {name:<24} 0x{va:08x} 0x{prog.word(va):08x} 0x{prog.word(va + 4):08x}"
    return [site("start_menu_open", got["open"]), site("start_menu_count", got["count"]),
            site("start_menu_count_press", got["count_press"]), f"value {'start_menu_secs_at':<24} {got['secs_at']}"]


def port_text(text, prog, got):
    """The port with the lines in it: the countdown's own, and its menu frame lines moved to the loop's head."""
    text = re.sub(r"(?m)^(?:# The start menu's countdown \(PAD-2371.*|site +start_menu_\w+ .*|value +start_menu_\w+ .*)\n", "",
                  text)
    out = []
    for line in text.splitlines():
        m = re.match(r"(site|value)\s+((?:challenge|comp)_menu_frame)(\S*)\s", line)
        if m and got["head"]:
            kind, name, rest = m.groups()
            if kind == "site" and not rest:
                va = got["head"]
                line = f"site {name} 0x{va:08x} 0x{prog.word(va):08x} 0x{prog.word(va + 4):08x}"
            elif rest in ("_moved", "_buttons_reg"):
                if any(x.startswith(f"value {name}_buttons_reg ") for x in out):
                    continue
                line = f"value {name}_buttons_reg {got['buttons']}   # the loop's head: the cursor has not moved yet"
        out.append(line)
    return "\n".join(out).rstrip("\n") + ("\n\n# The start menu's countdown (PAD-2371, tools/spike3_emu/s3menu.py)\n"
                                          + "\n".join(lines(prog, got)) + "\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("program", nargs="+")
    ap.add_argument("--port", help="write the lines into this port (one program)")
    args = ap.parse_args(argv)
    bad = 0
    for path in args.program:
        with open(path, "rb") as f:
            prog = Program(f.read())
        got = find(prog)
        print(f"== {path}")
        if not got:
            print("   no start menu of this shape")
            bad = 1
            continue
        print("\n".join(lines(prog, got)))
        if got["head"]:
            print(f"loop head 0x{got['head']:08x}, buttons in w{got['buttons']}")
        if args.port:
            with open(args.port, encoding="utf-8", newline="") as f:
                old = f.read()
            with open(args.port, "w", encoding="utf-8", newline="") as f:
                f.write(port_text(old, prog, got))
    return bad


if __name__ == "__main__":
    sys.exit(main())
