"""PAD-2078 proof aid: the coil rules the board holds (padled v7), one line per coil with a rule on the coil
boards, so a run can see which flipper's rule a freeze clears. Run from tools/spike2_emu: pad2078_rules.py <padled>."""
import os
import sys

sys.path.insert(0, os.getcwd())
import coilmap  # noqa: E402

data = open(sys.argv[1], "rb").read()
out = []
for node in range(16):
    for idx in range(16):
        r = coilmap.rule(data, node, idx)
        if r and (r.get("power") or r.get("input") is not None):
            out.append("%d.%d:%s/%s" % (node, idx, r.get("power"), r.get("input")))
print("rules " + " ".join(out))
