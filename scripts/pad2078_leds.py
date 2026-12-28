"""PAD-2078 round 20 proof aid: the RGB inserts lit now (padled), one "NAME #rrggbb" a line, from the title's own light
table. Run from tools/spike2_emu, in the slot's environment: pad2078_leds.py <padled> [samples] [GI]: GI = only the
lamps with GI in their name, one-colour ones too (their level)."""
import os
import re
import sys
import time

ARGS, sys.argv = sys.argv[1:], sys.argv[:1]                # playfield reads argv[1] as a title
sys.path.insert(0, os.getcwd())
import playfield as F  # noqa: E402

VAL = 20                                                     # padled.h: val[node][96] at offset 20
IDX = 96
GI = len(ARGS) > 2
if GI:                                                       # the strings are off the layout picture: every named lamp
    fixtures = [{"name": "%s @%d.%d" % (n, k[0], k[1]), "channels": {"L": k}} for k, n in F.load_led_names().items()
                if re.search(r"(^|[^A-Z])G\.?I([^A-Z]|$)", n.upper())]
else:
    fixtures = [f for f in F.group_fixtures(F.load_leds()) if len(f["channels"]) >= 3]
best = {}
for _ in range(int(ARGS[1]) if len(ARGS) > 1 else 8):   # the strongest of a blink's samples
    with open(ARGS[0], "rb") as fh:
        data = fh.read()
    for f in fixtures:
        v = []
        for c in f["channels"] if GI else ("R", "G", "B"):
            node, i = f["channels"].get(c) or f["channels"].get(c.lower()) or (None, 0)
            v.append(data[VAL + node * IDX + i] if node is not None else 0)
        if sum(v) > sum(best.get(f["name"], (-1,))):
            best[f["name"]] = tuple(v)
    time.sleep(0.12)
print("fixtures %d" % len(fixtures))
for n in sorted(best):
    print(n + (" " + "/".join(str(x) for x in best[n]) if GI else " #%02x%02x%02x" % best[n]))
