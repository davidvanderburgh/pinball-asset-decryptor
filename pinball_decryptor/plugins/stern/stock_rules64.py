"""PAD-2153: the hooks a Spike 3 (AArch64) game's own modes need for counts-as rows and rules
rewritten in C, read off the game program.

Spike 2's are read by game_mode_blocks / portshots off a 32-bit ARM program; a Spike 3 program is
a 64-bit PIE with the same C++ mode framework on most titles (``cmode`` / ``cmode_manager``:
Fallout, Transformers), so the same wrap in pad_mode_runtime.c works once the port names:

- ``rule <id> <vptr> @<object> <label>``: each mode's vtable word (vtable + 16) and its object.
  A Spike 3 mode is a static object (the constructor runs from the program's static init), so
  the port names it outright and the runtime needs no manager's get; both are link-time
  addresses, moved by the game's load address at run time.
- ``value stock_slot_shot`` / ``stock_slot_active`` / ``stock_field`` / ``stock_slot_lit``: the
  base class's shot entry calls the ACTIVE slot and then tail-calls the HANDLER slot with
  (this, x1 shot, w2 factor) - the handler is the slot the runtime wraps, as on Spike 2 - and
  the per-player lit mask is the u64 at object + field + 8 * player.
- ``gshot <mask> [@<light>] <name>``: the game's own shot bits, one per ``cshot`` object of the
  program's shot table, named after the insert of the shot's first lamp (the port's ``lamp`` lines
  carry the game's lamp number as ``# lamp N``); ``@<light>`` is that insert's first light id, so
  the runtime lights the right insert for a counts-as row. These are NOT the port's ``switch`` /
  ``shot`` bits (a Spike 3 port numbers its switches itself), so they have a line of their own:
  stock_remap names a row's shots by them and writes stock.cfg's rows as their masks.

The ``crule`` titles (Pokemon, Star Wars 2025) dispatch differently (the manager walks each
rule's lit bits into its v[8], not a shot into a handler); ``read`` says so and writes nothing.
Plain-C titles (AC/DC, Star Wars ELG, The Walking Dead) have no C++ rules at all.
"""

import os
import re
import struct

from . import stock_scan as S

BEGIN = "# ---- PAD-2153: the game's own modes for counts-as rows and rules in C (stock_rules64) ----"
END = "# ---- PAD-2153 end ----"


class NotApplicable(Exception):
    """This program's modes cannot take another shot (the reason is the message)."""


# ---- the game's shot table ------------------------------------------------------------------------
_HEAP, _STACK, _RET = 0x7000000000, 0x7100000000, 0x7200000000


def game_shots(prog, raw, model):
    """``[(mask, lamp)]`` of the program's ``cshot`` objects (mask u64 at +8, first lamp u16 at
    +0x10), read by running the code that builds them (unicorn: the constructors and their
    callers, every other call returning a fresh heap block), one-bit masks only, by mask."""
    from unicorn import Uc, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE, UcError
    from unicorn.arm64_const import UC_ARM64_REG_PC, UC_ARM64_REG_X0, UC_ARM64_REG_SP, UC_ARM64_REG_LR
    if "cshot" not in model or not model["cshot"].get("vtable"):
        return []
    vps = {model[c]["vtable"] + 16 for c in model
           if model[c].get("vtable") and (c == "cshot" or S.derives(model, c, "cshot"))}
    prog.ptrs                                         # the relocations, built
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for off, va, fsz, msz, _f in prog.loads:
        lo, hi = va & ~0xFFF, (va + msz + 0xFFF) & ~0xFFF
        buf = bytearray(hi - lo)
        buf[va - lo: va - lo + fsz] = raw[off: off + fsz]
        sel = (prog.rel_at >= va) & (prog.rel_at < va + msz)
        for a, t in zip(prog.rel_at[sel] - lo, prog.rel_to[sel]):
            buf[int(a): int(a) + 8] = struct.pack("<q", int(t))
        mu.mem_map(lo, hi - lo)
        mu.mem_write(lo, bytes(buf))
    mu.mem_map(_HEAP, 0x1000000)
    mu.mem_map(_STACK, 0x100000)
    mu.mem_map(_RET, 0x1000)
    st = {"heap": _HEAP + 0x1000, "n": 0, "lim": 0, "w": {}, "keep": set()}

    def on_code(uc, addr, size, _):
        st["n"] += 1
        if addr == _RET or st["n"] > st["lim"]:
            uc.emu_stop()
            return
        ins = struct.unpack("<I", bytes(uc.mem_read(addr, 4)))[0]
        if (ins & 0xFC000000) == 0x94000000:          # bl: a constructor runs, anything else returns heap
            o = ins & 0x3FFFFFF
            o = o - (1 << 26) if o & (1 << 25) else o
            if addr + 4 * o in st["keep"]:
                return
        elif (ins & 0xFFFFFC1F) != 0xD63F0000:        # blr
            return
        uc.reg_write(UC_ARM64_REG_X0, st["heap"])
        st["heap"] += 0x400
        uc.reg_write(UC_ARM64_REG_PC, addr + 4)

    def on_write(uc, acc, addr, size, value, _):
        if size == 8 and (value & 0xFFFFFFFFFFFFFFFF) in vps:
            st["w"][addr] = value

    mu.hook_add(UC_HOOK_CODE, on_code)
    mu.hook_add(UC_HOOK_MEM_WRITE, on_write)
    sites = [t[0] for v in vps for t in prog.address_sites(v)]
    fns = sorted({prog.func_start(s) for s in sites if prog.func_start(s)})
    st["keep"] = set(fns)
    for f in fns:
        for g in [f] + list(prog.caller_functions(f))[:400]:
            st["n"], st["lim"] = 0, 400000
            mu.reg_write(UC_ARM64_REG_SP, _STACK + 0xF0000)
            mu.reg_write(UC_ARM64_REG_LR, _RET)
            for r in range(8):
                mu.reg_write(UC_ARM64_REG_X0 + r, 0)
            try:
                mu.emu_start(g, _RET, count=0)
            except UcError:
                pass
    out = {}
    for a in sorted(st["w"]):
        if a < 0x1000:
            continue
        try:
            mask = struct.unpack("<Q", bytes(mu.mem_read(a + 8, 8)))[0]
            lamp = struct.unpack("<H", bytes(mu.mem_read(a + 16, 2)))[0]
        except UcError:
            continue
        if mask and not mask & (mask - 1) and mask not in out:
            out[mask] = lamp
    return sorted(out.items())


# ---- the base class's slots ---------------------------------------------------------------------------
def _disasm(prog, raw, addr, n):
    import capstone
    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    off = prog.va2off(addr)
    return list(md.disasm(bytes(raw[off: off + 4 * n]), addr))


_LDR_SLOT = re.compile(r"^(x\d+), \[(x\d+), #0x([0-9a-f]+)\]$")
_ADD_IMM = re.compile(r"^(x\d+), (x\d+), #0x([0-9a-f]+)$")


def _entry(ins):
    """(active slot, handler slot) when these instructions are the shot entry: a virtual call
    whose result is tested (tbz w0, #0) and then a tail call through another slot."""
    active = None
    for k, i in enumerate(ins):
        if i.mnemonic == "ret" or (i.mnemonic == "br" and active is None):
            return None                            # the function ended before it asked a slot
        m = _LDR_SLOT.match(i.op_str) if i.mnemonic == "ldr" else None
        if not m:
            continue
        nxt = ins[k + 1] if k + 1 < len(ins) else None
        if active is None and nxt is not None and nxt.mnemonic == "blr" and nxt.op_str == m.group(1) \
                and k + 2 < len(ins) and ins[k + 2].mnemonic == "tbz" and ins[k + 2].op_str.startswith("w0, #0"):
            active = int(m.group(3), 16)
            continue
        if active is not None:
            rest = ins[k + 1: k + 4]
            if any(j.mnemonic == "br" for j in rest) and not any(j.mnemonic == "blr" for j in rest):
                return active // 8, int(m.group(3), 16) // 8
    return None


def _lit_getter(ins):
    """L when the instructions are ``add x, x0's copy, #L; bl <player>; ...; ldr x0, [x, w0, sxtw #3]; ...
    ret``: the per-player u64 at this + L + 8 * (player - 1)."""
    add = None
    for i in ins[:12]:
        if i.mnemonic == "add":
            m = _ADD_IMM.match(i.op_str)
            if m:
                add = int(m.group(3), 16)
        if i.mnemonic == "ldr" and i.op_str.startswith("x0, [") and "sxtw #3" in i.op_str and add is not None:
            return add
        if i.mnemonic in ("ret", "br", "blr", "b"):           # "b": a tail call, the next function follows
            return None
    return None


def slots(prog, raw, model, base):
    """The base class's shot entry, active and handler slots, lit field and lit slot."""
    vt, nv = model[base]["vtable"], model[base]["nvirt"]
    found = None
    getters = {}
    for k in range(nv):
        f = prog.vslot(vt, k)
        if not f:
            continue
        ins = _disasm(prog, raw, f, 40)
        e = _entry(ins)
        if e and found is None:
            found = (k,) + e
        g = _lit_getter(ins)
        if g is not None:
            getters.setdefault(g, k)
    if not found:
        raise NotApplicable("%s has no shot entry this reader knows (a virtual that asks one slot and "
                            "then passes the shot to another)" % base)
    entry, active, shot = found
    if not (0 <= shot < nv and 0 <= active < nv):
        raise NotApplicable("%s's shot entry calls slots past its vtable" % base)
    handler = _disasm(prog, raw, prog.vslot(vt, shot), 120)
    named = set()
    for i in handler:
        if i.mnemonic == "ret":
            break
        for m in re.finditer(r"#0x([0-9a-f]+)", i.op_str):
            v = int(m.group(1), 16)
            named.add(v)
            named.add(v + 8)                       # [x, #F] with x = this + 8 * player: L = F + 8
    lit = [g for g in sorted(getters) if g in named]
    if not lit:
        raise NotApplicable("%s's handler reads no per-player lit mask this reader finds" % base)
    return {"entry": entry, "active": active, "shot": shot, "field": lit[0] - 8, "lit": getters[lit[0]]}


# ---- the whole read -------------------------------------------------------------------------------------
def read(raw):
    """``{"base", "slots", "rules": [(id, vptr, obj, name)], "shots": [(mask, lamp)]}`` of a Spike 3
    program; NotApplicable with the reason when its modes cannot take another shot."""
    from . import stock_scan_cpp as C
    try:
        prog = S.program(raw)
    except S.ScanError as e:
        raise NotApplicable("not a game program this can read (%s)" % e) from None
    if not getattr(prog, "a64", False):
        raise NotApplicable("not a 64-bit program (a Spike 2 port's rules come from game_mode_blocks)")
    model = S.class_model(prog)
    try:
        fam = C.family(model)
    except Exception as e:                          # noqa: BLE001 - the scanner's own error says why
        raise NotApplicable("no C++ rule manager in this game program: its rules are plain C (%s)" % e)
    base = fam[0] if isinstance(fam, (tuple, list)) else fam
    if not base:
        raise NotApplicable("no C++ rule manager in this game program: its rules are plain C")
    if base != "cmode":
        raise NotApplicable("its modes are %s objects, whose manager hands each one its lit shots rather than "
                            "the shot made, so a shot cannot be swapped on the way in" % base)
    sl = slots(prog, raw, model, base)
    r = C.read(prog, model)
    rules = []
    for m in sorted(r.modes, key=lambda m: m.id):
        if m.id == 0 and any(k.id and S.derives(model, k.cls, m.cls) for k in r.modes):
            continue                                # number 0, "no mode": only what others are built on (Fallout's Vault)
        if m.obj and m.vtable and (m.cls == base or S.derives(model, m.cls, base)):
            rules.append((m.id, m.vtable + 16, m.obj, m.name or m.cls))
    if not rules:
        raise NotApplicable("the mode manager names no modes")
    return {"base": base, "slots": sl, "rules": rules, "shots": game_shots(prog, raw, model)}


def lamp_names(port_text):
    """``{game lamp number: (insert name, its first light id)}`` from a port's
    ``lamp <lights> <shots> <name>  # lamp N, ...`` lines."""
    out = {}
    for line in port_text.splitlines():
        if not line.startswith("lamp "):
            continue
        body, _, note = line.partition("#")
        m = re.match(r"\s*lamp (\d+)\b", note)
        w = body.split(None, 3)
        if m and len(w) == 4 and w[3].strip():
            light = re.match(r"\d+", w[1])
            out.setdefault(int(m.group(1)), (w[3].strip(), int(light.group(0)) if light else 0))
    return out


def _title(name):
    return " ".join(w.capitalize() if w.isupper() else w for w in name.split())


def port_lines(info, names):
    """The port block for ``info`` (read()), shots named by ``names`` (lamp_names())."""
    sl = info["slots"]
    out = [BEGIN,
           "# The game's %s modes, each a static object (rule <id> <vtable word> @<object> <name>); the base class's"
           % info["base"],
           "# shot entry v[%d] asks v[%d] (active) and hands (this, x1 shot, w2 factor) to v[%d], the slot wrapped; the"
           % (sl["entry"], sl["active"], sl["shot"]),
           "# per-player lit mask is the u64 at +0x%x + 8 * player (v[%d] reads it). gshot lines are the game's own shot"
           % (sl["field"], sl["lit"]),
           "# bits (its cshot table, named by the insert of the shot's first lamp), not the switch bits above.",
           "value stock_slot_shot     %d" % sl["shot"],
           "value stock_slot_active   %d" % sl["active"],
           "value stock_slot_lit      %d" % sl["lit"],
           "value stock_field         0x%x" % sl["field"],
           "value stock_shot_arg      1",
           "value stock_factor_arg    2"]
    for rid, vptr, obj, name in info["rules"]:
        out.append("rule %-3d 0x%08x @0x%08x %s" % (rid, vptr, obj, name))
    seen, named, bare = {}, [], []
    for mask, lamp in info["shots"]:
        nm, light = names.get(lamp, ("", 0)) if lamp else ("", 0)
        nm = _title(nm)
        if not nm:                                  # no insert to name it by: listed after the named ones
            bare.append("gshot 0x%-14x %-6s Shot 0x%x" % (mask, "", mask))
            continue
        base, n = nm, 1
        while nm.lower() in seen:                   # two shots of one insert: the second is "<name> 2"
            n += 1
            nm = "%s %d" % (base, n)
        seen[nm.lower()] = 1
        named.append("gshot 0x%-14x %-6s %s" % (mask, "@%d" % light if light else "", nm))
    out += named + bare
    out.append(END)
    return out


def apply(port_path, raw):
    """Write (or rewrite) the block into the port; returns the lines, or raises NotApplicable."""
    with open(port_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    info = read(raw)
    lines = port_lines(info, lamp_names(text))
    nl = "\r\n" if "\r\n" in text else "\n"
    keep = text
    if BEGIN in keep:
        a = keep.index(BEGIN)
        b = keep.index(END, a) + len(END)
        keep = keep[:a].rstrip("\r\n") + nl + keep[b:].lstrip("\r\n")
    new = keep.rstrip("\r\n") + nl + nl.join(lines) + nl
    with open(port_path, "w", encoding="utf-8", newline="") as f:
        f.write(new)
    return lines


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Write a Spike 3 port's counts-as hooks (PAD-2153)")
    ap.add_argument("port")
    ap.add_argument("program", help="the decrypted game program (ELF)")
    a = ap.parse_args(argv)
    with open(a.program, "rb") as f:
        raw = f.read()
    try:
        lines = apply(a.port, raw)
    except NotApplicable as e:
        print("%s: %s" % (os.path.basename(a.port), e))
        return 1
    print("%s: %d rules, %d game shots" % (os.path.basename(a.port), sum(1 for x in lines if x.startswith("rule ")),
                                          sum(1 for x in lines if x.startswith("gshot "))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
