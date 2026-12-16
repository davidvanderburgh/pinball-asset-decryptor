"""Make the two rig programs: stock pools and edited pools, both with the same quicker-Discover defaults."""
import sys, hashlib
sys.path.insert(0, r"C:\Users\david\Documents\development\pad-triage\work\tickets\PAD-2177")
from pinball_decryptor.plugins.stern import pokemon_dex as P
from pinball_decryptor.plugins.stern.adjustments import AdjustmentTable
raw = open(r"C:/tmp/PAD-2177/progs/pokemon_le-0.88.game", "rb").read()
d = P.Dex(raw)
pools = d.parse_pools(open(r"C:/tmp/PAD-2177/edit.csv", encoding="utf-8").read())
print("pools:", pools)
edited = d.patched(pools)
assert len(edited) == len(raw)
print("pool bytes changed:", sum(a != b for a, b in zip(raw, edited)))
ov = {"AD_RULE_AREA_DISCOVER_NUM_SWITCHES_TO_QUALIFY": int(sys.argv[1]) if len(sys.argv) > 1 else 3,
      "AD_FREE_PLAY": 1, "AD_RULE_AREA_DISCOVER_TIMER": 10}
rng = {"AD_RULE_AREA_DISCOVER_NUM_SWITCHES_TO_QUALIFY": (1, 300)}
for name, src in (("stock", raw), ("edited", edited)):
    out = AdjustmentTable(src, wide_ok=True).patched_bytes(ov, rng)
    open("game_%s" % name, "wb").write(out)
    print(name, len(out), hashlib.sha1(out).hexdigest(), "diff vs stock:", sum(a != b for a, b in zip(raw, out)))
