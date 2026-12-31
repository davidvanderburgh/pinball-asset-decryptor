"""PAD-2789: the steps of the drop target hit proof: `python proof_pad2789_plan.py <banks.txt> <mode.log>` prints one a line,
`what it is|switch ids down|switch ids up|the DH lines it should log, sorted`. The switch ids are in the runtime's own lines."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from proof_pad2739_check import read_banks, switches  # noqa: E402


def plan(banks, ids):
    every = [(b, k + 1) for b, names in banks for k in range(len(names))]
    first = every[0]
    steps = [("first target of %s, not running" % first[0], [first], [], ["any", "idle", "runs"])]
    steps += [("%s target %d" % t, [t], [], ["any", t[0]]) for t in every[1:]]
    steps += [("all still down", [], [], []), ("all reset", [], every, []),
              ("%s target %d again" % first, [first], [], ["any", first[0]]), ("it goes back up", [], [first], [])]
    other = next((t for t in every if t[0] != first[0]), every[-1])
    if other != first:
        steps.append(("two at once", [first, other], [], ["any", "any", first[0], other[0]]))
        steps.append(("both reset", [], [first, other], []))
    return [(n, [ids[t][0] for t in d], [ids[t][0] for t in u], sorted(w)) for n, d, u, w in steps]


if __name__ == "__main__":
    with open(sys.argv[2], errors="replace") as f:
        IDS = switches(f.read())
    for n, d, u, w in plan(read_banks(sys.argv[1]), IDS):
        print("%s|%s|%s|%s" % (n, " ".join(map(str, d)), " ".join(map(str, u)), " ".join(w)))
