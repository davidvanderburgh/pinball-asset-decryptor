#!/usr/bin/env python3
"""PAD-2506: the port lines that let a mode play ANY of a Spike 3 game's light shows by its own number, read off the
game's program (port_show_numbers.py does it for the 32-bit Spike 2 programs).

    python show_lines64.py <game program> --port ports/spike3/<title>.port      print the lines the port lacks

`site show_start` (the port has it) is show_start(n): it refuses an n at or past a count it loads, then walks the
running shows' list, ending the ones the new one beats. From its own instructions come
  value show_count           the count it compares n with
  site  show_stop_number     the game's "stop every show with this number": what it calls to end each of those
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shaker_lines as S  # noqa: E402


def slot_loads(ins):
    """[(index, slot)] each `adrp xN, page` / `ldr xN, [xN, #off]`: a load of the global-table slot at page + off."""
    page, out = {}, []
    for k, x in enumerate(ins):
        ops = [o.strip() for o in x.op_str.split(",")]
        if x.mnemonic == "adrp":
            page[ops[0]] = S._imm64(x)
            continue
        m = re.match(r"(x\d+), \[(x\d+)(?:, #(0x[0-9a-f]+|\d+))?\]$", x.op_str)
        if x.mnemonic == "ldr" and m and m.group(2) in page:
            out.append((k, page[m.group(2)] + int(m.group(3) or "0", 0)))
        if ops and ops[0] in page:
            page.pop(ops[0])
    return out


def read_starter(e, va):
    """{count_slot, head_slot, num_off} of the show starter at va, or None."""
    ins = e.disasm(va, va + 0x180)
    loads = slot_loads(ins)
    if len(loads) < 2:
        return None
    count = next((s for k, s in loads if any(x.mnemonic == "cmp" and "uxth" in x.op_str for x in ins[k + 1:k + 4])), None)
    # the list head: a slot loaded, read once more, and tested for an empty list
    head = next((s for k, s in loads if s != count and ins[k + 1].mnemonic == "ldr" and
                 ins[k + 2].mnemonic in ("cbz", "cbnz")), None)
    if head is None:
        head = next((s for k, s in loads if s != count and any(
            x.mnemonic in ("cbz", "cbnz") for x in ins[k + 1:k + 5])), None)
    # each record's number: the ldrh whose value picks a table row (add ..., lsl #4)
    off = None
    for k, x in enumerate(ins[:-3]):
        m = re.match(r"(w\d+), \[x\d+, #(0x[0-9a-f]+)\]$", x.op_str)
        if x.mnemonic == "ldrh" and m and any(y.mnemonic == "add" and y.op_str.endswith("x%s, lsl #4" % m.group(1)[1:])
                                              for y in ins[k + 1:k + 4]):
            off = int(m.group(2), 16)
            break
    if None in (count, head, off):
        return None
    return {"count_slot": count, "head_slot": head, "num_off": off}


def find_stopper(e, starter, r):
    """Every routine the starter calls with a running show's own number (the shows a new one ends) that compares each
    record's number with it: the game's "stop every show with this number"."""
    num, found = ", #0x%x]" % r["num_off"], []
    ins = e.disasm(starter, starter + 0x200)
    for a, b, c in zip(ins, ins[1:], ins[2:]):
        if not (a.mnemonic == "ldrh" and a.op_str.startswith("w0, [") and a.op_str.endswith(num) and
                b.mnemonic == "bl" and c.op_str.startswith("w0, #0,")):
            continue
        f = S._tgt64(b)
        body = e.disasm(f, f + 0xa0)
        if f not in found and any(x.mnemonic == "ldrh" and x.op_str.endswith(num) and y.mnemonic == "cmp"
                                  for x, y in zip(body, body[1:])):
            found.append(f)
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("elf")
    ap.add_argument("--port", required=True)
    a = ap.parse_args(argv)
    with open(a.port, encoding="utf-8") as f:
        port = f.read()
    e = S.Elf64(a.elf)
    m = re.search(r"^site show_start\s+(0x\w+) (0x\w+)", port, re.M)
    va = int(m.group(1), 16)
    if e.word(va) != int(m.group(2), 16):
        raise SystemExit("%s: not the program %s was made from" % (a.elf, a.port))
    r = read_starter(e, va)
    if not r:
        raise SystemExit("%s: the show starter at 0x%x is not the known shape" % (a.elf, va))
    ptr = e.ptr.get(r["count_slot"], 0)
    count = e.word(ptr)
    stops = find_stopper(e, va, r)
    if len(stops) != 1 or not 2 <= count <= 4096:
        raise SystemExit("%s: count %s, stoppers %s" % (a.elf, count, [hex(s) for s in stops]))
    print("\n".join(S.missing_from([
        "# ---- PAD-2506: any of the game's light shows by its own number, read by show_lines64.py ----------",
        S.site_line(e, "show_stop_number", stops[0]), "value show_count           %d" % count], port)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
