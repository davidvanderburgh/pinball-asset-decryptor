"""PAD-2506: the starts of a Spike 3 (64-bit) title's own modes, as the runtime's ``block_*`` / ``place_*`` rows.

A mode of ours may hold a game mode off, run in its place, or wait until some are completed. The runtime does all of it
from the game mode's START (pad_mode_runtime.c ``block_arm``), which a port names as::

    site  block_start_<id>  <va> <word> <word>
    text  block_name_<id>   Vault Escape
    value place_audit_started_<id> / place_audit_completed_<id>   the audits the game counts it with

``<id>`` is the number the port's own mode list already gives it: the ``rule`` row's id (:mod:`.spike3_rules`) or the
``gmode_*_<n>`` row's (:mod:`.spike3_c_modes`).

No ``block_obj_<id>`` is written, so the runtime counts such a mode by its audits (its plain-C route). A C++ mode's
START is its own function on every title read, so it needs no object to be told apart. The runtime's object route reads
32-bit words and is Spike 2's.

Where the audits are read: on most C++ titles two virtuals of the mode return them (``mov w0, #id; ret``), found by the
names of what they return (:func:`_getters`). Star Wars (2025) has none, and a plain-C title has no objects: those are
matched by name (:func:`_by_name`).

Left out: multiballs (PAD-353: the balls are already on their way when the start is asked), starts several modes share
(AC/DC's songs: the game would be left with no song), and ids the runtime has no room for. The ones of those the game
counts as completed are written as ``text done_name_<n>`` / ``value done_audit_<n>``: a mode of ours can still wait for
them (PAD-747).
"""
import re
from collections import Counter

BEGIN = "# PAD-2506: the starts of the game's own modes (spike3_blocks, from the game program)"
END = "# PAD-2506 end"
#: BLOCK_IDS of pad_mode_runtime.c
IDS = 128
_RET = 0xD65F03C0
_STARTED, _COMPLETED = re.compile(r"_STARTED$|_STARTS$"), re.compile(r"_COMPLETED?S?$")


def _number(prog, f):
    """The number the function at *f* returns when that is all it does, else None."""
    w = prog.word(f)
    if w is None or prog.word(f + 4) != _RET:
        return None
    if (w & 0xFFE0001F) == 0x52800000:                           # mov w0, #n
        return (w >> 5) & 0xFFFF
    return 0 if w == 0x2A1F03E0 else None                        # mov w0, wzr


def _getters(prog, found, ids):
    """``(started slot, completed slot)``: the virtuals past START whose numbers are mostly audits named that way,
    next to each other; None when the title has none."""
    seen, right = {}, {}
    for _rid, vptr, _name in found["modes"]:
        for s in range(found["start_slot"], 110):
            f = prog.ptr(vptr + 8 * s)
            if not f or not prog.in_text(f):
                continue
            n = _number(prog, f)
            if not n:
                continue
            seen[s] = seen.get(s, 0) + 1
            for k, rx in enumerate((_STARTED, _COMPLETED)):
                if rx.search(ids.get(n, "")):
                    right[s, k] = right.get((s, k), 0) + 1
    best = None
    for s in seen:
        a, b = right.get((s, 0), 0), right.get((s + 1, 1), 0)
        if a >= 5 and b >= 5 and a * 2 > seen[s] and b * 2 > seen.get(s + 1, 0) and (best is None or a + b > best[0]):
            best = a + b, s, s + 1
    return best and best[1:]


def _by_name(key, ids):
    """``(started, completed)`` audit ids of the mode whose name in capitals is *key* (0 where there is none).
    Walking Dead writes some as ``MODE_<key>_...``, AC/DC its songs as ``<key>_MODE_...``."""
    def one(*ends):
        want = {"AUD_%s_%s" % (k, e) for e in ends for k in (key, "MODE_" + key, key + "_MODE")}
        hit = [i for i, n in ids.items() if n in want]
        return hit[0] if len(hit) == 1 else 0
    return one("STARTED", "START"), one("COMPLETED", "COMPLETE")


def _key(name):
    return re.sub(r"[^A-Z0-9]+", "_", name.upper().replace("'", "")).strip("_")


def read(raw, songs=()):
    """``(modes, extra)``: the modes a mode of ours may hold off, ``[dict(id, name, start, started, completed)]`` in id
    order, and ``[(name, completed audit)]`` of the ones only their completion is offered for. *songs* are the names of
    AC/DC's songs (the port's ``gmode_song`` rows: a table the game fills at boot, not in the program)."""
    from . import spike3_c_modes, spike3_rules, stock_scan64, stock_scan_c as SC
    prog = stock_scan64.Program64(raw)
    prog._ensure()
    _names, ids, _rec = SC.audit_ids(prog)
    out = []
    found = spike3_rules.read(raw)
    if found:
        slots = _getters(prog, found, ids)
        for rid, vptr, name in found["modes"]:
            start = prog.ptr(vptr + 8 * found["start_slot"])
            if slots:
                started, completed = (_number(prog, prog.ptr(vptr + 8 * s)) or 0 for s in slots)
            else:
                started, completed = _by_name(_key(name), ids)
            out.append(dict(id=rid, name=name, start=start, started=started, completed=completed))
    else:
        for n, m in enumerate(spike3_c_modes.read(raw), 1):
            started, completed = _by_name(m["key"], ids)
            out.append(dict(id=n, name=m["name"], start=m["start"], started=started, completed=completed))
    shared = Counter(m["start"] for m in out)

    def held(m):
        return (m["start"] and m["id"] < IDS and shared[m["start"]] == 1 and "multiball" not in m["name"].lower())
    extra = [(m["name"], m["completed"]) for m in out if m["completed"] and not held(m)]
    extra += [(n, _by_name(_key(n), ids)[1]) for n in songs]
    return [m for m in out if held(m)], [x for x in extra if x[1]]


def port_lines(modes, extra, word):
    """The port's block for :func:`read`'s answer; *word* reads a word of the program."""
    out = [BEGIN,
           "# A mode of ours holds these off, runs in the place of one, or waits until some are completed. The audits",
           "# are the game's own count of each: started, completed."]
    for m in modes:
        out.append("site  block_start_%-3d  0x%08x 0x%08x 0x%08x" % (m["id"], m["start"], word(m["start"]), word(m["start"] + 4)))
        out.append("text  block_name_%-3d   %s" % (m["id"], m["name"]))
        for k in ("started", "completed"):
            if m[k]:
                out.append("value place_audit_%s_%d  %d" % (k, m["id"], m[k]))
    if extra:
        out.append("# modes the game counts as completed whose start is not held off (multiballs, songs): only waited for")
    for n, (name, audit) in enumerate(extra):
        out += ["text  done_name_%-3d    %s" % (n, name), "value done_audit_%d  %d" % (n, audit)]
    return out + [END]


def apply(port_path, raw):
    """Write (or rewrite) the block into the port, in its own line ends; returns the modes."""
    from . import stock_scan64
    with open(port_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()
    names = dict(re.findall(r"(?m)^text\s+gmode_name_(\d+)\s+(.*?)\s*$", text))
    modes, extra = read(raw, [names[n] for n in re.findall(r"(?m)^value\s+gmode_song_(\d+)\s", text) if n in names])
    if not modes:
        raise ValueError("no modes found")
    nl = "\r\n" if "\r\n" in text else "\n"
    if BEGIN in text:
        a = text.index(BEGIN)
        b = text.index(END, a) + len(END)
        text = text[:a].rstrip("\r\n") + nl + text[b:].lstrip("\r\n")
    if re.search(r"(?m)^(site\s+block_start_|text\s+done_name_)\d", text):
        raise ValueError("the port already names its modes' starts another way")
    prog = stock_scan64.Program64(raw)
    text = text.rstrip("\r\n") + nl + nl.join(port_lines(modes, extra, prog.word)) + nl
    with open(port_path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return modes
