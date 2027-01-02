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
* ``value stock_slot_can <k>``     the "may I start now?" virtual START asks first: a mode the player has not lit says
                                   no, so the runtime answers yes for the one it was asked to start (PAD-2530)
* ``value stock_slot_running <k>`` the mode's running virtual, ``(this)`` -> its byte for the player up (bit 0)
* ``rule <id> <vptr> <name>``      every mode the table holds, with the vtable pointer its object carries (the
                                   vtable + 16) - the runtime starts a mode only when the object holds that word

PAD-2379: only Pokemon keeps that log line, so on the other titles START and the running test are found by the shape
of START's own code (:func:`_slots_by_shape`). Fallout and Transformers have no rule table: each ``rule`` row
names the mode's object itself (``rule <id> <vptr> @<object> <name>``).

Read with :mod:`.stock_scan_cpp` (the C++ reader, 64-bit through :mod:`.stock_scan64`). A plain-C title (The
Walking Dead, AC/DC, Star Wars ELG) has no rule manager: :func:`read` returns None (:mod:`.spike3_c_modes` reads it).
"""
import re

#: the log line the framework's plain mode prints from its START (Pokemon keeps it; the other titles do not)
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


#: how far into a function the START shape is looked for, in instructions
_START_REACH = 260


def _imm(w, top, scale):
    """``(rt, rn, byte offset)`` of an unsigned-immediate load or store whose top ten bits are *top*, else None."""
    if (w & 0xFFC00000) != top:
        return None
    return w & 31, (w >> 5) & 31, ((w >> 10) & 0xFFF) * scale


def _body(prog, f, reach):
    """The words of the function at *f*, up to the next function start or *reach* of them."""
    end = min(prog.next_start(f) or f + 4 * reach, f + 4 * reach)
    out = []
    for a in range(f, end, 4):
        w = prog.word(a)
        if w is None:
            break
        out.append((a, w))
    return out


def _can_slot(prog, model, classes, start_slot, running_slot):
    """The "may I start now?" virtual: the first slot START loads, before the running one's (PAD-2530). Read off the
    mode classes' own START bodies and what those call; None when none of them asks in that order."""
    from collections import Counter
    from . import stock_scan64 as S64
    memo, score = {}, Counter()
    for c in classes:
        v = S64.vslots(prog, model, c)
        if not v or start_slot >= len(v) or not v[start_slot]:
            continue
        near = _start_shape(prog, v[start_slot], memo)[2][:60]
        far = [h for g in near[:8] for h in _start_shape(prog, g, memo)[2][:20]]
        for g in [v[start_slot]] + near + far:
            slots = _start_shape(prog, g, memo)[0]
            if len(slots) > 1 and slots[1] == running_slot and slots[0] != start_slot:
                score[slots[0]] += 1
                break
    return score.most_common(1)[0][0] if score else None


def _reads_running(prog, f):
    """The byte offset a RUNNING reader returns: a short function that works out the player up (one call, or the
    same inlined), then loads one byte of the object and returns. None for anything else."""
    body = _body(prog, f, 14)
    n = next((i for i, (_a, w) in enumerate(body) if w == 0xD65F03C0), None)          # ret
    if n is None or not 6 <= n <= 12:
        return None
    body = [w for _a, w in body[:n]]
    if sum((w & 0xFC000000) == 0x94000000 for w in body) > 1 or any((w & 0xFC000000) == 0x14000000 for w in body):
        return None
    if any((w & 0xFFC00000) in (0x39000000, 0xB9000000, 0xF9000000) for w in body):   # it stores something
        return None
    got = [m for m in (_imm(w, 0x39400000, 1) for w in body) if m]
    return got[-1][2] if got and got[-1][0] == 0 and got[-1][2] >= 0x10 else None


def _start_shape(prog, f, memo):
    """``(first slots loaded, byte offsets stored, functions called)`` of the function at *f*."""
    if f not in memo:
        slots, stores, calls = [], set(), []
        for a, w in _body(prog, f, _START_REACH):
            m = _imm(w, 0xF9400000, 8)
            if m and m[1] != 31 and m[2] and len(slots) < 3:     # not a saved register, nor the vtable pointer
                slots.append(m[2] // 8)
            m = _imm(w, 0x39000000, 1)
            if m:
                stores.add(m[2])
            if (w & 0x7C000000) == 0x14000000:                    # b, bl
                d = w & 0x3FFFFFF
                calls.append(a + 4 * (d - (1 << 26) if d >> 25 else d))
        memo[f] = slots, stores, calls
    return memo[f]


def _slots_by_shape(prog, model, classes):
    """``(start slot, running slot)`` where the program has no START log line (Fallout, Transformers, Star Wars).

    In all of them the plain mode's START is one shape: ask the virtual before it (may the mode start?), ask whether
    the mode runs for the player up, then set the very byte that second virtual reads. The slot most classes' own
    bodies (or a function they call) match is START. A slot that only sets the byte asks neither, so it is never
    picked. None when nothing matches."""
    from collections import Counter
    from . import stock_scan64 as S64
    vs = [v for v in (S64.vslots(prog, model, c) for c in classes) if v]
    if not vs:
        return None
    n = min(map(len, vs))
    readers = {}
    for k in range(n):
        f = Counter(v[k] for v in vs).most_common(1)[0][0]
        off = _reads_running(prog, f) if f else None
        if off is not None:
            readers[k] = off
    memo, score = {}, Counter()
    for k in range(1, n):
        for v in vs:
            if not v[k]:
                continue
            near = _start_shape(prog, v[k], memo)[2][:60]
            far = [h for g in near[:8] for h in _start_shape(prog, g, memo)[2][:20]]     # Fallout: a base's base
            for g in [v[k]] + near + far:
                slots, stores, _calls = _start_shape(prog, g, memo)
                if len(slots) > 1 and slots[0] == k - 1 and readers.get(slots[1]) in stores:
                    score[k, slots[1]] += 1
                    break
    return score.most_common(1)[0][0] if score else None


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


def _installed(prog, by_vptr, call):
    """The class whose vtable the code after a constructor call puts in the object: an inlined subclass constructor
    calls its base's, then stores its own vtable (Star Wars: eight Vader modes built on one constructor). None when
    the next call comes first."""
    page = {}
    for i in range(1, 16):
        va = call + 4 * i
        w = prog.word(va)
        if w is None or (w & 0xFC000000) == 0x94000000:          # bl
            return None
        if (w & 0x9F000000) == 0x90000000:                       # adrp Xd
            imm = ((w >> 5 & 0x7FFFF) << 2) | (w >> 29 & 3)
            page[w & 31] = (va & ~0xFFF) + (((imm ^ 0x100000) - 0x100000) << 12)
            continue
        base = page.get(w >> 5 & 31)
        if base is None:
            continue
        if (w & 0xFFC00000) == 0xF9400000:                       # ldr Xt, [Xn, #imm]: the vtable from the GOT
            vt = prog.ptrs.get(base + (w >> 10 & 0xFFF) * 8)
        elif (w & 0xFFC00000) == 0x91000000:                     # add Xd, Xn, #imm: its address itself
            vt = base + (w >> 10 & 0xFFF)
        else:
            continue
        cls = by_vptr.get(vt) or by_vptr.get((vt or 0) + 16)
        if cls:
            return cls
    return None


def _cmode_vptrs(model):
    from . import stock_scan as S
    return {model[c]["vtable"] + 16: c for c in model
            if (model[c] or {}).get("vtable") and S.derives(model, c, "cmode")}


def settle_classes(prog, model, objs):
    """Gives each mode object of *objs* the class whose vtable it ends up with (:func:`_installed`)."""
    from . import stock_scan as S
    by_vptr = _cmode_vptrs(model)
    for o in objs:
        if o.get("class") and o.get("ctor_call") and S.derives(model, o["class"], "cmode"):
            o["class"] = _installed(prog, by_vptr, o["ctor_call"]) or o["class"]


def start_slots(prog, model, objs):
    """``(START slot, running slot)`` of the rule virtuals; (None, None) when they cannot be placed."""
    from . import stock_scan as S
    slot = _start_slot(prog, model)
    if slot is not None:
        return slot, _running_slot(prog, model, slot)
    classes = sorted({o["class"] for o in objs if o.get("class") and S.derives(model, o["class"], "cmode")})
    return _slots_by_shape(prog, model, classes) or (None, None)


def read(raw):
    """``{"table", "count", "start_slot", "can_slot", "running_slot", "modes": [(id, vptr, name)], "objs": {id: va}}`` from a
    Spike 3 game program's bytes, else None (a plain-C title, or a program the reader cannot place). ``table`` and
    ``count`` are None on a title with no rule table (Fallout, Transformers): its rows name each object instead."""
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
    classes = sorted({o["class"] for o in objs if o.get("class") and S.derives(model, o["class"], "cmode")})
    slot, running = start_slots(prog, model, objs)
    if slot is None:
        return None
    can = _can_slot(prog, model, classes, slot, running) if running is not None else None
    fw = set(C.FRAMEWORK)
    by_vptr = _cmode_vptrs(model)
    modes = []
    for o in objs:
        c = o.get("class")
        if c and o.get("ctor_call"):
            c = _installed(prog, by_vptr, o["ctor_call"]) or c
        if (not o.get("id")                              # no number, or 0: a base class, never started (PAD-2530)
                or not o.get("obj") or not c or c in fw or c.endswith("_null")
                or c == "cmode_generic"):            # the framework's fill-in, not a mode a player picks
            continue
        if not S.derives(model, c, "cmode"):
            continue
        vt = (model.get(c) or {}).get("vtable")
        if not vt:
            continue
        modes.append((o["id"], vt + 16, mode_name(c), o["obj"]))
    modes.sort()
    names = [m[2] for m in modes]
    for i, (rid, vptr, name, obj) in enumerate(modes):            # two of one class: numbered
        if names.count(name) > 1:
            modes[i] = (rid, vptr, "%s %d" % (name, names[:i + 1].count(name)), obj)
    return {"table": tab and tab[0], "count": tab and tab[1], "start_slot": slot, "can_slot": can, "running_slot": running,
            "modes": [m[:3] for m in modes], "objs": {m[0]: m[3] for m in modes}}


def mode_name(cls):
    """``cmode_story_bulbasaur_1`` -> ``Story Bulbasaur 1``: the class name as the player reads it."""
    s = re.sub(r"^cmode_", "", cls)
    return " ".join(w.upper() if w in ("ii", "iii", "iv") else w if w.isdigit() else w.capitalize()
                    for w in s.split("_") if w)


def port_lines(found):
    """The port's section for *found* (:func:`read`)."""
    out = ["# PAD-2141: the game's own modes, for PRACTICE MODE's start (spike3_rules.port_lines, from the game",
           "# program): the rule table, its length, the START virtual (Start(this)), then every mode"]
    placed = found.get("table") is None
    if not placed:
        out += ["data  stock_rule_table  0x%08x" % found["table"],
                "value stock_rule_count  %d" % found["count"]]
    out += slot_lines(found)
    for rid, vptr, name in found["modes"]:
        at = " @0x%08x" % found["objs"][rid] if placed else ""
        out.append("rule %-3d 0x%08x%s %s" % (rid, vptr, at, name))
    return out


def slot_lines(found):
    """The slots alone, for a port that already names its modes (``rule`` rows of the rule menu)."""
    out = ["value stock_slot_start  %d" % found["start_slot"]]
    if found.get("can_slot") is not None:
        out.append("value stock_slot_can  %d" % found["can_slot"])
    if found.get("running_slot") is not None:
        out.append("value stock_slot_running  %d" % found["running_slot"])
    return out
