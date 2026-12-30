"""PAD-2078 round 23: what the flippers' board was told in a proof run (result.json "rules"): one line for each rule set or
dropped on a flipper coil, so a rule left behind shows. Usage: pad2078_rules.py <run folder> [coils, 0,5,6]"""
import json
import sys


def timeline(rules, coils=(0, 5, 6)):
    """``[(ms, coil, input or None)]``: a rule set (its button's input) or dropped (None)."""
    out = []
    for line in rules:
        ms, _node, frame = str(line).split()[:3]
        b = bytes.fromhex(frame)
        if len(b) < 5 or b[2] != 0x41 or b[3] not in coils:
            continue
        out.append((int(ms), b[3], None if b[1] == 0x03 else b[27] if len(b) > 27 else -1))
    return out


if __name__ == "__main__":
    got = json.load(open(sys.argv[1] + "/result.json", encoding="utf-8"))
    coils = tuple(int(x) for x in sys.argv[2].split(",")) if len(sys.argv) > 2 else (0, 5, 6)
    for ms, coil, inp in timeline(got["rules"], coils):
        print("%8d  coil %d  %s" % (ms, coil, "dropped" if inp is None else "input 0x%02x" % inp))
