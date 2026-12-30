"""PAD-2739: what the conditions should say with some targets held down, against what the mode logged.

    plan(banks, ids)  -> [(what is held, [switch ids], {bank: targets down})]
    wrong(banks, down, log) -> "" or what does not match
As a program (the Spike 2 job): `plan <banks.txt> <mode.log>` prints `ids|bank:targets` a step; `check <banks.txt>
<bank:targets> <log text file>` prints what is wrong."""
import re
import sys


def read_banks(path):
    with open(path) as f:
        return [(ln.split(" ", 1)[0], ln.rstrip("\n").split(" ", 1)[1].split(",")) for ln in f if ln.strip()]


def switches(log):
    """{(bank, target): (id, the game's own name for the switch)} from the runtime's lines."""
    return {(b, int(n)): (int(i), nm) for b, n, i, nm in
            re.findall(r"drop targets: (\S+) target (\d+) is switch (\d+) \((.*?)\)\s*$", log, re.M)}


def plan(banks):
    out = [("", ())]
    for b, names in banks:
        out += [(b, (k,)) for k in range(1, len(names) + 1)]
        if len(names) > 1:
            out.append((b, tuple(range(1, len(names) + 1))))
    return out + [("*", ()), ("", ())]


def expect(banks, bank, held):
    want, every = set(), []
    for b, names in banks:
        down = [bank == "*" or (b == bank and k + 1 in held) for k in range(len(names))]
        every += down
        if len(names) > 1:
            want.add("%s:0 %s" % (b, "down" if all(down) else "some" if any(down) else "up"))
        want |= {"%s:%d %s" % (b, k + 1, "down" if d else "up") for k, d in enumerate(down)}
    if len(banks) > 1:
        want.add("*:0 %s" % ("down" if all(every) else "some" if any(every) else "up"))
    return want


def wrong(banks, bank, held, log):
    got = set(re.findall(r"DS (\S+:\d \w+)", log))
    want = expect(banks, bank, held)
    if "DS end" not in log:
        return "the mode did not run"
    return "" if got == want else "missing %s, extra %s" % (sorted(want - got), sorted(got - want))


if __name__ == "__main__":
    B = read_banks(sys.argv[2])
    if sys.argv[1] == "plan":
        with open(sys.argv[3], errors="replace") as f:
            ids = switches(f.read())
        for b, t in plan(B):
            keys = [(x, k + 1) for x, n in B for k in range(len(n)) if b == "*" or (x == b and k + 1 in t)]
            print("%s|%s:%s" % (" ".join(str(ids[k][0]) for k in keys), b, ",".join(map(str, t))))
    else:
        b, t = sys.argv[3].split(":")
        with open(sys.argv[4], errors="replace") as f:
            print(wrong(B, b, [int(x) for x in t.split(",") if x], f.read()))
