#!/usr/bin/env python3
"""vmcheck.py <job out> <runs.json> - PAD-1672's verdict on vmjob.sh's run of Night Harbour on one build.

PASS/FAIL lines, then a summary line; exit 0 when every check passed. The plays are read from mode.log in order (each
from its `begins` line, named by the job's steps.txt): win, loss (replays: the END must be the native engine's, every
chosen step held and shot), door (ended by Service Select), live (ended by a tilt), slam (ended by the game's end). A play that needs the screen
game must have had the buttons hidden, the flippers off and the ball kept (bits 0x07); the flipper rules after the
play on must be the rules before; no fault line in the game's log.
"""
import json
import os
import re
import sys

SLUG = "night_harbour"
NEED_BITS = 0x07          # PM_SG_BUTTONS | PM_SG_FLIPPERS | PM_SG_BALL
FAULT = re.compile(r"SIGSEGV|segfault|Segmentation|Tech Alert|TECH ALERT|core dumped|terminate called", re.I)


def main():
    out, runs_path = sys.argv[1], sys.argv[2]
    noaction = "--noaction" in sys.argv[3:]
    runs = json.load(open(runs_path))
    res = []

    def check(ok, what):
        res.append(("PASS" if ok else "FAIL", what))

    try:
        lines = open(os.path.join(out, "mode.log"), errors="replace").read().splitlines()
    except OSError:
        print("FAIL no mode.log")
        return 1
    ready = [x for x in lines if ("vm %s: ready" % SLUG) in x]
    check(bool(ready), "ready: " + (ready[0].split("vm %s: " % SLUG)[1][:120] if ready else
                                    "; ".join(x.split("] ", 1)[-1] for x in lines if "vm %s" % SLUG in x)[:200]))
    if noaction:
        check(any("no Action button: Start plays its part" in x for x in lines),
              "no Action button: Start plays Action's part")
    plays, cur = [], None
    for x in lines:
        if ("vm %s: begins" % SLUG) in x:
            cur = {"begins": x, "lines": []}
            plays.append(cur)
        elif cur is not None:
            cur["lines"].append(x)
    # the plays in the job's own order (steps.txt: "<s> <name> begins: ..."), every one of the five expected
    names = []
    try:
        for x in open(os.path.join(out, "steps.txt"), errors="replace"):
            f = x.split()
            if len(f) > 2 and f[2] == "begins:" and f[1] not in names:
                names.append(f[1])
    except OSError:
        pass
    rules = {}
    try:
        for x in open(os.path.join(out, "rules.txt")):
            k, _, v = x.strip().partition(" ")
            rules[k] = v
    except OSError:
        pass
    cab = dict(kv.split("=") for kv in rules.get("cabinet", "tilt=1 slam=1").split() if "=" in kv)
    has_tilt, has_slam = cab.get("tilt", "1") == "1", cab.get("slam", "1") == "1"
    names += [n for n in ("win", "loss", "door", "live", "slam") if n not in names and (has_slam or n != "slam")]
    info = {"plays": len(plays)}
    for i, name in enumerate(names):
        if i >= len(plays):
            check(False, "%s: never began" % name)
            continue
        p = plays[i]
        m = re.search(r"screen game bits 0x([0-9a-f]+)", p["begins"])
        bits = int(m.group(1), 16) if m else 0
        info.setdefault("bits", bits)
        check(bits & NEED_BITS == NEED_BITS, "%s: screen game bits 0x%x (buttons, flippers, ball: 0x07)" % (name, bits))
        check("0 missing from the set" in p["begins"] or "every one in the set" in p["begins"],
              "%s: its pictures all in the set" % name)
        ended = next((x for x in p["lines"] if ("vm %s: ended" % SLUG) in x), "")
        why = ended.split("vm %s: ended" % SLUG)[-1].strip(" -")[:140]
        if name in ("win", "loss"):
            end = next((x for x in p["lines"] if "END steps=" in x), "")
            me = re.search(r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+)", end)
            want = runs[name]["end"]
            got = me and {"steps": me.group(1), "hash": me.group(2), "outcome": me.group(3), "score": me.group(4)}
            check(got == want, "%s: END %s (native %s)" % (name, got, want))
            held = [int(v) for v in re.findall(r"held at step (\d+)", "\n".join(p["lines"]))]
            want_h = runs[name]["steps_chosen"]
            shots = [s for s in want_h if os.path.isfile(os.path.join(out, "rig_%s_%05d.png" % (name, s)))]
            check(held == want_h and shots == want_h, "%s: held at %s, shot %d of %d" % (name, held, len(shots), len(want_h)))
            left = next((x for x in p["lines"] if "screen game:" in x and "left it" in x), "")
            check("a ball waits in the shooter lane: 1" in left or (bits & 0x04 and "scoop" in left),
                  "%s: the ball still waiting as the game got it back (%s)" % (name, left.split("(")[-1][:60]))
            info[name] = got
        check(bool(ended) and ("given back" in ended or "back" in ended),
              "%s: ended, everything given back (%s)" % (name, why))
        # who ended it: Service Select the door play, the slam the game; the tilt the live play (the game reads it as
        # the ball's end, or the game's on its last ball), never the mode itself (won or lost)
        if name == "live" and has_tilt:
            check(bool(why) and not why.startswith(("won", "lost")), "live: ended from outside by the tilt (%s)" % why[:40])
        by = {"door": ("the service menu was opened",), "slam": ("the game is over",)}.get(name)
        if by:
            check(any(w in why for w in by), "%s: ended from outside by %s" % (name, " or ".join(by)))
        info[name + "_why"] = why
    # the flipper rules (padled) in a game after the two plays ended and after the play on: the same, and the rules
    # before the first play when they were read in a game (a Start the game took late leaves them empty: no flippers)
    def rl(k):
        v = rules.get(k, "")
        return v[len("rules"):].strip() if v.startswith("rules") else v.strip()
    before, mid, after = rl("before"), rl("after_replays"), rl("after_playon")
    # (the read before the first play is kept for the eye only: a game starting still sets its rules then). The
    # flipper rules are those the read in the service menu (after_ends: the flippers dead) shows off or changed; a rule
    # the game itself sets and drops in play (TMNT's 8.7) is not one of them
    def kv(t):
        return dict(x.split("=", 1) for x in t.split() if "=" in x)
    m, a, dead = kv(mid), kv(after), kv(rl("after_ends"))
    flips = sorted(k for k in m if dead.get(k) != m[k]) or sorted(m)
    check(bool(m) and all(a.get(k) == m[k] for k in flips),
          "flipper rules back after the plays and the play on (%s)" % " ".join("%s=%s" % (k, a.get(k, "-")) for k in flips))
    # the pinball game went on through the play on: the slam's play began at the first Start mode now, with no new
    # game asked for (coin and Start). The runtime reads a tilted ball as out of a game until the next ball is served
    # (pm_in_game: the game busy), so the live play's end says "the game is over" on some titles while the game goes on
    try:
        steps = open(os.path.join(out, "steps.txt"), errors="replace").read()
    except OSError:
        steps = ""
    on = " slam begins:" in steps and " slam try " not in steps
    if not has_slam:       # no slam play: the door play's game and the play on's coil drives say it (below)
        on = " door begins:" in steps
    check(on, "the game went on through the play on (the slam's play began with no new game)")
    pc = int((rules.get("playon_coils") or "0").split()[0] or 0)
    check(pc > 0, "the game played on: %d coil drives in its minute" % pc)
    faults = []
    for f in ("gzwatch.log", "mode.log"):
        try:
            faults += [x for x in open(os.path.join(out, f), errors="replace") if FAULT.search(x)]
        except OSError:
            pass
    check(not faults, "no fault line in the game's log%s" % (": " + faults[0].strip()[:120] if faults else ""))
    for r in res:
        print("%s %s" % r)
    nf = sum(1 for r in res if r[0] == "FAIL")
    json.dump(info, open(os.path.join(out, "vmcheck.json"), "w"), indent=1)
    print("%d of %d checks passed; bits 0x%x" % (len(res) - nf, len(res), info.get("bits", 0)))
    return 1 if nf else 0


if __name__ == "__main__":
    sys.exit(main())
