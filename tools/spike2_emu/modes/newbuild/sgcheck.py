#!/usr/bin/env python3
"""sgcheck.py <job out> [--scoop] - the verdict of sgjob.sh (PAD-1656): reads mode.log, rules.txt and gzwatch.log.

Prints one PASS / FAIL line per check and a summary last; exits 1 on any FAIL. The numbers expected are
sgdrive.py's sequence (its docstring)."""
import os
import re
import sys

IN = re.compile(r"in (\d+) ([LRAS]) p(\d+) r(\d+) d(\d+) hs(\d+) was(\d+) lh(\d+) ps(\d+) n(\d+) alt (\d+)\+(\d+) aps(\d+) sg(\d)")
ALT = re.compile(r"alt (\d+) (\d+)\+(\d+) aps(\d+)")


def main(out, scoop=False, noaction=False):
    log = open(os.path.join(out, "mode.log"), encoding="utf-8", errors="replace").read().splitlines()
    rules = dict(ln.split(" ", 1) for ln in open(os.path.join(out, "rules.txt")).read().splitlines() if " " in ln)
    gz_path = os.path.join(out, "gzwatch.log")
    gz = open(gz_path, encoding="utf-8", errors="replace").read().splitlines() if os.path.exists(gz_path) else []
    res = []

    def check(ok, what):
        res.append(("PASS " if ok else "FAIL ") + what)

    text = "\n".join(log)
    m = re.search(r"input: left flipper (\d+), right flipper (\d+), Action (\d+), Start (\d+) \(0 = none\) - ([^;]*)", text)
    need = (0, 1, 3) if noaction else (0, 1, 2, 3)        # no Action button: the three it has
    check(bool(m) and all(m.group(k + 1) != "0" for k in need) and "input lines" in m.group(5),
          "the runtime read the buttons from buttons.cfg's input lines: %s" % (m.group(0) if m else "no input line"))

    def kicks(t0, t1):
        """the plain kicks (no hold: a launch, a ball search's pulses) of coils the game was not already pulsing
        in the 30 s before t0 (Beatles' and D&D's trough retries every 5.8 s, a toy held 10 s are its own)"""
        coil = re.compile(r"\[coildrive\] (\d+) ms (node \d+ coil \d+): pulse \d+/255 for \d+ ms, hold (\d+)/255")
        got = [(int(x.group(1)), x.group(2), int(x.group(3))) for x in (coil.search(ln) for ln in gz) if x]
        idle = {c for t, c, _h in got if t0 - 30000 <= t < t0}
        return [(t, c) for t, c, h in got if t0 + 300 <= t <= t1 - 300 and not h and c not in idle]
    ids = dict(zip("LRAS", m.groups()[:4])) if m else {}

    # 1. the sequence, between the trigger's SG ON and SG OFF
    try:
        a = next(i for i, ln in enumerate(log) if "SG ON (trigger)" in ln)
        b = next(i for i, ln in enumerate(log) if "SG OFF (trigger)" in ln and i > a)
    except StopIteration:
        check(False, "no SG ON / SG OFF by trigger")
        return report(res)
    on = re.search(r"bits 0x([0-9a-f]+)", log[a])
    bits = int(on.group(1), 16) if on else 0
    check(bits & 0x13 == 0x13, "screen game on with buttons hidden, flippers off, clocks paused: bits 0x%02x" % bits)
    check(bool(bits & 0x04), "the ball held (it waits in the shooter lane, or a scoop holds): bits 0x%02x" % bits)
    seg = log[a:b + 1]
    rows = [IN.search(ln) for ln in seg]
    rows = [r for r in rows if r]
    by = {k: [r for r in rows if r.group(2) == k] for k in "LRAS"}
    n = {k: max([int(r.group(10)) for r in by[k]] or [0]) for k in "LRAS"}
    act = "S" if noaction else "A"              # no Action button: Start took its part (1 + 26 presses)
    want = {"L": 14, "R": 13, "A": 0, "S": 27} if noaction else {"L": 14, "R": 13, "A": 26, "S": 1}
    check(n == want, "presses counted %s: %s" % (want, n))
    pr = {k: (sum(int(r.group(3)) for r in by[k]), sum(int(r.group(4)) for r in by[k])) for k in "LRAS"}
    check(all(p == r for p, r in pr.values()), "every press has its release: %s" % pr)
    rel_a = [int(r.group(8)) for r in by[act] if int(r.group(4))][(1 if noaction else 0):]
    rel_l = [int(r.group(8)) for r in by["L"] if int(r.group(4))]
    check(len(rel_a) == 26 and 1400 <= rel_a[1] <= 1600 and 120 <= rel_a[0] <= 200,
          "Action's tap held ~150 ms and its hold ~1500 ms: %s" % rel_a[:2])
    was_a = [int(r.group(7)) for r in by[act] if int(r.group(4))][(1 if noaction else 0):]
    check(len(was_a) > 1 and 80 <= was_a[1] <= 100, "the hold counted ~90 steps down: %s" % was_a[:2])
    check(len(rel_l) > 1 and 600 <= rel_l[1] <= 800, "the left flipper's hold ~700 ms: %s" % rel_l[:2])
    ps = max([int(r.group(9)) for r in by[act]] or [0])
    check(7 <= ps <= 9, "the mash read 8 a second at its height: %d" % ps)
    alts = [(int(r.group(11)), int(r.group(13))) for r in rows] + \
        [(int(x.group(2)), int(x.group(4))) for x in (ALT.search(ln) for ln in seg) if x]
    total = max([t for t, _ in alts] or [0])
    aps = max([s for _, s in alts] or [0])
    check(total == 26, "alternations 26 (L-R, R-L at the hold, then 24): %d" % total)
    check(7 <= aps <= 9, "alternations at 8 a second at their height: %d" % aps)
    check(all(r.group(14) == "1" for r in rows), "every input line read screen game on")
    hid = [i for k, i in ids.items() if ("switch %s: the game does not see it" % i) in "\n".join(seg)]
    check(set(ids[k] for k in "AS" if ids.get(k, "0") != "0") <= set(hid) and ids.get("S", "0") != "0",
          "Action and Start hidden from the game: switches %s" % hid)
    lv = re.search(r"left it after \d+ ms \(the mode left it\).*a ball waits in the shooter lane: (\d)", "\n".join(log[a:b + 3]))
    check(bool(lv) and lv.group(1) == "1", "the runtime reads the ball still waiting in the shooter lane as it leaves")
    lane = re.search(r"screen game: the shooter lane is switch (\d+)", text)
    wl_path = os.path.join(out, "watch.log")
    wl = open(wl_path, encoding="utf-8", errors="replace").read() if os.path.exists(wl_path) else ""
    edges = [(int(t), s) for t, s in re.findall(r"\[sw\] (\d+) ms .*?([+-])%s[a-z]\b" % (lane.group(1) if lane else "x"), wl)]
    t0, t1 = int(log[a].split()[0]), int(log[b].split()[0])
    before = [s for t, s in edges if t < t0]
    during = [s for t, s in edges if t0 <= t <= t1]
    check(bool(lane) and before[-1:] == ["+"] and not during,
          "26 Action presses launched no ball: the lane switch %s closed before it and through it (the rig's log)"
          % (lane.group(1) if lane else "?"))
    def coils(k):
        return {c: (int(pw), int(i)) for c, pw, i in re.findall(r"8\.(\d+)=(\d+)/(\d+)", rules.get(k, ""))}
    before = coils("before")
    flips = {c for c, (_p, i) in before.items() if i in (24, 25, 26, 27)}     # the flipper buttons' board inputs
    gone = {k: {c for c in before if before[c][0] and coils(k).get(c, (0, 0))[0] == 0}   # a rule already at 0
            for k in ("on", "still")}                                        # (Guardians 8.6) is no flipper
    check(bool(flips) and gone["on"] == flips and gone["still"] == flips,
          "the flipper rules (8.%s) cleared in it and 20 s on, the rest untouched: %s | %s"
          % (",".join(sorted(flips)), rules.get("on"), rules.get("still")))
    check(all(coils(k) == before for k in ("off", "cycled", "ended")),
          "the flipper rules back as before after it, the cycles and the outside end: %s" % rules.get("before"))

    # 2. twenty in and out
    ons = [ln for ln in log if "SG ON (cycle)" in ln]
    offs = [ln for ln in log if "SG OFF (cycle)" in ln]
    check(len(ons) == 20 and len(offs) == 20 and all("bits 0x00" not in x for x in ons + offs)
          and "SG CYCLES DONE 20" in text, "twenty enters and leaves, each with its bits: %d on, %d off" % (len(ons), len(offs)))
    paused = [ln for ln in log if "CLOCK WATCH paused 1" in ln]
    unpaused = [ln for ln in log if "CLOCK WATCH paused 0" in ln]
    check(len(paused) >= 22 and len(unpaused) >= 23, "the layer beside it paused and went on each time: %d / %d"
          % (len(paused), len(unpaused)))

    # 3. ended from outside
    check(bool(re.search(r"screen game: SG TEST left it after \d+ ms \(the mode ended\)", text))
          and "SG TEST ENDED: screen game on 0" in text, "pm_end gave the screen game back by itself")

    # 3b. a menu's hold (pm_button_hide) on Action and Start, no screen game
    try:
        c = next(i for i, ln in enumerate(log) if "BH ON" in ln)
        d = next(i for i, ln in enumerate(log) if "BH OFF" in ln and i > c)
        n_hid = int(re.search(r"BH ON (\d+)", log[c]).group(1))
        u0, u1 = int(log[c].split()[0]), int(log[d].split()[0])
        moved = [s for t, s in edges if u0 <= t <= u1]
        before_bh = [s for t, s in edges if t < u0]
        pul = ["%d ms %s" % k for k in kicks(u0, u1)]
        check(n_hid >= (1 if noaction else 2) and before_bh[-1:] == ["+"] and not moved and not pul,
              "a menu's hold on Action and Start (%d switches): two Action presses launched no ball, no coil pulsed%s"
              % (n_hid, (": " + pul[0][:80]) if pul else ""))
    except (StopIteration, AttributeError):
        check(False, "no BH ON / BH OFF")

    # 4. the game plays on
    if scoop:
        held = "scoop: a ball settled - held while the game on the screen lasts" in text
        let = re.search(r"scoop: let go after (\d+) ms \(the game on the screen is over\)", text)
        check(held and let and int(let.group(1)) >= 12000,
              "the scoop held a ball past its own 10 s and let go as the screen game ended: %s" % (let.group(0) if let else "-"))
    starts = re.findall(r"SG BALL START player (\d+)", text)
    check(bool(starts) and starts[-1] == "1" and "2" not in starts,
          "the next ball is player 1's (Start in the screen game added no player): %s" % starts)
    # the game's clock and the runtime's start within ~0.1 s of each other: a pulse inside the screen game's window
    # (its ends 0.3 s in) is the game's own - a launch, a ball search, a kick
    t_on, t_off = (int(log[i].split()[0]) for i in (a, b))
    pulses = ["%d ms %s" % k for k in kicks(t_on, t_off)]
    check(not pulses, "no coil kicked in the %d s it lasted (no launch, no ball search): %s"
          % ((t_off - t_on) // 1000, pulses[0] if pulses else "none"))
    search = [ln for ln in gz if "search" in ln.lower()]
    res.append("INFO ball search lines in the game's log: %d%s" % (len(search), (": " + search[0][:160]) if search else ""))
    res.append("INFO " + rules.get("launch", "launch ?") + " coil drives after the Action press that followed")
    return report(res)


def report(res):
    for ln in res:
        print(ln)
    bad = [ln for ln in res if ln.startswith("FAIL")]
    print("%d of %d checks pass" % (sum(ln.startswith("PASS") for ln in res), sum(not ln.startswith("INFO") for ln in res)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], "--scoop" in sys.argv[2:], "--noaction" in sys.argv[2:]))
