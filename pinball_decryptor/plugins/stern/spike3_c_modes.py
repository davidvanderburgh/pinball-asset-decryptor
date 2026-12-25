"""The game modes of a Spike 3 title written in plain C, read from its program (PAD-2379).

Star Wars (the Comic Edition), The Walking Dead and AC/DC have no mode objects: a mode is a function that starts it,
and a game flag or a process that is there while it runs. What each has, and where it is read:

* its start: the function that counts ``AUD_<MODE>_STARTED`` (:mod:`stock_scan_c`, as on Spike 2). One that is never
  called but handed to the process maker is the mode's process; its start is then the function that makes it;
* its running test: the game flag named ``FG_<MODE>_ACTIVE``, else the process its start makes first;
* what must be lit: the flag the start turns away without (Walking Dead's Horde and Bicycle Girl), or the mode
  object's byte per player (All Out War);
* what it is called with: its one object where it has one; a jackpot value where the caller passes one.

The rows (:func:`port_lines`) are the runtime's ``gmode`` route (pad_mode_runtime.c). They are not ``block_*`` rows:
the runtime hooks every ``block_start_<n>`` a port places, to keep that mode from starting.

AC/DC's songs are a table the game fills at boot: ``tools/spike3_emu/acdc_songs.py`` reads that one.
"""
import re

import numpy as np

from . import stock_scan_c as SC

BEGIN = "# PAD-2379: the game's own modes (spike3_c_modes, from the game program)"
END = "# PAD-2379 end"
#: what a mode that is handed a jackpot to begin with gets: the figure Star Wars passes its own final multiball
JACKPOT = 250000
#: counted like a mode and no mode: awards in one, or a start that needs what only a long game collects (AC/DC's
#: cannon sequence plays the awards of the songs finished before it, and refuses with none)
NOT_MODES = re.compile(r"_AWARDS$|^ALL_MAIN_MODES$|^REQUESTS$|^VIP_PASSES$|^CANNON_SEQUENCE$|^ENCORE$")
_SMALL = {"of", "the", "a"}
_LOUD = {"TNT", "CDC"}


def _imm(w):
    """``(register, number)`` of a ``mov wN, #n``, else None."""
    return (w & 31, (w >> 5) & 0xFFFF) if w & 0xFFE00000 == 0x52800000 else None


def _branch(prog, va):
    """The target of a ``bl`` or ``b`` at *va*, else None."""
    w = prog.word(va)
    if w is None or w >> 26 not in (0x25, 5):
        return None
    d = w & 0x3FFFFFF
    return va + 4 * (d - (1 << 26) if d >> 25 else d)


def _calls(prog, f, reach=200):
    """``[(place, target, {register: number})]``: *f*'s calls, with the plain numbers in its registers at each."""
    out, regs = [], {}
    end = min(prog.next_start(f), f + 4 * reach)
    for va in range(f, end, 4):
        w = prog.word(va) or 0
        m = _imm(w)
        if m:
            regs[m[0]] = m[1]
            continue
        if w >> 26 == 0x25:
            out.append((va, _branch(prog, va), dict(regs)))
            regs = {r: n for r, n in regs.items() if r >= 19}
        elif w & 31 in regs and w & 0x1C000000 in (0x10000000, 0x08000000, 0x18000000) and w >> 24 != 0x37:
            regs.pop(w & 31, None)
    return out


def _const(prog, va, reg, back=10):
    """The address ``adrp`` + ``add`` leave in *reg* just before *va*, else None."""
    low = None
    for k in range(1, back):
        w = prog.word(va - 4 * k) or 0
        if low is None:
            if w & 0xFFC00000 == 0x91000000 and w & 31 == reg:
                low, reg = (w >> 10) & 0xFFF, (w >> 5) & 31
            elif w >> 26 == 0x25 or (w & 31 == reg and w & 0x1F000000 in (0x0A000000, 0x0B000000, 0x12000000)):
                return None
    if low is None:
        return None
    for k in range(1, 40):
        w = prog.word(va - 4 * k) or 0
        if w & 0x9F000000 == 0x90000000 and w & 31 == reg:
            page = ((w >> 5) & 0x7FFFF) << 2 | (w >> 29) & 3
            page -= (1 << 21) if page >> 20 else 0
            return (((va - 4 * k) >> 12) + page << 12) + low
    return None


def _starts(prog, names, ids):
    """``{function: mode key}``: the function that counts each mode's start audit."""
    add = SC.find_audit_add(prog, ids)
    by_name = {n: i for i, n in ids.items()}
    words = np.frombuffer(prog.b[:len(prog.b) // 4 * 4], dtype="<u4")
    out = {}
    for key, name in SC.mode_audits(names):
        i = by_name.get(name)
        if i is None or not add or NOT_MODES.search(key):
            continue
        for k in np.nonzero(words == (0x52800000 | i << 5))[0]:
            va = prog.off2va(int(k) * 4)
            if va is None:
                continue
            for j in range(1, 8):
                t = _branch(prog, va + 4 * j)
                if t is not None:
                    if t == add:
                        out.setdefault(prog.func_start(va), key)
                    break
    return out


def _flag_of(key, flags):
    """The number of the flag that is up while mode *key* runs, by its name."""
    short = [key, key.rstrip("S"), re.sub(r"_MULTIBALL$", "", key),
             re.sub(r"^FINAL_MULTIBALL$", "FM", key)]
    for k in short:
        for form in ("FG_%s_ACTIVE", "FG_%s_MODE_ACTIVE", "FG_%s_MULTIBALL_ACTIVE"):
            if form % k in flags:
                return flags[form % k]
    return None


def mode_name(key):
    """``BICYCLE_GIRL`` -> ``Bicycle Girl``."""
    words = key.split("_")
    return " ".join(w if w in _LOUD else w.lower() if i and w.lower() in _SMALL else w.capitalize()
                    for i, w in enumerate(words))


def _object(prog, start, calls_of):
    """All Out War's shape: the start is called on one static object, asks a function of that object whether the
    player's byte is lit, and other modes' starts read the object's running byte. ``{obj, built, lit, on}`` or None."""
    obj = None
    for va in calls_of(start):
        obj = _const(prog, va, 0)
        if obj:
            break
    if not obj:
        return None
    first = _calls(prog, start, 12)
    lit = on = None
    if first:
        f = first[0][1]
        for va in range(f, min(prog.next_start(f), f + 80), 4):
            w = prog.word(va) or 0
            if w & 0xFFC00000 == 0x39400000 and lit is None:       # ldrb w0, [x0, #n]: the player's byte
                lit = obj + ((w >> 10) & 0xFFF)
    seen = {}
    for site in prog.address_sites(obj):
        w = prog.word(site[1] + 4) or 0
        if w & 0xFFC00000 == 0x39400000:
            seen[(w >> 10) & 0xFFF] = seen.get((w >> 10) & 0xFFF, 0) + 1
    if seen:
        on = obj + max(seen, key=seen.get)
    return dict(obj=obj, built=obj - 8, lit=lit, on=on) if lit and on else None


def _left(prog, start):
    """The address of player 1's "how many still to go" byte, when the first thing *start* asks is whether that count
    is 0 (AC/DC's Album, Jam and Tour Multiball); else None."""
    calls = _calls(prog, start)
    if not calls:
        return None
    f = calls[0][1]
    for va in range(f, min(prog.next_start(f), f + 60) - 24, 4):
        page, add, less, at, load, test, no = (prog.word(va + 4 * i) or 0 for i in range(7))
        if (page & 0x9F000000 == 0x90000000 and add & 0xFFC00000 == 0x91000000      # adrp + add: the object
                and less == 0x51000400                                              # sub w0, w0, #1: the player
                and at & 0xFFE0FC00 == 0x8B20C000                                   # add x0, xN, w0, sxtw
                and load & 0xFFC003FF == 0x39400000                                 # ldrb w0, [x0, #n]
                and test & 0xFF00001F == 0x34000000 and no == 0x52800000):          # cbz w0, on; else answer 0
            obj = _const(prog, va + 8, add & 31)
            return obj + ((load >> 10) & 0xFFF) if obj else None
    return None


def _is_code(prog, va):
    """Whether *va* is where a function begins (what a process maker is handed)."""
    return bool(va) and prog.in_text(va) and prog.func_start(va) == va


def read(raw):
    """``[mode]`` in the audits' order, each ``dict(key, name, start, flag|proc|on, light, arg, obj, built, lit, left)``.
    Raises ValueError when the program is not a plain-C one."""
    from . import stock_scan64
    prog = stock_scan64.Program64(raw)
    prog._ensure()
    names, ids, _ = SC.audit_ids(prog)
    flags = {n: i for i, n in enumerate(SC.name_array(prog, b"FG_") or []) if n}
    if not flags:
        raise ValueError("not a plain-C program")

    def calls_of(f):
        return [int(v) for v in _callers(prog, f)]

    out = []
    for f, key in _starts(prog, names, ids).items():
        if not calls_of(f):                                         # the mode's process? its start makes it
            made = _made_by(prog, f)
            if len(made) == 1:
                f = made.pop()
        m = dict(key=key, name=mode_name(key), start=f)
        calls = _calls(prog, f)
        flag = _flag_of(key, flags)
        if flag is not None:
            m["flag"] = flag
        else:
            procs = [r[0] for va, _, r in calls if r.get(0) and _is_code(prog, _const(prog, va, 1))]
            if procs:
                m["proc"] = procs[0]
        # lit: the first call asks for a flag named ..._LIT, and the mode starts only with it
        if calls:
            n = calls[0][2].get(0)
            if n is not None and [k for k, i in flags.items() if i == n and k.endswith("_LIT")]:
                m["light"] = n
        if "flag" not in m and "proc" not in m:
            o = _object(prog, f, calls_of)
            if not o:
                continue
            m.update(o)
        elif _takes_value(prog, f):
            m["arg"] = JACKPOT
        left = _left(prog, f)
        if left:
            m["left"] = left
        out.append(m)
    return out


def _callers(prog, f):
    """The places that call *f*."""
    words = np.frombuffer(prog.b[:len(prog.b) // 4 * 4], dtype="<u4")
    at = np.nonzero((words >> 26 == 0x25) | (words >> 26 == 5))[0]
    d = (words[at] & 0x3FFFFFF).astype(np.int64)
    d[d >= 1 << 25] -= 1 << 26
    base = f - prog.va2off(f)                                       # one code segment: file place + base
    va = at.astype(np.int64) * 4 + base
    return va[va + 4 * d == f]


def _made_by(prog, f):
    """The functions that hand *f* to the process maker (its second argument, a process number the first). A mode
    that is only in a table of functions is called from there: no maker, and it is its own start."""
    out = set()
    for site in prog.address_sites(f):
        for va in range(site[1], site[1] + 24, 4):
            if (prog.word(va) or 0) >> 26 == 0x25:
                if _const(prog, va, 1) == f:
                    out.add(prog.func_start(va))
                break
    return out


def _takes_value(prog, f):
    """Whether *f* keeps what it is handed in x0 (a jackpot) before its first call."""
    for va in range(f, f + 4 * 14, 4):
        w = prog.word(va) or 0
        if w & 0xFFFFFFE0 == 0xAA0003E0:                            # mov xN, x0
            return True
        if w >> 26 == 0x25 or _imm(w) and _imm(w)[0] == 0:
            return False
    return False


def port_lines(modes, word):
    """The port's rows for *modes*; *word(va)* reads the program (a ``site`` row carries its first two words)."""
    out = [BEGIN,
           "# gmode_start: starts it. It runs while its flag is up, its process is there, or its byte is set (gmode_on).",
           "# gmode_light / gmode_lit: what the start asks to be lit first. gmode_arg / gmode_obj: what it is called with",
           "# gmode_left: how many the player still has to collect first (a byte per player, 0 lets it start)"]
    for n, m in enumerate(modes, 1):
        out += ["text  gmode_name_%d  %s" % (n, m["name"]),
                "site  gmode_start_%d  0x%08x 0x%08x 0x%08x" % (n, m["start"], word(m["start"]), word(m["start"] + 4))]
        for k in ("flag", "proc", "light", "arg"):
            if m.get(k) is not None:
                out.append("value gmode_%s_%d  %d" % (k, n, m[k]))
        for k in ("on", "obj", "built", "lit", "left"):
            if m.get(k) is not None:
                out.append("data  gmode_%s_%d  0x%08x" % (k, n, m[k]))
    return out + [END]


def apply(port_path, raw):
    """Write (or rewrite) the block into the port, in its own line ends; returns the modes."""
    from . import stock_scan64
    with open(port_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    modes = read(raw)
    if not modes:
        raise ValueError("no modes found")
    prog = stock_scan64.Program64(raw)
    nl = "\r\n" if "\r\n" in text else "\n"
    if BEGIN in text:
        a = text.index(BEGIN)
        b = text.index(END, a) + len(END)
        text = text[:a].rstrip("\r\n") + nl + text[b:].lstrip("\r\n")
    text = text.rstrip("\r\n") + nl + nl.join(port_lines(modes, prog.word)) + nl
    with open(port_path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return modes
