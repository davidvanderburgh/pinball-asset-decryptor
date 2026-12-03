"""PAD-1822 emulator proof: a video mode lit at the scoop takes the next ball there, even with an award of the game's
lit at the scoop too (PAD-1801's rig run: "the game's own scoop award (e.g. a lit battle) runs before ours; the video
mode then waits for the next scoop").

The flow is PAD-1801's (scripts/proof_pad1801_rig.py, the same Godzilla LE project and Try it) with one play: the ball
is plunged, the Left and Right ramps light a battle (BATTLE READY), the Maser target lights the video mode, and the
right scoop is made. On this branch the game's rules do not hear that scoop shot, the ball is held and the play begins
there; on main the battle's selection screen comes up instead and the video mode stays lit. After a play the scoop is
made once more: the battle, still lit, opens its selection screen then.

    python scripts/proof_pad1822_rig.py <out> --slot N

Saved in <out>: rig shots (rig_battle_ready, rig_scoop, rig_next_scoop), mode.log, result.json."""

import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
_src = open(os.path.join(HERE, "proof_pad1801_rig.py"), encoding="utf-8").read()
Q = type(sys)("proof_pad1822_base")
Q.__file__ = os.path.join(HERE, "proof_pad1801_rig.py")
exec(compile(_src.replace("PAD-1801", "PAD-1822").replace("pad1801", "pad1822").replace(
    'if __name__ == "__main__"', "if False"), Q.__file__, "exec"), Q.__dict__)

LEFT_RAMP, RIGHT_RAMP = 73, 81                       # L Ramp Made Opto, R Ramp Made Opto (godzilla_le switch_list)
HIDDEN = r"scoop: the game's rules did not hear the scoop shot"
_done = []


def play(rig, run, r, drain_first, out):
    if _done:                                        # one play: the second of PAD-1801's runs is not this proof's
        return {"run": run, "ok": True, "skipped": "one play is this proof"}
    _done.append(run)
    V, say, wait_line = Q.VIDEO, Q.say, Q.wait_line
    got = {"run": run}
    rig.put(r["inputs"], V + ".inputs")
    tmp = os.path.join(out, "tmp_" + run)
    os.makedirs(tmp, exist_ok=True)
    with open(os.path.join(tmp, "replay"), "w", newline="\n") as f:
        f.write("seed 1 level 0 offset 0\n")
    lines = []
    rig.new_lines()
    got["plunge"] = rig("plunge").strip()[-120:]
    time.sleep(5)
    for _ in range(2):                               # both ramps light a battle at the scoop (PAD-1031: 1 + 1)
        for sw in (LEFT_RAMP, RIGHT_RAMP):
            rig("press", sw, 150)
            time.sleep(2.5)
    time.sleep(3)
    rig.shot("rig_battle_ready.png")
    got["lit_ok"] = Q.lit(rig, lines, got, os.path.join(tmp, "replay"))
    lines += rig.new_lines()
    n0 = len(lines)
    rig("press", Q.SCOOP, Q.SCOOP_MS)
    time.sleep(4)
    rig.shot("rig_scoop.png")
    ln, m = wait_line(rig, r"vm %s: the play starts (\d+) ms after it began - screen game bits (0x\w+), the ball (.*)"
                      % V, 25, lines)
    got["starts"] = ln and ln[-240:]
    got["held"] = m and m.group(3)
    got["rules_did_not_hear"] = [x[-200:] for x in lines[n0:] if HIDDEN in x]
    got["scoop_lines"] = [x[-200:] for x in lines[n0:] if "scoop:" in x or "roster:" in x][:12]
    say(run, "first scoop - play starts:", bool(ln), "| rules did not hear it:", bool(got["rules_did_not_hear"]))
    if ln:
        ln2, m2 = wait_line(rig, r"END steps=(\d+) hash=(\w+) outcome=(-?\d+) score=(-?\d+) \((.*)\)", 600, lines)
        got["end"] = m2 and {"steps": m2.group(1), "hash": m2.group(2), "why": m2.group(5)}
        got["same_as_native"] = bool(m2) and m2.group(2) == r["end"]["hash"] and m2.group(1) == r["end"]["steps"]
        time.sleep(12)                               # the scoop lets go; the ball is the player's again
    else:
        time.sleep(30)                               # main: the game's selection screen runs its course
        lines += rig.new_lines()
        got["still_lit"] = not [x for x in lines[n0:] if re.search(r"vm %s: no longer lit" % V, x)]
    lines += rig.new_lines()
    n1 = len(lines)
    rig("press", Q.SCOOP, Q.SCOOP_MS)               # the next scoop: the battle, still lit, takes this one
    time.sleep(4)
    rig.shot("rig_next_scoop.png")
    time.sleep(6)
    lines += rig.new_lines()
    got["next_scoop_lines"] = [x[-200:] for x in lines[n1:] if "scoop:" in x or "roster:" in x or "vm %s" % V in x][:12]
    got["next_rules_did_not_hear"] = [x for x in lines[n1:] if HIDDEN in x]
    got["ok"] = bool(got["lit_ok"] and got["starts"] and got["held"] == "held in the scoop" and got["rules_did_not_hear"]
                     and got.get("same_as_native") and not got["next_rules_did_not_hear"])
    say(run, "ok:", got["ok"])
    return got


Q.play = play

if __name__ == "__main__":
    sys.exit(Q.main() or 0)
