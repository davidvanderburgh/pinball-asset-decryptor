"""PAD-2717 emulator proof: how far behind is the rival's score on each machine?

    python3 scripts/proof_pad2717_lag.py sample <out.csv> <seconds>      (root, beside the running games)
    python3 scripts/proof_pad2717_lag.py report <out.csv> [<from> <to>]  (seconds into the sampling)

Both games run on this computer, so one clock times both: each game's own duel state is read from its memory fifty times
a second (the runtime's `duel`, by the symbol in mode.so), and a score one machine has is looked for in what the other
one draws as its rival's."""
import csv
import os
import struct
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SDK = os.path.join(HERE, "..", "tools", "spike2_emu", "modes", "sdk")
#: the head of the runtime's `duel`, compiled for the machine only to ask where each field is
ASK = """
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
int socket(int, int, int);
int setsockopt(int, int, int, const void *, unsigned);
#include "duel.h"
struct duel_head { int quiet, armed, only, on, asked, calls; unsigned row; char family[DU_NAME], name[DU_NAME];
                   unsigned long began, invite_ms, bad_net; struct duel_net net; };
__attribute__((section("fields"))) const unsigned at[] = { offsetof(struct duel_head, name), offsetof(struct duel_head, net.state),
    offsetof(struct duel_head, net.score), offsetof(struct duel_head, net.rival.id),
    offsetof(struct duel_head, net.rival.score) };
"""


def games():
    """{name: (memory, {field: address})} of the games with a duel in them."""
    import offsets_pad2717 as O
    out = {}
    for pid in sorted(filter(str.isdigit, os.listdir("/proc")), key=int):        # the game before its helpers
        try:
            with open("/proc/%s/maps" % pid) as f:
                maps = [line for line in f if line.rstrip().endswith("mode.so")]
            if not maps:
                continue
            base = int(maps[0].split("-")[0], 16) + O.DUEL
            mem = open("/proc/%s/mem" % pid, "rb", 0)
            mem.seek(base + O.NAME)
            name = mem.read(16).split(b"\0")[0].decode("ascii", "replace")
        except OSError:
            continue
        if name:
            out.setdefault(name, (mem, base))
    return out


def sample(path, seconds):
    import offsets_pad2717 as O
    found = games()
    print("games:", sorted(found))
    names = sorted(found)
    t0 = time.time()
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t"] + [n + k for n in names for k in (":state", ":score", ":rival", ":quiet")])
        while time.time() - t0 < seconds:
            row = ["%.3f" % (time.time() - t0)]
            for n in names:
                mem, base = found[n]
                for at, fmt in ((O.STATE, "<i"), (O.SCORE, "<Q"), (O.RIVAL, "<Q"), (0, "<i")):
                    mem.seek(base + at)
                    row.append(struct.unpack(fmt, mem.read(struct.calcsize(fmt)))[0])
            w.writerow(row)
            time.sleep(0.02)


def report(path, lo=0.0, hi=1e9):
    with open(path, newline="") as f:
        rows = [r for r in csv.DictReader(f)]
    names = sorted({k.split(":")[0] for k in rows[0] if ":" in k})
    for a, b in (names, names[::-1]):
        lags, was = [], None
        for i, r in enumerate(rows):
            t, score = float(r["t"]), int(r[a + ":score"])
            if was is not None and score > was and lo <= t <= hi and r[a + ":state"] == r[b + ":state"] == "2":
                got = next((float(q["t"]) for q in rows[i:] if int(q[b + ":rival"]) >= score), None)
                lags.append((got - t) if got is not None else None)
            was = score
        seen = sorted(x for x in lags if x is not None)
        print("%s's score on %s: %d changes, %d never seen there%s" % (a, b, len(lags), len(lags) - len(seen),
              "; seconds behind: median %.2f, 95%% %.2f, worst %.2f" % (seen[len(seen) // 2], seen[int(len(seen) * .95)],
                                                                      seen[-1]) if seen else ""))


def offsets(folder):
    """Writes offsets_pad2717.py into *folder* (needs arm-linux-gnueabihf-gcc)."""
    c = os.path.join(folder, "ask.c")
    with open(c, "w") as f:
        f.write(ASK)
    subprocess.run(["arm-linux-gnueabihf-gcc", "-w", "-c", "-fno-common", "-I", SDK, c, "-o", c + ".o"], check=True)
    subprocess.run(["arm-linux-gnueabihf-objcopy", "-O", "binary", "-j", "fields", c + ".o", c + ".bin"], check=True)
    with open(c + ".bin", "rb") as f:
        name, state, score, _rid, rival = struct.unpack("<5I", f.read(20))
    nm = subprocess.run(["arm-linux-gnueabihf-nm", os.path.join(SDK, "prebuilt", "mode.so")], capture_output=True, text=True)
    duel = next(int(x.split()[0], 16) for x in nm.stdout.splitlines() if x.split()[-1] == "duel")
    with open(os.path.join(folder, "offsets_pad2717.py"), "w") as f:
        f.write("DUEL, NAME, STATE, SCORE, RIVAL = %r\n" % ((duel, name, state, score, rival),))


if __name__ == "__main__":
    sys.path.insert(0, os.environ.get("OFFSETS", "/tmp/PAD-2717"))
    what, args = sys.argv[1], sys.argv[2:]
    if what == "offsets":
        offsets(args[0])
    elif what == "sample":
        sample(args[0], float(args[1]))
    else:
        report(args[0], *map(float, args[1:]))
