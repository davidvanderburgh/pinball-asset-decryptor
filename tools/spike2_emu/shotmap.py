"""A mode's shot names -> what a rig's ball is sent at (PAD-2554).

A Blocks mode names the game's shots as its port file does ("Left ramp", "Maser target"); a route file and the
game's switch table have names of their own ("left_ramp", "L RAMP MADE OPTO", "PWRLINE TGT L"). ``place(names, routes,
switches)`` finds, for each shot:

    {"fly": route}      a route of the title's route file, or one bare switch (ballpath.Routes.route takes both)
    {"press": symbol}   a cabinet button: pressed, no ball flies

and leaves out what it cannot place, so the caller can say "the bot cannot hit it on this game" instead of guessing.
A route file may settle a name itself with ``"shots": {"Skill shot": "right_ramp", "Slam tilt": null}`` (null: never).
Pure: no rig needed.
"""
import re

#: how the tables shorten the words shots are named by
SAME = {"l": "left", "lft": "left", "r": "right", "rt": "right", "rgt": "right", "c": "center", "ctr": "center",
        "cent": "center", "centre": "center", "cntr": "center", "mid": "center", "middle": "center", "tgt": "target", "targ": "target", "trgt": "target",
        "targets": "target", "pwrline": "powerline", "pwr": "powerline", "shld": "shield", "spin": "spinner",
        "spnr": "spinner", "bot": "bottom", "btm": "bottom", "lwr": "lower", "upr": "upper", "up": "upper", "lp": "loop",
        "ln": "lane", "rtn": "return", "ret": "return", "sling": "slingshot", "bldg": "building",
        "bumpers": "bumper", "btn": "button", "but": "button", "flip": "flipper", "orb": "orbit", "rmp": "ramp",
        "sw": "", "switch": "", "opto": "", "the": "", "shot": "", "standup": "target", "stand": "", "beasts": "beast", "s": ""}
#: a switch where the shot is made beats the one where it begins
MADE = {"made": 3, "exit": 2, "end": 2, "top": 1, "hit": 1}
BEGUN = {"enter": 1, "entry": 1, "entrance": 1, "ent": 1}
SIDES = {"left", "right"}
SPARE = set(MADE) | set(BEGUN)
#: never a ball's: a shot named by one of these is a button, a trough switch or a rule of the game's
_NOT_FLOWN = {"trough", "shooter", "tilt", "coin", "door", "start"}


def words(name):
    out = []
    # "Dragula target (x2)" is one target, "Upper pf spinner (0x1000)" one of two shots of the same switch
    bare = re.sub(r"\(0x[0-9a-f]+\)|(?<![a-z0-9])(x2|2x)(?![a-z0-9])", " ", re.sub(r"^switch_", "", str(name).lower()))
    for w in re.findall(r"[a-z]+|\d+", bare):
        w = SAME.get(w, w)
        if w:
            out.append(w)
    return out


def _switch_for(want, switches):
    """The switch whose words are the shot's, but for the words that only say which end of it: its symbol or None."""
    best = None
    for sym in sorted(switches):
        has = words(sym)
        if set(has) & _NOT_FLOWN:
            continue
        extra = set(has) - want
        # "Powerline left" is PWRLINE LEFT TGT, and a plain "Slingshot" is either one
        if not want <= set(has) or not extra <= SPARE | {"target"} | (set() if want & SIDES else SIDES):
            continue
        rank = sum(MADE.get(w, 0) - BEGUN.get(w, 0) * 2 for w in extra) * 2 - len(extra) - 9 * len(extra & SIDES)
        if best is None or rank > best[0]:
            best = (rank, sym)
    return best and best[1]


def _passed(route):
    """The switches a route's ball goes over."""
    for el in route.get("path") or []:
        sym = el.get("at") if isinstance(el, dict) else el
        if isinstance(sym, str) and sym.lstrip("~").startswith("switch_"):
            yield sym.lstrip("~").lower()


def place(names, routes, switches, own=None):
    """``routes`` = the route file's own routes, ``switches`` = the game's switch symbols, ``own`` = the route file's
    "shots"."""
    own = {str(k).lower(): v for k, v in (own or {}).items()}
    switches = {s.lower() for s in switches}
    by_words = {}
    for r in sorted(routes):
        by_words.setdefault(frozenset(words(r)), r)
    out = {}
    for name in names:
        if name.lower() in own:
            to = own[name.lower()]
            if to and (to in routes or to.lower() in switches):
                out[name] = {"fly": to}
            continue
        want = set(words(name))
        if not want or want & _NOT_FLOWN:
            continue
        sym = _switch_for(want, switches)
        if "button" in want:
            if sym:
                out[name] = {"press": sym}
            continue
        route = by_words.get(frozenset(want))
        if route is None and sym is not None and not want & {"spinner", "target", "bumper"}:
            # a whole ramp or loop, where a route makes this switch: its way in and out are flown too
            route = next((r for r in sorted(routes) if sym in list(_passed(routes[r])) and
                          want & set(words(r)) == set(words(r))), None)
        if route is not None or sym is not None:
            out[name] = {"fly": route or sym}
    return out
