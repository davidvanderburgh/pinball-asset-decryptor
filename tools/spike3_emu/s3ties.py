#!/usr/bin/env python3
"""PAD-2505: which playfield insert sits at which shot on a Spike 3 title, so a mode's "light the shots that score"
lights them.

A Spike 3 program ties no light to a switch in a table the port tool can follow (a Spike 2 one does: lampmap.py), so
a drafted port's `lamp` lines had shot mask 0 and a mode could light every insert but not its own shots. The ties are
written here once per title, light name to switch name, and a port gets each one as the mask of ITS switch line: a
Pro without a switch, or with its bits in another order, is right by itself.

What a tie is made on: both names say the same place, and, where the program's device table places the insert, the
two are next to each other there (Fallout's table places none of its inserts: its ties are by name, and the game's own
shot list names the same lights: the port's `gshot` lines). An insert whose switch is a guess is left out.

    python3 s3ties.py <port>...     writes the masks into the ports' `lamp` lines (nothing else is touched)
"""
import re
import sys

TIES = {
    "ac_dc_remastered": {
        "LEFT OUTLANE (SUPER LANES)": "Left outlane (super lanes)",
        "LEFT RETURN LANE (SUPER LANES)": "Left return lane (super lanes)",
        "RIGHT RETURN LANE (SUPER LANES)": "Right return lane (super lanes)",
        "RIGHT OUTLANE (SUPER LANES)": "Right outlane (super lanes)",
        "(A)C/DC": "(A)c/dc opto", "A(C)/DC": "A(c)/dc opto", "AC(/)DC": "Ac(/)dc opto", "AC/(D)C": "Ac/(d)c opto",
        "AC/D(C)": "Ac/d(c) opto",
        "(T.)N.T.": "(T.)n.t. opto", "T.(N.)T.": "T.(n.)t. opto", "T.N.(T.)": "T.n.(t.) opto",
        "T.N.T. NOTE": "Detonator target",
        "(R)OCK": "(R)ock", "R(O)CK": "R(o)ck", "RO(C)K": "Ro(c)k", "ROC(K)": "Roc(k)",
        "LEFT RAMP LEFT TARGET": "Left ramp left target", "LEFT RAMP RIGHT TARGET": "Left ramp right target",
        "RIGHT RAMP TARGET": "Right ramp right target",
        "LEFT ORBIT NOTE": "Left orbit", "RIGHT ORBIT NOTE": "Right orbit",
        "LEFT RAMP NOTE": "Left ramp exit", "RIGHT RAMP NOTE": "Right ramp exit", "BELL NOTE": "Bell opto",
        "LEFT POP": "Left pop bumper", "RIGHT POP": "Right pop bumper", "BOTTOM POP": "Bottom pop bumper",
        "(A)XE": "Top lane left", "A(X)E": "Top lane center", "AX(E)": "Top lane right",
        "LOWER P/F LEFT LOOP": "Low pf l-loop", "LOWER P/F RIGHT LOOP": "Low pf r-loop",
        "LOWER P/F LEFT TARGET": "Low pf left tgt", "LOWER P/F RIGHT TARGET": "Low pf right tgt",
        "LOWER P/F CAPTIVE BALL FLASH": "Low pf captive ball opto",
    },
    "fallout": {
        "JUNK": "Junk target", "FALLOUT RADIO JUNK TARGET": "Junk target",
        "POP TARGET LEFT": "Pop target-left", "POP TARGET CENTER": "Pop target-center",
        "POP TARGET RIGHT": "Pop target-right",
        "RADROACH TARGET 1": "Radroach 1 target", "RADROACH TARGET 2": "Radroach 2 target",
        "RADROACH TARGET 3": "Radroach 3 target", "RADROACH TARGET 4": "Radroach 4 target",
        "MINI NUKE TOP": "3 Bank-top", "MINI NUKE MIDDLE": "3 Bank-middle", "MINI NUKE BOTTOM": "3 Bank-bottom",
        "RADIO TOWER TARGET 5": "Radio tower target",
        "VAULT LEFT TARGET 1": "Vault target-left", "VAULT LEFT TARGET 2": "Vault target-left",
        "VAULT LEFT TARGET 3": "Vault target-left",
        "VAULT CENTER TARGET 1": "Vault target-center", "VAULT CENTER TARGET 2": "Vault target-center",
        "VAULT CENTER TARGET 3": "Vault target-center",
        "VAULT RIGHT TARGET 1": "Vault target-right", "VAULT RIGHT TARGET 2": "Vault target-right",
        "VAULT RIGHT TARGET 3": "Vault target-right",
        "RIGHT RAMP": "Right ramp made opto", "JUMP RAMP": "Jump ramp opto", "OUTER LOOP BOLT": "Outer loop",
        "SUNDRIES": "Sundries scoop opto", "DEATHCLAW FIRE": "Deathclaw hit",
        "BOTTLE CAP FLASH": "Bottle cap spinner opto",
    },
    "pokemon": {
        "BERRY TARGET LEFT": "Berry target left", "BERRY TARGET CENTER": "Berry target center",
        "BERRY TARGET RIGHT": "Berry target right",
        "TRAINING 1": "Lower left target-bot", "TRAINING 2": "Lower left target-mid",
        "TRAINING 3": "Lower left target-top",
        "TOWN TARGET TOP": "Lower right target-top", "TOWN TARGET BOTTOM": "Lower right target-bot",
        "LEFT ORBIT": "Left orbit", "RIGHT ORBIT": "Right orbit",
        "LEFT RAMP": "Left ramp made 1 opto", "RIGHT RAMP": "Right ramp made opto",
        "ARENA LEFT 10 POINT": "Arena left 10 pt sw", "ARENA RIGHT 10 POINT": "Arena right 10 pt switch",
        "(B)ATTLE": "(B)attle target", "B(A)TTLE": "B(a)ttle target", "BA(T)TLE": "Ba(t)tle target",
        "BAT(T)LE": "Bat(t)le target", "BATT(L)E": "Batt(l)e target", "BATTL(E)": "Battl(e) target",
        "TEAM ROCKET": "Team rocket enter",
        "TOP POP FLASH": "Top pop bumper", "BOTTOM POP FLASH": "Bot pop bumper",
        "TOP LANE LEFT": "Top lane left", "TOP LANE RIGHT": "Top lane right",
        "SPINNER FLASH": "Spinner opto", "RIGHT EJECT FLASH": "Right eject",
    },
    "star_wars_2025": {
        "LEFT OUTLANE": "Left outlane", "LEFT RETURN LANE-LEFT": "Left return lane-left",
        "LEFT RETURN LANE-RIGHT": "Left return lane-right", "RIGHT RETURN LANE": "Right return lane",
        "RIGHT OUTLANE": "Right outlane", "RIGHT TARGET": "Right target",
        "(F)ORCE": "(F)orce target", "F(O)RCE": "F(o)rce target", "FO(R)CE": "Fo(r)ce target",
        "FOR(C)E": "For(c)e target", "FORC(E)": "Forc(e) target",
        "LOCK 1": "Death star lock 1", "LOCK 2": "Death star lock 2", "LOCK 3": "Death star lock 3",
        "LEFT SPINNER FLASH": "Left spinner opto", "RT SPINNER FLASH": "Right spinner opto",
    },
    "transformers": {
        "MEGATRON TARGET LEFT": "Megatron target left", "MEGATRON TARGET RIGHT": "Megatron target right",
        "GRIMLOCK TARGET LEFT": "Grimlock target left", "GRIMLOCK TARGET RIGHT": "Grimlock target right",
        "GRIMLOCK": "Grimlock enter", "MEGATRON": "Megatron hit", "SOUNDWAVE": "Soundwave lock 1 opto",
        "OPTIMUS": "Optimus hit", "CAPTIVE BALL": "Captive ball target", "VUK": "Vuk opto",
        "LEFT OUTLANE": "Left outlane", "AUTOBOT INLANE": "Left return lane", "DECEPTICON INLANE": "Right return lane",
        "COUNTDOWN TO EXTINCTION": "Right outlane",
        "POP BUMPER": "Right pop bumper", "POP FLASH": "Right pop bumper",
        "LEFT SLING FLASH": "Left slingshot", "RIGHT SLING FLASH": "Right slingshot",
        "UPPER LEFT SLING FLASH": "Upper left sling",
        "DROP TARGET LEFT": "3 Bank drop left", "DROP TARGET CENTER": "3 Bank drop center",
        "DROP TARGET RIGHT": "3 Bank drop right",
        "RIGHT ORBIT": "Right orbit", "CENTER ORBIT": "Center loop",
        "LEFT RAMP": "Left ramp exit opto", "RIGHT RAMP": "Right ramp exit opto",
        "OPTIMUS TARGET LEFT": "Pf target 1", "SPINNER TARGET LEFT": "Pf target 2",
        "RIGHT RAMP TARGET RIGHT": "Pf target 3", "SPINNER FLASH": "Spinner opto",
    },
    "walking_dead_remastered": {
        "LEFT OUTLANE": "Left outlane", "LEFT RETURN LANE": "Left return lane",
        "RIGHT RETURN LANE": "Right return lane", "RIGHT OUTLANE": "Right outlane",
        "LEFT POP BUMPER": "Left pop bumper", "RIGHT POP BUMPER": "Right pop bumper",
        "TOP POP BUMPER": "Top pop bumper", "LEFT TOP LANE": "Left top lane", "RIGHT TOP LANE": "Right top lane",
        "TOWER": "Tower target", "WELL WALKER": "Well walker",
        "LEFT PRISON TARGET": "Left prison target", "RIGHT PRISON TARGET": "Right prison target",
        "LEFT LOOP ARROW": "Left loop", "RIGHT LOOP ARROW": "Right loop", "CENTER LANE ARROW": "Center lane",
        "LEFT RAMP ARROW": "Left ramp exit", "RIGHT RAMP ARROW": "Right ramp exit",
        "RIGHT SPINNER FLASH": "Right spinner",
    },
}

UNTIED = "shot ties not read (shot mask 0)"


def _key(name):
    return " ".join(name.upper().split())


def ties_for(game):
    """the ties of a port's `game` ({} when the title has none): the longest title its name starts with"""
    best = max((t for t in TIES if game == t or game.startswith(t + "_")), key=len, default=None)
    return TIES[best] if best else {}


def masks(lines):
    """{light name: shot mask} for the port whose *lines* these are, by its own `game` and `switch` lines"""
    game, switches = "", {}
    for ln in lines:
        w = ln.split("  #")[0].split(None, 3)
        if len(w) > 1 and w[0] == "game":
            game = w[1]
        elif len(w) == 4 and w[0] == "switch":
            switches[_key(w[3])] = int(w[2], 0)
    return {_key(light): switches[_key(sw)] for light, sw in ties_for(game).items() if _key(sw) in switches}


def note(tied):
    """what a port's lamp heading says about its shot masks"""
    return "%d tied to their shot by name and place (s3ties.py)" % tied if tied else UNTIED


def tie_port(text):
    """(the port's *text* with its `lamp` lines' shot masks written, how many inserts were tied)"""
    lines = text.split("\n")
    by, tied, head = masks(lines), 0, None
    for n, ln in enumerate(lines):
        if re.match(r"# \d+ inserts .*; (shot ties not read|\d+ tied to their shot)", ln):
            head = n
        m = re.match(r"(lamp\s+\S+\s+)(\S+)(\s+)(.*?)(\s+#.*)?$", ln)
        if not m or not by:
            continue
        mask = by.get(_key(m.group(4)), 0)
        tied += bool(mask)
        lines[n] = "%s%-14s %s%s" % (m.group(1), "0x%x" % mask if mask else "0", m.group(4), m.group(5) or "")
    if head is not None and by:
        lines[head] = lines[head].split("; ")[0] + "; " + note(tied)
    return "\n".join(lines), tied


def main(argv):
    for path in argv:
        with open(path, encoding="utf-8", newline="") as f:
            old = f.read()
        new, tied = tie_port(old)
        if new != old:
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(new)
        print("%s: %d inserts tied to a shot" % (path, tied))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
