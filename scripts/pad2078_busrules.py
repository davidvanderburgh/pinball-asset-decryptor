"""PAD-2078 round 23: what the flippers' board was told in a proof run (result.json "rules"): one line for each rule set or
dropped on a flipper coil, so a rule left behind shows. Usage: pad2078_busrules.py <run folder> [coils, 0,5,6]"""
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
        out.append((int(ms), b[3], None if b[1] == 0x03 else b[26] if len(b) > 26 else -1))
    return out


def left_on(line, quiet=2000):
    """``[(ms, how long, coils)]``: the times one flipper kept its rule for over *quiet* ms while another had none: a
    rule the board was never told to drop. In a round every flipper has one, outside it none has."""
    out, state = [], {}
    for k, (ms, coil, inp) in enumerate(line):
        state[coil] = inp
        lasts = line[k + 1][0] - ms if k + 1 < len(line) else None
        on = sorted(c for c, v in state.items() if v is not None)
        if on and len(on) < len(state) and (lasts is None or lasts > quiet):
            out.append((ms, lasts, on))
    return out


if __name__ == "__main__":
    got = json.load(open(sys.argv[1] + "/result.json", encoding="utf-8"))
    coils = tuple(int(x) for x in sys.argv[2].split(",")) if len(sys.argv) > 2 else (0, 5, 6)
    for ms, coil, inp in timeline(got["rules"], coils):
        print("%8d  coil %d  %s" % (ms, coil, "dropped" if inp is None else "input 0x%02x" % inp))
    print("left on by itself:", left_on(timeline(got["rules"], coils)) or "never")
