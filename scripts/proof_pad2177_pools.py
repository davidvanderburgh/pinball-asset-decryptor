"""PAD-2177 proof: run Pokemon's own Discover pick (the game program's weighted roll) under
unicorn, once for every roll it can make, on the stock program and on one with edited pools,
and print each biome's odds. Usage: python scripts/proof_pad2177_pools.py PROGRAM.elf [pools.csv]

Pools bigger than the game's own block are put where the card's runtime puts them: a block of
their own (here at BLOCK), with the base and the immediates repointed (Dex.relocated). Each
biome's odds are then checked against the file's weights, roll for roll.
"""
import struct
import sys
from collections import Counter

sys.path.insert(0, ".")
import capstone                                                             # noqa: E402
from unicorn import Uc, UcError, UC_ARCH_ARM64, UC_MODE_ARM, UC_HOOK_CODE  # noqa: E402
from unicorn.arm64_const import (UC_ARM64_REG_SP, UC_ARM64_REG_LR,          # noqa: E402
                                 UC_ARM64_REG_PC, UC_ARM64_REG_X0, UC_ARM64_REG_X1)
from pinball_decryptor.plugins.stern import pokemon_dex as P               # noqa: E402
from pinball_decryptor.plugins.stern.stock_scan64 import Program64          # noqa: E402


def picker(d):
    """The pick: the one pool function with offsets and counts but no list size."""
    p = d._p
    fs = {}
    for kind, _k, va in d.sites:
        fs.setdefault(p.func_start(va), set()).add(kind)
    pick = [f for f, k in fs.items() if k == {"off", "count"}]
    assert len(pick) == 1, fs
    return pick[0]


BLOCK = 0x40000000


def odds(raw, biome, f, exclude=0, block=b""):
    """``Counter{dex: rolls that pick it}`` from the game's pick (at *f*) for *biome*."""
    p = Program64(raw)
    cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    o = p.va2off(f)
    bls = [int(i.op_str[1:], 16) for i in cs.disasm(raw[o:o + (p.next_start(f) - f)], f)
           if i.mnemonic == "bl"]
    player_fn, rand_fn = bls[0], [t for t in bls if t != bls[0]][0]
    mu = Uc(UC_ARCH_ARM64, UC_MODE_ARM)
    for off, va, fsz, msz, _f in p.loads:
        lo, hi = va & ~0xfff, (va + msz + 0xfff) & ~0xfff
        try:
            mu.mem_map(lo, hi - lo)
        except UcError:
            pass
        mu.mem_write(va, raw[off:off + fsz])
    for at, to in p.ptrs.items():
        try:
            mu.mem_write(at, struct.pack("<Q", to))
        except UcError:
            pass
    if block:
        mu.mem_map(BLOCK, (len(block) + 0xfff) & ~0xfff)
        mu.mem_write(BLOCK, block)
    mu.mem_map(0x7F000000 - 0x100000, 0x200000)
    obj = 0x7F000000 - 0x80000
    mu.mem_write(obj + 0x74, struct.pack("<I", biome))      # player 1's biome
    ret = 0x5F000000
    mu.mem_map(ret, 0x1000)
    state = {"r": 0, "total": None}

    def call(uc, addr, _s, _u):
        if addr == player_fn:
            uc.reg_write(UC_ARM64_REG_X0, 1)
        else:
            state["total"] = uc.reg_read(UC_ARM64_REG_X1) & 0xFFFFFFFF
            uc.reg_write(UC_ARM64_REG_X0, state["r"])
        uc.reg_write(UC_ARM64_REG_PC, uc.reg_read(UC_ARM64_REG_LR))

    mu.hook_add(UC_HOOK_CODE, call, begin=player_fn, end=player_fn)
    mu.hook_add(UC_HOOK_CODE, call, begin=rand_fn, end=rand_fn)

    def run(r):
        state["r"] = r
        mu.reg_write(UC_ARM64_REG_SP, 0x7F000000)
        mu.reg_write(UC_ARM64_REG_LR, ret)
        mu.reg_write(UC_ARM64_REG_X0, obj)
        mu.reg_write(UC_ARM64_REG_X1, exclude)
        mu.emu_start(f, ret, count=200000)
        return mu.reg_read(UC_ARM64_REG_X0) & 0xFFFFFFFF

    run(0)
    total = state["total"]
    return Counter(run(r) for r in range(total)), total


def show(raw, label, d, exclude=0, block=b"", want=None):
    """Each biome's odds in *raw*, named from the stock program's :class:`Dex` *d*. *want*:
    ``{biome: [(dex, weight)]}`` the odds must be exactly (when nothing is excluded)."""
    print("==", label)
    f = picker(d)
    bad = 0
    for b in P.ORDER:
        c, total = odds(raw, b, f, exclude, block)
        if want is not None:
            w = Counter()
            for x, n in want[b]:
                if n and x != exclude:
                    w[x] += n
            ok = c == w
            bad += not ok
            print("  %-8s %d rows, %s" % (P.BIOMES[b], len(want[b]),
                                          "odds exactly the weights" if ok else "ODDS DIFFER"))
        top = ", ".join("%s %d/%d" % (d.name(x), n, total) for x, n in c.most_common(6))
        print("  %-8s %3d species can be met, %s%s" % (P.BIOMES[b], len(c), top,
                                                     ", ..." if len(c) > 6 else ""))
    return bad


if __name__ == "__main__":
    raw = open(sys.argv[1], "rb").read()
    d = P.Dex(raw)
    show(raw, "stock program", d)
    if len(sys.argv) > 2:
        pools = d.parse_pools(open(sys.argv[2], encoding="utf-8").read())
        block = b""
        if P.fits(pools):
            new = d.patched(pools)
        else:
            new, block = d.relocated(pools, BLOCK)
            print("relocated: %d rows in a block of their own at 0x%x (the game's own has room "
                  "for %d)" % (len(block) // 8, BLOCK, P.TOTAL_ROWS))
        print("patched: %d bytes changed, size %s" % (
            sum(1 for a, b in zip(raw, new) if a != b), "kept" if len(new) == len(raw) else "CHANGED"))
        bad = show(new, "edited pools (%s)" % sys.argv[2], d, block=block, want=pools)
        show(new, "edited pools, just met Pikachu (it is skipped)", d, exclude=25, block=block)
        print("RESULT:", "all odds match" if not bad else "%d biome(s) differ" % bad)
        sys.exit(1 if bad else 0)
