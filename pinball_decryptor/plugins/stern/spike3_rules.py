"""PAD-2141: where a Spike 3 (64-bit) C++ rule title keeps its own modes, so the mode runtime can start one.

PRACTICE MODE (PAD-2004) starts one of the game's own modes on a practice ball: on Spike 2 through the mode
manager's getter (``site stock_rule_get``, ``data stock_mode_manager``) and the mode's START virtual. A Spike 3
program reaches its rules another way: the manager's getter (``cmp w1, #count-1``, then a load from a static table)
is a virtual the compiler inlines nearly everywhere, and the table it reads is a run of relocated pointers, one per
rule id. So the port names the table itself, read off THIS program:

* ``data stock_rule_table <va>``   the run of rule objects, entry *id* = the object of rule *id*
* ``value stock_rule_count <n>``   its length (a rule id at or past it is never read)
* ``value stock_slot_start <k>``   the START virtual: the slot of ``cmode::Start`` (the function that logs
                                   "cmode::Start() Starting mode %d") in the plain mode's vtable; ``Start(this)``
* ``value stock_slot_running <k>`` the mode's running virtual, ``(this)`` -> its byte for the player up (bit 0)
* ``rule <id> <vptr> <name>``      every mode the table holds, with the vtable pointer its object carries (the
                                   vtable + 16) - the runtime starts a mode only when the object holds that word

Read with :mod:`.stock_scan_cpp` (the C++ reader, 64-bit through :mod:`.stock_scan64`). A plain-C title (The
Walking Dead, AC/DC) has no rule manager: :func:`read` returns None.
"""
import re

#: the log line the framework's plain mode prints from its START (Pokemon, Fallout, Star Wars, Transformers)
START_LOG = b"cmode::Start() Starting mode"


def _start_slot(prog, model):
    """The START virtual's slot: where ``cmode::Start`` (or a ``cmode_*::Start`` override that logs the same way)
    sits in a mode vtable. None when the log line or its function is not found."""
    raw = prog.b
    o = raw.find(START_LOG)
    if o < 0:
        return None
    va = prog.off2va(o)
    if va is None:
        return None
    prog._ensure()
    fns = {prog.func_start(r) for r in prog.references(va)}
    fns.discard(None)
    from . import stock_scan64 as S64
    for cls in ("cmode_null", "cmode"):
        for k, f in enumerate(S64.vslots(prog, model, cls)):
            if f in fns:
                return k
    for cls in sorted(c for c in model if c.startswith("cmode_")):
        for k, f in enumerate(S64.vslots(prog, model, cls)):
            if f in fns:
                return k
    return None


def _ldrb(w):
    """An ``ldrb`` of either form: immediate offset, or register offset (``[x19, w0, sxtw]``)."""
    return (w & 0xFFC00000) == 0x39400000 or (w & 0xFFE00C00) == 0x38600800


def _running_slot(prog, model, start_slot):
    """The mode's running virtual: ``Start`` asks it first (a mode already running for the player is not started
    again). In ``cmode::Start`` (``cmode`` has no vtable of its own in
    some builds: ``cmode_null``'s slots) it is the second vtable load before the first call - after one other check's - each
    compared with its inline default; the running one's default reads the player's byte (``ldrb``). None when the
    start does not read that way."""
    from . import stock_scan64 as S64
    v = S64.vslots(prog, model, "cmode") or S64.vslots(prog, model, "cmode_null")
    if not v or start_slot >= len(v) or not v[start_slot]:
        return None
    f = v[start_slot]
    vtreg, loads = None, []
    for i in range(24):
        w = prog.word(f + 4 * i)
        if w is None or (w & 0xFC000000) == 0x94000000:         # bl: past the checks
            break
        if (w & 0xFFC00000) == 0xF9400000:                       # ldr Xt, [Xn, #imm]
            rt, rn, off = w & 31, (w >> 5) & 31, ((w >> 10) & 0xFFF) * 8
            if rn == 0 and off == 0:
                vtreg = rt
            elif vtreg is not None and rn == vtreg:
                loads.append(off // 8)
    if len(loads) < 2:
        return None
    k = loads[1]
    for cls in sorted(c for c in model if c.startswith("cmode_") and not c.endswith("_null")):
        vc = S64.vslots(prog, model, cls)
        d = vc[k] if k < len(vc) else None
        if d and any(_ldrb(prog.word(d + 4 * i) or 0) for i in range(10)):
            return k
    return None


def _table(prog, objs):
    """``(va, count)``: the run of relocated pointers whose entry *id* is rule *id*'s object - the base most
    rules line up with, at least 9 in 10 of them (a rule the reader numbers past the table, Pokemon's 53, is
    simply not in it); None when no such run is found."""
    by_id = {o["id"]: o["obj"] for o in objs if o.get("id") is not None and o.get("obj")}
    if not by_id:
        return None
    ptrs = prog.ptrs
    bases = set()
    want = set(by_id.values())
    for a, v in ptrs.items():
        if v in want:
            for i, obj in by_id.items():
                if obj == v:
                    bases.add(a - 8 * i)
    best, hits = None, 0
    for base in bases:
        n = sum(1 for i, obj in by_id.items() if ptrs.get(base + 8 * i) == obj)
        if n > hits:
            best, hits = base, n
    if best is None or hits * 10 < len(by_id) * 9 or hits < 3:
        return None
    n = 0
    while ptrs.get(best + 8 * n) is not None and n < 1024:
        n += 1
    return best, n


def read(raw):
    """``{"table", "count", "start_slot", "modes": [(id, vptr, name)]}`` from a Spike 3 game program's bytes,
    else None (a plain-C title, or a program the reader cannot place)."""
    from . import stock_scan64 as S64
    from . import stock_scan as S
    from . import stock_scan_cpp as C
    prog = S64.Program64(raw)
    model = S64.class_model(prog)
    fam = C.family(model)
    if fam is None:
        return None
    objs = C.init_objects(prog, model, fam[0])
    tab = _table(prog, objs)
    slot = _start_slot(prog, model)
    if tab is None or slot is None:
        return None
    running = _running_slot(prog, model, slot)
    fw = set(C.FRAMEWORK)
    modes = []
    for o in objs:
        c = o.get("class")
        if (o.get("id") is None or not o.get("obj") or not c or c in fw or c.endswith("_null")
                or c == "cmode_generic"):            # the framework's fill-in, not a mode a player picks
            continue
        if not S.derives(model, c, "cmode"):
            continue
        vt = (model.get(c) or {}).get("vtable")
        if not vt:
            continue
        modes.append((o["id"], vt + 16, mode_name(c)))
    modes.sort()
    return {"table": tab[0], "count": tab[1], "start_slot": slot, "running_slot": running, "modes": modes}


def mode_name(cls):
    """``cmode_story_bulbasaur_1`` -> ``Story Bulbasaur 1``: the class name as the player reads it."""
    s = re.sub(r"^cmode_", "", cls)
    return " ".join(w if w.isdigit() else w.capitalize() for w in s.split("_") if w)


def port_lines(found):
    """The port's section for *found* (:func:`read`)."""
    out = ["# PAD-2141: the game's own modes, for PRACTICE MODE's start (spike3_rules.port_lines, from the game",
           "# program): the rule table, its length, the START virtual (Start(this)), then every mode",
           "data  stock_rule_table  0x%08x" % found["table"],
           "value stock_rule_count  %d" % found["count"],
           "value stock_slot_start  %d" % found["start_slot"]]
    if found.get("running_slot") is not None:
        out.append("value stock_slot_running  %d" % found["running_slot"])
    for rid, vptr, name in found["modes"]:
        out.append("rule %-3d 0x%08x %s" % (rid, vptr, name))
    return out
