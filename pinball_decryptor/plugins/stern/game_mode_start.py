"""The game's own modes the Emulate tab can start at once (PAD-1988).

DoomWalrus666: "I want to test Planet X videos. I don't want to do all the qualifying modes and
shots, I want to start the mode immediately and test."

The list is read from the build's port (``mode_runtime.port_file``), the same rows the mode runtime
uses to call each mode's own start (``tools/spike2_emu/modes/sdk/pad_mode_runtime.c``, "PAD-1988:
the Emulate tab's Start a mode"). Each entry has a ROUTE, the port row that names it, and a number:

* ``rule <id>``   the mode manager's rule (``rule <id> <vtable> <name>`` rows; needs ``site
  stock_rule_get``, ``data stock_mode_manager`` and ``value stock_slot_start``). Every mode the
  game has, multiballs too, on the titles whose ports list them (Godzilla, Munsters Pro).
* ``wizard <n>``  a mini-wizard's object (``data wizard_obj_<n>``, ``text wizard_name_<n>``; needs
  ``value stock_slot_start`` and ``stock_slot_active``).
* ``go <n>``      a plain-C title's mini-wizard start (``site wizard_go_<n>``).
* ``block <id>``  a named mode's start with its object (``site block_start_<id>``, ``data
  block_obj_<id>``, ``text block_name_<id>``). A start without an object is left out: a plain-C
  start's arguments are its own.
* ``gmode <n>``   a plain-C Spike 3 title's mode (``site gmode_start_<n>``, ``text gmode_name_<n>``;
  :mod:`spike3_c_modes` reads what its start needs from the game program).

On Spike 3 a ``rule`` row may name the mode's object itself (``rule <id> <vtable> @<object> <name>``);
it then needs only ``value stock_slot_start``.

One name is listed once: a mode a port names on two routes (Godzilla's Planet X Multiball is both
rule 7 and mini-wizard 3) takes the first of wizard, go, rule, block, gmode.

PAD-2845: a game program can hold a mode its model never starts in a game (Godzilla Pro: Super Train). The port says so
with ``value practice_out_<route>_<n> 1``. :func:`practice_modes` leaves those out; the Emulate tab keeps them.
"""
import re

#: the routes, in the order one of them wins when a mode is named on several
ROUTES = ("wizard", "go", "rule", "block", "gmode")


def _strip_comment(text):
    """A trailing `` # ...`` comment is not part of a name."""
    m = re.search(r"\s#", text)
    return (text[:m.start()] if m else text).strip()


def _rows(text):
    """``(kind, key, rest)`` of each port line (``site``/``data``/``value``/``text``/``rule``)."""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 2)
        if len(parts) < 2:
            continue
        yield parts[0], parts[1], parts[2] if len(parts) > 2 else ""


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def modes(port_text):
    """The modes this build's port lets the Emulate tab start, sorted by name: a list of dicts
    ``{"value": "<route> <n>", "route", "n", "label"}``."""
    site, data, value, text, rules = set(), set(), set(), {}, []
    for kind, key, rest in _rows(port_text or ""):
        if kind == "site":
            site.add(key)
        elif kind == "data":
            data.add(key)
        elif kind == "value":
            value.add(key)
        elif kind == "text":
            text[key] = _strip_comment(rest)
        elif kind == "rule" and key.isdigit():
            bits = rest.split(None, 1)
            name = bits[1] if len(bits) > 1 else ""
            placed = re.match(r"@0x[0-9a-fA-F]+\s*", name)      # PAD-2153: the port names its object
            if bits:
                rules.append((int(key), _strip_comment(name[placed.end():] if placed else name), bool(placed)))
    found = []
    has_slots = "stock_slot_start" in value and "stock_slot_active" in value
    for key, name in text.items():
        m = re.match(r"wizard_name_(\d+)$", key)
        if m and name:
            n = int(m.group(1))
            if "wizard_obj_%d" % n in data and has_slots:
                found.append(("wizard", n, name))
            elif "wizard_go_%d" % n in site:
                found.append(("go", n, name))
    if "stock_slot_start" in value:
        # PAD-2141: a Spike 3 port names the rule table itself (spike3_rules), PAD-2379: or each mode's object
        got = (("stock_rule_get" in site and "stock_mode_manager" in data)
               or ("stock_rule_table" in data and "stock_rule_count" in value))
        for n, name, placed in rules:
            if name and (got or placed):
                found.append(("rule", n, name))
    for key, name in text.items():
        m = re.match(r"block_name_(\d+)$", key)
        if m and name:
            n = int(m.group(1))
            if "block_start_%d" % n in site and "block_obj_%d" % n in data:
                found.append(("block", n, name))
        m = re.match(r"gmode_name_(\d+)$", key)
        if m and name and "gmode_start_%s" % m.group(1) in site:
            found.append(("gmode", int(m.group(1)), name))
    best = {}
    for route, n, name in found:
        k = _norm(name)
        if k and (k not in best or ROUTES.index(route) < ROUTES.index(best[k][0])):
            best[k] = (route, n, name)
    out = [{"value": "%s %d" % (r, n), "route": r, "n": n, "label": name} for r, n, name in best.values()]
    out.sort(key=lambda d: (d["label"].lower(), d["value"]))
    return out


def practice_modes(port_text):
    """:func:`modes` a player can reach on this model: without the ones the port marks ``practice_out_<route>_<n>``
    (by name, so a mode on two routes cannot come back by the other)."""
    names, out = {}, set()
    for kind, key, rest in _rows(port_text or ""):
        m = re.match(r"practice_out_([a-z]+_\d+)$", key) if kind == "value" else None
        if m and rest.split()[:1] not in ([], ["0"]):
            out.add(m.group(1))
        m = re.match(r"(wizard|block|gmode)_name_(\d+)$", key) if kind == "text" else None
        if m:
            names["%s_%s" % m.groups()] = _strip_comment(rest)
            if m.group(1) == "wizard":
                names["go_" + m.group(2)] = _strip_comment(rest)
        if kind == "rule" and key.isdigit():
            names["rule_" + key] = _strip_comment(re.sub(r"^\S+\s*(@0x[0-9a-fA-F]+\s*)?", "", rest))
    gone = {_norm(names[k]) for k in out if k in names}
    return [m for m in modes(port_text) if _norm(m["label"]) not in gone]


def modes_for_port(path, practice=False):
    """:func:`modes` of a port file (*practice*: :func:`practice_modes`); [] when there is none."""
    if not path:
        return []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return (practice_modes if practice else modes)(f.read())
    except OSError:
        return []


#: the runtime's answer lines in mode.log (pad_mode_runtime.c, on_startm_tick)
_ANSWER = re.compile(r"start a mode: (.*)")


def answers(log_text):
    """The runtime's ``start a mode:`` lines in a slice of mode.log, oldest first."""
    return [m.group(1).strip() for m in _ANSWER.finditer(log_text or "")]


def outcome(lines):
    """``(state, text)`` from :func:`answers`: ``"started"``, ``"refused"``, ``"waiting"`` or
    ``""`` (no answer yet), with the last line."""
    for line in reversed(lines):
        if " started (" in line:
            return "started", line
        if " not started - " in line or "was not understood" in line:
            return "refused", line
        if " waits for a game in play" in line:
            return "waiting", line
    return "", ""
