"""PAD-444: which of the game's own modes plays each in-game clip, and a mode's OWN copy of a
clip it shares with another mode.

A field report (Godzilla retheme): the battle vs Gigan and the Ghidorah and Gigan tag team play
the same two clips, so whatever footage a retheme puts in them shows in both battles. The ask was
to see the clips of each mode and to point a mode at new footage of its own.

HOW THE GAME PLAYS A CLIP. Every in-game clip is played by NAME (:mod:`.video_bank`): the
in-game video bank maps a name to a clip file, and the code holds the ADDRESS of the name, a C
string in the game program - a ``movw``/``movt`` pair, a literal-pool word, or a pointer in a
table (:func:`.progreloc.reference_census` finds all three). So "which mode plays this clip" is
"whose code holds the address of its name", and a mode's own copy is three things:

* the new name, a C string in the game program's extension segment (where longer program text
  already goes, :func:`.progreloc.extension_segment`), and that mode's references - only
  those - pointed at it (:func:`program_plan`);
* the new name in the bank, a clip the card never had (:func:`.video_bank.add_clip`);
* its file: the project's copy of the shared clip, or whatever replaces it on the Video tab.

Every other mode keeps the shared clip. Nothing is moved: the shared clip, its name and every
other reference stay where they are, so a card built without the copy is the card it was.

WHOSE CODE (a C++ title; a title whose rules are plain C has no mode classes, and Deadpool
plays its clips from display files no mode class is in: both are read source file by source file
instead, :mod:`.clip_files`, PAD-634). A mode is a class ``cmode_<name>``, a class deriving from ``cmode``
named freely (``cberserker_rage``), or on a title with no ``cmode`` a rule class that is its own
``Singleton<>`` (``Mode_Stopping_A_Juggernaut``: :func:`_mode_classes`, PAD-624); its screens
are display-layer classes ``BDL<Name>...`` (paired by name, as the SDK's stock-mode reader pairs them), the
functions of one source file lie together, and the file's static initialiser - the function
that builds its global objects, often holding clip names - is at the end of the file. A code
reference belongs to a mode when its function is

* ``own``: one of the mode's or its display layers' own virtual functions;
* ``init``: a static initialiser (``.init_array``) right after a run of the mode's own
  virtuals (the file it ends);
* ``unit``: anything else whose nearest own virtuals before and after it are both the mode's.

A pointer in a table belongs to a mode (``table``) when every function that loads the table's
address is the mode's. Anything else names no mode (main play, attract, the battle select
screen, a table several modes read) and is never offered a copy.

MEASURED on stock Godzilla Pro and Premium/LE 1.16: 481 of the bank's names are in the program,
three of them played by two modes - ``gigan_ghidorah_vs_godzilla13`` (both battles' static
initialisers) and ``gigan_ghidorah_vs_godzilla17`` (the battle vs Gigan's initialiser and the
tag team's background table), and ``PlanetX_Normal_Loop`` (Planet X multiball and O2
destroyer). The global objects each of those initialisers builds are used by its own battle's
functions and no other's, which is what makes ``init`` safe.
"""
from __future__ import annotations

import bisect
import contextlib
import hashlib
import json
import os
import re
import struct
from dataclasses import dataclass, field

#: bumped when what :func:`analyse` reads changes; older cached readings are read again
#: (4: each clip's sounds, :mod:`.clip_sounds`; 5: freely named and singleton mode classes, PAD-624,
#: and a bank's clip another bank also names, and the scenes that play their own clips, PAD-627;
#: 6: the clips of a scene that is no video bank, by name, PAD-624; 7: the plain-C titles and
#: Deadpool, source file by source file, PAD-634: :mod:`.clip_files`; 8: how the program plays
#: each clip, PAD-827: :mod:`.clip_static`; 11: a Spike 3 card's sounds, PAD-2000;
#: 12: a Spike 3 card's modes can own their copies too, PAD-2000; 13: the clips shown at full frame, PAD-2440)
READ_REV = 13
#: the note of a reading that cannot say whose code is whose
NOTE_APART = "the app can't tell this game's modes apart in its program"
#: a :attr:`CardClips.bank_of` value's third item: the clip is a scene's own, not a video bank's
SCENE = "scene"
#: the most clip-name characters a project file keeps (engine._sanitize_title's cap)
NAME_MAX = 64
#: how far back from a table's pointer the table's start is looked for (words)
TABLE_BACK = 256
#: PAD-2000: how far back (bytes) from a global an initialiser fills the code's use of it is looked for
GLOBAL_BACK = 4096
#: how many of one mode's own virtuals in a row before a static initialiser make it that
#: mode's file's (a mode's file has dozens; a stray one in another file stands alone)
INIT_RUN = 3
#: how far after a clip name's ``movw`` its ``movt`` is looked for (instructions): the
#: reference census pairs within 6, and the Gigan battle's initialiser loads seven names with
#: their halves 8 apart (LE 1.16 0x91528 / 0x91548, gigan_ghidorah_vs_godzilla60), which the
#: emulator showed it plays
WIDE_PAIR = 24
#: the longest string a clip name is looked for at the end of: the linker keeps one copy of
#: a name that ends a longer string (Godzilla's "tilt" is "Avertisseur de tilt" + 16)
HOST_MAX = 256
#: the most scene directories :func:`read_card` reads for a bank, most clips first (the
#: in-game bank holds most of a title's clips; a title with a clip in every scene is not
#: read scene by scene)
BANKS_MAX = 12
#: a singleton rule class that serves every mode, not one (:func:`_mode_classes`): the mode
#: select screen, the shared mode code, a manager, a display or lighting part (Uncanny X-Men
#: ``Mode_Select``, ``Sentinels_Controller``)
NOT_MODES = re.compile(r"(^|_)(Info|Shared|Select|Advance)$|(Manager|Controller|Display|"
                       r"Lighting|Frame|Effect)$")


class ClipModesError(ValueError):
    """A copy that can't be made; the message is a sentence."""


@dataclass
class Ref:
    """One place in the game program that names a clip."""
    kind: str               # a progreloc kind: lone, group, movw_a32, movw_t32
    offs: list              # file offsets of the word(s) / instruction(s) to rewrite
    at: int                 # the VA of the first of them
    mode: str = ""          # the cmode class whose code it is, "" for none
    how: str = ""           # own / init / unit / table

    def to_json(self):
        return [self.kind, list(self.offs), self.at, self.mode, self.how]

    @classmethod
    def from_json(cls, v):
        return cls(v[0], list(v[1]), int(v[2]), v[3], v[4])


@dataclass
class Reading:
    """What :func:`analyse` read off one game program."""
    sha1: str = ""
    labels: dict = field(default_factory=dict)    # cmode class -> "Battle vs Gigan"
    refs: dict = field(default_factory=dict)      # clip name -> [Ref]

    def modes_of(self, name):
        """The classes of the modes that play *name*, in label order (none: [])."""
        got = {r.mode for r in self.refs.get(name, ()) if r.mode}
        return sorted(got, key=lambda c: (self.labels.get(c, c).lower(), c))

    def refs_of(self, name, mode):
        return [r for r in self.refs.get(name, ()) if r.mode == mode]

    def elsewhere(self, name):
        """Whether code that is no one mode's (main play, attract, the battle select screen)
        names *name* too."""
        return any(not r.mode for r in self.refs.get(name, ()))

    def label(self, mode):
        return self.labels.get(mode) or mode_label(mode)

    def to_json(self):
        return {"sha1": self.sha1, "labels": dict(self.labels),
                "refs": {n: [r.to_json() for r in rs] for n, rs in self.refs.items()}}

    @classmethod
    def from_json(cls, d):
        return cls(d.get("sha1", ""), dict(d.get("labels") or {}),
                   {n: [Ref.from_json(r) for r in rs] for n, rs in (d.get("refs") or {}).items()})


def mode_label(cls):
    """``cmode_battle_vs_ghidorah_and_gigan`` -> ``Battle vs Ghidorah and Gigan``, as the
    Modes tab names the game's own modes (:class:`.stock_modes.Mode`); ``cberserker_rage`` ->
    ``Berserker Rage`` (:func:`.stock_scan.class_words`); a singleton rule class in words,
    its kind's prefix dropped (``Mode_Stopping_A_Juggernaut`` -> ``Stopping a Juggernaut``,
    ``Multiball_Berserker`` -> ``Berserker Multiball``, ``Rule_Danger_Room`` -> ``Danger
    Room``); a plain-C title's mode key as the Modes tab names it (``SWEET_EMOTION`` -> ``Sweet
    Emotion``, :func:`.clip_files.c_label`)."""
    from .clip_files import c_label, is_c_key
    if is_moment(cls):
        from .clip_moments import moment_label
        return moment_label(cls)
    if is_c_key(cls):
        return c_label(cls)
    if cls.startswith("cmode_"):
        from .stock_modes import Mode
        return Mode(id=0, cls=cls).name
    if cls != cls.lower():
        return _singleton_words(cls)
    from .stock_scan import class_words
    return re.sub(r"\bMball\b", "Multiball", class_words(cls))


def _singleton_words(cls):
    words = [w for w in cls.split("::")[-1].split("_") if w]
    tail = []
    if len(words) > 1 and words[0] in ("Mode", "Rule"):
        words = words[1:]
    elif len(words) > 1 and words[0] == "Multiball":
        words, tail = words[1:], ["Multiball"]
    out = []
    for w in words + tail:
        lw = w.lower()
        out.append(lw if out and lw in _SMALL else w[:1].upper() + w[1:])
    return " ".join(out)


_SMALL = ("vs", "and", "of", "the", "a", "an", "to", "in", "on", "at", "for")


#: PAD-1989: a "mode" key that is one moment of a mode (:mod:`.clip_moments`), not a mode
MOMENT = "moment:"


def is_moment(mode):
    return isinstance(mode, str) and mode.startswith(MOMENT)


def shared_words(rec):
    """PAD-1989: what a moment's record plays without its own clip, in words (None for a
    mode's record: that is its shared clip's name)."""
    if not is_moment(rec.get("mode")):
        return None
    from .clip_moments import moment_spec
    spec = moment_spec(rec["mode"])
    return spec["shared"] if spec else None


def mode_slug(cls):
    """The part of a mode's class a copy's name ends with: ``battle_vs_gigan``
    (``cberserker_rage`` -> ``berserker_rage``, ``Mode_Escape_Nimrod`` -> ``escape_nimrod``)."""
    return _stem(cls).lower()


def _stem(cls):
    """A mode class less its kind's prefix: ``cmode_``, the ``c`` of a freely named class, a
    singleton's ``Mode_`` / ``Multiball_`` / ``Rule_``."""
    if cls.startswith("cmode_"):
        return cls[6:]
    if re.match(r"^c[a-z]", cls):
        return cls[1:]
    for pre in ("Mode_", "Multiball_", "Rule_"):
        if cls.startswith(pre) and len(cls) > len(pre):
            return cls[len(pre):]
    return cls


# ---- reading ---------------------------------------------------------------------------------
def _mode_classes(S, model, prog=None):
    """The concrete mode classes, less the manager and the ``_null`` stand-ins:

    * ``cmode_*`` that no other mode class derives from (Godzilla, Jaws, King Kong);
    * any other class deriving from ``cmode`` that none derives from, or that the game builds
      an object of (:func:`.stock_scan_cpp.init_objects`: Deadpool's ``cbattle_juggernaut``
      is a mode and the base of its Sauron variant) - the titles whose mode classes are
      named freely (Deadpool, Star Wars, Mandalorian, Venom, TMNT: ``cberserker_rage``);
    * on a title with no ``cmode`` (Uncanny X-Men, Jurassic Park the Pinball), each rule
      class that is its own ``Singleton<>`` (``Mode_Stopping_A_Juggernaut``,
      ``Multiball_Berserker``, ``Rule_Danger_Room``), less the parts that serve them all
      (:data:`NOT_MODES`)."""
    allc = [c for c in model if c.startswith("cmode_") and c != "cmode_manager"]
    bases = set()
    for c in allc:
        bases.update(S.chain_of(model, c))
    out = [c for c in allc if c not in bases and not c.endswith("_null")]
    if "cmode" in model:
        free = [c for c in model if not c.startswith("cmode") and S.derives(model, c, "cmode")]
        fb = set()
        for c in free:
            fb.update(S.chain_of(model, c))
        got = {c for c in free if c not in fb}
        if prog is not None and free:
            try:
                from . import stock_scan_cpp as SC
                got |= {o["class"] for o in SC.init_objects(prog, model, "cmode")
                        if o["class"] in free}
            except Exception:                               # noqa: BLE001 - leaves alone
                pass
        if got:
            # a framework class a freely named mode derives from is no mode (cmode_battle), nor
            # a cmode_ class that is no cmode (Deadpool's cmode_song_player)
            out = [c for c in out if c not in fb and S.derives(model, c, "cmode")]
        out += sorted(c for c in got if not c.endswith("_null") and c != "cmode_manager")
        return out
    if out:
        return out
    if getattr(prog, "a64", False):
        # PAD-2000: the Spike 3 titles with no cmode (AC/DC, The Walking Dead, Star Wars ELG)
        # are plain C; their singletons are the jukebox and display parts, no mode
        return []
    return sorted(c for c in model if "Singleton<%s>" % c in S.chain_of(model, c)
                  and not NOT_MODES.search(c))



def _layers(model, modes):
    """``{BDL layer class: mode class}``: a layer goes to the mode with the LONGEST name it
    starts with (the SDK's ``display_layers``: BDLKingOfTheMonstersMultiballStart is the
    multiball's, not king of the monsters')."""
    import re
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())          # noqa: E731
    keys = sorted(((norm(_stem(c)), c) for c in modes), key=lambda kc: -len(kc[0]))
    out = {}
    for layer in model:
        if not layer.startswith("BDL"):
            continue
        n = norm(layer[3:])
        for k, c in keys:
            if k and n.startswith(k):
                out[layer] = c
                break
    return out


def _anchors(S, prog, model, modes, layers):
    """``{function VA: mode class}`` for every own virtual of a mode or its display layers that
    exactly one mode has."""
    got = {}
    for cls in list(modes) + list(layers):
        owner = layers.get(cls, cls)
        try:
            _base, own = S.own_slots(prog, model, cls)
        except Exception:                                   # noqa: BLE001 - a class the scan can't read
            continue
        for _k, f in own:
            if f and prog.in_text(f):
                got.setdefault(f, set()).add(owner)
    return {f: next(iter(o)) for f, o in got.items() if len(o) == 1}


def _inits(S, prog):
    """The sorted VAs the static initialisers start at: every ``.init_array`` entry, and the
    function a one-instruction ``b`` stub there branches to (PAD-2000: on a 64-bit program
    too, whose entries are relocations)."""
    out = set()
    for w in prog.init_functions():
        out.add(w)
        x = prog.word(w)
        if x is None:
            continue
        if getattr(prog, "a64", False):
            if (x & 0xFC000000) == 0x14000000:
                t = w + 4 * ((x & 0x3FFFFFF) - ((x & 0x2000000) << 1))
                if prog.in_text(t):
                    out.add(t)
        elif (x & 0x0F000000) == 0x0A000000 and (x >> 28) == 0xE:
            out.add(S.branch_target(x, w))
    return sorted(out)


class _Owners:
    def __init__(self, S, prog, anchors, inits):
        self.S, self.prog = S, prog
        self.anchors = anchors
        self.avas = sorted(anchors)
        self.inits = inits
        self._table = {}

    def of_function(self, fn):
        """``(mode class, how)`` of the function starting at *fn*, ``("", "")`` for none."""
        a = self.anchors.get(fn)
        if a:
            return a, "own"
        i = bisect.bisect_right(self.avas, fn) - 1
        prev = self.anchors[self.avas[i]] if i >= 0 else ""
        nxt = self.anchors[self.avas[i + 1]] if i + 1 < len(self.avas) else ""
        # a prologue can start a few instructions before the push (0xa3b9c on LE 1.16)
        j = bisect.bisect_left(self.inits, fn - 16)
        if j < len(self.inits) and self.inits[j] <= fn:
            # the file it ends: the run of one mode's own virtuals right before it, and a
            # run, not a stray one (main play's initialiser follows a tiny virtual of the
            # Mechagodzilla multiball that lives in its file, Pro 1.16 0x475fc)
            run = 0
            while i - run >= 0 and self.anchors[self.avas[i - run]] == prev:
                run += 1
            return (prev, "init") if prev and run >= INIT_RUN else ("", "")
        if prev and prev == nxt:
            return prev, "unit"
        return "", ""

    def of_code(self, va):
        fn = self.prog.func_start(va)
        if getattr(self.prog, "a64", False) and fn in self.init_code():
            got = self.of_init_ref(fn, va)
            if got[0]:
                return got
        return self.of_function(fn)

    # -- PAD-2000: a 64-bit program's static initialisers --------------------------------------
    # GCC for 64-bit ARM puts every file's static initialiser in .text.startup, which the linker
    # gathers at the START of the code: an initialiser no longer ends its own file, so the
    # file's mode can't be read off where it is. Instead a clip name an initialiser hands over
    # is followed to the global it fills (the object a constructor builds from it, or the word
    # it is stored at), and the global belongs to the mode whose code alone uses it.
    def init_code(self):
        """The functions that are a static initialiser's: each one, and a function only they
        call (a ``__static_initialization_and_destruction_0`` left out of line)."""
        got = getattr(self, "_init_code", None)
        if got is None:
            got = set(self.inits)
            if got:
                # the initialisers sit together: a piece among them no call reaches is theirs
                lo, hi = min(got), self.prog.next_start(max(got))
                got.update(f for f in self.prog.starts_in(lo, hi)
                           if not self.prog.callers(f) and not self.prog.referenced(f))
            todo, seen = list(got), set()
            while todo:
                for c in self.prog.facts(todo.pop()).calls:
                    t = c["target"]
                    if t in got or t in seen or not self.prog.in_text(t):
                        continue
                    seen.add(t)
                    if got.issuperset(self.prog.caller_functions(t)):
                        got.add(t)
                        todo.append(t)
            self._init_code = got
        return got

    def of_init_ref(self, fn, va):
        """``(mode, "global")`` of the clip name made at *va* in the initialiser code at *fn*."""
        from .stock_scan import Val
        f = self.prog.facts(fn)
        dest = None
        mine = lambda v: isinstance(v, Val) and any(s[0] == va for s in v.sites)  # noqa: E731
        for c in f.calls:
            if c["va"] < va or not any(mine(v) for v in c["args"].values()):
                continue
            o = c["args"].get("r0")
            if isinstance(o, Val) and self.is_global(o.v):
                dest = o.v
            break
        stores = [(sva, addr, src) for sva, addr, src in getattr(f, "gstores", ())
                  if sva >= va and self.is_global(addr)]
        if dest is None:
            dest = next((addr for _s, addr, src in stores if mine(src)), None)
        if dest is None and stores:
            # a list built on the stack and copied into a global (a vector's buffer): the
            # first global the initialiser fills after the name is made
            dest = stores[0][1]
        if dest is None:
            return "", ""
        m = self.of_global(dest)
        return (m, "global") if m else ("", "")

    def is_global(self, v):
        """Whether *v* is the address of a global (past the code; a small number such as a
        size is an address too in a program loaded at 0)."""
        return v >= self.prog.thi and self.prog.is_address(v)

    def of_global(self, dest):
        """The mode whose code alone makes the address of the global at *dest* (or of the
        nearest one before it that any code outside the initialisers makes), else ""."""
        got = self._table.get(("g", dest))
        if got is not None:
            return got
        inits = self.init_code()
        out = ""
        hits = self.prog.address_range(dest - GLOBAL_BACK, dest + 1)
        by = {}
        for v, a, _u, _k in hits:
            by.setdefault(v, []).append(a)
        for v in sorted(by, reverse=True):
            fns = {self.prog.func_start(a) for a in by[v]}
            fns -= inits
            if not fns:
                continue
            owners = {self.of_function(f)[0] for f in fns} - {""}
            if len(owners) == 1:
                out = owners.pop()
            break
        self._table[("g", dest)] = out
        return out

    def of_table(self, wva):
        """The mode whose functions alone load the address of the table holding the pointer
        at *wva*: walk back to the nearest word whose address the code loads."""
        if wva in self._table:
            return self._table[wva]
        got = ("", "")
        step = getattr(self.prog, "P", 4)
        for k in range(TABLE_BACK):
            refs = self.prog.references(wva - step * k)
            if not refs:
                continue
            owners = {self.of_code(r)[0] for r in refs}
            if len(owners) == 1 and "" not in owners:
                got = (owners.pop(), "table")
            break
        self._table[wva] = got
        return got


def _spans(raw, names):
    """``([(file offset, text)], {(file offset, delta): name})``: the C strings that hold one
    of *names*, whole or as their tail (the reference census reads each string once), and
    which name each place in them is."""
    hosts, at = {}, {}
    for n in names:
        try:
            key = n.encode("latin1") + b"\0"
        except UnicodeEncodeError:
            continue
        o = raw.find(key)
        while o >= 0:
            z = raw.rfind(b"\0", max(0, o - HOST_MAX), o)
            host = raw[z + 1:o + len(key) - 1] if z >= 0 else b""
            if z >= 0 and host and all(0x20 <= c <= 0x7E for c in host):
                hosts[z + 1] = host.decode("latin1")
                at[(z + 1, o - z - 1)] = n
            o = raw.find(key, o + 1)
    return sorted(hosts.items()), at


def _wide_pairs(S, prog, raw, spans, at_name, census):
    """Add to *census* the ``movw``/``movt`` pairs naming a clip whose halves are further apart
    than the census looks (:data:`WIDE_PAIR`): the same register, nothing between them writing
    it, and no call between them when it is a register a call may change."""
    import numpy as np
    from . import progreloc
    seen = {r["offs"][0] for refs in census.values() for r in refs}
    want = {}                                       # VA -> (host offset, delta)
    for off, _text in spans:
        va = prog.off2va(off)
        if va is None:
            continue
        for (h, d), _n in at_name.items():
            if h == off:
                want[va + d] = (off, d)
    if not want:
        return
    lows = np.array(sorted({v & 0xFFFF for v in want}), dtype=np.uint32)
    for seg in progreloc.load_segments(raw):
        if not seg[4] & progreloc.PF_X:
            continue
        off0, n = seg[1], seg[2] // 4
        a = np.frombuffer(raw[off0:off0 + n * 4], dtype="<u4")
        cond_ok = (a >> 28) != 0xF
        is_w = ((a & 0x0FF00000) == 0x03000000) & cond_ok
        imm = ((a >> 4) & 0xF000) | (a & 0xFFF)
        for i in np.flatnonzero(is_w & np.isin(imm, lows)).tolist():
            if off0 + 4 * i in seen:
                continue
            rd = int((a[i] >> 12) & 0xF)
            for j in range(i + 1, min(i + 1 + WIDE_PAIR, n)):
                w = int(a[j])
                if (w >> 28) != 0xF and (w & 0x0FF00000) == 0x03400000 and (w >> 12) & 0xF == rd:
                    va = int(imm[i]) | (((w >> 4) & 0xF000 | (w & 0xFFF)) << 16)
                    hit = want.get(va)
                    if hit is not None:
                        census.setdefault(hit[0], []).append(
                            {"kind": progreloc.KIND_A32, "delta": hit[1],
                             "offs": [off0 + 4 * i, off0 + 4 * j], "va": va})
                    break
                if (w & 0x0E000000) == 0x0A000000 and (w >> 28) != 0xF and rd in (0, 1, 2, 3, 12, 14):
                    break                           # a call or branch may change it
                regs = S._regs_at(prog, seg[0] + 4 * j)
                if regs is None or rd in regs[1]:
                    break                           # written between: not a pair


def analyse(elf, names, ctx=None):
    """:class:`Reading` of the game program *elf* (bytes) for the clip *names*. Read-only.
    *ctx*, a dict when given, gets the ``prog`` it read, so :mod:`.clip_sounds` reads the same
    program without building it again."""
    from . import stock_scan as S
    elf = bytes(elf)
    out = Reading(sha1=hashlib.sha1(elf).hexdigest())
    try:
        prog = S.program(elf)
    except S.ScanError:
        return out
    if ctx is not None:
        ctx["prog"] = prog
    model = S.class_model(prog)
    modes = _mode_classes(S, model, prog)
    anchors = {}
    if modes:
        layers = _layers(model, modes)
        anchors = _anchors(S, prog, model, modes, layers)
        owners = _Owners(S, prog, anchors, _inits(S, prog))
        out.refs = clip_refs(prog, elf, names, owners)
        if ctx is not None:
            ctx["owners"] = owners      # PAD-1064: whose code each sound call is (:mod:`.clip_sounds`)
    if not any(r.mode for rs in out.refs.values() for r in rs):
        # PAD-634: no mode class's code names a clip (a plain-C title, Deadpool): by file
        from . import clip_files
        files, labels = clip_files.owners(S, prog, model, modes, anchors)
        if files is not None:
            if ctx is not None:
                ctx["owners"], ctx["labels"] = files, labels
            if out.refs:
                own(prog, out.refs, files)
            else:
                out.refs = clip_refs(prog, elf, names, files)
            for rs in out.refs.values():
                for r in rs:
                    if r.mode and r.mode not in out.labels:
                        out.labels[r.mode] = labels.get(r.mode) or mode_label(r.mode)
            return out
    for rs in out.refs.values():
        for r in rs:
            if r.mode and r.mode not in out.labels:
                out.labels[r.mode] = mode_label(r.mode)
    if ctx is not None:
        ctx["labels"] = {m: out.labels.get(m) or mode_label(m) for m in modes}
    return out


def clip_refs(prog, elf, names, owners=None):
    """``{clip name: [Ref]}``: every place in the game program *elf* (its
    :class:`.stock_scan.Program` *prog*) that names one of *names*, in address order, each
    given its mode by *owners* (:class:`_Owners`, :class:`.clip_files.FileOwners`; none
    without)."""
    from . import progreloc
    from . import stock_scan as S
    spans, at_name = _spans(elf, sorted(set(names)))
    if getattr(prog, "a64", False):
        from . import stock_scan64 as S64
        census = S64.reference_census(prog, spans)
    else:
        census = progreloc.reference_census(elf, spans)
        _wide_pairs(S, prog, elf, spans, at_name, census)
    out = {}
    for off, refs in census.items():
        for ref in refs:
            name = at_name.get((off, ref["delta"]))
            if name is None:
                continue                 # another part of the string, not a clip's name
            first = ref["offs"][0]
            at = prog.off2va(first)
            if at is None:
                continue
            out.setdefault(name, []).append(Ref(ref["kind"], list(ref["offs"]), at))
    for rs in out.values():
        rs.sort(key=lambda r: r.at)
    if owners is not None:
        own(prog, out, owners)
    return out


def own(prog, refs, owners):
    """Give each :class:`Ref` of *refs* (``{clip: [Ref]}``) its mode by *owners*: a code
    reference by the function it is in, a pointer in a table by the code that loads the
    table."""
    from . import progreloc
    from .stock_scan64 import KIND_ADRP
    for rs in refs.values():
        for r in rs:
            code = r.kind in (progreloc.KIND_A32, progreloc.KIND_T32, KIND_ADRP) or (
                prog.tlo <= r.at < prog.code_end)
            r.mode, r.how = owners.of_code(r.at) if code else owners.of_table(r.at)


# ---- a mode's own copy -----------------------------------------------------------------------
def own_name(clip, mode, taken=()):
    """The name a copy of *clip* for *mode* gets: ``<clip>_<mode slug>``, shortened to
    :data:`NAME_MAX` characters, and numbered when *taken* has it already."""
    slug = mode_slug(mode)
    base = "%s_%s" % (clip, slug)
    if is_moment(mode):
        from .clip_moments import moment_own
        base = moment_own(mode) or base
    if len(base) > NAME_MAX:
        room = NAME_MAX - len(clip) - 1
        base = "%s_%s" % (clip, slug[:room]) if room >= 4 else clip[:NAME_MAX - 6] + "_own"
    name, n = base, 2
    taken = set(taken)
    while name in taken:
        tail = "_%d" % n
        name = base[:NAME_MAX - len(tail)] + tail
        n += 1
    return name


def copy_of(name, names, labels):
    """``(clip, mode)`` when *name* is a copy :func:`own_name` made (the name of another clip
    in *names*, ``_`` and a mode's slug in *labels*), else None. How a card built with a copy,
    and extracted again, still knows it is one."""
    for mode in sorted(labels, key=lambda m: -len(mode_slug(m))):
        tail = "_" + mode_slug(mode)
        if name.endswith(tail) and name[:-len(tail)] in names:
            return name[:-len(tail)], mode
    return None


def _cstring_va(raw, prog_maps, text):
    """The VA of a whole C string equal to *text* already in *raw*, or None."""
    off2va = prog_maps
    key = b"\0" + text.encode("latin1") + b"\0"
    o = raw.find(key)
    while o >= 0:
        va = off2va(o + 1)
        if va is not None:
            return va
        o = raw.find(key, o + 1)
    return None


@dataclass
class ProgramPlan:
    writes: list = field(default_factory=list)    # [(file offset, bytes)]
    blob: bytes = b""                              # the new names, for base_va
    lines: list = field(default_factory=list)     # what the log says, one per copy
    done: list = field(default_factory=list)      # the records whose mode now plays the copy
    skipped: list = field(default_factory=list)   # (record, why)
    moves: list = field(default_factory=list)     # (Ref, the VA it now encodes)
    #: PAD-1989: (file offset, bytes) the patched program must hold (a moment's writes)
    expect: list = field(default_factory=list)


def program_plan(elf, records, names, base_va, reading=None):
    """Point each record's mode at its own clip in the game program *elf*.

    *records* are :func:`records` entries (``name``, ``clip``, ``mode``, ``state``); *names*
    every clip name of the card's banks; *base_va* where :attr:`ProgramPlan.blob` will be
    mapped (the first free byte of the extension segment). A record whose mode already
    plays its copy (a card an earlier build made) needs no write, and a copy put back
    (``state == "shared"``) points the mode at the shared clip again."""
    from . import progreloc
    raw = bytes(elf)
    want = set(names)
    for r in records:
        want.update((r["name"], r["clip"]))
    reading = reading or analyse(raw, want)
    a64 = raw[4:5] == b"\x02"
    # parity: dispatch, a 64-bit (Spike 3) program has its own reader
    if a64:                                      # PAD-2000: a Spike 3 card's 64-bit program
        from . import stock_scan64 as S64
        off2va = S64.file_off2va(raw)
        prog64 = S64.Program64(raw)

        def why_not(ref):
            return S64.retarget_check(raw, _ref64(ref), prog64)

        def moved(ref, va):
            return S64.retarget_writes(raw, _ref64(ref), va)
    else:
        off2va, _va2off = progreloc.seg_maps(progreloc.load_segments(raw))

        def why_not(ref):
            return ""

        def moved(ref, va):
            return progreloc.retarget_writes(raw, {"kind": ref.kind, "offs": ref.offs}, va)
    plan = ProgramPlan()
    blob = bytearray()
    placed = {}

    def address(text):
        va = placed.get(text) or _cstring_va(raw, off2va, text)
        if va is None:
            va = base_va + len(blob)
            blob.extend(text.encode("latin1") + b"\0")
            blob.extend(bytes(-len(blob) % 4))
        placed[text] = va
        return va

    for rec in records:
        name, clip, mode = rec["name"], rec["clip"], rec["mode"]
        if is_moment(mode):
            blob.extend(bytes(-len(blob) % 4))
            _moment_plan(raw, rec, plan, base_va, blob)
            continue
        label = reading.label(mode)
        back = rec.get("state") == "shared"
        src, dst = (name, clip) if back else (clip, name)
        moving = reading.refs_of(src, mode)
        there = reading.refs_of(dst, mode)
        if not moving:
            if there:
                plan.done.append(rec)
                continue
            why = ("the game program has no place where %s plays %s" % (label, src))
            plan.skipped.append((rec, why))
            continue
        why = next((w for w in map(why_not, moving) if w), "")
        if why:
            plan.skipped.append((rec, why))
            continue
        va = address(dst)
        for ref in moving:
            plan.writes += moved(ref, va)
            plan.moves.append((ref, va))
        plan.done.append(rec)
        plan.lines.append(
            "%s plays %s again (%d place(s) in the game program)" % (label, clip, len(moving))
            if back else
            "%s plays a clip of its own, %s, instead of sharing %s (%d place(s) in the "
            "game program)"
            % (label, name, clip, len(moving)))
    plan.blob = bytes(blob)
    return plan


def _ref64(ref):
    return {"kind": ref.kind, "offs": list(ref.offs), "at": ref.at}


def _moment_plan(raw, rec, plan, base_va, blob):
    """PAD-1989: point the moment *rec* names (its ``mode``, ``moment:<key>``) at its own clip,
    or back at the shared pick (``state == "shared"``)."""
    from . import clip_moments as MO
    key = rec["mode"][len(MOMENT):]
    label = mode_label(rec["mode"])
    try:
        site = MO.find(raw, key)
        if rec.get("state") == "shared":
            if not site.own:
                plan.done.append(rec)
                return
            writes, expect = MO.unplan(raw, site)
            line = "%s plays %s again" % (label, MO.MOMENTS[key]["shared"])
        else:
            if site.own == rec["name"]:
                plan.done.append(rec)
                return
            writes, expect = MO.plan(raw, site, rec["name"], base_va, blob)
            line = ("%s plays a clip of its own, %s, instead of %s"
                    % (label, rec["name"], MO.MOMENTS[key]["shared"]))
    except MO.MomentError as e:
        plan.skipped.append((rec, str(e)))
        return
    plan.writes += writes
    plan.expect += expect
    plan.done.append(rec)
    plan.lines.append(line)


def check_program(elf, plan):
    """Raise :class:`ClipModesError` unless *elf* with *plan*'s writes applied encodes, at every
    reference the plan moves, the address it was moved to - and no write lands on another's
    bytes."""
    from . import progreloc
    buf = bytearray(elf)
    seen = set()
    for off, b in plan.writes:
        span = set(range(off, off + len(b)))
        if span & seen:
            raise ClipModesError("two of the copies' writes overlap at file offset 0x%x" % off)
        seen |= span
        buf[off:off + len(b)] = b
    raw = bytes(buf)
    for ref, va in plan.moves:
        if raw[4:5] == b"\x02":
            from . import stock_scan64 as S64
            got = S64.reference_value(raw, _ref64(ref))
        else:
            got = progreloc.reference_value(raw, {"kind": ref.kind, "offs": ref.offs})
        if got != va:
            raise ClipModesError("the game program does not read back as planned at 0x%x"
                                 % ref.at)
    for off, b in plan.expect:
        if raw[off:off + len(b)] != b:
            raise ClipModesError("the game program does not read back as planned at file "
                                 "offset 0x%x" % off)
    return True


# ---- the bank --------------------------------------------------------------------------------
def bank_plan(bank, adds):
    """Add each ``(name, size)`` of *adds* the bank *bank* (a scene's bytes) does not hold yet.
    Returns ``(new bytes, [(name, path below scene.assets)])``."""
    from . import video_bank as VB
    edit = VB.BankEdit(bank, VB.parse(bank))
    out = []
    for name, size in adds:
        if name in edit:
            continue
        # a copy is named after the game's own clip, and some have spaces ("Well_Walker_Award 2")
        out.append((name, edit.add(name, size, spaces=" " in name)["path"]))
    return edit.done(), out


# ---- one Write -------------------------------------------------------------------------------
class WriteJob:
    """One Write's copies, shared by its two steps: the game program step
    (:meth:`plan_program`, inside the program-text step, since the new names go in the same
    extension segment) and the bank step (:meth:`bank_files`, beside the modes' clips). A
    copy whose program part did not happen gets no bank entry and no file either, so the
    card never names a clip it does not have."""

    def __init__(self, records, rows, banks):
        """*records* the project's (:func:`records`); *rows* its ``video/manifest.txt``
        (:func:`manifest_rows`); *banks* ``{bank dir: scene bytes}`` read off the card."""
        from . import video_bank as VB
        self.records = list(records)
        self.rows = dict(rows)
        self.banks = dict(banks)
        self.names = set()
        self.bank_of = {}                          # clip name -> bank dir
        self.path_of = {}                          # clip name -> its file below scene.assets
        for d, data in self.banks.items():
            for c in VB.parse(data).library.entries:
                self.names.add(c.name)
                self.bank_of.setdefault(c.name, d)
                self.path_of.setdefault(c.name, c.path)
        self.program = None                        # the ProgramPlan, once planned
        self.done = []
        self.why = ""                              # why no copy was made at all
        self.lines = []
        self.skipped = []                          # (record, why)

    def bank_dir(self, rec):
        """The scene directory (card path, leading slash) of the bank holding the shared clip."""
        d = self.bank_of.get(rec["clip"])
        if d:
            return d
        path = self.rows.get(rec.get("of") or "")
        return path.split("/scene.assets/", 1)[0] if path and "/scene.assets/" in path else ""

    def plan_program(self, raw, base_va):
        """The :class:`ProgramPlan` for the game program *raw*, its new names mapped at
        *base_va*; records the outcome."""
        ok = [r for r in self.records if self.bank_dir(r)]
        for r in self.records:
            if r not in ok:
                self.skipped.append((r, "its shared clip %s is in no video bank on this card"
                                     % r["clip"]))
        plan = program_plan(raw, ok, self.names, base_va)
        check_program(raw, plan)
        self.program = plan
        self.done = list(plan.done)
        self.lines += plan.lines
        self.skipped += plan.skipped
        return plan

    def fail(self, why):
        self.program, self.done, self.why = None, [], why

    def bank_files(self, project, scratch, source_of=None, banks=None):
        """``(replaced, new, lines)`` for the bank step: each bank that gains a copy,
        rewritten into *scratch* (``[(card rel, file)]``, no leading slash), and each copy's
        file at the path its bank now names. A copy the card already has (a build on an
        earlier build's card) goes over that card's file instead, unless the project's file
        IS that file (an extract of the card: the Video tab's own slot, written as any other).
        *source_of(rec, staged)* picks the file a copy goes on as (the project's staged file
        by default); *banks* ``{bank dir: bytes}`` overrides a bank the same build already
        rewrote (the modes' clips). Raises :class:`ClipModesError` when a copy's file is
        missing."""
        banks = dict(self.banks, **(banks or {}))
        wanted = {}
        replaced, new, lines = [], [], []
        for rec in self.done:
            if rec.get("state") == "shared":
                continue
            if rec["name"] in self.names and (rec.get("rel") or "") in self.rows:
                continue
            src = os.path.join(project, *(rec.get("rel") or "").split("/"))
            if not rec.get("rel") or not os.path.isfile(src):
                raise ClipModesError("the file of %s's own clip (%s) is not in the project"
                                     % (mode_label(rec["mode"]), rec.get("rel") or rec["name"]))
            if source_of is not None:
                src = source_of(rec, src) or src
            if rec["name"] in self.names:
                card = "%s/scene.assets/%s" % (self.bank_of[rec["name"]].strip("/"),
                                               self.path_of[rec["name"]])
                replaced.append((card, src))
                lines.append("%s's own clip %s is on this card already; the project's file "
                             "goes over it (%s)" % (mode_label(rec["mode"]), rec["name"], card))
                continue
            wanted.setdefault(self.bank_dir(rec), []).append((rec, src))
        for d, items in wanted.items():
            data, added = bank_plan(banks[d], [(r["name"], os.path.getsize(s)) for r, s in items])
            rel = d.strip("/") + "/scene.radium"
            out = os.path.join(scratch, *d.strip("/").split("/"), "scene.radium")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as f:
                f.write(data)
            replaced.append((rel, out))
            paths = dict(added)
            for rec, src in items:
                card = "%s/scene.assets/%s" % (d.strip("/"), paths[rec["name"]])
                new.append((card, src))
                lines.append("%s's own clip %s is a new clip in the video bank (%s)"
                             % (mode_label(rec["mode"]), rec["name"], card))
        return replaced, new, lines


# ---- the project's record --------------------------------------------------------------------
#: the key in ``.staged_changes.json``: ``[{"name", "clip", "mode", "rel", "of", "state"}]``
#: (``rel`` the copy's file, ``of`` the shared clip's, ``state`` "own" or "shared")
KEY = "own_clips"


def records(project):
    """The project's copies, as recorded (``[]`` for none)."""
    from ...core import staged_changes
    got = staged_changes.load(project).get(KEY) or []
    return [dict(r) for r in got if isinstance(r, dict) and r.get("name") and r.get("clip")
            and r.get("mode")]


def save_records(project, recs):
    from ...core import staged_changes
    data = staged_changes.load(project)
    if recs:
        data[KEY] = [dict(r) for r in recs]
    else:
        data.pop(KEY, None)
    staged_changes.save(project, data)


def pending(project):
    """How many copies the project's next Write has to make or put back."""
    return len(records(project))


def remove_copies(project):
    """Revert all: delete each copy's file the project made (one the card already has is a
    file of the extract, and stays) and forget every copy. Returns how many files went."""
    rows = manifest_rows(project)
    gone = 0
    for rec in records(project):
        rel = rec.get("rel") or ""
        if not rel or rel in rows or rec.get("state") == "shared":
            continue
        try:
            os.remove(os.path.join(project, *rel.split("/")))
            gone += 1
        except OSError:
            pass
    save_records(project, [])
    return gone


# ---- a card's clips, for the Video tab -------------------------------------------------------
@dataclass
class CardClips:
    """A card's clips and the modes that play them, keyed the way the project names them."""
    card: str = ""
    game: str = ""
    version: str = ""
    reading: Reading = field(default_factory=Reading)
    name_of: dict = field(default_factory=dict)    # project rel -> clip name
    bank_of: dict = field(default_factory=dict)    # clip name -> [its directory, path(, SCENE)]
    note: str = ""                                  # why there is nothing, in words
    #: clips of a bank the game plays by name that nothing in the program names: never shown
    unplayed: list = field(default_factory=list)
    #: the sounds each clip's code asks for (:class:`.clip_sounds.SoundReading`, a dict here
    #: until :attr:`sound_reading` reads it)
    sounds: dict = field(default_factory=dict)
    #: PAD-627: a clip name a second bank holds too (Godzilla's JUKEBOX loops are in the in-game
    #: bank and the attract one): name -> [[directory, path], ...] past :attr:`bank_of`'s
    twins: dict = field(default_factory=dict)
    #: PAD-627: the scene directories read that are no bank: a scene that plays clips of its
    #: own (Godzilla's Xilien broadcast, its city maps), shown with the scene, never by name
    scenes: list = field(default_factory=list)
    #: project rel -> clip name of a twin's row (:attr:`twins`; not :attr:`name_of`, whose
    #: rows are the clips the modes and copies are about), and project rel -> scene directory
    #: of a scene's own clip; both from the project's manifest, as :attr:`name_of`
    twin_of: dict = field(default_factory=dict)
    scene_of: dict = field(default_factory=dict)
    #: PAD-827: clip name -> what the program says about how it is played (a table it is
    #: picked from or played in turn with, a play call that loops it): :mod:`.clip_static`
    static: dict = field(default_factory=dict)
    #: PAD-1475: the light shows each mode's own code starts (:class:`.clip_shows.ShowReading`, a dict here until
    #: :attr:`show_reading` reads it)
    shows: dict = field(default_factory=dict)
    #: PAD-1989: the moments this card's program has (:mod:`.clip_moments`): mode key
    #: (``moment:<key>``) -> {"clip": the shared clip its row is under, "own": the clip a
    #: build gave it ("" for none)}
    moments: dict = field(default_factory=dict)
    #: PAD-2000: whether Write can give one mode of a shared clip a clip of its own (False keeps
    #: a shared clip one row, played by each of its modes; every card's Write can now)
    own_clips: bool = True
    #: PAD-2440: the clips the card's program shows at full frame (:mod:`.clip_full_frame`), None for a program
    #: that can't be told to, clip by clip
    full_frame: list | None = None

    @property
    def show_reading(self):
        from .clip_shows import ShowReading
        return ShowReading.from_json(self.shows)

    @property
    def sound_reading(self):
        from .clip_sounds import SoundReading
        return SoundReading.from_json(self.sounds)

    def modes_of_rel(self, rel):
        n = self.name_of.get(rel)
        return self.reading.modes_of(n) if n else []

    def to_json(self):
        return {"rev": READ_REV, "card": self.card, "game": self.game, "version": self.version,
                "reading": self.reading.to_json(), "name_of": dict(self.name_of),
                "bank_of": dict(self.bank_of), "note": self.note,
                "unplayed": list(self.unplayed), "sounds": dict(self.sounds),
                "twins": dict(self.twins), "scenes": list(self.scenes),
                "static": dict(self.static), "shows": dict(self.shows),
                "moments": dict(self.moments), "own_clips": self.own_clips,
                "full_frame": self.full_frame}

    @classmethod
    def from_json(cls, d):
        return cls(d.get("card", ""), d.get("game", ""), d.get("version", ""),
                   Reading.from_json(d.get("reading") or {}), dict(d.get("name_of") or {}),
                   dict(d.get("bank_of") or {}), d.get("note", ""),
                   list(d.get("unplayed") or ()), dict(d.get("sounds") or {}),
                   dict(d.get("twins") or {}), list(d.get("scenes") or ()),
                   static=dict(d.get("static") or {}), shows=dict(d.get("shows") or {}),
                   moments=dict(d.get("moments") or {}),
                   own_clips=bool(d.get("own_clips", True)),
                   full_frame=d.get("full_frame"))


def _full_frame(elf):
    """The names on the program's Full frame list, None when it can't have one."""
    from . import clip_full_frame
    try:
        return sorted(clip_full_frame.find(elf).names)
    except (ValueError, struct.error, IndexError):
        return None


def manifest_rows(project):
    """``{"video/<file>": card path}`` from the project's ``video/manifest.txt``."""
    out = {}
    try:
        with open(os.path.join(project, "video", "manifest.txt"), encoding="utf-8") as f:
            for line in f:
                if line.startswith("#"):
                    continue
                cols = line.rstrip("\r\n").split("\t")
                if len(cols) >= 2 and cols[0]:
                    out["video/" + cols[0]] = cols[1]
    except OSError:
        pass
    return out


def _bank_dirs(rows):
    """The scene directories the project's clips come from, most clips first (at most
    :data:`BANKS_MAX`)."""
    count = {}
    for path in rows.values():
        if "/scene.assets/" in path:
            d = path.split("/scene.assets/", 1)[0]
            count[d] = count.get(d, 0) + 1
    return sorted(count, key=lambda d: (-count[d], d))[:BANKS_MAX]


def _cache_path(card, dirs=()):
    """The reading's cache file: by the card's file and the scene directories it is read from
    (PAD-2289: a reading made before the project had its clips named no modes, and stuck)."""
    from .title_reader import cache_dir
    try:
        st = os.stat(card)
    except OSError:
        return None
    from .clip_sounds import READ_REV as SOUNDS_REV
    from .clip_shows import READ_REV as SHOWS_REV
    key = "%s|%d|%d|%d|%d|%d" % (os.path.normcase(os.path.abspath(card)), st.st_size,
                                 int(st.st_mtime), READ_REV, SOUNDS_REV, SHOWS_REV)
    key += "".join("|" + d for d in sorted(dirs))
    return os.path.join(cache_dir("clip_modes"), hashlib.sha1(key.encode()).hexdigest() + ".json")


def read_card(card, rows, cancel=None):
    """:class:`CardClips` for the card image *card* and a project's manifest *rows*
    (:func:`manifest_rows`). Opens the card read-only; cached per card file (path, size,
    time), so the second look is instant. Never raises: a card it can't read is a
    :class:`CardClips` whose ``note`` says why."""
    from . import video_bank as VB
    out = CardClips(card=card)
    if not card or not os.path.isfile(card):
        out.note = "the card the project was extracted from is not on this PC"
        return out
    cache = _cache_path(card, _bank_dirs(rows))
    if cache and os.path.isfile(cache):
        try:
            with open(cache, encoding="utf-8") as f:
                got = CardClips.from_json(json.load(f))
            _name_rows(got, rows)
            return got
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            pass
    from . import spike3
    names, banks, twins, scenes, own = set(), {}, {}, [], {}
    try:
        # parity: dispatch, each era opens its own card format
        opened = _open_spike3 if spike3.is_spike3_card(card) else _open_spike2
        out.own_clips = True               # PAD-2000: a Spike 3 Write makes the copies too
        with opened(card) as (game, version, preview, fragments):
            out.game, out.version = game or "", version or ""
            elf = preview("/%s/game" % game, 256 << 20) if game else None
            for d in _bank_dirs(rows):
                if cancel is not None and cancel():
                    return out
                data = bank = None
                try:
                    data = preview("%s/scene.radium" % d, 64 << 20)
                    bank = VB.parse(data) if data else None
                except (OSError, ValueError, VB.VideoBankError):
                    bank = None
                if bank is None:
                    if data:
                        scenes.append(d)
                        # PAD-624: its clips named as Extract names them (Batman 66, Bond 60th:
                        # a library of several Videos is no video bank)
                        for name, path in _scene_clips(data, d, rows):
                            names.add(name)
                            own.setdefault(name, [d, path, SCENE])
                    continue
                for c in bank.library.entries:
                    names.add(c.name)
                    if c.name in banks:
                        twins.setdefault(c.name, []).append([d, c.path])
                    else:
                        banks[c.name] = [d, c.path]
    except _CardNote as e:
        out.note = str(e)
        return out
    except (OSError, ValueError) as e:
        out.note = "the card could not be read (%s)" % e
        return out
    if not elf or elf[:4] != b"\x7fELF":
        out.note = "the card's game program could not be read"
        return out
    if cancel is not None and cancel():
        return out
    ctx = {}
    out.reading = analyse(elf, names, ctx=ctx)
    if elf[4:5] == b"\x02":                # PAD-2000: a Spike 3 program, read by the 64-bit readers
        from .clip_shows import ShowReading
        out.sounds = _sounds64(elf, names, fragments, out, ctx)
        out.shows = ShowReading(note="the app doesn't read a Spike 3 game's light shows yet").to_json()
        out.static = {}
    else:
        out.sounds = _sounds(elf, names, fragments, out, ctx)
        out.static = _static(out, ctx)
        out.shows = _shows(out, ctx)
    out.moments = _moments(elf, names)
    out.full_frame = _full_frame(elf)
    for name, v in own.items():                     # a bank's clip of the name comes first
        banks.setdefault(name, v)
    out.bank_of = {n: v for n, v in banks.items()}
    out.twins, out.scenes = twins, scenes
    # PAD-2000: not on a Spike 3 card - its display layers play clips their program never
    # names (AC/DC's Hell's Bells total, combo award), so an unnamed clip may still show
    out.unplayed = unplayed(out.reading, banks) if elf[4:5] != b"\x02" else []
    if not out.reading.labels:
        out.note = NOTE_APART
    _name_rows(out, rows)
    if cache:
        try:
            tmp = cache + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(out.to_json(), f)
            os.replace(tmp, cache)
        except OSError:
            pass
    return out


class _CardNote(Exception):
    """A card :func:`read_card` can't read, in words for the tab."""


@contextlib.contextmanager
def _open_spike2(card):
    """``(game, version, preview(path, cap), image.bin's fragment count)`` of a Spike 2 card."""
    from .explorer import CardImage
    from .mode_tryit import TryItError, card_title
    from .clip_sounds import card_fragments
    try:
        game, version, part = card_title(card)
    except TryItError as e:
        raise _CardNote(str(e)) from None
    with CardImage(card) as img:
        fragments = card_fragments(img, part, game) if game else None
        yield game, version, (lambda path, cap: img.preview(part, path, cap=cap)), fragments


@contextlib.contextmanager
def _open_spike3(card):
    """PAD-2000: the same of a Spike 3 card: its games partition, opened read-only with the
    user's own key. The game program is the one ``/games/game`` names (a card with modes
    keeps the stock one's link), and the card's name gives the version."""
    from . import mode_project as MP, spike3_card, spike3_modes
    from .ext4 import Ext4Reader
    from .mode_write import lookup
    game, version = MP.card_from_name(card) or ("", "")
    try:
        vol = spike3_card.open_games(card)
    except Exception as e:                                  # noqa: BLE001 - no key, unreadable
        raise _CardNote("the Spike 3 card could not be opened (%s)" % e) from None
    try:
        reader = Ext4Reader(vol, 0, vol.size)
        _state, target = spike3_modes.card_state(reader)
        if not game and target and "/" in target:
            game = target.split("/")[-2]

        def preview(path, cap):
            if path == "/%s/game" % game:
                node = spike3_modes.game_program(reader, target) if target else None
            else:
                node = lookup(reader, path)
            if node is None or (node["mode"] & 0xF000) != 0x8000 or node["size"] > cap:
                return None
            return bytes(reader.read_file_bytes(node))
        from .clip_sounds64 import card_sound_ids
        yield game, version, preview, card_sound_ids(reader, game)
    finally:
        vol.close()


def _moments(elf, names):
    """PAD-1989: :attr:`CardClips.moments` of the game program *elf* (a moment whose shared
    clip is in no bank of the card is left out)."""
    from . import clip_moments as MO
    out = {}
    if elf[4:5] == b"\x02":                # PAD-2000: its sites are 32-bit code (Spike 2)
        return out
    for key in MO.MOMENTS:
        try:
            site = MO.find(elf, key)
        except (MO.MomentError, ValueError, struct.error):
            continue
        if site.names and site.names[0] in names:
            out[MOMENT + key] = {"clip": site.names[0], "own": site.own}
    return out


def _shows(clips, ctx):
    """PAD-1475: :func:`.clip_shows.analyse`'s reading as a dict; a failure is its note, never the modes'."""
    from . import clip_shows as SH
    if ctx.get("prog") is None:
        return SH.ShowReading(note="the game program could not be read").to_json()
    try:
        got = SH.analyse(game=clips.game, version=clips.version, ctx=ctx)
    except Exception as e:                                  # noqa: BLE001
        got = SH.ShowReading(note="the light shows could not be read (%s)" % e)
    return got.to_json()


def _sounds(elf, names, fragments, clips, ctx):
    """:func:`.clip_sounds.analyse`'s reading as a dict; a failure is its note, never the
    modes' (a prototype rides along, it never breaks the tab)."""
    from . import clip_sounds as CS
    try:
        got = CS.analyse(elf, names, fragments, game=clips.game, version=clips.version,
                         refs=clips.reading.refs or None, ctx=ctx)
    except Exception as e:                                  # noqa: BLE001
        got = CS.SoundReading(note="the sounds could not be read (%s)" % e)
    return got.to_json()


def _sounds64(elf, names, fragments, clips, ctx):
    """PAD-2000: :func:`_sounds` of a Spike 3 (64-bit) program (:mod:`.clip_sounds64`)."""
    from . import clip_sounds as CS, clip_sounds64 as C64
    try:
        got = C64.analyse(elf, names, fragments, refs=clips.reading.refs or None, ctx=ctx)
    except Exception as e:                                  # noqa: BLE001
        got = CS.SoundReading(note="the sounds could not be read (%s)" % e)
    return got.to_json()


def _static(clips, ctx):
    """:func:`.clip_static.analyse`'s facts per clip; {} when the program could not be read
    (it rides along, it never breaks the tab)."""
    from . import clip_static as ST
    prog = ctx.get("prog")
    if prog is None or getattr(prog, "a64", False):     # PAD-2000: it reads 32-bit code
        return {}
    return ST.analyse(prog, clips.reading.refs, clips.game, clips.version).facts()


def unplayed(reading, bank_of):
    """The clips nothing in the game program names, in the banks the game plays BY NAME (a
    bank a third of whose clips the program names: Godzilla's in-game bank, 443 of 598).
    Such a bank is only ever asked for a clip by its name, so these never show. A scene's own
    clips (an attract scene's) play with the scene and are never in this list."""
    by_dir = {}
    for name, v in bank_of.items():
        if len(v) < 3:                      # not a scene's own clip (:data:`SCENE`)
            by_dir.setdefault(v[0], []).append(name)
    out = []
    for _d, names in by_dir.items():
        named = [n for n in names if reading.refs.get(n)]
        if names and len(named) * 3 >= len(names):
            out += [n for n in names if not reading.refs.get(n)]
    return sorted(out)


def _scene_clips(data, d, rows):
    """``[(clip name, path under scene.assets)]`` of the project's clips in the scene directory
    *d* whose ``scene.radium`` (*data*) is no video bank: each named by the scene element that
    references it, as Extract named its file (:func:`.engine._parse_radium`)."""
    from .engine import _parse_radium
    pre = "%s/scene.assets/" % d
    refs = [p[len(pre):] for p in rows.values() if p.startswith(pre)]
    if not data or not refs:
        return []
    try:
        named = _parse_radium(data)
    except (ValueError, IndexError, struct.error):
        return []
    return [(named[r], r) for r in refs if named.get(r)]


def _name_rows(clips, rows):
    """*clips*' row maps for the project's manifest *rows*: :attr:`CardClips.name_of`,
    :attr:`~CardClips.twin_of` and :attr:`~CardClips.scene_of`."""
    clips.name_of = _names_of(rows, clips.bank_of, clips)
    # PAD-624: a scene's own clip is named only where the program names it (Batman 66's
    # attract loops); one it never names stays the scene's (PAD-627's words)
    paired = (clips.sounds or {}).get("pairs") or {}
    for rel, name in list(clips.name_of.items()):
        if len(clips.bank_of.get(name, ())) > 2 and not (clips.reading.refs.get(name)
                                                          or paired.get(name)):
            del clips.name_of[rel]
    twin = {"%s/scene.assets/%s" % (d, path): name
            for name, at in clips.twins.items() for d, path in at}
    scenes = set(clips.scenes)
    clips.twin_of, clips.scene_of = {}, {}
    for rel, path in rows.items():
        if rel in clips.name_of:
            continue
        if path in twin:
            clips.twin_of[rel] = twin[path]
        elif "/scene.assets/" in path and path.split("/scene.assets/", 1)[0] in scenes:
            clips.scene_of[rel] = path.split("/scene.assets/", 1)[0]


def _names_of(rows, bank_of, clips):
    """``{project rel: clip name}``: each manifest row's card path, matched to the bank clip
    at that path; plus the project's own copies, which no manifest row names yet."""
    by_path = {}
    for name, v in bank_of.items():
        d, path = v[0], v[1]
        by_path["%s/scene.assets/%s" % (d, path)] = name
    out = {}
    for rel, path in rows.items():
        n = by_path.get(path)
        if n:
            out[rel] = n
    return out
