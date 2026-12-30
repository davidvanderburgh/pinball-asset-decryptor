"""PAD-2078 round 23's scenarios for proof_pad2251_rig.py --r23 <key=value,...> (that script starts the card, walks the
start menu and picks the fighters; this one sets the battle up and plays it).

tour=1        the tournament (0: the normal battle)          n=5     rounds to set (old engines: 3)
min=2         the minimum number of rounds                   play=4  the operator's row (0: not touched)
secs=30       seconds a round; long=1 makes round 1 last 150 s and drains balls after the save would have run out
mind=1        fighters with Mind Control, fired in each round's last seconds; the node bus is traced for the flipper rules
menu=1        after the game: pictures of the operator menu page the two rounds rows are on (menu1.png, menu2.png)
fill=1        his example: ramp 2, spinner 0.2, everything else 1, power bar 10: when does the ability fire
var=1         health by round 10,13,10,11,15,5               film=1  slow motion of the VS screen and the victory
"""
import os
import re
import time

R = dict(tour=1, n=3, min=0, play=0, secs=30, long=0, mind=0, fill=0, var=0, film=0, wins="12112", menu=0)
SIDES = (("Maser target", "Powerline left", "Left ramp", "Top spinner"),
         ("Shield target left", "Shield target center", "Godzilla target"))
SWITCH = {"Maser target": r"MASER", "Powerline left": r"POWER ?LINE.*(LEFT|LT|\bL\b)|LEFT POWER ?LINE",
          "Left ramp": r"(LEFT|L\.?) RAMP (EXIT|MADE)|RAMP EXIT LEFT|LEFT RAMP", "Top spinner": r"TOP SPINNER",
          "Shield target left": r"SHIELD.*LEFT|LEFT SHIELD", "Shield target center": r"SHIELD.*(CENTER|CTR|MID)",
          "Godzilla target": r"GODZILLA T"}


def args(text):
    R.update((k, v if k == "wins" else int(v)) for k, v in (x.split("=") for x in text.split(",") if x))


def setup(SB, d, names):
    """The battle's settings for this run: the engine before round 23 has none of the new keys."""
    new = "n_rounds" in SB.NUMBERS
    sides = SIDES
    if not all(x in names for s in SIDES for x in s):        # another title: its first shots, turn about
        play = [x for x in names if not re.search(r"button|flipper|skill|slingshot|return|start", x, re.I)]
        sides = (play[0:8:2], play[1:8:2])
    d.update(tournament=bool(R["tour"]), helper_on=True, helper=["SHOOT FOR BLUE SHOTS", "SHOOT FOR GRAY SHOTS"],
             win_wait=1)
    for side, shots in zip(d["sides"], sides):
        side["shots"] = list(shots)
    d["combo"].update(on=True, seconds=6)
    d["fighters"][1][0].update(name="MECHAGODZILLA", color="#3a3a3a")
    d["fighters"][0][0].update(name="KIRYU SAGA", color="#7a0f0f")
    for side in d["fighters"]:
        for f in side:
            if R["mind"]:
                f["ability"] = {"name": "MIND CONTROL", "kind": "mind", "value": 15}
            elif R["fill"]:
                f["ability"] = {"name": "RAMPAGE", "kind": "lightall", "value": 5}
    for i, r in enumerate(d["rounds"]):
        r.update(seconds=150 if R["long"] and i == 0 else R["secs"], balls=1, add_balls=0, lit="all", bonus=0, bonus3=0,
                 bonus4=0, swap=["Building", "Right ramp"] if "Building" in names and i == 0 else [], swap_every=15)
    if new:
        d.update({"n_rounds": R["n"], "min_rounds": R["min"] or R["n"], "health": 100, "damage": 1})
        d["power_fill"] = 1 if R["mind"] else 10 if R["fill"] else 1000
        if R["fill"]:
            d.update(harm_var=True, shot_harm={"Top spinner": 0.2, "Left ramp": 2.0})
        if R["var"]:
            d["health_var"] = True
            d["round_health"] = [10, 13, 10, 11, 15, 5] + list(d["round_health"][6:])
        d["tour_set"] = {}                                   # the tournament on the same numbers
    else:
        d.update(health=1000, damage=1, power=100 if R["mind"] else 1)
    return sides


def rules(rig):
    """The flipper rule frames of the run (cmd 0x41: 7th byte on = coil, input): [(ms, node, bytes)]."""
    out = []
    for ln in rig("rules").splitlines():
        m = re.search(r"\[nbts\] t=(\d+) node=(\d+) cmd=41 len=(\d+) (\S.*)", ln)
        if m:
            out.append((int(m.group(1)), int(m.group(2)), m.group(4)))
    return out


def play(rig, find, wait, shot, film, result, swl, L, S, say, sides, speed):
    checks = result["checks"] = []
    sw = {}
    for ln in swl.splitlines():
        f = ln.split(None, 4)
        for name, pat in SWITCH.items():
            if len(f) >= 5 and name not in sw and f[0].isdigit() and re.search(pat, f[4], re.I):
                sw[name] = f[4].strip() if f[0] == "0" else int(f[0])
    for side in sides:                                       # another title: the switch of the shot's own name
        for name in side:
            for ln in swl.splitlines():
                f = ln.split(None, 4)
                if len(f) >= 5 and name not in sw and f[4].strip().lower().startswith(name.lower()):
                    sw[name] = f[4].strip() if f[0] == "0" else int(f[0])
    result["switches"] = {k: str(v) for k, v in sw.items()}
    say("switches", sw)
    mine = [[sw[x] for x in side if x in sw] for side in sides]
    ends, played, minds, combos = r"battle: the end|battle: the ball drained|battle: over", 0, [], []
    for rnd in range(1, 10):
        ln, m = find(r"battle: round %d - (\d+) s|battle: the end|the combo battle's intro" % rnd, 200)
        if ln and "intro" in ln:                             # the combo phase comes first, 6 s a turn
            combos.append(rnd)
            shot("combos_before_round%d" % rnd)
            ln, m = find(r"battle: round %d - (\d+) s|battle: the end" % rnd, 200)
        if not ln or "the end" in ln:
            break
        played, t0 = rnd, time.time()
        secs = int(m.group(1))
        say("  round %d: %d s" % (rnd, secs))
        time.sleep(1)
        for _ in range(3):
            if "launched" in rig("plunge"):
                break
            time.sleep(1)
        want = int(R["wins"][(rnd - 1) % len(R["wins"])]) - 1
        if R["fill"] and rnd == 1:                           # 3 ramps, 10 spins, 2 others: the last one fires it
            seq = [sw["Left ramp"]] * 3 + [sw["Top spinner"]] * 10 + [sw["Maser target"]] * 2
            for i, x in enumerate(seq):
                rig("press", x, 60)
                ln, _ = find(r"power is full", 0.4)
                if ln:
                    result["fired_at"] = i + 1
                    break
                time.sleep(0.8 if i > 11 else 0.3)       # a shot with no harm of its own counts twice a second at most
            checks.append(("the ability fires on hit 15 of 15", result.get("fired_at") == 15))
            shot("fill")
        else:
            rig("press", mine[want][0], 100)
            time.sleep(0.7)
            rig("press", mine[want][-1], 100)
        shot("hud%d" % rnd)
        over = None
        while time.time() - t0 < secs + 60 and not over:
            left = secs - (time.time() - t0)
            if R["mind"] and 0 < left < 7 and len(minds) < rnd:
                rig("press", mine[want][len(minds) % len(mine[want])], 100)
                ln, _ = find(r"battle: .*(mind|flipper).*", 0.6)
                minds.append(ln or "")
                say("  mind: %s" % (ln or "(nothing)").strip()[-120:])
                shot("mind%d" % rnd)
            if R["long"] and rnd == 1 and time.time() - t0 > 125 and result.setdefault("late_drains", 0) < 3:
                result["late_drains"] += 1
                rig("drain")
                time.sleep(3)
                rig("plunge")
            ln, m = find(r"battle: (tournament round %d - .+|round %d (goes to|is a draw|over).*)|%s" % (rnd, rnd, ends), 0.5)
            over = ln or over
        say("  round %d over: %s" % (rnd, (over or "(not over)").strip()[-110:]))
        if not over or "drained" in over:
            break
        t1 = time.time()                                     # the balls come home; the button is pressed all the while
        while time.time() - t1 < 60:
            rig("press", L, 80)
            rig("drain")
            ln, m = find(r"battle: tournament round %d - |battle: the combo|%sbattle: the end"
                         % (rnd + 1, "" if R["tour"] else "battle: the ball is home|"), 0.4)
            if ln:
                break
        if ln and "intro" in ln:
            combos.append(rnd + 1)
            shot("combos_before_round%d" % (rnd + 1))
        if ln and "the end" in ln:
            result["end"] = ln
            break
        for k in range(4):
            rig("press", L, 80)
            time.sleep(0.4)
        shot("between%d" % rnd)
    result["played"] = played
    for _ in range(40):
        rig("drain")
        if find(r"battle: the balls are home", 0.4)[0]:
            break
    if R["film"]:
        rig("speed", speed)
        result["victory"] = wait(r"battle: the victory screen", 90)[0]
        film("victory", 50)
        rig("speed", 1)
    else:
        result["victory"] = wait(r"battle: the victory screen", 90)[0]
        for k in range(10):
            shot("victory%d" % k)
            time.sleep(0.4)
    result["over"] = wait(r"battle: over", 150)[0]
    time.sleep(6)
    for k in range(4):                                       # attract: the button once more
        rig("press", L, 80)
        time.sleep(0.4)
    shot("after")
    if R["menu"]:                                            # the real operator menu: the battle's rounds page
        import proof_pad1668_rig as P
        time.sleep(20)
        for row in (2, 1):
            steps = ["25", "w2", "25", "w2"] + ["26"] * 4 + ["25", "w1.5"] + ["26"] * 2 + ["25", "w1.5"]
            steps += ["26"] * 7 + ["25", "w2", "26", "25", "w2"] + ["26"] * row + ["w1"]
            say("  menu row %d: %s" % (row, 
                rig("menu", P.win_to_wsl(os.path.join(rig.out, "menu%d.png" % row)), " ".join(steps), timeout=240,
                    tries=1).strip()[-200:]))
    n = R["play"] or R["n"]
    checks.append(("all %d rounds played" % n, played == n))
    if n > 1:                                                # DoomWalrus666: always right before the last round
        checks.append(("the combos came once, right before round %d" % n, combos == [n]))
    checks.append(("the game is over", bool(result["over"])))
    if R["mind"]:
        checks.append(("Mind Control came in each round", len([x for x in minds if x]) == played))
        fr = rules(rig)
        result["rules"] = ["%d n%d %s" % x for x in fr]
        import pad2078_busrules
        stuck = pad2078_busrules.left_on(pad2078_busrules.timeline(result["rules"]))
        say("  a flipper left on by itself: %s" % (stuck or "never"))
        checks.append(("no flipper rule is left behind", bool(fr) and not stuck))
        say("  %d flipper rule frames" % len(fr))
    for c in checks:
        say("  %-36s %s" % (c[0], "ok" if c[1] else "FAILED"))
    return 0 if all(c[1] for c in checks) else 1
