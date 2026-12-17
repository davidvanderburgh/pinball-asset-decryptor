"""PAD-2177: tally the rig's logged Discover picks and check each one against the program's own pool block.
Usage: python check.py PROGRAM picks.log [picks.log ...]
Each PICK line has biome, skip (species just met), total, roll and the species the game's pick returned. The pool
each biome reads (offset into the block at 0x2652d80, entry count) is taken from the pick's own instructions in
PROGRAM, so the edited and the stock program are checked the same way."""
import struct, sys, re
from collections import Counter, defaultdict
import capstone
sys.path.insert(0, r"C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2177")
from pinball_decryptor.plugins.stern import pokemon_dex as P
from pinball_decryptor.plugins.stern.stock_scan64 import Program64

raw = open(sys.argv[1], "rb").read()
p = Program64(raw)
cs = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
ins = {}
o = p.va2off(0x592240)
for i in cs.disasm(raw[o:o + 0x180], 0x592240):
    ins[i.address] = i.op_str
imm = lambda a: int(ins[a].split("#")[-1], 16)
BLOCK = 0x2652d80
off = {2: 0, 0: imm(0x592284), 1: imm(0x5923b0), 3: imm(0x592380)}
cnt = {0: imm(0x5922ac), 2: imm(0x5922b0), 1: imm(0x5923a0), 3: imm(0x5923a0)}
bo = p.va2off(BLOCK)
pool = {b: [struct.unpack_from("<II", raw, bo + off[b] + 8 * i) for i in range(cnt[b])] for b in off}
names = P.Dex(open(r"C:/tmp/PAD-2177/progs/pokemon_le-0.88.game", "rb").read())
import os
if os.environ.get("POOLS"):   # round 2: pools past the game's block, moved by the runtime - check against the file
    pp = names.parse_pools(open(os.environ["POOLS"], encoding="utf-8").read())
    n13 = max(len(pp[1]), len(pp[3]))
    pool = {b: list(pp[b]) + [(pp[b][0][0], 0)] * ((n13 if b in (1, 3) else len(pp[b])) - len(pp[b])) for b in pp}

tally = defaultdict(Counter)
bad = 0
nor = [0]
n = 0
for path in sys.argv[2:]:
    for line in open(path, encoding="utf-8"):
        m = re.match(r"PICK \S+ biome=(\d+) player=\d+ skip=(\d+) total=(\d+) roll=(\d+|None) caller=\S+ -> (\d+)", line)
        if not m:
            continue
        g = m.groups()
        noroll = g[3] == "None"
        b, skip, total, roll, got = (int(x) if x != "None" else -1 for x in g)
        if b > 3:
            b = 2          # an unset biome (-1) reads Forest's pool (the csel's else)
        ents = [(d, w) for d, w in pool[b] if d != skip]
        want_total = sum(w for _d, w in ents)
        cum, want = 0, 0
        for d, w in ents:
            cum += w
            if roll < cum:
                want = d
                break
        ok = want_total == total and (want == got if not noroll else got in [d for d, w in ents if w])
        nor[0] += noroll
        bad += not ok
        n += 1
        tally[b][got] += 1
        if not ok:
            print("MISMATCH", line.strip(), "expected total %d -> %d" % (want_total, want))
print("%d picks checked against the program's pools (%d without a logged roll: total + species only), %d mismatches" % (n, nor[0], bad))
for b in P.ORDER:
    live = [(d, w) for d, w in pool[b] if w]
    tw = sum(w for _d, w in live)
    print("%-8s pool %d species with weight (sum %d); met %d times:" % (P.BIOMES[b], len(live), tw, sum(tally[b].values())))
    for d, c in tally[b].most_common():
        w = sum(x for e, x in pool[b] if e == d)
        print("    %-12s dex %3d  met %3d   weight %3d (%.0f%%)" % (names.name(d), d, c, w, 100.0 * w / tw if tw else 0))
