"""PAD-2711: blocks of the user's own ("My blocks"), for every maker whose modes are made of blocks.

An own block is a named stack with up to :data:`MAX_INPUTS` inputs::

    {"id": "pay_3f2a", "name": "Pay", "help": "Scores, and counts it.",
     "inputs": [{"n": 1, "name": "points", "kind": "num", "value": {"k": "num", "v": 1000}}],
     "do": [{"op": "score", "points": {"k": "input", "n": 1}}],
     "vars": [], "timers": [], "shows": [], "menus": []}

A mode calls it with ``{"op": "my", "block": "pay_3f2a", "in1": <value>}``. In the stack a number input is the value
``{"k": "input", "n": 1}``; a shot or sound input is the text ``"@in2"`` where a shot's or a sound's name goes. An
input keeps its number ``n`` for good, so taking one out does not shift the others in the modes that call the block.

**A mode carries the own blocks it uses**, in its program's ``my_blocks``, so every way a mode travels (copied, saved as
text, in a mod pack, sent to a machine) takes them along and the build tools need no other file. The project keeps them
all in :data:`LIBRARY_NAME`, in the folder that holds the modes: what the palette offers, used or not.

**A call is expanded, not compiled** (:func:`expand`): it becomes an If that is always true with the block's stack in
it. Every maker's translator and check already handles an If, and the rows after it keep their place, so what is said
of a row outside is still said of that row. The If keeps the block's id in ``_my``; :func:`call_path` leads a place
inside it back to the call, the row the user sees.

Only what reads a mode to build, check or play it expands. What loads and saves it for the editor must not: the calls
would be lost.
"""
import copy
import json
import os
import re

LIBRARY_NAME = "my_blocks.json"
_TMP = LIBRARY_NAME + ".tmp"
#: a file of own blocks saved for another project
FILE_KIND = "pad-my-blocks"
FILE_SUFFIX = ".myblocks.json"
KEY = "my_blocks"
OP = "my"

MAX_BLOCKS = 100            # in one library
MAX_INPUTS = 4
MAX_N = 9                   # the highest number an input may have (it is one digit in a mode's text)
MAX_NAME = 40
MAX_HELP = 160
INPUT_NAME = 24
MAX_EXPANDED = 5000         # blocks one mode may grow to; the translators' own limits are far lower
KINDS = {"num": "a number", "shot": "a shot", "sound": "a sound"}
#: the named things of a mode that a block's stack may use; one the mode lacks is added when the call is expanded
CARRIED = ("vars", "timers", "shows", "menus")

ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,47}$")
_REF_RE = re.compile(r"^@in([1-%d])$" % MAX_N)
_IN_RE = re.compile(r"^in([1-%d])$" % MAX_N)
_TRUE = {"k": "cmp", "op": "=", "a": {"k": "num", "v": 1}, "b": {"k": "num", "v": 1}}


def is_library_file(name):
    """Whether a file name is this module's, for the walks that must not take it for a mode."""
    return os.path.basename(str(name or "")).lower() in (LIBRARY_NAME, _TMP)


# ---- the shape --------------------------------------------------------------------------------
def _text(v, most):
    return " ".join(v.split())[:most].strip() if isinstance(v, str) else ""


def clean_def(raw):
    """One definition with every key there and of its kind, or None when it has no id, name or stack."""
    if not isinstance(raw, dict) or not isinstance(raw.get("do"), list):
        return None
    ident, name = raw.get("id"), _text(raw.get("name"), MAX_NAME)
    if not isinstance(ident, str) or not ID_RE.match(ident) or not name:
        return None
    inputs, ns = [], set()
    for n in (raw.get("inputs") if isinstance(raw.get("inputs"), list) else [])[:MAX_INPUTS]:
        n = n if isinstance(n, dict) else {}
        kind = n.get("kind") if n.get("kind") in KINDS else "num"
        value = copy.deepcopy(n.get("value"))
        if kind == "num" and not isinstance(value, dict):
            value = {"k": "num", "v": value if isinstance(value, int) and not isinstance(value, bool) else 0}
        elif kind != "num" and not isinstance(value, str):
            value = ""
        num = n.get("n")
        if not isinstance(num, int) or isinstance(num, bool) or not 1 <= num <= MAX_N or num in ns:
            num = next(x for x in range(1, MAX_N + 1) if x not in ns)
        ns.add(num)
        inputs.append({"n": num, "name": _text(n.get("name"), INPUT_NAME) or "input %d" % num,
                       "kind": kind, "value": value})
    out = {"id": ident, "name": name, "help": _text(raw.get("help"), MAX_HELP), "inputs": inputs,
           "do": [copy.deepcopy(b) for b in raw["do"] if isinstance(b, dict)]}
    for key in CARRIED:
        have = raw.get(key) if isinstance(raw.get(key), list) else []
        out[key] = [copy.deepcopy(v) for v in have if isinstance(v, dict) and _name(v)]
    return out


def clean(raw):
    """``raw`` (anything a file held) as a list of definitions, each id once."""
    raw = raw.get("blocks") if isinstance(raw, dict) else raw
    out, ids = [], set()
    for d in raw if isinstance(raw, list) else ():
        d = clean_def(d)
        if d and d["id"] not in ids and len(out) < MAX_BLOCKS:
            ids.add(d["id"])
            out.append(d)
    return out


def _name(v):
    return str(v.get("name") or "").strip()


def new_id(name, taken=()):
    """An id for a new block: its name and four random letters, so two projects' blocks of one name stay two."""
    stem = re.sub(r"[^a-z0-9]+", "_", str(name or "").lower()).strip("_")[:32]
    stem = stem if stem[:1].isalpha() else ("b_" + stem).strip("_")
    while True:
        ident = "%s_%s" % (stem, os.urandom(2).hex())
        if ident not in taken:
            return ident


def free_name(name, taken):
    """*name*, or "name 2", "name 3"... when *taken* has it (whatever its capitals)."""
    have = {str(t).casefold() for t in taken}
    out, n = name, 2
    while out.casefold() in have:
        out = "%s %d" % (name[:MAX_NAME - 4].rstrip(), n)
        n += 1
    return out


def offered(mfr):
    """Can this maker's modes use blocks of the user's own?"""
    from . import block_watch
    return block_watch.offered(mfr)         # every maker whose modes are made of blocks


# ---- what a program uses ----------------------------------------------------------------------
def _calls(x):
    """Every call in a stack, inside its Ifs too."""
    for b in x if isinstance(x, list) else ():
        if isinstance(b, dict):
            if b.get("op") == OP:
                yield b
            for arm in ("then", "else"):
                yield from _calls(b.get(arm))


def _program_calls(program):
    scripts = program.get("scripts") if isinstance(program, dict) else None
    for s in scripts if isinstance(scripts, list) else ():
        if isinstance(s, dict):
            yield from _calls(s.get("do"))


def _ids(calls):
    return list(dict.fromkeys(b["block"] for b in calls if isinstance(b.get("block"), str)))


def used_ids(program, defs=None):
    """The ids of the own blocks a program calls, those called inside them too, in the order they are met."""
    by = {d["id"]: d for d in (clean(program.get(KEY)) if defs is None else defs)} if isinstance(program, dict) else {}
    out = _ids(_program_calls(program))
    for i in out:                                   # grows as it is read
        out += [n for n in _ids(_calls(by[i]["do"])) if n not in out] if i in by else []
    return out


def embed(program, library=()):
    """*program* carrying exactly the own blocks it uses: its own copy of each, or the *library*'s where it has none.
    Changes ``my_blocks`` in place (gone when none is used) and returns the program."""
    defs = {d["id"]: d for d in clean(library)}
    defs.update((d["id"], d) for d in clean(program.get(KEY)))
    used = [copy.deepcopy(defs[i]) for i in used_ids(program, defs.values()) if i in defs]
    stacks = [s.get("do") for s in program.get("scripts") or () if isinstance(s, dict)] + [d["do"] for d in used]
    for b in [b for s in stacks for b in _calls(s) if b.get("block") in defs]:
        ns = {i["n"] for i in defs[b["block"]]["inputs"]}
        for k in [k for k in b if _IN_RE.match(k) and int(k[2:]) not in ns]:
            del b[k]                                # the value of an input the block no longer has
    if used:
        program[KEY] = used
    else:
        program.pop(KEY, None)
    return program


def uses(programs, library=()):
    """``{id: [the keys of the modes that use it]}`` of ``{key: program}``."""
    library, out = clean(library), {}
    for key, program in programs.items():
        for i in used_ids(program, library + clean(program.get(KEY))):
            out.setdefault(i, []).append(key)
    return out


# ---- a mode as it is built --------------------------------------------------------------------
class _TooBig(Exception):
    pass


def _filled(x, values):
    """*x* (a stack or a part of one) copied with every input replaced by its value."""
    if isinstance(x, dict):
        if x.get("k") == "input":
            v = values.get(x.get("n"))
            return copy.deepcopy(v) if isinstance(v, dict) else {"k": "num", "v": 0}
        out = {k: _filled(v, values) for k, v in x.items()}
        if x.get("op") == "callout" and _REF_RE.match(str(x.get("role") or "")) and out["role"].isdigit():
            out["id"] = int(out.pop("role"))        # a callout of the game's that has a number and no role
        return out
    if isinstance(x, list):
        return [_filled(v, values) for v in x]
    m = _REF_RE.match(x) if isinstance(x, str) else None
    if m:
        v = values.get(int(m.group(1)))
        return v if isinstance(v, str) else ""
    return x


def expand(program, wrong=None):
    """*program* with each call of an own block replaced by the block's stack, its inputs filled in, and the variables,
    timers, shows and menus the stack needs added where the mode has none of that name. The very same object comes back
    when there is nothing to do. *wrong*, a list, is given ``(path, sentence)`` for each call that cannot be made."""
    if not isinstance(program, dict) or not (KEY in program or any(True for _b in _program_calls(program))):
        return program
    defs = {d["id"]: d for d in clean(program.get(KEY))}
    out = {k: copy.deepcopy(v) for k, v in program.items() if k != KEY}
    wrong = wrong if wrong is not None else []
    met, count = [], [0]

    def one(b, at, inside):
        d = defs.get(b.get("block")) if isinstance(b.get("block"), str) else None
        body = []
        if d is None:
            wrong.append((at, "This mode uses one of your blocks that is not in this project any more. "
                              "Take it out, or load the block again."))
        elif d["id"] in inside:
            wrong.append((at, "Your block %s uses itself, so it would never end." % d["name"]))
        else:
            values = {}
            for i in d["inputs"]:
                n = i["n"]
                v = b.get("in%d" % n)
                values[n] = v if isinstance(v, dict if i["kind"] == "num" else str) and v else i["value"]
                if i["kind"] != "num" and not values[n]:
                    wrong.append((at, "Your block %s has no %s picked for %s." % (d["name"], i["kind"], i["name"])))
            if d["id"] not in met:
                met.append(d["id"])
            body = stack(_filled(d["do"], values), at, inside + (d["id"],))
        return {"op": "if", "cond": copy.deepcopy(_TRUE), "then": body, "else": None, "_my": str(b.get("block") or "")}

    def stack(blocks, at, inside):
        """*at*: the path of the stack, or inside an own block the path of its call (what the user can see)."""
        res = []
        for i, b in enumerate(blocks):
            here = at if inside else at + [i]
            count[0] += 1
            if count[0] > MAX_EXPANDED:
                raise _TooBig()
            if isinstance(b, dict) and b.get("op") == OP:
                b = one(b, here, inside)
            elif isinstance(b, dict):
                for arm in ("then", "else"):
                    if isinstance(b.get(arm), list):
                        b[arm] = stack(b[arm], at if inside else here + [arm], inside)
            res.append(b)
        return res

    for i, s in enumerate(out.get("scripts") if isinstance(out.get("scripts"), list) else []):
        if isinstance(s, dict) and isinstance(s.get("do"), list):
            try:
                s["do"] = stack(s["do"], ["scripts", i, "do"], ())
            except _TooBig:
                s["do"] = []
                wrong.append((["scripts", i, "hat"], "Your own blocks make this mode too big: over %d blocks once each "
                                                     "is put in its place." % MAX_EXPANDED))
                break
    for ident in met:
        for key in CARRIED:
            have = out.get(key) if isinstance(out.get(key), list) else []
            names = {_name(v).lower() for v in have if isinstance(v, dict)}
            more = [copy.deepcopy(v) for v in defs[ident][key] if _name(v).lower() not in names]
            if more:
                out[key] = have + more
    return out


def inlined(program):
    """:func:`expand`, with each stack put straight where its call was: for words about the mode (its rules sheet, what
    counts as the same rules). The rows after a call are not where the editor has them."""
    flat = expand(program)
    if flat is program:
        return program

    def stack(blocks):
        out = []
        for b in blocks:
            if isinstance(b, dict):
                for arm in ("then", "else"):
                    if isinstance(b.get(arm), list):
                        b[arm] = stack(b[arm])
                if "_my" in b:
                    out += b["then"]
                    continue
            out.append(b)
        return out
    for s in flat.get("scripts") if isinstance(flat.get("scripts"), list) else []:
        if isinstance(s, dict) and isinstance(s.get("do"), list):
            s["do"] = stack(s["do"])
    return flat


def call_path(program, path):
    """A place in ``expand(program)`` as a place in *program*: cut at the call it is inside of."""
    x, out = program, []
    for p in path:
        try:
            x = x[p]
        except (KeyError, IndexError, TypeError):
            return list(path)                       # not a place in the program: as it was given
        out.append(p)
        if isinstance(x, dict) and x.get("op") == OP:
            return out
    return out


def _row_marks():
    try:
        from . import row_marks
    except ImportError:         # loaded by its path (the build tools): from its own file
        import importlib.util as ilu
        spec = ilu.spec_from_file_location("pad_row_marks",
                                           os.path.join(os.path.dirname(os.path.abspath(__file__)), "row_marks.py"))
        row_marks = ilu.module_from_spec(spec)
        spec.loader.exec_module(row_marks)
    return row_marks


def problems(program, check, marks=None):
    """What stops *program* being built: its calls that cannot be made, then ``check(expanded, marks)``, the maker's own
    list. A line about a row inside an own block is said of the call, and names the block. *marks* as in
    core/row_marks.py."""
    wrong = []
    flat = expand(program, wrong)
    if flat is program:
        return check(program, marks)
    row_marks = _row_marks()
    names = {d["id"]: d["name"] for d in clean(program.get(KEY))}
    rows = []
    check(flat, rows)
    mine = []
    for path, text in wrong:
        mine.append({"text": text, "paths": [path]})
    for r in rows:
        paths, inside = [], []
        for p in r["paths"]:
            to = call_path(program, p)
            if to not in paths:
                paths.append(to)
            inside.append(_at(program, to).get("block") if len(to) < len(p) else None)
        block = names.get(inside[0]) if inside and inside[0] and len(set(inside)) == 1 else None
        mine.append({"text": "%s (in your block %s)" % (r["text"], block) if block else r["text"], "paths": paths})
    out = []
    at = {}
    for r in mine:
        for p in r["paths"] or [None]:
            if p is not None:
                at[len(out)] = p
            out.append(r["text"])
    rows = row_marks.marks_of(out, at)
    if marks is not None:
        marks.extend(rows)
    return [r["text"] for r in rows]


def _at(program, path):
    x = program
    for p in path:
        x = x[p]
    return x if isinstance(x, dict) else {}


# ---- the project's library --------------------------------------------------------------------
def load(folder):
    """The own blocks kept in *folder* (the one that holds the modes); none when there is no file or it does not read."""
    try:
        with open(os.path.join(folder, LIBRARY_NAME), encoding="utf-8-sig") as f:
            return clean(json.load(f))
    except (OSError, ValueError, TypeError, RecursionError):
        return []


def save(folder, blocks):
    """Write the library (none: take the file away). The folder must be there."""
    path = os.path.join(folder, LIBRARY_NAME)
    blocks = clean(blocks)
    if not blocks:
        if os.path.isfile(path):
            os.unlink(path)
        return blocks
    from .audio_slots import replace_with_retry
    tmp = os.path.join(folder, _TMP)
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump({"blocks": blocks}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    replace_with_retry(tmp, path)
    return blocks


def merged(library, blocks):
    """*library* with *blocks* in it: one of the same id is replaced, a new one goes last."""
    library, blocks = clean(library), clean(blocks)
    new = {d["id"]: d for d in blocks}
    return [new.pop(d["id"], d) for d in library] + list(new.values())


def refreshed(program, library):
    """``(program, changed)``: the library's version of each own block the program uses (it wins)."""
    have = clean(program.get(KEY)) if isinstance(program, dict) else []
    if not have and not any(True for _b in _program_calls(program)):
        return program, False
    out = dict(program)
    out[KEY] = merged(have, [d for d in clean(library)])
    embed(out, library)
    return out, clean(out.get(KEY)) != have


#: what a stack names, by the list of the mode it is in
def _needs(x, need):
    """*need* (``{carried list: set of lower-case names}``) with every variable, timer, menu and show *x* names."""
    if isinstance(x, list):
        for v in x:
            _needs(v, need)
    elif isinstance(x, dict):
        def add(key, name):
            if isinstance(name, str) and name.strip():
                need[key].add(name.strip().lower())
        if "k" not in x and x.get("op") in ("set", "change"):
            add("vars", x.get("var"))
        if x.get("k") == "var":
            add("vars", x.get("name"))
        add("timers", x.get("timer"))
        add("menus", x.get("menu"))
        if x.get("op") == "show" and x.get("show") == "mine":
            add("shows", x.get("name"))
        for v in x.values():
            _needs(v, need)
    return need


def capture(program):
    """Each block the program carries, given the mode's own variables, timers, shows and menus its stack names, so a
    mode that uses it later can be given them. An entry it has already stays as it is: two modes that keep a variable
    differently do not write over each other. Changes ``my_blocks`` in place and returns the program."""
    blocks = clean(program.get(KEY))
    for d in blocks:
        need = _needs(d["do"], {key: set() for key in CARRIED})
        for key in CARRIED:
            kept = [v for v in d[key] if _name(v).lower() in need[key]]
            have = {_name(v).lower() for v in kept}
            mine = program.get(key) if isinstance(program.get(key), list) else []
            for v in mine:
                if isinstance(v, dict) and _name(v).lower() in need[key] - have:
                    have.add(_name(v).lower())
                    kept.append(copy.deepcopy(v))
            d[key] = kept
    if blocks:
        program[KEY] = blocks
    return program


def _same(a, b):
    """Two definitions that do the same thing under the same words, whatever their ids and a number after the name."""
    stem = lambda d: re.sub(r" \d+$", "", d["name"]).casefold()        # noqa: E731
    return stem(a) == stem(b) and all(a[k] == b[k] for k in a if k not in ("id", "name"))


def settle(library, programs):
    """The project's blocks and modes made to agree: ``(library, {key: the program as it must be saved})``.
    *programs* is ``{key: program}`` of every mode. A mode may have come from another project, from a backup or from
    another person, with blocks the library lacks or has otherwise. One it lacks joins it. One it has otherwise replaces
    the library's when no mode here still uses that; else it becomes a block of its own ("Pay 2"), so no mode changes
    what it does."""
    library = clean(library)
    carried = {key: clean(p.get(KEY)) for key, p in programs.items() if isinstance(p, dict) and KEY in p}
    by = {d["id"]: d for d in library}
    versions = {}
    for blocks in carried.values():
        for d in blocks:
            versions.setdefault(d["id"], []).append(d)
    for ident, ds in versions.items():
        if ident not in by or by[ident] not in ds:
            library = merged(library, [ds[0]])
    changed = {}
    for key, blocks in carried.items():
        by = {d["id"]: d for d in library}
        if all(by.get(d["id"]) == d for d in blocks):
            continue
        program, library = adopt(library, programs[key])
        changed[key] = program
    return library, changed


def _renamed(x, ids):
    """*x* with every call of a block in *ids* calling its new id (in place)."""
    for b in _calls(x):
        b["block"] = ids.get(b.get("block"), b.get("block"))


def adopt(library, program):
    """A mode that came from elsewhere, into a project that has *library*: ``(program, library)``. A block the library
    lacks joins it. One it has under the same id with other contents becomes a block of its own ("Pay 2"), so neither
    the mode that came nor the ones that were here change what they do."""
    blocks = clean(program.get(KEY)) if isinstance(program, dict) else []
    if not blocks:
        return program, clean(library)
    program = copy.deepcopy(program)
    blocks, library, ids = _joined(library, blocks)
    program[KEY] = blocks
    for s in program.get("scripts") or []:
        if isinstance(s, dict):
            _renamed(s.get("do"), ids)
    return program, library


def _joined(library, blocks):
    """*blocks* put into *library*: ``(the blocks as they went in, the library, {old id: new id})``."""
    library = clean(library)
    have = {d["id"]: d for d in library}
    ids = {}
    # a block that calls one that must become a new one is itself another block from then on
    while True:
        changed = [d for d in blocks if d["id"] not in ids and d["id"] in have
                   and (d != have[d["id"]] or any(i in ids for i in _ids(_calls(d["do"]))))]
        if not changed:
            break
        for d in changed:
            twin = next((x for x in library if x["id"] not in ids and _same(x, d)), None)
            ids[d["id"]] = twin["id"] if twin else new_id(d["name"], set(have) | set(ids.values()))
    out = []
    for d in blocks:
        d = copy.deepcopy(d)
        _renamed(d["do"], ids)
        d["id"] = ids.get(d["id"], d["id"])
        if d["id"] in have:
            d = copy.deepcopy(have[d["id"]])
        else:
            d["name"] = free_name(d["name"], [x["name"] for x in library])
            library.append(d)
        out.append(d)
    return out, library, ids


# ---- a file of its own ------------------------------------------------------------------------
def export_text(library, ids):
    """The text of a file with the blocks *ids* and those they use."""
    library = clean(library)
    want = [i for i in ids if any(d["id"] == i for d in library)]
    want = used_ids({"scripts": [{"do": [{"op": OP, "block": i} for i in want]}]}, library)
    return json.dumps({"kind": FILE_KIND, "format": 1, "blocks": [d for d in library if d["id"] in want]},
                      indent=1, ensure_ascii=False) + "\n"


def import_text(library, text):
    """``(library, [names], error)``: the blocks of a saved file put into *library*."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or data.get("kind") != FILE_KIND:
        return clean(library), [], "That file has no blocks of your own in it."
    blocks = clean(data)
    if not blocks:
        return clean(library), [], "That file has no blocks of your own in it."
    if len(clean(library)) + len(blocks) > MAX_BLOCKS:
        return clean(library), [], "A project holds %d blocks of your own at most." % MAX_BLOCKS
    out, library, _ids_ = _joined(library, blocks)
    return library, [d["name"] for d in out], ""
