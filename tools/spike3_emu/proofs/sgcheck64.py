#!/usr/bin/env python3
"""sgcheck64.py OUT TAG - the verdict of one sgrun.sh run (PAD-1673): the screen game state on Spike 3.

From the runtime's log (mode_<tag>.log), the driver's marks (driver.out) and the bridge's log (bridge_<tag>.log: the
node boards' flipper rules as the game arms, clears and fires them, and the ball model's lines):
  - the screen game began with the buttons hidden, the flippers off and the ball held (its bits), and was left;
  - SG TEST's input block saw every press of the sequence exactly once (14 left, 14 right, 7 Start: a hidden press
    must not come back as a second edge; 6 Action where the title has one) and the alternations;
  - the hider took the buttons (buttons.cfg's ids) and gave the flippers back;
  - the flipper rules were cleared at sg.on, none FIRED until sg.off, they were armed again, and fired after;
  - the ball stayed in the shooter lane (nothing launched it before the rig's plunge);
  - the next ball is player 1's: the seven hidden Starts added no one. The control run (sgrun.sh CONTROL=1: no Start
    in it, the right flipper pressed instead, one Start after sg.off) has player 2's next: a Start the game hears adds one.
Prints one line per check and VERDICT PASS / FAIL.
"""
import os
import re
import sys


def read(p):
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def hms(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def main():
    out, tag = sys.argv[1], sys.argv[2]
    log = read(os.path.join(out, "mode_%s.log" % tag))
    drv = read(os.path.join(out, "driver.out"))
    br = read(os.path.join(out, "bridge_%s.log" % tag))
    checks = []

    def check(name, ok, detail=""):
        checks.append(bool(ok))
        print("%s %s%s" % ("ok  " if ok else "FAIL", name, (": " + detail) if detail else ""))

    on = re.search(r"screen game: [^\n]*?\(bits 0x([0-9a-f]+)\)", log)
    bits = int(on.group(1), 16) if on else 0
    check("screen game began", bool(on), "bits 0x%02x" % bits)
    check("the buttons hidden, the flippers off, the ball held", (bits & 0x07) == 0x07, "bits 0x%02x" % bits)
    left = re.search(r"screen game: \S.* left it after (\d+) ms \(([^)]*)\)", log)
    check("screen game left", bool(left), "after %s ms (%s)" % left.groups() if left else "")

    ids = dict(re.findall(r"^input (\w+) (\d+)", read(os.path.join(out, "buttons.cfg")), re.M))
    rows = re.findall(r"\bin \d+ ([LRAS]) p(\d+) r(\d+) .* sg(\d)", log)
    control = "control start" in drv              # CONTROL=1: the seven Starts were right flipper presses
    for b, want in ((("L", 14), ("R", 21), ("S", 0)) if control else (("L", 14), ("R", 14), ("S", 7))) \
            + ((("A", 6),) if "action" in ids else ()):
        p = sum(int(x[1]) for x in rows if x[0] == b and x[3] == "1")
        r = sum(int(x[2]) for x in rows if x[0] == b and x[3] == "1")
        rw = want + (1 if b == "R" and "right flipper held" in drv else 0)   # PRE=hold: its release is the game's
        check("%s presses in it, once each" % b, p == want and r == rw, "%d presses, %d releases of %d" % (p, r, want))
    alts = [int(a) for a in re.findall(r"\bin \d+ [LR] .* alt (\d+)\+\d+ aps\d+ sg1", log)]
    check("alternations", bool(alts) and max(alts) - min(alts) >= 24, "%d" % (max(alts) - min(alts) if alts else 0))
    hidden = set(re.findall(r"switch (\d+): (?:the game does not see it|held when it came to be wanted)", log))
    back = set(re.findall(r"switch (\d+): the game sees it again", log))
    mine = {ids[k] for k in ("left", "right", "start", "action") if k in ids}
    if control:
        mine.discard(ids.get("start"))   # never pressed in it: nothing to take
    check("the hider took the buttons", mine <= hidden, "took %s of %s" % (sorted(hidden, key=int), sorted(mine, key=int)))
    check("the flippers given back", {ids.get("left"), ids.get("right")} <= back, "gave back %s" % sorted(back, key=int))

    marks = {m: hms(t) for m, t in re.findall(r"\[sgrun\] ([a-z. ]+?) at (\d+:\d+:\d+\.\d+)", drv)}
    t_on, t_off, t_plunge = marks.get("sg.on"), marks.get("sg.off"), marks.get("plunge")
    rules = [(hms(t), c, what) for t, c, what in
             re.findall(r"^(\d+:\d+:\d+\.\d+) # \[rule\] node \d+ coil (\d+):? (rule cleared|armed|FIRED)", br, re.M)]
    # the flippers: the rules armed with a hold (`hold 30/255`) - not a slingshot's or a kicker's
    flips = set(re.findall(r"# \[rule\] node \d+ coil (\d+) armed: pulse [^\n]*, hold ", br))
    rules = [r for r in rules if r[1] in flips]
    if t_on and t_off:
        cleared = {c for t, c, w in rules if w == "rule cleared" and t_on <= t < t_on + 3}
        fired_in = [(t, c) for t, c, w in rules if w == "FIRED" and t_on < t < t_off]
        armed = {c for t, c, w in rules if w == "armed" and t_off <= t < t_off + 3}
        fired_after = {c for t, c, w in rules if w == "FIRED" and t > t_off}
        check("the flipper rules cleared at sg.on", len(cleared) >= 2, "coils %s" % sorted(cleared))
        check("no flipper fired in it", not fired_in, "%d fired" % len(fired_in))
        check("the rules armed again at sg.off", cleared <= armed, "coils %s" % sorted(armed))
        # the left and right flippers the run presses after (a third, an upper flipper on its own button, is not)
        check("the flippers fire after", len(fired_after & cleared) >= 2, "coils %s" % sorted(fired_after))
    else:
        check("the driver's marks", False, "no sg.on / sg.off mark")
    launched = [l for l in br.splitlines() if "[ball] plunged" in l or "launched by the game" in l]
    first = hms(launched[0].split()[0] + ".0") if launched else None
    if re.search(r"a ball waits there: 1", log):
        check("the ball stayed in the shooter lane until the rig's plunge",
              bool(launched) and t_plunge is not None and first >= int(t_plunge), launched[0][:90] if launched else "")
    else:
        print("     (no ball waited in the shooter lane as it began: the game had launched it)")
    balls = re.findall(r"SG BALL START player (\d+)", log)
    want = "2" if control else "1"
    check("the next ball is player %s's (%s)" % (want, "the control: a Start the game hears adds a player" if control
                                                else "the seven hidden Starts added no one"),
          len(balls) >= 2 and balls[1] == want, "ball starts: players %s" % ", ".join(balls))
    for line in drv.splitlines():
        if "[sgrun]" in line and ": " in line:
            print("     " + line)
    ok = all(checks)
    print("VERDICT %s (%d of %d)" % ("PASS" if ok else "FAIL", sum(checks), len(checks)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
