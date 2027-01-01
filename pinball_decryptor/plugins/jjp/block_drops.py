"""PAD-2691: the drop targets a Blocks mode can stand up or knock down, game by game.

For every maker on the shared Blocks editor (JJP, Pinball Brothers, Spooky, Barrels of Fun, American Pinball, Dutch
Pinball).  Spike has its own (plugins/stern/dropbanks.py, PAD-2681).

One entry per group a player sees as one thing.  A group is one or more *units*: the coil that raises it, the coil
that knocks it down (None: the game has none), the switches that tell where its targets are, and whether those are made
while a target is DOWN (nearly every game) or while it is UP (three Spooky banks).  The coils and
switches go by the port's names and were read out of each game's own program, never guessed from a name; what could not
be settled is left out.  :func:`drops` keeps only what the port at hand has, so a rebuilt port names no missing coil.
"""
import re


def _u(up, down, *switches):
    return (up, down, list(switches), 1)


def _made_up(up, down, *switches):
    """The same, for a bank whose switches are made while its targets stand UP."""
    return (up, down, list(switches), 0)


def _halloween():
    """Halloween and Ultraman are one playfield."""
    return [("upper", "upper drop target", [_u("upper_drop_reset", None, "upper_drop_target")]),
            ("middle", "middle drop target", [_u("middle_drop_reset", "middle_drop_knockdown", "middle_drop_target")]),
            ("lower", "lower right drop target",
             [_u("right_front_drop_reset", "right_front_drop_knockdown", "lower_drop_target")]),
            ("bank", "3-bank drop targets", [_made_up("bank_target_reset", None, "bank_1", "bank_2", "bank_3")])]


def _hobbit():
    five = [_u("coil_drop_5bank_%d_up" % n, "coil_drop_5bank_%d_down" % n, "switch_5bank_%d" % n) for n in range(1, 6)]
    three = {s: [_u("coil_drop_%s3bank_%s_up" % (s, w), "coil_drop_%s3bank_%s_down" % (s, w), "switch_%s3bank_%s" % (s, w))
                 for w in ("top", "center", "bottom")] for s in "lr"}
    return [("five_bank", "5-bank drop targets", five), ("left_bank", "left 3-bank drop targets", three["l"]),
            ("right_bank", "right 3-bank drop targets", three["r"])]


#: the port's ``game`` -> [(name, label, units)]
GROUPS = {
    # ---- Jersey Jack
    "Godfather": [
        ("bad_guy", "bad guy drop target",
         [_u("coil_bad_guy_drop_target_up", "coil_bad_guy_drop_target_down", "switch_drop_target")]),
        ("right", "right drop target",
         [_u("coil_right_drop_target_up", "coil_right_drop_target_down", "switch_r_drop_target")])],
    "EltonJohn": [
        ("rocketman", "Rocket Man drop target",
         [_u("coil_drop_reset_rocketman", "coil_drop_release_rocketman", "switch_drop_rocketman")]),
        ("three_bank", "3-bank drop targets",
         [_u("coil_drop_reset_3_bank", None, "switch_drop_3_bank_left", "switch_drop_3_bank_middle", "switch_drop_3_bank_right")])],
    "Hobbit": _hobbit(),
    "ToyStory": [("drop_target", "drop target", [_u("coil_drop_target", "coil_drop_target_release", "switch_drop_target")])],
    "WizardOfOz": [("winkie", "Winkie drop target", [_u("coil_drop_reset", "coil_drop_retract", "switch_winkie_drop")])],
    # ---- Pinball Brothers: no game has a coil that knocks one down
    "predator": [
        ("left", "left bank drop targets", [_u("LEFT_BANK_RESET", None, "left_bank_1", "left_bank_2", "left_bank_3")]),
        ("top", "top bank drop targets", [_u("TOP_BANK_RESET", None, "top_bank_1", "top_bank_2", "top_bank_3")]),
        ("jungle", "jungle drop target", [_u("SINGLE_DROP_RESET", None, "single_drop_target")])],
    "abba": [
        ("notes", "note drop targets",
         [_u("NOTES_DROP_RESET", None, "note_drop_target_left", "note_drop_target_middle", "note_drop_target_right")]),
        ("keys", "key drop targets",
         [_u("KEYS_DROP_RESET", None, "key_drop_target_left", "key_drop_target_middle", "key_drop_target_right")]),
        ("helicopter", "helicopter drop target", [_u("HELICOPTER_SINGLE_DROP", None, "top_saucer_shield_single_drop")])],
    "queen": [
        ("left", "left drop target", [_u("LEFT_DROP_RESET", None, "left_drop_target")]),
        ("center", "center drop target", [_u("CENTER_DROP_RESET", None, "center_drop_target")]),
        ("right", "right drop target", [_u("RIGHT_DROP_RESET", None, "right_drop_target")]),
        ("piano", "piano drop targets",
         [_u("PIANO_DROP_RESET", None, "piano_white_1", "piano_white_2", "piano_white_3", "piano_white_4")])],
    "alien": [("bank", "drop targets", [_u("DROP_RESET", None, "drop_1", "drop_2", "drop_3")])],
    # ---- Spooky
    "alice_cooper": [
        ("front", "front drop target", [_u("dropTarget1Reset", "dropTarget1Knockdown", "frontDropTarget")]),
        ("back", "back drop target", [_u("dropTarget2Reset", "dropTarget2Knockdown", "backDropTarget")]),
        ("upper", "upper drop target", [_u("dropTarget3Reset", "dropTarget3Knockdown", "target3")])],
    "rick_and_morty": [
        ("left", "left drop target", [_u("leftDropReset", "leftDropKnockdown", "leftDrop")]),
        ("right", "right drop target", [_u("rightDropReset", "rightDropKnockdown", "rightDrop")])],
    "beetlejuice": [("right", "right drop target", [_u("DropReset", "DropKnockdown", "right_drop_target")])],
    "evil_dead": [
        ("cabin_front", "cabin front drop target",
         [_u("CABIN FRONT DROP RESET UP", "CABIN FRONT DROP KNOCK DOWN", "cabin_front_drop_target")]),
        ("cabin_back", "cabin back drop target",
         [_u("CABIN BACK DROP RESET UP", "CABIN BACK DROP KNOCK DOWN", "cabin_back_drop_target")]),
        ("gro", "G-R-O drop targets",
         [_made_up("UPPER DROP BANK G-R-O", None, "groovy_drop_1_G", "groovy_drop_2_R", "groovy_drop_3_O")]),
        ("ovy", "O-V-Y drop targets",
         [_made_up("LOWER DROP BANK O-V-Y", None, "groovy_drop_4_O", "groovy_drop_5_V", "groovy_drop_6_Y")])],
    "halloween_78": _halloween(),
    "ultraman": _halloween(),
    "texas_chainsaw": [("drop_target", "drop target", [_u("drop_reset_up", "drop_knock_down", "drop_target")])],
    "scooby_doo": [
        ("rear", "rear drop targets",
         [_u("rear_drop_bank_reset", None, "rear_left_drop_target", "rear_middle_drop_target", "rear_right_drop_target")]),
        ("forward", "forward drop targets",
         [_u("forward_drop_bank_reset", None, "forward_left_drop_target", "forward_middle_drop_target",
             "forward_right_drop_target")])],
    "legends_of_tera": [
        ("drop_target", "drop target", [_u("DROP_TARGET_RESET", "DROP_TARGET_KNOCKDOWN", "drop_target")])],
    # ---- Barrels of Fun
    "dune": [
        ("bank", "3-bank drop targets", [_u("DROP_BANK_RESET", None, "drop_top", "drop_middle", "drop_bottom")]),
        ("sand_trap", "sand trap drop target", [_u("SAND_TRAP_DROP_UP", "SAND_TRAP_DROP_DOWN", "sand_trap_target")])],
    "labyrinth": [
        ("city_gate", "city gate drop target", [_u("CITY_GATE_RESET", "CITY_GATE_KNOCKDOWN", "city_gate")]),
        ("wiseman", "Wiseman drop target", [_u("WISEMAN_RESET", "WISEMAN_KNOCKDOWN", "wiseman")])],
    "winchester": [
        ("lower", "lower bank drop targets",
         [_u("LOWER_DROP_BANK_UP", None, "drop_spirits", "drop_mystery", "drop_advance13")]),
        ("key", "K-E-Y drop targets", [_u("UPPER_DROP_BANK_UP", None, "drop_key_k", "drop_key_e", "drop_key_y")]),
        ("inline", "inline drop targets",
         [_u("INLINE_DROP_UP", "INLINE_DROP_DOWN", "inline_front", "inline_middle", "inline_back")])],
    "bonjovi": [
        ("left", "left drop target", [_u("LEFT_DROP_UP", "LEFT_DROP_DOWN", "drop_left")]),
        ("right", "right drop target", [_u("RIGHT_DROP_UP", "RIGHT_DROP_DOWN", "drop_right")])],
    # ---- American Pinball
    "bbq": [("bank", "3-bank drop targets", [_u("dropReset", None, "drop1", "drop2", "drop3")])],
    "hot_wheels": [
        # the game's own code reads only the first of the three switches to tell where this one is
        ("upper", "upper drop target", [_u("threeBankReset", "threeBankTrip", "inlineDrop1")]),
        ("lower", "lower drop target", [_u("dropTarget", "dropTargetTrip", "dropTarget")])],
    "oktoberfest": [("drop_target", "drop target", [_u("dropTarget", "dropTargetTrip", "vukDropTarget")])],
}


def _key(name):
    return "_".join(str(name or "").split()).lower()


def _have(port, *lists):
    """{a name as the tables fold it: the port's own}."""
    out = {}
    for k in lists:
        for n in port.get(k) or ():
            n = n.get("symbol") or n.get("name") if isinstance(n, dict) else n
            out[_key(n)] = n
    return out


def drops(port):
    """This game's drop targets: ``[{"name", "label", "knock", "units": [{"up", "down", "switches", "down_is"}]}]``.  A group with
    a coil or switch the port has not got is left out; *knock* says every unit of it has a coil that knocks it down."""
    port = port or {}
    coils, switches = _have(port, "coils", "coil_ids"), _have(port, "switches", "switch_ids")
    out = []
    for name, label, units in GROUPS.get(str(port.get("game") or ""), ()):
        got = [{"up": coils.get(_key(u)), "down": coils.get(_key(d)) if d else None,
                "switches": [switches.get(_key(s)) for s in sw], "down_is": is_} for u, d, sw, is_ in units]
        if all(g["up"] and all(g["switches"]) for g in got):
            out.append({"name": name, "label": label, "knock": all(g["down"] for g in got), "units": got})
    return out


def targets(group):
    """PAD-2748: one group's targets in order, ``[(switch, made = down?)]``: target n of a condition is the nth."""
    return [(s, u["down_is"]) for u in group["units"] for s in u["switches"]]


def _words(switch):
    """A switch's name as words: groovy_drop_1_G -> groovy, drop, 1, G; frontDropTarget -> front, Drop, Target."""
    return re.findall(r"[A-Z]?[a-z]+|[A-Z]+|\d+", str(switch))


def target_names(group):
    """PAD-2748: what the pick list calls each target of a group: what its switch's name has that the others' have not
    (left_bank_2: "2").  A number before a letter goes: groovy_drop_1_G is "G".  A group of one: its label."""
    got = [_words(s) for s, _down in targets(group)]
    if len(got) < 2:
        return [group["label"]] * len(got)
    while all(len(w) > 1 for w in got) and len({w[0].lower() for w in got}) == 1:
        got = [w[1:] for w in got]
    while all(len(w) > 1 for w in got) and len({w[-1].lower() for w in got}) == 1:
        got = [w[:-1] for w in got]
    got = [w[1:] if len(w) == 2 and w[0].isdigit() and len(w[1]) == 1 else w for w in got]
    return [" ".join(w).upper() if len(w) == 1 and len(w[0]) == 1 else " ".join(w).lower() for w in got]


def choices(port):
    """What the editor's pick lists hold: ``[{"name", "label", "knock", "names"}]``, *names* one word a target (PAD-2748)."""
    return [dict({k: g[k] for k in ("name", "label", "knock")}, names=target_names(g)) for g in drops(port)]


def known(names):
    """:func:`choices` as the checks below read them, ``{name: (label, knock, targets)}``; None: not known."""
    return None if names is None else {d["name"]: (d["label"], d["knock"], len(d.get("names") or ())) for d in names}


#: PAD-2748: what "is a drop target up or down" can ask -> (the runtimes' number for it, can one target be that)
STATES = {"up": (0, True), "some": (1, False), "down": (2, True)}


def asked(c):
    """The target a drops condition asks about: 1 and up, 0 = the whole bank, None = not a number."""
    n = c.get("target") or 0
    return n if isinstance(n, int) and not isinstance(n, bool) and n >= 0 else None


def state_switches(port, c):
    """PAD-2748: the switches drops condition *c* looks at, ``[(switch, made = down?)]``: one target's, a bank's, or every
    bank's ("*").  [] when this game has not got them."""
    what, n = str(c.get("what") or ""), asked(c)
    if what == "*" or n == 0:
        return hit_switches(port, what) if n == 0 else []
    got = [t for g in drops(port) if g["name"] == what for t in targets(g)]
    return got[n - 1:n] if n else []


def cond_problem(c, where, known):
    """:func:`problem` of a condition that asks whether drop targets are up or down (PAD-2748)."""
    what, n = str(c.get("what") or ""), asked(c)
    if c.get("state") not in STATES or n and not STATES[c["state"]][1]:
        return "%s asks about a drop target: %s." % (where, "up, or down" if n else "all down, partly down, or all up")
    if not what or n is None or what == "*" and n:
        return "%s asks about drop targets with none chosen." % where
    if known is None:
        return None
    if not known:
        return "%s asks about drop targets, which this game has not got." % where
    if what != "*" and what not in known:
        return "%s asks about the %s drop targets, which this game has not got." % (where, what.replace("_", " "))
    if what != "*" and n > known[what][2]:
        return "%s asks about target %d of the %s, which have %d." % (where, n, known[what][0], known[what][2])
    return None


def hit_switches(port, what):
    """PAD-2789: the switches of one group, or of every group ("*"): ``[(switch, made = down?)]``, each once."""
    out = []
    for g in drops(port):
        if what in ("*", g["name"]):
            out += [(s, u["down_is"]) for u in g["units"] for s in u["switches"]]
    return list(dict.fromkeys(out))


def moves(port, what, to):
    """A drop block as coils: ``(1 up / 0 down, [(coil, [switches], down_is)])``, or None when this game cannot do it."""
    up = to != "down"
    got = [(u["up"] if up else u["down"], u["switches"], u["down_is"]) for g in drops(port)
           if what == "*" and up or what == g["name"] and (up or g["knock"]) for u in g["units"]]
    return (1 if up else 0, got) if got else None


def hat_words(h):
    """PAD-2789: which targets a When a drop target is hit waits for."""
    what = str((h or {}).get("what") or "*")
    return "any drop target" if what == "*" else "a %s drop target" % what.replace("_", " ")


def hat_problem(h, where, known):
    """:func:`problem` of a When a drop target is hit (PAD-2789)."""
    what = str(h.get("what") or "")
    if not what:
        return "%s: no drop targets picked" % where
    if known is None:
        return None
    if not known:
        return "%s: this game has no drop targets PAD can read" % where
    if what != "*" and what not in known:
        return "%s: this game has no %s drop targets" % (where, what.replace("_", " "))
    return None


def problem(b, where, known):
    """What is wrong with drop block *b* (None: nothing).  *known*: :func:`known`'s, or None when not known."""
    what, down = str(b.get("what") or ""), b.get("to") == "down"
    if b.get("to") not in ("up", "down"):
        return "%s moves drop targets: up, or down." % where
    if not what or what == "*" and down:
        return "%s moves drop targets with none chosen." % where
    if known is None:
        return None
    if not known:
        return "%s moves drop targets, which this game has not got." % where
    if what != "*" and what not in known:
        return "%s moves the %s drop targets, which this game has not got." % (where, what)
    if down and not known[what][1]:
        return "%s knocks down the %s, but this game has no coil that does that." % (where, known[what][0])
    return None
