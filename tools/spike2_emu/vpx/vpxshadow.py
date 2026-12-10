#!/usr/bin/env python3
"""vpxshadow.py - put the Spike 2 emulator behind a SCRIPTED tribute table.

    python vpxshadow.py <title>.shadow.json "<table.vpx>" <out dir>

A tribute has no ROM: its rules live in its own script, wound through every
hit sub, timer and light. Rewriting that is a table of its own, so this does
the smaller thing that makes the real game playable on it:

  * the whole original script stays - physics tweaks, flipper tricks, ball
    rolling, ramp sounds, GI, flasher shows, PuP calls - and its rules keep
    running as a SHADOW GAME that never gets a Start, so its lights and
    sounds stay lively while its ball logic never fires;
  * every switch object the map names gets a new event sub that hands the
    edge to PAD.Controller and then calls the original sub (renamed `_orig`)
    for its sound and animation;
  * the ball goes where the REAL game says: Drain feeds a cvpmBallStack on
    the machine's trough switches, each scoop/VUK is a saucer stack whose
    coil the game fires, the auto plunger fires on the game's coil, posts and
    drop-target resets follow their coils;
  * the original's own ball creation and auto-launch lines are commented out
    (`neuter`), so the shadow game cannot add balls;
  * DOF and the backglass stay on the B2S.Server the tribute's LoadEM made:
    Table1_Init keeps it as PadB2S before `Controller` becomes PAD.Controller,
    and every `Controller.B2S...` call (the script's own and controller.vbs's
    DOF sub) goes to it; the DOF calls of the table's own subs the bridge
    stands in for (a bumper's Hit, the sub that kicks a saucer, the trough
    or the plunger) are copied into the bridge's subs and coil callbacks,
    and the map's `b2s_name` renames cGameName, the name DOF looks for;
  * keys: Start, launch, coins and the flipper BUTTONS go to the machine, and
    Table1_KeyDown passes everything else on to the original handler;
  * the flippers are the MACHINE's coils: core.vbs's sLLFlipper/sLRFlipper
    callbacks go to the table's own SolLFlipper/SolRFlipper (their tricks and
    sounds stay), since a tribute flips from the key only while ITS game is
    in play, which it never is. The map's `flippers` can name other subs.

Lamps: the map's `lamps` put table lights on the machine's LEDs (an RGB
insert's three, `rgb`, also give the light the insert's colour);
`retrofit_lights` are new lights cloned where the machine has an insert the
table lacks, and `dark` lights, which the machine has no LED for, are held
off so the shadow game cannot leave them lit. `lamp_calls` show an insert
(or the GI's look) with a sub of extra_vbs, and `after_init` statements run
at the end of Table1_Init, after the table's own init, to undo a light show
or GI-off its boot leaves for a game of its own that never starts.

Switches the table has no object for: `retrofit_triggers` are new triggers,
cloned from `clone` and given a `shape` (drag points), drawn as nothing; the
switches map names them like any other object. On a ramp (`surface`), with a
`radius`, one is also where a magnet the table lacks goes (Rush's time
machine, a cvpmMagnet in `extra_vbs` that its coil turns on and off).
`retrofit_items` copy any other kind of object (a kicker, a wall) the same
way, moved to `at` or laid along a `shape`, with `fields` of their own.
`replaced_subs` are table subs a sub of `extra_vbs` takes the place of (a
hole that hands the ball on instead of destroying it): the table's own is
renamed <name>_orig, out of the way, as a switch's is.

The map (<title>.shadow.json) says which object is which switch; see
rush_le.shadow.json for the fields. The patched table is re-signed and gets
a PinMAMETimer (core.vbs's) and a PadTestTimer (vpxkeys.py) cloned from an
existing timer.
"""
import json
import math
import os
import re
import shutil
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vpxfile  # noqa: E402
import vpxsounds  # noqa: E402

SUB_RE = r"^(\s*)(Public\s+|Private\s+)?Sub\s+(%s)\s*(\([^)]*\))?(\s*'.*|\s*:.*)?$"

#: a switch's event -> the table sub(s) that carry it. "pass" (PAD-887) is a
#: spinner standing in for the machine's OPTO: a ball through it spins it a
#: dozen times, and the opto must see one pass, not twelve
EVENT_SUBS = {"hit": ("_Hit",), "hold": ("_Hit", "_UnHit"), "spin": ("_Spin",),
              "pass": ("_Spin",), "slingshot": ("_Slingshot",), "drop": ("_Hit",),
              "latch": ("_Hit",)}
PASS_MS = 600


def trough_init(switches):
    """The cvpmBallStack InitSw call for a trough's switches (ids): seven
    arguments, or InitSw8 for eight (core.vbs has no other arity)."""
    sw = ["1%03d" % n for n in switches]
    if len(sw) > 8:
        raise ValueError("a trough of %d switches: core.vbs takes at most 8" % len(sw))
    if len(sw) == 8:
        return "InitSw8 0,%s" % ",".join(sw)
    return "InitSw 0,%s" % ",".join((sw + ["0"] * 7)[:7])


def saucers(m):
    return {k: v for k, v in m.get("saucers", {}).items() if k != "_"}


def rename_sub(lines, name, rep):
    """Rename `Sub <name>` to `Sub <name>_orig`; True if it existed. Every
    definition of it (PAD-954): a script that defines a Sub twice runs the
    LAST one (VBScript: no error), and Alice Cooper's tribute defines sw9_Hit,
    the drop targets' and Spinner_Spin two or three times - renaming only the
    first left the later copy in force over the bridge's own sub.

    The renamed sub is no longer an event handler, and two things follow
    (PAD-977, VPW's Game of Thrones):
      * `Me` in it was the object; in a plain Sub it is the script itself, so
        Spinner001_Spin's `Me.TimerEnabled` stopped the table. It becomes the
        object's name (`<object>_<event>`; Table1_* is Table1).
      * its rules are the SHADOW game's, which never got a Start: GoT's top
        lanes, dragon scoop, pops and upper lanes reach `House(CurrentPlayer)`,
        made only by its own ResetForNewGame, and Visual Pinball ends the
        table on the "Object required". It runs under On Error Resume Next,
        so a statement that needs that game is skipped and the rest (the
        sound, the animation, the scoop's kick) still happens."""
    pat = re.compile(SUB_RE % re.escape(name), re.I)
    found = [(i, m) for i, m in ((i, pat.match(line.rstrip())) for i, line in enumerate(lines)) if m]
    obj = name.rsplit("_", 1)[0] if "_" in name else None
    for i, m in reversed(found):   # from the bottom, so an inserted line moves nothing still to do
        lines[i] = lines[i].replace(m.group(3), name + "_orig", 1)
        end = _sub_end(lines, i)
        if obj:
            for k in range(i, end + 1):
                lines[k] = _me_to(lines[k], obj)
        if end == i:                # one line: `Sub x_Hit : a : b : End Sub`
            h = re.match(r"\s*(?:Public\s+|Private\s+)?Sub\s+\w+(?:\s*\([^)]*\))?", lines[i], re.I).end()
            lines[i] = lines[i][:h] + " : On Error Resume Next" + lines[i][h:]
        else:
            lines.insert(i + 1, m.group(1) + "\tOn Error Resume Next   ' PAD: the shadow game's rules never stop the table")
    if found:
        n = len(found)
        rep.append("renamed Sub %s -> %s_orig%s" % (name, name, " (%d definitions)" % n if n > 1 else ""))
    return bool(found)


def _sub_end(lines, i):
    """The line of the `End Sub` closing the Sub whose header is line i (i
    itself for a one-line Sub)."""
    if any(re.match(r"\s*End\s+Sub\b", lines[i][a:b], re.I) for a, b in _statements(lines[i])[1:]):
        return i
    for k in range(i + 1, len(lines)):
        if re.match(r"\s*End\s+Sub\b", lines[k], re.I):
            return k
    return i


def _me_to(line, obj):
    """`Me` -> obj in a line's code, quotes and the comment left alone."""
    out, inq, i = [], False, 0
    while i < len(line):
        ch = line[i]
        if ch == '"':
            inq = not inq
        elif not inq and ch == "'":
            out.append(line[i:])
            break
        elif (not inq and line[i:i + 2].lower() == "me" and (i == 0 or not (line[i - 1].isalnum() or line[i - 1] == "_"))
              and not (line[i + 2:i + 3].isalnum() or line[i + 2:i + 3] == "_")):
            out.append(obj)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _statements(line):
    """A line's `:`-joined statements, quotes respected; the first comment
    ends the split. Returns [(start, end)] spans."""
    spans, start, inq = [], 0, False
    for i, ch in enumerate(line):
        if ch == '"':
            inq = not inq
        elif not inq and ch == "'":
            break
        elif not inq and ch == ":" and not line[max(0, i - 1):i + 1].startswith("::"):
            spans.append((start, i))
            start = i + 1
    spans.append((start, len(line)))
    return spans


def quiet_sub(lines, name, rep):
    """Rename `Sub <name>` to `_orig` and return its argument list, so gen can
    stand an empty Sub of the same shape in its place; None if absent."""
    pat = re.compile(SUB_RE % re.escape(name), re.I)
    for i, line in enumerate(lines):
        m = pat.match(line.rstrip())  # Batman 66: a header can end in a space
        if m:
            lines[i] = line.replace(m.group(3), name + "_orig", 1)
            rep.append("quieted Sub %s (the machine runs that now)" % name)
            return m.group(4) or "()"
    rep.append("WARNING: quiet_subs names %s, which the script has no Sub for" % name)
    return None


PROC_RE = re.compile(r"^\s*(?:Public\s+|Private\s+)?(Sub|Function)\s+(\w+)", re.I)
DIM_RE = re.compile(r"^\s*(?:Dim|Public|Private)\s+(?!Sub\b|Function\b|Const\b|Property\b)(.+)$", re.I)
SET_VAR_RE = re.compile(r"\bSet\s+(\w+)\s*=", re.I)
FOR_EACH_RE = re.compile(r"\bFor\s+Each\s+\w+\s+In\s+(\w+)\s*$", re.I)


def _procs(lines):
    """(name, first line, last line) of every Sub and Function."""
    out, i = [], 0
    while i < len(lines):
        m = PROC_RE.match(lines[i])
        if not m:
            i += 1
            continue
        kind = m.group(1)
        end_re = re.compile(r"\s*End\s+%s\b" % kind, re.I)
        end = i
        if not any(end_re.match(lines[i][a:b]) for a, b in _statements(lines[i])[1:]):
            end = next((k for k in range(i + 1, len(lines)) if end_re.match(lines[k])), i)
        out.append((m.group(2), i, end))
        i = end + 1
    return out


def empty_walks(lines, quiet, rep):
    """PAD-1102: module variables only a quieted Sub ever `Set`, which code
    still running walks with `For Each`. Munsters' StartRainbow (quieted: the
    machine runs the lights) was all that gave RainbowLights its lights, and
    the table saves RainbowTimer enabled, so its first tick, 20 ms after the
    table loaded, stopped Visual Pinball on "Object not a collection" (and
    StopAttractMode's StopRainbow would have, at the game's start). Such a
    variable starts as an empty list instead: the loops walk nothing, which
    is what the quieted show leaves for them. The names, sorted."""
    procs = _procs(lines)
    in_proc = set()
    for _, a, b in procs:
        in_proc.update(range(a, b + 1))
    module = set()
    for i, line in enumerate(lines):
        if i in in_proc:
            continue
        for stmt in (line[a:b] for a, b in _statements(line)):
            d = DIM_RE.match(_code(stmt))
            if d:
                module.update(re.sub(r"\([^)]*\)", "", v).strip().lower() for v in d.group(1).split(","))
    dead = {n.lower() + "_orig" for n in quiet}
    set_dead, set_live, walked = {}, set(), {}
    for name, a, b in procs + [("", i, i) for i in range(len(lines)) if i not in in_proc]:
        is_dead = name.lower() in dead
        for k in range(a, b + 1):
            for stmt in (_code(lines[k][x:y]).strip() for x, y in _statements(lines[k])):
                for v in SET_VAR_RE.findall(stmt):
                    if is_dead:
                        set_dead.setdefault(v.lower(), (v, name[:-5]))
                    else:
                        set_live.add(v.lower())
                f = FOR_EACH_RE.search(stmt)
                if f and not is_dead:
                    walked.setdefault(f.group(1).lower(), []).append(name or "the script")
    found = sorted(v for v in set_dead if v not in set_live and v in walked and v in module)
    for v in found:
        var, by = set_dead[v]
        subs = sorted(set(walked[v]))
        rep.append("%s starts as an empty list: only the quieted %s set it, and %s still walk%s it"
                   % (var, by, ", ".join(subs), "s" if len(subs) == 1 else ""))
    return [set_dead[v][0] for v in found]


def neuter(lines, patterns, rep):
    """Comment out every line that creates or launches a ball, or that the map
    names for another reason (a table show the machine runs). A statement
    sharing its line with others (`Sub Drain_Hit : PlungerIM.AutoFire : End
    Sub`) cannot be commented without taking the rest, so it is guarded with
    `If False Then` instead."""
    n = 0
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith("'"):
            continue
        for p in patterns:
            if p.lower() not in s.lower():
                continue
            spans = _statements(line)
            if len(spans) == 1:
                lines[i] = re.sub(r"^(\s*)", r"\1'PAD neutered: ", line, count=1)
            else:
                parts = []
                for a, b in spans:
                    seg = line[a:b]
                    if p.lower() in seg.lower() and not seg.strip().lower().startswith("if "):
                        lead = len(seg) - len(seg.lstrip())
                        seg = seg[:lead] + "If False Then " + seg[lead:]   # PAD neutered
                    parts.append(seg)
                lines[i] = ":".join(parts) + line[spans[-1][1]:]
            n += 1
            break
    rep.append("neutered %d line(s) that created or launched balls, or showed the table's own effects" % n)


B2S_RE = re.compile(r"\bController\.B2S", re.I)
CONTROLLER_VBS_RE = re.compile(r'ExecuteGlobal\s+(GetTextFile\s*\(\s*"controller\.vbs"\s*\))', re.I)


def route_b2s(lines, rep):
    """A tribute's LoadEM (controller.vbs) puts B2S.Server in `Controller`,
    and DOF and the backglass go through it (`Controller.B2SSetData`). Once
    Table1_Init hands `Controller` to PAD.Controller those calls must still
    reach the B2S server: the table's own become `PadB2SCtl.B2S...`, and
    controller.vbs gets the same rewrite as it loads (PadB2SText), which
    covers its DOF sub. `\\b` keeps B2SController.B2S... (DOFALT) as it is."""
    n = loads = 0
    for i, line in enumerate(lines):
        line, k = B2S_RE.subn("PadB2SCtl.B2S", line)
        line, j = CONTROLLER_VBS_RE.subn(r"ExecuteGlobal PadB2SText(\1)", line)
        lines[i], n, loads = line, n + k, loads + j
    if n or loads:
        rep.append("B2S/DOF kept on the B2S server: %d call(s) in the script%s"
                   % (n, ", and controller.vbs's" if loads else ""))


LOADEM_RE = re.compile(r"\bLoadEM\b", re.I)
LOADEM_DEF_RE = re.compile(r"^\s*(?:Public\s+|Private\s+)?Sub\s+LoadEM\b", re.I)
BLOCK_OPEN_RE = re.compile(r"^(?:If\b.*\bThen|Select\s+Case\b.*)$", re.I)
BLOCK_CLOSE_RE = re.compile(r"^End\s+(?:If|Select)\b", re.I)


def early_b2s(lines, rep):
    """PAD-1094: a tribute that calls LoadEM only on one of its settings
    (Aerosmith's Table1_Init does it under `If bUseFlexDMD`, and ships with
    DMDMode = 2, PinUP, which the patch takes out) never starts B2S.Server:
    no backglass, and controller.vbs's DOF is a no-op until LoadController
    sets B2SOn. Such a table gets PadLoadEM: the bridge's Table1_Init starts
    B2S.Server before the table's own init (so its `If B2SOn` backglass set-up
    runs), and the table's own LoadEM calls become PadLoadEM, which does
    nothing once it ran. A table calling LoadEM unconditionally is left as it
    is. True when the table was given PadLoadEM."""
    depth, conditional, calls = 0, False, []
    for i, line in enumerate(lines):
        code = _code(line).strip()
        if not code or LOADEM_DEF_RE.match(code):
            continue
        if re.match(r"^(?:Public\s+|Private\s+)?(?:Sub|Function)\b", code, re.I):
            depth = 0
        if LOADEM_RE.search(code):
            calls.append(i)
            if depth > 0 or re.match(r"^If\b", code, re.I):   # in a block, or `If x Then LoadEM`
                conditional = True
        if BLOCK_CLOSE_RE.match(code):
            depth = max(0, depth - 1)
        elif BLOCK_OPEN_RE.match(code):
            depth += 1
    if not conditional:
        return False
    for i in calls:
        code = _code(lines[i])
        lines[i] = LOADEM_RE.sub("PadLoadEM", code) + lines[i][len(code):]
    rep.append("B2S/DOF: the table starts B2S.Server only on some of its settings; "
               "the bridge starts it before the table's init (%d call(s) made PadLoadEM)" % len(calls))
    return True


GAMENAME_RE = re.compile(r'^(\s*(?:Const\s+)?cGameName\s*=\s*)"[^"]*"', re.I)


def rename_game(lines, name, rep):
    """The map's `b2s_name`: the name LoadEM hands B2S.Server, which is the
    name DOF looks the table up by in its config (Rush's tribute says
    "rushle", the DOF Config Tool knows it as "rush_le")."""
    for i, line in enumerate(lines):
        if GAMENAME_RE.match(line):
            lines[i] = GAMENAME_RE.sub(lambda mo: mo.group(1) + vb(name), line, count=1)
            rep.append("B2S/DOF game name is %s" % name)
            return


# ---- DOF: the table's own feedback calls, carried into the bridge's subs
#
# A shadow map's `orig_hits: false` keeps a tribute's hit subs out of the way,
# and its kickers, trough and plunger now fire on the machine's coils through
# cvpmBallStack: the `DOF 107, DOFPulse` in a bumper's Hit sub and the
# SoundFXDOF beside `Kicker1.Kick` never ran, so a cabinet's contactors stayed
# still. The unconditional ones are copied into the subs that stand in.

DOF_RE = re.compile(r"^(?:Call\s+)?DOF\s*\(?\s*([^,()]+?)\s*,\s*([^,()]+?)\s*\)?$", re.I)
FXDOF_RE = re.compile(r"\bSoundFXDOF\s*\(", re.I)


def _code(line):
    """A line without its comment."""
    inq = False
    for i, ch in enumerate(line):
        if ch == '"':
            inq = not inq
        elif ch == "'" and not inq:
            return line[:i]
    return line


def _args(text):
    """The comma-separated arguments up to the closing paren, nesting kept."""
    out, depth, inq, cur = [], 0, False, ""
    for ch in text:
        if ch == '"':
            inq = not inq
        elif not inq and ch == "(":
            depth += 1
        elif not inq and ch == ")":
            if depth == 0:
                break
            depth -= 1
        elif not inq and ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
            continue
        cur += ch
    out.append(cur.strip())
    return out


def _dof_in(stmt):
    """`PadDOF event, state, toy` for each DOF a statement fires."""
    found = []
    mo = DOF_RE.match(stmt)
    if mo:
        found.append("PadDOF %s, %s, Empty" % (mo.group(1), mo.group(2)))
    for mo in FXDOF_RE.finditer(stmt):
        a = _args(stmt[mo.end():])
        if len(a) == 4:
            found.append("PadDOF %s, %s, %s" % (a[1], a[2], a[3]))
    return found


def _walk(lines):
    """Every statement inside a Sub or Function, as (sub name lowered, block
    path, statement). The path names the If/Case/loop branch the statement
    runs in - () is the sub's own level; a single-line If's statements are
    conditional and get a path of their own. A "not tilted" guard is
    NOT_TILTED in the path, not a branch id (see dof_of_sub)."""
    head = re.compile(r"^(?:public\s+|private\s+)?(?:sub|function)\s+(\w+)", re.I)
    sub, path, ids = None, [], [0]

    def new(low=""):
        if NOT_TILTED_RE.match(low):
            return NOT_TILTED
        ids[0] += 1
        return ids[0]
    for line in lines:
        code = _code(line)
        cond = None             # a single-line If: the rest of the line is its
        for a, b in _statements(code):
            s = code[a:b].strip()
            low = s.lower()
            if not s:
                continue
            if cond:
                if not re.match(r"end\s+if\b", low):
                    yield sub, cond, s
                continue
            mo = head.match(s)
            if mo:
                sub, path = mo.group(1).lower(), []
                continue
            if sub is None:
                continue
            if re.match(r"end\s+(sub|function)\b", low):
                sub = None
                continue
            if low.startswith("if ") and re.search(r"\bthen$", low):
                path.append(new(low))
            elif low.startswith("if ") and re.search(r"\bthen\b", low):
                cond = tuple(path) + (new(low),)
                yield sub, cond, re.split(r"(?i)\bthen\b", s, maxsplit=1)[1].strip()
            elif re.match(r"(elseif\b.*\bthen$|else$|case\b)", low) and path:
                path[-1] = new()
            elif re.match(r"(select\s+case|for\b|do\b|while\b)", low):
                path.append(new())
            elif re.match(r"(end\s+(if|select)|next|loop|wend)\b", low) and path:
                path.pop()
            else:
                yield sub, tuple(path), s


def _dedupe(calls):
    seen = []
    for c in calls:
        if c not in seen:
            seen.append(c)
    return seen


#: PAD-1117: a hit sub's "not tilted" guard - `If Not Tilted Then`, `If Tilted = False Then`, `If Not (bTilted)
#: Then`. Munsters' pop bumpers fire their DOF (107-112, 302-304) only inside one, so the bridge carried none and the
#: bumpers' toys stayed still. The shadow game never runs, so its tilt flag never rises and the guard is always true:
#: what it wraps runs at the sub's own level. (The machine's tilt is its own; it never reached the table's flag.)
NOT_TILTED = "not-tilted"
NOT_TILTED_RE = re.compile(r"if\s+(?:not\s*\(?\s*\w*tilt\w*\s*\)?|\(?\s*\w*tilt\w*\s*\)?\s*=\s*(?:false|0))\s*then\b",
                           re.I)


#: PAD-1212: the playfield sound a stood-in sub played - `PlaySoundAt
#: "fx_droptarget", dt1`, `PlaySoundAtBall "fx_target"`, the trough's `PlaySoundAt
#: SoundFXDOF("fx_Ballrel", 123, DOFPulse, DOFContactors), BallRelease`, a VPW
#: table's `RandomSoundRubberStrong 1` / `SoundSaucerKick 1, sw9`. Foo Fighters'
#: drops, targets, spinner and trough kick made no sound behind the machine (and
#: nothing for a cabinet's exciters to shake to): only their DOF was carried.
#: The statement is carried as written, so a SoundFXDOF in it fires its DOF and
#: plays or drops the sound by the cabinet's own DOF settings, as the table did;
#: the table's music and voices are already silence (vpxsounds.py).
SOUND_STMT_RE = re.compile(r"^(?:Call\s+)?(?:(?i:PlaySound|RandomSound)\w*|Sound(?!FX)[A-Z]\w*)\b(?!\s*[=(.])"
                           r"|^(?:Call\s+)?(?i:PlaySound|RandomSound)\w*\s*\(")


AT_OBJ_RE = re.compile(r"^(?:Call\s+)?PlaySoundAt\w*\s*\(?.*,\s*(\w+)\s*\)?$", re.I)


#: written into every script this patcher makes since PAD-1212: a copy whose
#: script lacks it was patched before its playfield sounds were carried
#: (vpxsetup.SHADOW_REPATCH)
SOUNDS_NOTE = "' PAD: the table's own playfield sounds play beside the machine's switches and coils"


def _is_sound(stmt, shapes=()):
    """A sound statement to carry. Not one played AT a wall, ramp or rubber
    (`shapes`, lowered names): JP's PlaySoundAt reads the object's .x, which
    they have not, and Foo Fighters' kick target (a slingshot wall) stopped
    Visual Pinball on that line (PAD-992)."""
    if not SOUND_STMT_RE.match(stmt):
        return False
    mo = AT_OBJ_RE.match(stmt)
    return not (mo and mo.group(1).lower() in shapes)


def _sound_only(stmt):
    """A sound statement with each `SoundFXDOF(snd, event, state, toy)` made
    `PadFXSound(snd, toy)`: the DOF goes as a PadDOF of its own, before it,
    so a sound that fails (a table helper erroring) never costs the
    cabinet's contactor; PadFXSound plays or drops the sound by the
    cabinet's DOF settings as SoundFXDOF did."""
    out, i = "", 0
    for mo in FXDOF_RE.finditer(stmt):
        if mo.start() < i:
            continue
        a = _args(stmt[mo.end():])
        if len(a) != 4:
            continue
        depth, inq, j = 0, False, mo.end()
        while j < len(stmt):                 # the call's closing paren
            ch = stmt[j]
            if ch == '"':
                inq = not inq
            elif not inq and ch == "(":
                depth += 1
            elif not inq and ch == ")":
                if depth == 0:
                    break
                depth -= 1
            j += 1
        out += stmt[i:mo.start()] + "PadFXSound(%s, %s)" % (a[0], a[3])
        i = j + 1
    return out + stmt[i:]


def _feedback(stmts, sounds):
    """The PadDOF calls (and, with `sounds`, the sound statements, PAD-1212)
    of these statements, in order. `sounds` is True or the table's
    shapeless objects (see _is_sound)."""
    out = []
    shapes = sounds if isinstance(sounds, (set, frozenset)) else ()
    for s in stmts:
        out.extend(_dof_in(s))
        if sounds and _is_sound(s, shapes):
            out.append(_sound_only(s))
    out = _dedupe(out)
    if any(not c.startswith("PadDOF ") for c in out):
        # a sound statement names the table's own helpers and objects: one
        # that fails (an ActiveBall a Spin event has not got) never costs the
        # switch, which went to the machine first
        i = next(i for i, c in enumerate(out) if not c.startswith("PadDOF "))
        out.insert(i, "On Error Resume Next")
    return out


def dof_of_sub(stmts, name, sounds=False):
    """The DOF a sub always fires: its own level, no branch (a "not tilted"
    guard is no branch: NOT_TILTED). With `sounds`, its sounds too (PAD-1212)."""
    return _feedback([s for sub, path, s in stmts if sub == name.lower()
                      and all(p == NOT_TILTED for p in path)], sounds)


def dof_at_fire(stmts, obj, sounds=False):
    """The DOF fired beside `<obj>.Kick` / `.AutoFire` / `.Fire`, in the same
    branch of the same sub (Rush: `kicker1.Kick 190, 15` then SoundFXDOF 113).
    With `sounds`, the sounds played there too (PAD-1212: Foo Fighters'
    `fx_Ballrel` beside `BallRelease.Kick 90, 4`)."""
    fire = re.compile(r"\b%s\.(kick\w*|autofire|fire)\b" % re.escape(obj), re.I)
    where = {(sub, path) for sub, path, s in stmts if fire.search(s)}
    return _feedback([s for sub, path, s in stmts if (sub, path) in where], sounds)


def is_dof(call):
    return call.startswith("PadDOF ")


def _sound_name(stmt):
    """What a carried sound statement plays, for the patch report."""
    mo = re.search(r'"([^"]*)"', stmt)
    return mo.group(1) if mo else stmt.split()[0]


def vb(s):
    return '"' + s.replace('"', '""') + '"'


def vb_value(v):
    """A JSON number or string as a VBScript literal."""
    return str(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else vb(str(v))


def _argcount(rest):
    depth, inq, n, seen = 0, False, 0, False
    for ch in rest:
        if ch == '"':
            inq = not inq
        elif not inq:
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == "," and depth == 0:
                n += 1
            elif ch == "'":
                break
            elif ch == ":" and depth == 0:
                # PAD-1207: the statement ends here; what follows is the
                # next call, not more arguments
                break
        if not ch.isspace():
            seen = True
    return (n + 1) if seen else 0


def _resuming(lines, i):
    """Whether line i already runs under the enclosing procedure's own `On
    Error Resume Next`: a wrapper then must not end it with `On Error Goto 0`
    (GOTG's and Aerosmith's PuPInit relied on theirs for the rest)."""
    for j in range(i - 1, -1, -1):
        s = lines[j].strip().lower()
        if re.match(r"(public\s+|private\s+)?(sub|function)\s", s):
            return False
        if s.startswith("on error resume next"):
            return True
        if s.startswith("on error goto 0"):
            return False
    return False


def _optional(lines, i, fallback, note):
    """Wrap line i's CreateObject so a failure runs `fallback` instead."""
    line = lines[i]
    ind = re.match(r"^\s*", line).group(0)
    out = [ind + "On Error Resume Next", line.rstrip("\r"),
           ind + "If Err Then Err.Clear : %s : End If   ' PAD: %s" % (fallback, note)]
    if not _resuming(lines, i):
        out.append(ind + "On Error Goto 0")
    lines[i] = "\n".join(out)


def pup_stub(lines, rep, force=False):
    """PinUP Player is a separate install most machines lack, and a tribute
    that calls it dies at CreateObject before anything else runs. Make the
    object optional: when CreateObject fails, PuPlayer becomes a class with
    every method the script calls, each taking the argument count the script
    uses, doing nothing. With force=True it always stands in, even on a
    cabinet with PinUP installed, so the tribute cannot play its soundtrack
    over the machine's own. Returns the class text."""
    counts, spelling = {}, {}
    for line in lines:
        s = line.strip()
        if s.startswith("'"):
            continue
        # any case: Aerosmith's PuPInit calls `puplayer.getroot`
        # each call on the line on its own (PAD-1207: Batman 66's timer
        # string `...:puPlayer.LabelSet a,b,c,d,e:puPlayer.LabelSet a,b,c,d,e`
        # read as one 9-argument call, a false WARNING in every patch log,
        # and a method called only after another on its line went missing)
        for m in re.finditer(r"\bPuPlayer\.(\w+)\s*", s, re.I):
            meth, rest = m.group(1), s[m.end():]
            if rest.startswith("("):
                span = _paren_span(rest, 0)
                inner = rest[1:span[1]] if span else rest[1:]
                n = _argcount(inner)
            elif rest.startswith("="):
                continue
            else:
                n = _argcount(rest)
            counts.setdefault(meth.lower(), {}).setdefault(n, 0)
            counts[meth.lower()][n] += 1
            spelling.setdefault(meth.lower(), meth)
    # EVERY creation: Iron Maiden makes it twice (lines 104 and 1738), and
    # the second, left bare, stopped the table at load
    made = 0
    for i, line in enumerate(lines):
        if line.lstrip().startswith("'"):
            continue
        creation = r'Set\s+PuPlayer\s*=\s*CreateObject\("PinUpPlayer\.PinDisplay"\)'
        if re.search(creation, line, re.I):
            if force:
                lines[i] = re.sub(creation, "Set PuPlayer = New PadNoPuP", line, flags=re.I)
            else:
                _optional(lines, i, "Set PuPlayer = New PadNoPuP", "no PinUP Player here")
            made += 1
    if made:
        rep.append("PuP %s at %d place(s) (PadNoPuP stands in, %d methods)"
                   % ("disabled" if force else "made optional", made, len(counts)))
    out = ["", "'---- PAD: PinUP Player's shape, for a machine without it", "Class PadNoPuP"]
    for meth, cs in list(counts.items()):
        if meth in ("getroot",):
            # a read, not a Sub: PinUP's GetRoot is its folder path, a
            # string every table joins with "\" (PAD-1346: Munsters reads
            # `PupVideos=PuPlayer.getroot` outside any On Error, and the
            # Nothing this used to return stopped the table at load with
            # "Object variable not set")
            del counts[meth]
            out.append('\tPublic Function %s() : %s = "" : End Function'
                       % (spelling[meth], spelling[meth]))
    for meth, cs in sorted(counts.items()):
        n = max(cs, key=cs.get)
        if len(cs) > 1:
            rep.append("WARNING: PuPlayer.%s is called with %s arguments; the stub takes %d" % (meth, sorted(cs), n))
        args = ", ".join("a%d" % k for k in range(n))
        out.append("\tPublic Sub %s(%s) : End Sub" % (spelling[meth], args))
    out += ["End Class", ""]
    return "\n".join(out)


def _paren_span(text, start):
    """(open, close) of the parenthesised list that opens at text[start] ==
    "(", or None when it does not close on this text."""
    depth, inq = 0, False
    for i in range(start, len(text)):
        ch = text[i]
        if ch == '"':
            inq = not inq
        elif not inq:
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return start, i
    return None


FLEX_CLASS = "PadNoFlex"
#: the DMD libraries a tribute may need, and the null object each becomes
DMD_STUBS = {"flexdmd_stub": ("FlexDMD.FlexDMD", "PadNoFlex", "FlexDMD"),
             "ultradmd_stub": ("UltraDMD.DMDObject", "PadNoUltra", "UltraDMD")}
#: what a null object answers where a value matters: the library's version
#: a table checks before it goes on (UltraDMD 1.9: major 1, minor 9)
DMD_VALUES = {"getmajorversion": "1", "getminorversion": "9", "isrendering": "False"}


def flexdmd_stub(lines, rep, progid="FlexDMD.FlexDMD", cls=FLEX_CLASS, label="FlexDMD"):
    """FlexDMD (a DMD library, a separate install) is the whole display of a
    tribute like VPW's Game of Thrones: "No FlexDMD found. This table will
    not run without it." Behind a PAD table the machine's own display is
    the game's (the app's window), so FlexDMD becomes a null object:
    PadNoFlex, a class with every member the script uses on FlexDMD or on
    anything made from it (scenes, fonts, labels, actors...): a property
    takes anything and reads back Empty, a method does nothing and gives
    back another PadNoFlex (so chains and Set work). A method the script
    calls with two argument counts (NewLabel: 3 or 6) takes the most and
    the shorter calls are padded with 0; a name that is both assigned and
    called with arguments (Show) has its assignments renamed to Show_set.
    Returns the class text, "" when the script makes no FlexDMD."""
    made = [i for i, ln in enumerate(lines)
            if re.search(r'Set\s+(\w+)\s*=\s*CreateObject\("%s"\)' % re.escape(progid), ln, re.I)
            and not ln.lstrip().startswith("'")]
    if not made:
        return ""
    roots = {re.search(r'Set\s+(\w+)\s*=', lines[i], re.I).group(1).lower() for i in made}
    # everything made from it: Set x = <var>.Member...
    objs = set(roots)
    grew = True
    while grew:
        grew = False
        for ln in lines:
            m = re.match(r"\s*Set\s+(\w+)\s*=\s*(\w+)\.", _code(ln), re.I)
            if m and m.group(2).lower() in objs and m.group(1).lower() not in objs:
                objs.add(m.group(1).lower())
                grew = True
    use = re.compile(r"\b(%s)\." % "|".join(sorted(re.escape(o) for o in objs)), re.I)
    withobj = re.compile(r"(%s)(\.|\s*$)" % "|".join(sorted(re.escape(o) for o in objs)), re.I)
    member = re.compile(r"(\w+)")
    lets, calls, spelling = set(), {}, {}
    objects = set()                 # members read as objects: chained, Set, or a statement
    sites = []                      # (line index, statement start, member, args, paren) for the padding
    # `With FlexDMD` / `With scene.GetImage(x)`: the block's bare .Member lines
    # are the object's (GOT sets GameName, Width, Run, Show that way)
    with_stack = []
    in_with = [False] * len(lines)
    for i, ln in enumerate(lines):
        code = _code(ln).strip()
        mw = re.match(r"With\s+(\S.*)$", code, re.I)
        if mw:
            with_stack.append(bool(withobj.match(mw.group(1).strip())))
        elif re.match(r"End\s+With\b", code, re.I):
            if with_stack:
                with_stack.pop()
        elif with_stack and with_stack[-1]:
            in_with[i] = True
    bare = re.compile(r"(?:^|(?<=\bThen )|(?<=\bElse ))\s*\.(?=\w)", re.I)
    for i, ln in enumerate(lines):
        code = _code(ln)
        for a, b in _statements(code):
            seg = code[a:b]
            starts = [(m.start(), m.end()) for m in use.finditer(seg)]
            if in_with[i]:
                starts += [(m.start(), m.end()) for m in bare.finditer(seg)]
            for st, pos in sorted(starts):
                lead = seg[:st].strip()
                if re.search(r"\b(Then|Else)$", lead, re.I):
                    lead = ""
                is_set = bool(re.match(r"Set\s", lead, re.I))
                # the chain: obj.Member(args).Member.Member args
                while True:
                    mm = member.match(seg, pos)
                    if not mm:
                        break
                    name = mm.group(1).lower()
                    spelling.setdefault(name, mm.group(1))
                    pos = mm.end()
                    after = seg[pos:]
                    if re.match(r"\s*\(", after):
                        at = pos + after.index("(")
                        span = _paren_span(seg, at)
                        if span is None:
                            calls.setdefault(name, set())
                            break
                        tail = seg[span[1] + 1:].strip()
                        # `.SetAlignedPosition ((i-1)*25)+14, 32, x`: a bare call whose
                        # first argument merely starts with a parenthesis
                        if not lead and tail and tail[0] not in ".:":
                            n = _argcount(after.strip())
                            calls.setdefault(name, set()).add(n)
                            sites.append((i, a, name, n, False))
                            objects.add(name)
                            break
                        n = _argcount(seg[span[0] + 1:span[1]])
                        calls.setdefault(name, set()).add(n)
                        sites.append((i, a, name, n, True))
                        pos = span[1] + 1
                        if seg[pos:pos + 1] == ".":
                            objects.add(name)
                            pos += 1
                            continue
                        if is_set or not lead:
                            objects.add(name)
                        break
                    if re.match(r"\s*=(?!=)", after) and not lead:
                        lets.add(name)
                    elif after.startswith("."):
                        calls.setdefault(name, set()).add(0)
                        objects.add(name)
                        pos += 1
                        continue
                    elif not lead and after.strip() and not after.strip().startswith(("=", ")", ",", "&", "+", "-", "*", "/", "<", ">", ":")):
                        n = _argcount(after.strip())          # a bare call: obj.AddActor actor
                        calls.setdefault(name, set()).add(n)
                        sites.append((i, a, name, n, False))
                        objects.add(name)
                    else:
                        calls.setdefault(name, set()).add(0)
                        if is_set or not lead:
                            objects.add(name)
                    break
    # a name assigned AND called with arguments: its assignments become name_set
    both = {n for n in lets if n in calls and calls[n] and max(calls[n]) > 0}
    for i, ln in enumerate(lines):
        for n in both:
            ln = re.sub(r"\b(%s)\.(%s)(\s*=(?!=))" % ("|".join(sorted(objs)), re.escape(n)),
                        lambda m: "%s.%s_set%s" % (m.group(1), spelling[n], m.group(3)), ln, flags=re.I)
            if in_with[i]:
                ln = re.sub(r"(^|\bThen |\bElse |:)(\s*)\.(%s)(\s*=(?!=))" % re.escape(n),
                            lambda m: "%s%s.%s_set%s" % (m.group(1), m.group(2), spelling[n], m.group(4)), ln, flags=re.I)
        lines[i] = ln
    # the shorter calls padded to the stub's arity
    padded = 0
    for i, a, name, n, paren in sorted(sites, key=lambda t: (t[0], -t[1])):
        want = max(calls[name])
        if n >= want:
            continue
        code = _code(lines[i])
        spans = _statements(code)
        seg_span = next(((x, y) for x, y in spans if x == a), None)
        if seg_span is None:
            continue
        seg = code[seg_span[0]:seg_span[1]]
        m = re.search(r"\b%s\s*" % re.escape(spelling[name]), seg, re.I)
        if not m:
            continue
        fill = ", 0" * (want - n) if n else (", ".join(["0"] * want) if paren else " " + ", ".join(["0"] * want))
        if paren:
            at = seg.index("(", m.end() - 1) if "(" in seg[m.end() - 1:] else None
            span = _paren_span(seg, at) if at is not None else None
            if span is None:
                rep.append("WARNING: %s call on line %d spans lines; not padded" % (name, i + 1))
                continue
            seg = seg[:span[1]] + (fill if n else fill) + seg[span[1]:]
            head = seg[:m.start()]
            if not head.strip() or re.search(r"\b(Then|Else)\s*$", head, re.I) or head.strip() == ".":
                # a statement: parentheses round more than one argument need Call
                lead_ws = len(head) - len(head.lstrip())
                seg = head[:lead_ws] + "Call " + seg[lead_ws:] if not head.strip() else \
                    re.sub(r"(\b(?:Then|Else)\s*)$", r"\1Call ", head, flags=re.I) + seg[len(head):]
        else:
            seg = seg.rstrip() + fill
        lines[i] = code[:seg_span[0]] + seg + code[seg_span[1]:] + lines[i][len(code):]
        padded += 1
    for i in made:
        var = re.search(r'Set\s+(\w+)\s*=', lines[i], re.I).group(1)
        lines[i] = re.sub(r'CreateObject\("%s"\)' % re.escape(progid),
                          "New %s   ' PAD: %s stands in (vpxshadow.py)" % (cls, label), lines[i], flags=re.I)
        rep.append("%s replaced by %s (%s): the machine's display is the game's" % (label, cls, var))
    out = ["", "'---- PAD: %s's shape, a null object (the machine's own display is the game's)" % label, "Class %s" % cls]
    names = sorted(set(lets) | set(calls))
    for name in names:
        sp = spelling[name]
        if name in both:
            out.append("\tPublic Property Let %s_set(v) : End Property" % sp)
        elif name in lets:
            out.append("\tPublic Property Get %s : %s = Empty : End Property" % (sp, sp))
            out.append("\tPublic Property Let %s(v) : End Property" % sp)
            continue
        n = max(calls.get(name) or {0})
        args = ", ".join("a%d" % k for k in range(n))
        if name in DMD_VALUES:
            # a version the script checks (KISS: "Incompatible Version of UltraDMD")
            out.append("\tPublic Function %s(%s) : %s = %s : End Function" % (sp, args, sp, DMD_VALUES[name]))
        elif name in objects:
            out.append("\tPublic Function %s(%s) : Set %s = New %s : End Function" % (sp, args, sp, cls))
        else:
            # read as a value (`Do While UltraDMD.IsRendering`): Empty, which is False and 0
            out.append("\tPublic Function %s(%s) : %s = Empty : End Function" % (sp, args, sp))
    out += ["End Class", ""]
    rep.append("%s: %d members (%d padded call%s)" % (cls, len(names), padded, "" if padded == 1 else "s"))
    return "\n".join(out)


def flex_optional(lines, rep):
    """FlexDMD is a separate install too, and JP's Deadpool (DMD Type
    defaults to FlexDMD) dies at its CreateObject. When it fails, the table
    falls back to its desktop DMD: the object is Nothing and UseFlexDMD is
    False (ExecuteGlobal, so a table where it is a Const just keeps it). The
    machine's LCD is the real display either way."""
    for i, line in enumerate(lines):
        m = re.match(r'^(\s*)Set\s+(\w+)\s*=\s*CreateObject\("FlexDMD\.FlexDMD"\)', line, re.I)
        if m:
            var = m.group(2)
            _optional(lines, i, 'Set %s = Nothing : ExecuteGlobal "UseFlexDMD = False"' % var,
                      "no FlexDMD here")
            rep.append("FlexDMD made optional (%s falls back to the desktop DMD)" % var)


def lamp_number(node, index):
    return 1000 + node * 100 + index


def mapped_lights(m):
    """name -> lamp entry, the table's own lights and the retrofit ones."""
    out = {}
    for table in (m.get("lamps", {}), m.get("retrofit_lights", {}).get("lights", {})):
        out.update((k, v) for k, v in table.items() if k != "_" and isinstance(v, dict))
    return out


def lamp_groups(m):
    """lamp number -> [table lights]: the controller reports a mapped insert
    under the number of its FIRST LED (padcontroller.VpxMap), lit when any of
    the insert's LEDs is; several table lights may share one."""
    groups = {}
    for name, v in mapped_lights(m).items():
        node, idx = v["leds"][0]
        groups.setdefault(lamp_number(node, idx), []).append(name)
    return groups


def drop_missing_lights(m, names):
    """PAD-1127: take the lights the table has no object for out of the
    map's `lamps` and `dark`, and return their names. The bridge names
    each one bare in PadLampsInit (PadLamps.Add .., Array(li044a001)), and
    a name the table lacks stops the whole script with "Variable is
    undefined" before the table plays: a copy of a table that dropped or
    renamed one light (JP's Deadpool without li044a001) would never start.
    `names` is the table's object names, lower case. A lamp marked
    `optional` (a light only some copies of the table add, PAD-1994) goes
    as quietly: it is not in the returned list."""
    gone = [n for n in m.get("lamps", {}) if n != "_" and n.lower() not in names]
    quiet = {n.lower() for n in gone if m["lamps"][n].get("optional")}
    low = {n.lower() for n in gone}
    for n in m.get("dark", []):
        if n.lower() not in names and n.lower() not in low:
            gone.append(n)
            low.add(n.lower())
    if gone:
        m["lamps"] = {k: v for k, v in m.get("lamps", {}).items() if k.lower() not in low}
        if "dark" in m:
            m["dark"] = [n for n in m["dark"] if n.lower() not in low]
    return [n for n in gone if n.lower() not in quiet]


def has_items(text, names):
    """PAD-1994: `PadHasItems("A B")` in a map's extra_vbs becomes True when
    the table has every object named, else False, answered here from the
    table's objects. Windows VPX stops a table with "Variable is undefined"
    on a run-time Eval of a name it lacks, On Error Resume Next or not (the
    Rush tribute with Mike St P's bulb names), so the script never probes.
    `names` is the table's object names, lower case; None (no table) = False."""
    def answer(mo):
        want = mo.group(1).split()
        return "True" if names is not None and all(w.lower() in names for w in want) else "False"
    return re.sub(r'PadHasItems\("([\w ]+)"\)', answer, text)


def lamp_calls(m):
    """lamp number -> [lamp_calls entries]: inserts the table shows with a
    sub of its own (extra_vbs) rather than a Light, keyed like lamp_groups."""
    out = {}
    for name, v in m.get("lamp_calls", {}).items():
        if name == "_" or not isinstance(v, dict):
            continue
        # PAD-2023: `raw` is a raw_lamp_rewrite or raw_coil_rewrite number: the sub
        # gets that level, 0..255 (TMNT LE's glider servo, a position)
        num = v["raw"] if "raw" in v else lamp_number(*v["leds"][0])
        out.setdefault(num, []).append(v)
    return out


LAMP_READ_RE = re.compile(r"\bController\.ChangedLamps\b", re.I)


def own_lamp_reads(lines, rep):
    """A tribute that once ran a ROM keeps a lamp loop of its own
    (Batman 66's and Aerosmith's LampTimer, `If B2SOn Then chglamp =
    Controller.ChangedLamps`). `Controller` is PAD.Controller now, and each
    such read takes the changes PadUpdateLamps waits for: the lights it
    missed stayed as they were. The table's reads come back Empty."""
    n = 0
    for i, line in enumerate(lines):
        code, sep, comment = _split_comment(line)
        code, k = LAMP_READ_RE.subn("Empty", code)
        if k:
            lines[i], n = code + sep + comment, n + k
    if n:
        rep.append("the table's own %d read(s) of Controller.ChangedLamps answer Empty "
                   "(the bridge reads it)" % n)


def _split_comment(line):
    inq = False
    for i, ch in enumerate(line):
        if ch == '"':
            inq = not inq
        elif ch == "'" and not inq:
            return line[:i], "'", line[i + 1:]
    return line, "", ""


def _calls_orig(m, name):
    # with the machine's lamps on the table, a tribute's own hit subs (its
    # rules: lights, sounds, scores) stay out of the way; the real game's LCD
    # and sound say what a hit was worth
    return m.get("orig_hits", True) or name.lower() in {n.lower() for n in m.get("orig_keep", [])}


def gen_plunger(m, had, dof=None):
    """The plunger lane's switch and PadAutoPlunge, the machine's launch coil."""
    p = m.get("plunger")
    if not p:
        return []
    # PAD-1099: the lane's own subs obey orig_hits like every other switch's.
    # They are the tribute's rules - skill shots, ball savers, songs, its own
    # light effects (Foo Fighters', Deadpool's and Bond's `lighteffect 6`) and
    # even gates (GotG opens its left loop gate, Deadpool its gate3) - and ran
    # on every launch behind the machine. GotG's put a skill-shot arrow on
    # white and blinking each time. A map that needs them names the lane
    # trigger in orig_keep.
    lane = p["lane_trigger"]
    orig = _calls_orig(m, lane)
    fx = lambda ev: "".join(" : " + c for c in (dof or {}).get(lane + ev, ()))   # noqa: E731
    return ["Sub %s_Hit : Controller.Switch(1%03d) = True" % (lane, p["lane_switch"])
            + (" : %s_Hit_orig" % lane if orig and had.get(lane + "_Hit") else fx("_Hit"))
            + " : End Sub",
            "Sub %s_UnHit : Controller.Switch(1%03d) = False" % (lane, p["lane_switch"])
            + (" : %s_UnHit_orig" % lane if orig and had.get(lane + "_UnHit") else fx("_UnHit"))
            + " : End Sub",
            # PAD-960: a VPX Plunger the patched file makes a solenoid
            # launcher (auto_plunger_item) fires at full strength on Fire;
            # an impulse plunger (cvpmImpulseP) has AutoFire
            "Sub PadAutoPlunge(e) : If e Then %s.%s : End If : End Sub"
            % (p["autoplunge"], "Fire" if p.get("auto_plunger") else "AutoFire")]


_SET_LIGHT_COLOR = re.compile(r"(?ims)^[ \t]*(?:public[ \t]+|private[ \t]+)?sub[ \t]+SetLightColor(?:Timed)?\b.*?^[ \t]*end[ \t]+sub")
_COLOUR_SET = re.compile(r"(?i)\.(color|colorfull)\s*=\s*RGB\s*\(([^)]*)\)")


def full_colour_lights(script):
    """True when the table's own SetLightColor gives a light the same Color
    as its ColorFull (JP's Foo Fighters, PAD-1101), so a lit RGB insert's
    colour goes on both. Most tributes set Color a dim tint of ColorFull
    (RGB(18, 0, 0) beside RGB(255, 0, 0)), and PadDim copies that; on a table
    built for equal colours that dim Color is the light's whole area, and its
    lit arrows showed all but black. Needs most of at least three pairs."""
    # SetLightColor, or the SetLightColorTimed it hands on to (Batman 66, GotG)
    body = "".join(mo.group(0) for mo in _SET_LIGHT_COLOR.finditer(script or ""))
    pairs, colour = [], None
    for prop, args in _COLOUR_SET.findall(body):
        args = re.sub(r"\s+", "", args)
        if prop.lower() == "color":
            colour = args
        elif colour is not None:
            pairs.append(colour == args)
            colour = None
    return len(pairs) >= 3 and sum(pairs) * 5 >= len(pairs) * 4


def gen(m, had, quiet=None, dof=None):
    """The bridge's own script, appended after the original. `dof`: handler
    (`sw001_Hit`, `sol:3`) -> the table's DOF calls it must fire itself."""
    cab = m["cabinet"]
    quiet = quiet or {}
    dof = dof or {}

    def fx(handler):
        return "".join(" : " + c for c in dof.get(handler, ()))

    def also(s):
        # PAD-1212: what else the stood-in sub did that the table still needs,
        # as a VBScript statement (Foo Fighters' MOD target: `LTShake`, its
        # paddle's shake; the sub's rules stay out)
        return " : " + s["also"] if s.get("also") else ""
    lamps = lamp_groups(m) or lamp_calls(m)
    # PAD-1622: a kicker taking the ball takes it off the ramp-roll list
    off = "WireRampOff : " if had.get("WireRampOff") else ""

    def calls_orig(name):
        return _calls_orig(m, name)
    out = ["", "", "'" + "=" * 70, "'==== PAD: the Spike 2 emulator drives this table (vpxshadow.py) ====",
           "'" + "=" * 70,
           SOUNDS_NOTE,
           "Dim bsTrough"]
    for k in saucers(m):
        out.append("Dim bs%s" % k)
    out += ["", "' the B2S.Server LoadEM made (DOF, the backglass): `Controller` is",
            "' PAD.Controller once Table1_Init has run, so B2S calls go here",
            "Dim PadB2S",
            "Function PadB2SCtl",
            "\tIf IsObject(PadB2S) Then Set PadB2SCtl = PadB2S Else Set PadB2SCtl = Controller",
            "End Function",
            "Function PadB2SText(t)   ' controller.vbs as it loads: its B2S calls to PadB2SCtl",
            "\tDim re : Set re = New RegExp",
            "\tre.Pattern = \"\\bController\\.B2S\" : re.IgnoreCase = True : re.Global = True",
            "\tPadB2SText = re.Replace(t, \"PadB2SCtl.B2S\")",
            "End Function"]
    if dof or m.get("flipper_dof"):
        out += ["Sub PadDOF(e, s, toy)   ' a DOF call of the table's, from a sub the bridge stands in for",
                "\tOn Error Resume Next   ' a table without controller.vbs has no DOF",
                "\tIf Not IsEmpty(toy) Then",
                "\t\tIf DOFeffects(toy) <> 1 And DOFeffects(toy) <> 2 Then Exit Sub   ' as SoundFXDOF",
                "\tEnd If",
                "\tDOF e, s",
                "End Sub"]
    if any("PadFXSound(" in c for v in (dof or {}).values() for c in v):
        # PAD-1212: a carried sound's SoundFXDOF, its DOF gone to PadDOF
        out += ["Function PadFXSound(snd, toy)   ' SoundFXDOF's sound: none where the cabinet's toy stands in",
                "\tDim v : v = 0",
                "\tOn Error Resume Next   ' a table without controller.vbs has no DOFeffects",
                "\tv = DOFeffects(toy)",
                "\tOn Error Goto 0",
                "\tIf v = 1 Then PadFXSound = \"\" Else PadFXSound = snd",
                "End Function"]
    # ---- Init
    if had.get("PadLoadEM"):
        out += ["", "' PAD-1094: B2S.Server (DOF, the backglass) whatever DMD the table is set to;",
                "' the table's own LoadEM calls come here and do nothing once it ran",
                "Sub PadLoadEM",
                "\tOn Error Resume Next   ' a table without controller.vbs has no B2S",
                "\tIf IsEmpty(B2SOn) Then LoadEM",
                "End Sub"]
    out += ["", "Sub Table1_Init"]
    if had.get("PadLoadEM"):
        out.append("\tPadLoadEM                   ' before the table's init: its If B2SOn set-up runs")
    if had["Table1_Init"]:
        out.append("\tTable1_Init_orig            ' the table's own physics, sounds, attract")
    out += ["\tOn Error Resume Next",
            "\tIf IsObject(Controller) Then",
            "\t\tIf Not Controller Is Nothing Then Set PadB2S = Controller",
            "\tEnd If",
            "\tSet Controller = CreateObject(\"PAD.Controller\")",
            "\tIf Err Then MsgBox \"Can't load PAD.Controller: \" & Err.Description",
            "\tController.GameName = %s" % vb(m["title"]),
            # PAD-1480: the B2S.Server LoadEM made, to PAD.Controller: DOF runs
            # inside it here, so the cabinet's E events (the shaker, the
            # buttons) and the BACKBOX GI bulbs go through it
            "\tIf IsObject(PadB2S) Then Controller.PadB2S PadB2S",
            "\tErr.Clear",
            "\tController.Run GetPlayerHWnd",
            "\tIf Err Then MsgBox \"Can't start the game: \" & Err.Description",
            "\tOn Error Goto 0",
            "\tPinMAMETimer.Interval = PinMAMEInterval",
            "\tPinMAMETimer.Enabled = True",
            "\tSet bsTrough = New cvpmBallStack",
            # core.vbs's InitSw takes seven switches (InitSw8 eight): a trough
            # of fewer is padded with 0 - Can Crusher's one ball stopped on
            # "Wrong number of arguments" (PAD-943)
            "\t\tbsTrough.%s" % trough_init(m["trough"]["switches"]),
            "\t\tbsTrough.Balls = %d" % m["trough"].get("balls", 6),
            "\t\tbsTrough.InitKick %s, %d, %d" % (m["trough"]["release"], *m["trough"]["kick"])]
    for name, s in m["switches"].items():
        if name != "_" and s.get("event") == "drop" and s.get("up_closed"):
            # PAD-952: a bank whose switches are made while its targets STAND
            # (Halloween's pumpkin bank): standing at the start, handed over
            # when the game is up like the trough
            out.append("\tController.Switch(%d) = True   ' %s stands" % (1000 + s["id"], name))
    for k, s in saucers(m).items():
        out.append("\tSet bs%s = New cvpmBallStack" % k)
        if s.get("stack") or s.get("kick_from"):
            # a lock lane (PAD-901): the kicker takes each ball in and the
            # stack rolls it down to the lowest free switch, `switch` first.
            # kick_from (PAD-905): the ball leaves by another kicker, where
            # the table's own teleport put it (John Wick's VUK and arch lock)
            sw = ["1%03d" % n for n in [s["switch"]] + s.get("stack", [])]
            out += ["\t\tbs%s.InitSw 0,%s" % (k, ",".join((sw + ["0"] * 7)[:7])),
                    "\t\tbs%s.InitKick %s, %d, %d" % (k, s.get("kick_from", k), s["dir"], s["power"])]
        else:
            out.append("\t\tbs%s.InitSaucer %s, 1%03d, %d, %d" % (k, k, s["switch"], s["dir"], s["power"]))
        out.append("\t\tbs%s.KickZ = %s" % (k, s.get("kickz", 0)))
    if lamps:
        out.append("\t' the machine's lamps: the shadow game's light shows stop, ours start")
        for seq in m.get("_lightseqs", []):
            out.append("\t%s.StopPlay" % seq)
        out += ["\tPadLampsInit",
                "\tSet LampCallback = GetRef(\"PadUpdateLamps\")"]
    # the map's `after_init` (PAD-1093): statements run once the table's own
    # init is done, to undo what it left behind for a game of its own that
    # never starts (GotG's boot ends in its EndOfGame: GI off, domes flashing)
    after = m.get("after_init") or []
    for line in ([after] if isinstance(after, str) else after):
        out.append("\t" + line)
    out += ["End Sub", "",
            "Sub Table1_Exit",
            "\tOn Error Resume Next",
            "\tController.Stop"]
    if had["Table1_Exit"]:
        out.append("\tTable1_Exit_orig")
    out += ["\tController.PadB2SFinish",
            "\tIf IsObject(PadB2S) Then PadB2S.Stop  ' its backglass closes with the table",
            "End Sub",
            "Sub Table1_Paused : Controller.Pause = 1 : End Sub",
            "Sub Table1_UnPaused : Controller.Pause = 0 : End Sub", ""]
    # ---- keys
    skip = list(m.get("keys_skip_orig", []))
    flips = flipper_subs(m, had)
    if flips:
        # the machine flips: its coils call the table's own flipper subs below,
        # so the shadow game's keyboard flippers must not (double flips, or none
        # at all - an EM-style tribute gates them on ITS game being in play)
        skip += [k for k in ("LeftFlipperKey", "RightFlipperKey") if k not in skip]
    keymap = [("StartGameKey", cab["start"]), ("LeftFlipperKey", cab["left_flipper"]),
              ("RightFlipperKey", cab["right_flipper"])]
    if cab.get("up_right_flipper"):
        # Stern's right button closes the upper flipper's switch too
        keymap.append(("RightFlipperKey", cab["up_right_flipper"]))
    if cab.get("up_left_flipper"):
        keymap.append(("LeftFlipperKey", cab["up_left_flipper"]))
    if cab.get("launch_key") and cab.get("launch"):
        # one key, or several: a tribute that reads its Action button from
        # more than one key (the TMNT Glider: the lockbar key, Enter, = and C)
        # has cabinets wired to any of them, and a key it skips must still
        # reach the machine (PAD-2023)
        lk = cab["launch_key"]
        for k in ([lk] if isinstance(lk, str) else lk):
            keymap.append((k, cab["launch"]))
    out += ["Sub Table1_KeyDown(ByVal KeyCode)"]
    for key, sw in keymap:
        out.append("\tIf KeyCode = %s Then Controller.Switch(%d) = True" % (key, sw))
    if cab.get("coin"):
        if (m.get("platform") or "spike2") != "spike2":
            # PulseSw is one timer tick, which the Spike 1 node bus's polls miss
            # (Ghostbusters: CREDITS 0 after three); 600 ms counted on the rig.
            # The Spooky board takes the table's switches from a file it polls
            # (PAD-952): the same long press
            out.append("\tIf KeyCode = AddCreditKey Then vpmTimer.PulseSwitch %d, 600, 0" % cab["coin"])
        else:
            out.append("\tIf KeyCode = AddCreditKey Then vpmTimer.PulseSw %d" % cab["coin"])
    if skip:
        out.append("\tSelect Case KeyCode")
        out.append("\t\tCase %s" % ", ".join(skip))
        out.append("\t\t\t' the machine's keys: never the shadow game's")
        out.append("\t\tCase Else")
        if had["Table1_KeyDown"]:
            out.append("\t\t\tTable1_KeyDown_orig KeyCode")
        out.append("\tEnd Select")
    elif had["Table1_KeyDown"]:
        out.append("\tTable1_KeyDown_orig KeyCode")
    out += ["End Sub", "Sub Table1_KeyUp(ByVal KeyCode)"]
    for key, sw in keymap:
        out.append("\tIf KeyCode = %s Then Controller.Switch(%d) = False" % (key, sw))
    if skip:
        out.append("\tSelect Case KeyCode")
        out.append("\t\tCase %s" % ", ".join(skip))
        out.append("\t\tCase Else")
        if had["Table1_KeyUp"]:
            out.append("\t\t\tTable1_KeyUp_orig KeyCode")
        out.append("\tEnd Select")
    elif had["Table1_KeyUp"]:
        out.append("\tTable1_KeyUp_orig KeyCode")
    out += ["End Sub", ""]
    out, _ = with_service_keys(out)
    # ---- the trough and the plunger lane
    t = m["trough"]
    out += ["Sub %s_Hit" % t["drain"],
            "\tbsTrough.AddBall Me",
            "\tPlaySoundAt \"fx_drain\", %s" % t["drain"]]
    out += ["\t" + c for c in dof.get(t["drain"] + "_Hit", ())]
    out += ["End Sub"]
    out += gen_plunger(m, had, dof)
    # ---- switches
    out.append("")
    if any(s.get("event") == "pass" for k, s in m["switches"].items() if k != "_"):
        # every spin restarts the quiet time, so one pass is one pulse; the
        # dictionary is made on first use (a top-level Set may never run)
        out += ["Dim PadPassAt",
                "Sub PadPassSw(sw)",
                "\tIf IsEmpty(PadPassAt) Then Set PadPassAt = CreateObject(\"Scripting.Dictionary\")",
                "\tIf PadPassAt.Exists(sw) Then",
                "\t\tIf GameTime - PadPassAt(sw) < %d Then PadPassAt(sw) = GameTime : Exit Sub" % PASS_MS,
                "\tEnd If",
                "\tPadPassAt(sw) = GameTime",
                "\tvpmTimer.PulseSw sw",
                "End Sub"]
    # PAD-974: balls the tribute makes for its own mechanics and never shows
    # are not the machine's (Batman 66's bat disc posts ride the turntable
    # over its lock triggers): a switch sub one of them runs does nothing. The
    # tribute calls some of these subs itself, with no ball (Batman 66's
    # swPlungerRest_UnHit): an ActiveBall that errors is not a helper
    helpers = m.get("helper_balls", [])
    if helpers:
        out += ["Function PadHelperBall()   ' ActiveBall is one of the tribute's unseen helper balls",
                "\tDim b, y",
                "\tPadHelperBall = False",
                "\tOn Error Resume Next",
                "\tSet b = ActiveBall",
                "\tIf Not IsObject(b) Then Exit Function",
                "\tOn Error GoTo 0",
                "\ty = False"]
        for h in helpers:
            out.append("\tIf IsObject(%s) Then y = y Or (b Is %s)" % (h, h))
        out += ["\tPadHelperBall = y", "End Function"]
    guard = "\tIf PadHelperBall() Then Exit Sub"
    for name, s in m["switches"].items():
        if name == "_":
            continue
        ev = s.get("event", "hit")
        sid = 1000 + s["id"]
        if ev == "hit":
            pulse = "vpmTimer.PulseSw %d" % sid
            if had.get(name + "_Hit") and calls_orig(name):
                rest = " : %s_Hit_orig" % name
            else:
                rest = fx(name + "_Hit") + also(s)
            if s.get("unless"):
                # PAD-1366: `unless`, a VBScript condition under which this hit
                # is not the machine's switch (the table's own sub still runs).
                # JAWS 50th's far right ramp re-fires its ball onto the left
                # ramp's return wire, over the trigger that is LEFT RAMP MADE:
                # that ball is not a left ramp. Evaluated once per hit, so a
                # condition that counts something down counts once.
                pulse = "If Not (%s) Then %s" % (s["unless"], pulse)
            if s.get("up") and s.get("unless"):
                out += ["Sub %s_Hit" % name] + ([guard] if helpers else []) + [
                        "\tIf ActiveBall.VelY < 0 Then", "\t\t" + pulse, "\tEnd If"]
                if rest:
                    out.append("\t" + rest[3:])
                out.append("End Sub")
            elif s.get("up") or s.get("unless"):
                # a ramp's opto the ball also rolls back over: one pulse a
                # shot, on the way up (PAD-907, Rush's time machine); the
                # table's own sub still runs on every hit
                out += ["Sub %s_Hit" % name] + ([guard] if helpers else []) + [
                        "\tIf ActiveBall.VelY < 0 Then %s" % pulse if s.get("up") else "\t" + pulse]
                if rest:
                    out.append("\t" + rest[3:])
                out.append("End Sub")
            elif helpers:
                out += ["Sub %s_Hit" % name, guard, "\t%s%s" % (pulse, rest), "End Sub"]
            else:
                out.append("Sub %s_Hit : %s%s : End Sub" % (name, pulse, rest))
        elif ev == "hold":
            b1 = "Controller.Switch(%d) = True" % sid
            b0 = "Controller.Switch(%d) = False" % sid
            if had.get(name + "_Hit") and calls_orig(name):
                b1 += " : %s_Hit_orig" % name
            else:
                b1 += fx(name + "_Hit") + also(s)
            if had.get(name + "_UnHit") and calls_orig(name):
                b0 += " : %s_UnHit_orig" % name
            else:
                b0 += fx(name + "_UnHit")
            if s.get("knock"):
                # PAD-1121: a ball held in the trigger (Munsters' Herman magnet) is
                # knocked off the opto by the next ball on the real machine; the
                # table's magnet grabs that ball too and nothing comes loose. So a
                # ball arriving while another sits in the trigger and `knock` (a
                # VBScript condition: the magnet is on) holds opens the switch, and
                # it stays open until the trigger is empty. The trigger counts its
                # balls, so one leaving another inside does not open it either.
                n, k = "PadIn_" + name, "PadKnocked_" + name
                g = [guard] if helpers else []
                out += (["Dim %s, %s" % (n, k), "Sub %s_Hit" % name] + g
                        + ["\t%s = %s + 1" % (n, n),
                           "\tIf %s > 1 Then" % n,
                           "\t\tIf %s Then %s = True" % (s["knock"], k),
                           "\tEnd If",
                           "\tController.Switch(%d) = Not CBool(%s)" % (sid, k)]
                        + ["\t" + x for x in b1.split(" : ", 1)[1:]]
                        + ["End Sub", "Sub %s_UnHit" % name] + g
                        + ["\t%s = %s - 1" % (n, n),
                           "\tIf %s <= 0 Then %s = 0 : %s = False" % (n, n, k),
                           "\tController.Switch(%d) = (%s > 0) And Not CBool(%s)" % (sid, n, k)]
                        + ["\t" + x for x in b0.split(" : ", 1)[1:]]
                        + ["End Sub"])
            elif helpers:
                out += ["Sub %s_Hit" % name, guard, "\t" + b1, "End Sub",
                        "Sub %s_UnHit" % name, guard, "\t" + b0, "End Sub"]
            else:
                out.append("Sub %s_Hit : %s : End Sub" % (name, b1))
                out.append("Sub %s_UnHit : %s : End Sub" % (name, b0))
        elif ev in ("spin", "pass"):
            body = ("vpmTimer.PulseSw %d" if ev == "spin" else "PadPassSw %d") % sid
            if had.get(name + "_Spin") and calls_orig(name):
                body += " : %s_Spin_orig" % name
            else:
                body += fx(name + "_Spin") + also(s)
            out.append("Sub %s_Spin : %s : End Sub" % (name, body))
        elif ev == "slingshot":
            body = "vpmTimer.PulseSw %d" % sid
            if had.get(name + "_Slingshot") and calls_orig(name):
                body += " : %s_Slingshot_orig" % name
            else:
                body += fx(name + "_Slingshot") + also(s)
            out.append("Sub %s_Slingshot : %s : End Sub" % (name, body))
        elif ev == "latch":
            # PAD-1206: a ball a MECHANISM holds (Iron Maiden's Sarcophagus). The ball
            # drops onto the trigger, the switch closes and stays closed: a pulse told
            # the game the lock was empty again at once, so it never counted the lock
            # and served another ball. No UnHit opens it either - the table switches
            # the trigger off under the ball as the mechanism turns - so the map's
            # `call` (a sub of its extra_vbs) notes the ball for the table's own
            # mechanics and the map's code opens the switch when the ball leaves.
            body = "Controller.Switch(%d) = True" % sid
            if s.get("call"):
                body += " : " + s["call"]
            if had.get(name + "_Hit") and calls_orig(name):
                body += " : %s_Hit_orig" % name
            else:
                body += fx(name + "_Hit") + also(s)
            if helpers:
                out += ["Sub %s_Hit" % name, guard, "	" + body, "End Sub"]
            else:
                out.append("Sub %s_Hit : %s : End Sub" % (name, body))
        elif ev == "drop":
            # PAD-952: a drop target's switch stays as the hit left it until
            # the game resets the bank (drop_resets): open on a machine whose
            # bank reads made while standing (`up_closed`), else made
            body = "Controller.Switch(%d) = %s" % (sid, "False" if s.get("up_closed") else "True")
            if s.get("call"):
                # PAD-1228: the map's sub that drops the target on the table
                # (Rush's instrument bank is three stand-up HitTargets the
                # tribute's own hit subs hid; with those out of the way it
                # stood like a stand-up and its switch only blinked)
                body += " : " + s["call"]
            if had.get(name + "_Hit") and calls_orig(name):
                body += " : %s_Hit_orig" % name
            else:
                body += fx(name + "_Hit") + also(s)
            if helpers:
                out += ["Sub %s_Hit" % name, guard, "\t" + body, "End Sub"]
            else:
                out.append("Sub %s_Hit : %s : End Sub" % (name, body))
    for sub_name, names in m.get("drop_resets", {}).items():
        if sub_name == "_":
            continue
        # the bank's reset coil stands every target of it up again
        sets = ["Controller.Switch(%d) = %s" % (1000 + m["switches"][n]["id"],
                                                "True" if m["switches"][n].get("up_closed") else "False")
                for n in names]
        out.append("Sub %s(e) : If e Then %s : End If : End Sub" % (sub_name, " : ".join(sets)))
    # ---- lamps
    if lamps:
        out += ["", "'---- the machine's lamps: number 1000 + node * 100 + LED index, one",
                "'     table light (or several) per insert; core.vbs calls LampCallback",
                "'     every tick with UseLamps = 0, and this reads ChangedLamps itself",
                "'     The dictionaries are made in PadLampsInit, not by top-level",
                "'     code here: Iron Maiden's script stops running its top level",
                "'     before this tail, and a Set up here never happened",
                "Dim PadLamps, PadLampState, PadTick, PadDark, PadCalls, PadLampHome",
                "Sub PadLampsInit",
                "\tSet PadLamps = CreateObject(\"Scripting.Dictionary\")",
                "\tSet PadLampState = CreateObject(\"Scripting.Dictionary\")",
                "\tSet PadLampHome = CreateObject(\"Scripting.Dictionary\")",
                "\tPadTick = 0"]
        for num, names in sorted(lamp_groups(m).items()):
            out.append("\tPadLamps.Add \"%d\", Array(%s)" % (num, ", ".join(names)))
        # an insert the table shows some other way (a fader's bulb, a plastic's
        # image, a flasher): the map's sub of extra_vbs, called (arg, value)
        out.append("\tSet PadCalls = CreateObject(\"Scripting.Dictionary\")")
        for num, calls in sorted(lamp_calls(m).items()):
            out.append("\tPadCalls.Add \"%d\", Array(%s)" % (num, ", ".join(
                "Array(GetRef(%s), %s)" % (vb(c["call"]), vb_value(c.get("arg", 0))) for c in calls)))
        # lights the machine has no LED for: held off, or the shadow game's
        # last state (an attract light, a blink) would stay on them
        out += ["\tPadDark = Array(%s)" % ", ".join(m.get("dark", [])),
                "\tPadReassertLamps",
                "End Sub",
                "Sub PadUpdateLamps",
                "\tDim chg, ii, o, k, c, f",
                "\tchg = Controller.ChangedLamps",
                "\tIf IsEmpty(chg) Then Exit Sub",
                "\tFor ii = 0 To UBound(chg)",
                "\t\tk = CStr(chg(ii, 0))",
                "\t\tIf PadLamps.Exists(k) Then",
                "\t\t\tPadLampState(k) = chg(ii, 1)",
                "\t\t\tFor Each o In PadLamps(k) : PadLampSet o, chg(ii, 1) : Next",
                "\t\tEnd If",
                "\t\tIf PadCalls.Exists(k) Then",
                "\t\t\tFor Each c In PadCalls(k)",
                "\t\t\t\tSet f = c(0) : f c(1), chg(ii, 1)",
                "\t\t\tNext",
                "\t\tEnd If",
                "\tNext",
                "End Sub",
                "Sub PadLampSet(o, v)   ' 0 off, 1 on, more: a lit RGB insert's colour",
                # PAD-1113: a light's Color and ColorFull come back from VPX as
                # OLE_COLOR, an unsigned VT_UI4 VBScript cannot compare ("Variable
                # uses an Automation type not supported", 458): read through CLng.
                # core.vbs calls LampCallback under On Error Resume Next, so the
                # error was silent and ended the whole batch: no colour insert lit.
                # Its own On Error keeps one light's failure to that light.
                "\tOn Error Resume Next",
                "\tIf v > 1 Then",
                # PAD-1714: a GI bulb the machine tints (Rush's red, white and
                # blue strings) keeps its own colours to go back to when the
                # game's GI is plain white again (the bridge sends 1 then)
                "\t\tIf Not PadLampHome.Exists(o.Name) Then PadLampHome.Add o.Name, Array(CLng(o.Color), CLng(o.ColorFull))",
                "\t\tIf CLng(o.ColorFull) <> v Then o.ColorFull = v : o.Color = PadDim(v)",
                "\t\tIf o.State <> 1 Then o.State = 1",
                "\tElse",
                "\t\tIf v = 1 And PadLampHome.Exists(o.Name) Then o.Color = PadLampHome(o.Name)(0) : o.ColorFull = PadLampHome(o.Name)(1) : PadLampHome.Remove o.Name",
                "\t\tIf o.State <> v Then o.State = v",
                "\tEnd If",
                "End Sub",
                "Function PadDim(v)   ' the light's Color beside ColorFull, as the table's SetLightColor makes it"]
        if had.get("PadFullColour"):
            # PAD-1101: JP's Foo Fighters sets Color = ColorFull; a Color a
            # 14th as bright left its lit arrows all but black
            out.append("\tPadDim = v")
        else:
            out.append("\tPadDim = RGB((v And 255) \\ 14, ((v \\ 256) And 255) \\ 14, ((v \\ 65536) And 255) \\ 14)")
        out += ["End Function",
                "Sub PadReassertLamps   ' the machine's last word on every mapped light, again",
                "\tDim k, o",
                "\tFor Each k In PadLampState.Keys",
                "\t\tIf PadLamps.Exists(k) Then",
                "\t\t\tFor Each o In PadLamps(k) : PadLampSet o, PadLampState(k) : Next",
                "\t\tEnd If",
                "\tNext",
                "\tFor Each o In PadDark",
                "\t\tIf o.State <> 0 Then o.State = 0",
                "\tNext",
                "End Sub",
                "Sub PadDumpLamps(path)   ' vpxkeys.py lamps <file>: every mapped light's state",
                "\tDim fso, f, k, o",
                "\tSet fso = CreateObject(\"Scripting.FileSystemObject\")",
                "\tSet f = fso.CreateTextFile(path & \".tmp\", True)",
                "\tFor Each k In PadLamps.Keys",
                "\t\tFor Each o In PadLamps(k) : f.WriteLine k & \" \" & o.Name & \" \" & o.State : Next",
                "\tNext",
                "\tf.Close",
                "\tIf fso.FileExists(path) Then fso.DeleteFile path",
                "\tfso.MoveFile path & \".tmp\", path",
                "End Sub"]
    for name, args in quiet.items():
        out.append("Sub %s%s : End Sub   ' PAD: quiet; the machine runs this now" % (name, args))
    # ---- saucers
    for k, s in saucers(m).items():
        # an entry opto the ball passes on its way in (PAD-910: Rush's side
        # scoop is SIDE SCOOP OPTO, then LOWER SIDE SCOOP where it rests and
        # the coil kicks; held on the opto, the game never kicked)
        enter = "vpmTimer.PulseSw 1%03d" % s["enter"] if s.get("enter") else ""
        # PAD-1933: a ball that finds the lane full leaves the way the coil
        # kicks one, at the stack's KickZ too (John Wick's VUK lifts the ball
        # onto the right wire; kicked flat, it never reached it)
        kickz = ", %s" % s["kickz"] if s.get("kickz") else ""
        if s.get("stack"):
            # a full lane: the ball has nowhere to stop and rolls back out
            if s.get("kick_from"):
                full = ["\t\t%sMe.DestroyBall : vpmCreateBall %s" % (off, s["kick_from"]),
                        "\t\t%s.Kick %d, %d%s" % (s["kick_from"], s["dir"], s["power"], kickz)]
            else:
                full = ["\t\tMe.Kick %d, %d" % (s["dir"], s["power"])]
            out += ["Sub %s_Hit" % k] + (["\t" + enter] if enter else []) + [
                    "\tIf bs%s.Balls >= %d Then" % (k, 1 + len(s["stack"]))] + full + [
                    "\t\tExit Sub",
                    "\tEnd If",
                    "\t%sbs%s.AddBall Me : PlaySoundAt \"fx_kicker_enter\", %s%s" % (off, k, k, fx(k + "_Hit"))]
            if s.get("held_ms"):          # the post is down: it rolls on through
                out.append("\tIf PadHeld%s And Not PadHeld%sRun Then PadHeld%s_Next" % (k, k, k))
            out.append("End Sub")
        elif s.get("lift") is not None:
            # PAD-1094: a kicker the ball cannot be kicked out of from where
            # it rests (Aerosmith's elevator: the kick bounced off its roof and
            # fell back in, a ball stuck for good). The table's own eject puts
            # the ball at this height first (ElevatorKickOut: eBall.Z = 35);
            # the coil does the same here, on the ball the kicker holds
            out += ["Dim PadLiftBall%s" % k,
                    "Sub %s_Hit : Set PadLiftBall%s = ActiveBall : %s%sbs%s.AddBall Me : "
                    "PlaySoundAt \"fx_kicker_enter\", %s%s : End Sub"
                    % (k, k, enter + " : " if enter else "", off, k, k, fx(k + "_Hit")),
                    "Sub PadLift%s_Sol(e)" % k,
                    "\tIf e Then",
                    "\t\tOn Error Resume Next",
                    "\t\tIf bs%s.Balls > 0 Then PadLiftBall%s.Z = %s" % (k, k, s["lift"]),
                    "\t\tOn Error Goto 0",
                    "\tEnd If",
                    "\tbs%s.SolOut e" % k,
                    "End Sub"]
        else:
            out.append("Sub %s_Hit : %s%sbs%s.AddBall Me : PlaySoundAt \"fx_kicker_enter\", %s%s : End Sub"
                       % (k, enter + " : " if enter else "", off, k, k, fx(k + "_Hit")))
        for f, fs in s.get("feeders", {}).items():
            # PAD-952: another hole into the same lane (Halloween's three left
            # scoops, one subway): its own entry opto, then the lane's stack
            fenter = "vpmTimer.PulseSw 1%03d : " % fs["enter"] if fs.get("enter") else ""
            cap = 1 + len(s.get("stack", []))
            if s.get("kick_from"):      # a full lane: out where the lane lets balls out
                full = "%sMe.DestroyBall : vpmCreateBall %s : %s.Kick %d, %d%s" % (
                    off, s["kick_from"], s["kick_from"], s["dir"], s["power"], kickz)
            else:
                full = "Me.Kick %d, %d" % (s["dir"], s["power"])
            out += ["Sub %s_Hit" % f,
                    "\t%sIf bs%s.Balls >= %d Then %s : Exit Sub" % (fenter, k, cap, full),
                    "\t%sbs%s.AddBall Me : PlaySoundAt \"fx_kicker_enter\", %s%s" % (off, k, f, fx(f + "_Hit")),
                    "End Sub"]
        if s.get("held_ms"):
            # a lock POST (PAD-901): the game holds it down for as long as it
            # wants balls out (Deadpool: 12 s at a multiball, every locked
            # ball rolling out under it), where a kicker coil is one pulse a
            # ball; a ball each held_ms while the post stays down
            out += ["Dim PadHeld%s, PadHeld%sRun" % (k, k),
                    "PadHeld%s = False : PadHeld%sRun = False" % (k, k),
                    "Sub PadHeld%s_Sol(e)" % k,
                    "\tPadHeld%s = CBool(e)" % k,
                    "\tIf PadHeld%s And Not PadHeld%sRun Then PadHeld%s_Next" % (k, k, k),
                    "End Sub",
                    "Sub PadHeld%s_Next" % k,
                    "\tPadHeld%sRun = False" % k,
                    "\tIf Not PadHeld%s Then Exit Sub" % k,
                    "\tIf bs%s.Balls = 0 Then Exit Sub" % k,
                    "\tbs%s.ExitSol_On" % k,
                    "\tPadHeld%sRun = True" % k,
                    "\tvpmTimer.AddTimer %d, \"PadHeld%s_Next '\"" % (s["held_ms"], k),
                    "End Sub"]
    # ---- solenoids
    out += ["", "'---- the machine's coils (godzilla-style numbering: the map's small numbers)"]
    held = {"bs%s.SolOut" % k: "PadHeld%s_Sol" % k for k, s in saucers(m).items() if s.get("held_ms")}
    held.update({"bs%s.SolOut" % k: "PadLift%s_Sol" % k for k, s in saucers(m).items()
                 if s.get("lift") is not None and not s.get("stack")})
    for num, s in m["solenoids"].items():
        if num == "_" or not s.get("callback"):
            continue
        cb = held.get(s["callback"], s["callback"])
        calls = dof.get("sol:" + num)
        if calls:
            # the coil's own action, then the DOF the table fired beside it
            out += ["Sub PadSol%s(e)" % num, "\t%s e" % cb, "\tIf e Then"]
            out += ["\t\t" + c for c in calls]
            out += ["\tEnd If", "End Sub",
                    "SolCallback(%s) = %s          ' %s" % (num, vb("PadSol" + num), s["name"])]
        else:
            out.append("SolCallback(%s) = %s          ' %s" % (num, vb(cb), s["name"]))
    for name, f in m.get("switch_fakes", {}).items():
        # a latched post the controller follows (PAD-968): its state, as a
        # solenoid of its own
        if name != "_" and isinstance(f, dict) and f.get("callback") and f.get("solenoid"):
            out.append("SolCallback(%d) = %s          ' %s, as the controller follows it"
                       % (int(f["solenoid"]), vb(f["callback"]), f.get("name", name)))
    fdof = {k: v for k, v in m.get("flipper_dof", {}).items() if k != "_"}
    fflag = flipper_flag(m)
    for const, sub in flips.items():
        arm = (had.get("_nfozzy") or {}).get(const)
        if arm:
            # nFozzy's tricks (nfozzy_arming), armed as the table's key handler
            # did: FlipperActivate on the press, FlipperDeActivate on the
            # release, each on its edge only (a coil's level may come again
            # unchanged), or the press flag itself for a table that sets it
            # (Hook); then the table's own flipper sub
            def on(b, p):
                return ("If %s <> 1 Then FlipperActivate %s, %s" % (p, b, p)) if b else "%s = 1" % p

            def off(b, p):
                return ("If %s = 1 Then FlipperDeActivate %s, %s" % (p, b, p)) if b else "%s = 0" % p
            out += ["Sub PadNfz_%s(e)" % const, "\tIf CBool(e) Then"]
            out += ["\t\t" + on(b, p) for b, p in arm]
            out += ["\tElse"]
            out += ["\t\t" + off(b, p) for b, p in arm]
            out += ["\tEnd If", "\t%s e" % sub, "End Sub"]
            sub = "PadNfz_" + const
        if fflag:
            # PAD-1096: the table's flipper sub plays its flipper sound and DOF
            # event only while ITS game runs (Batman 66: `if bGameInPlay then
            # PlaySoundAt SoundFXDOF(..., 101, ...)`), and the machine runs the
            # game: the flag is held up just for the table's own flip
            out += ["Sub PadFlipOn_%s(e)" % const,
                    "\tDim was : was = %s" % fflag,
                    "\t%s = True" % fflag,
                    "\t%s e" % sub,
                    "\t%s = was" % fflag,
                    "End Sub"]
            sub = "PadFlipOn_" + const
        if const in fdof:
            # PAD-1094: the table's DOF event for this flipper (its own script
            # names it, but never fires it on a flip), from the machine's coil
            out += ["Sub PadFlip_%s(e)" % const, "\t%s e" % sub,
                    "\tOn Error Resume Next   ' a table without controller.vbs has no DOF",
                    "\tIf e Then PadDOF %d, 1, DOFFlippers Else PadDOF %d, 0, DOFFlippers"
                    % (fdof[const], fdof[const]),
                    "End Sub"]
            sub = "PadFlip_" + const
        out.append("SolCallback(%s) = %s          ' the machine's flipper coil" % (const, vb(sub)))
    # ---- test hook
    out += ["", "Sub PadTestTimer_Timer",
            "\tOn Error Resume Next"]
    if lamps:
        # a light show the shadow game still runs (a LightSeq, a GI timer, a
        # tilt) can overwrite the machine's states; every half second they
        # are put back, so the machine always wins within that
        out.append("\tPadTick = PadTick + 1 : If PadTick Mod 5 = 0 Then PadReassertLamps")
    if m.get("test_shoot"):
        out.append("\tPadTraceTick")
    out += ["\tDim fso, p, f, parts",
            "\tSet fso = CreateObject(\"Scripting.FileSystemObject\")",
            "\tp = fso.GetSpecialFolder(2) & \"\\padvpx_keys.txt\"",
            "\tIf Not fso.FileExists(p) Then Exit Sub",
            "\tSet f = fso.OpenTextFile(p, 1)",
            "\tDo While Not f.AtEndOfStream",
            "\t\tparts = Split(Trim(f.ReadLine), \" \")",
            "\t\tIf UBound(parts) = 1 Then",
            "\t\t\tIf parts(0) = \"down\" Then Table1_KeyDown CInt(parts(1))",
            "\t\t\tIf parts(0) = \"up\" Then Table1_KeyUp CInt(parts(1))",
            "\t\t\tIf parts(0) = \"lamps\" Then PadDumpLamps parts(1)",
            "\t\tEnd If"]
    if m.get("test_shoot"):
        # a generated table's test shooter (vpxgen.PadShoot): a ball at a spot
        out += ["\t\tIf UBound(parts) = 4 Then",
                "\t\t\tIf parts(0) = \"shoot\" Then",
                "\t\t\t\tPadShoot CInt(parts(1)), CInt(parts(2)), CInt(parts(3)), CInt(parts(4))",
                "\t\t\tEnd If",
                "\t\tEnd If"]
    out += ["\tLoop",
            "\tf.Close",
            "\tfso.DeleteFile p",
            "End Sub", ""]
    out += [has_items(m.get("extra_vbs", ""), m.get("_names"))]
    return "\n".join(out) + "\n"


#: The coin door's service buttons on Visual Pinball's 7 8 9 0 (DirectInput
#: 8-11, VPM's coin door keys), in the coin door's order: Back, Minus, Plus,
#: Select. A first boot opens Guided Setup, where a player sets Free Play,
#: and a table without these could never leave it (PAD-882). The switch is
#: the controller's SERVICE number (padcontroller.py), not a title's id.
SERVICE_KEYS = [(8, 9011, "7: Service Back"), (9, 9010, "8: Service Minus"),
                (10, 9009, "9: Service Plus"), (11, 9008, "0: Service Select")]


#: PAD-1482: the arrow keys on the same four buttons, as a menu reads them:
#: Up and Down move (Minus, Plus), Right goes in (Select), Left comes out
#: (Back). DirectInput's codes. An arrow Visual Pinball already has for one of
#: its own keys (a cabinet with its flippers or nudges there) stays its own.
ARROW_KEYS = [(200, 9010, "Up: Service Minus"), (208, 9009, "Down: Service Plus"),
              (203, 9011, "Left: Service Back"), (205, 9008, "Right: Service Select")]
#: Visual Pinball's own keys, by the names its script engine gives them; read
#: with Eval, so a name an older Visual Pinball lacks is passed over.
VPX_OWN_KEYS = ("LeftFlipperKey", "RightFlipperKey", "StagedLeftFlipperKey",
                "StagedRightFlipperKey", "LeftMagnaSave", "RightMagnaSave", "PlungerKey",
                "StartGameKey", "AddCreditKey", "AddCreditKey2", "LockbarKey",
                "LeftTiltKey", "RightTiltKey", "CenterTiltKey", "MechanicalTilt")


def arrow_function_vbs():
    """PadArrow(k): the service switch an arrow key presses, 0 for any other
    key or an arrow Visual Pinball has for its own. The same text is in
    PADSPIKE2.vbs, for tables that load the system script."""
    out = ["' PAD: the arrow keys on the coin door's buttons (vpxshadow.py, PAD-1482):",
           "' Up Minus, Down Plus, Left Back, Right Select. An arrow Visual Pinball",
           "' has for one of its own keys stays its own.",
           "Function PadArrow(ByVal k)",
           "\tPadArrow = 0",
           "\tSelect Case k"]
    out += ["\t\tCase %d PadArrow = %d   ' %s" % (k, sw, what) for k, sw, what in ARROW_KEYS]
    out += ["\t\tCase Else Exit Function",
            "\tEnd Select",
            "\tDim n, v",
            "\tOn Error Resume Next",
            "\tFor Each n In Array(%s)" % ", ".join('"%s"' % n for n in VPX_OWN_KEYS),
            "\t\tv = Empty : v = Eval(n)",
            "\t\tIf v = k Then PadArrow = 0",
            "\tNext",
            "\tOn Error Goto 0",
            "End Function"]
    return out


_PAD882_LINE = re.compile(r"If KeyCode = (8|9|10|11) Then Controller\.Switch\(90(08|09|10|11)\) = ")
_PAD882_GUARD = "If KeyCode < 8 Or KeyCode > 11 Then "


def with_service_keys(lines):
    """`lines` (a script's) with the service buttons in the bridge's
    Table1_KeyDown / Table1_KeyUp, on 7 8 9 0 and the arrow keys, and the
    table's own handler kept off those keys. Used by the patch and, for a
    table patched before PAD-882 or PAD-1482, by service_keys_in_place: all
    give the same script. -> (lines, changed)."""
    if any("PadArrow(KeyCode)" in ln for ln in lines):
        return lines, False
    out, sub, changed = [], None, False
    lo, hi = SERVICE_KEYS[0][0], SERVICE_KEYS[-1][0]
    for ln in lines:
        s, cr = ln.strip(), "\r" if ln.endswith("\r") else ""
        if s in ("Sub Table1_KeyDown(ByVal KeyCode)", "Sub Table1_KeyUp(ByVal KeyCode)"):
            sub = "True" if "KeyDown" in s else "False"
            if sub == "True":
                out += [x + cr for x in arrow_function_vbs()]
            out.append(ln)
            out += ["\tIf KeyCode = %d Then Controller.Switch(%d) = %s   ' %s%s"
                    % (k, sw, sub, what, cr) for k, sw, what in SERVICE_KEYS]
            out.append("\tIf PadArrow(KeyCode) Then Controller.Switch(PadArrow(KeyCode)) = %s"
                       "   ' arrows: Up Minus, Down Plus, Left Back, Right Select%s" % (sub, cr))
            changed = True
            continue
        if sub and s == "End Sub":
            sub = None
        elif sub and _PAD882_LINE.match(s):
            continue                        # a PAD-882 table's: written again above
        elif sub:
            call = s[len(_PAD882_GUARD):] if s.startswith(_PAD882_GUARD) else s
            if call in ("Table1_KeyDown_orig KeyCode", "Table1_KeyUp_orig KeyCode"):
                ln = "%sIf (KeyCode < %d Or KeyCode > %d) And PadArrow(KeyCode) = 0 Then %s%s" % (
                    ln[:len(ln) - len(ln.lstrip())], lo, hi, call, cr)
        out.append(ln)
    return out, changed


def service_keys_in_place(path):
    """A table this patcher wrote before PAD-882 (or PAD-1482's arrow keys)
    gets the service keys where it is, once (the tab's Play runs this, as it quiets old soundtracks).
    Returns the report lines, [] when there was nothing to do."""
    table = vpxfile.VpxTable(path)
    script = table.script()
    table.ole.close()
    if "(vpxshadow.py)" not in script:
        return []                           # not a scripted tribute this kit patched
    lines, changed = with_service_keys(script.split("\n"))
    if not changed:
        return []
    tmp = path + ".pad-keys.tmp"
    vpxfile.write_patched(path, tmp, script="\n".join(lines))
    check = vpxfile.VpxTable(tmp)
    ok = check.verify()
    check.ole.close()
    if not ok:
        os.remove(tmp)
        return ["WARNING: %s with the service keys does not verify; left as it was"
                % os.path.basename(path)]
    os.replace(tmp, path)
    return ["keys: the coin door's service buttons on 7 8 9 0 (Back, Minus, Plus, Select) "
            "and the arrow keys (Left Back, Up Minus, Down Plus, Right Select)"]


def flipper_subs(m, had):
    """core.vbs flipper constant -> the table's own flipper sub, for the
    machine's flipper coils to call. The map's `flippers` names them
    (`{"sLLFlipper": "SolLFlipper", ...}`); without it, a table's SolLFlipper /
    SolRFlipper / SolULFlipper / SolURFlipper are taken when it has them."""
    flips = dict(m.get("flippers", {}))
    flips.pop("_", None)
    if not flips:
        for const, sub in (("sLLFlipper", "SolLFlipper"), ("sLRFlipper", "SolRFlipper"),
                           ("sULFlipper", "SolULFlipper"), ("sURFlipper", "SolURFlipper")):
            if had.get(sub):
                flips[const] = sub
    return flips


def flipper_warnings(m, had, lines):
    """PAD-1112: what leaves the machine's flipper coils moving nothing. A
    tribute that flips inline in its key handlers (Munsters: `If
    bGameInPlay ... LF.Fire`) has no SolLFlipper, and without the map's
    `flippers` its flippers never move: the keys go to the machine, the
    table's handler flips only while its own game runs. A sub the map names
    must be in the script or the map's extra_vbs."""
    flips = flipper_subs(m, had)
    if not flips:
        return ["WARNING: the machine's flipper coils move nothing: the table has no "
                "SolLFlipper/SolRFlipper and the map names no `flippers`"]
    extra = (m.get("extra_vbs") or "").split("\n")
    out = ["WARNING: the map's flipper sub %s is in neither the table's script nor extra_vbs"
           % sub for sub in dict.fromkeys(flips.values())
           if not has_sub(lines, sub) and not has_sub(extra, sub)]
    # PAD-1511: the machine's upper flipper coil (core.vbs's sURFlipper 34 /
    # sULFlipper 36) calls only a sub the map names for it: RebelB's JP 30th
    # flips its third bat in SolRFlipper2, which no default picks, and that
    # bat never moved. A table whose lower flipper's sub moves the upper bat
    # too (JPSalas's JP 4.02: RightFlipper and RightFlipper1) needs none
    sols = {str(k) for k in m.get("solenoids", {})}
    for num, const, lower in (("34", "sURFlipper", "sLRFlipper"), ("36", "sULFlipper", "sLLFlipper")):
        if num in sols and const not in flips and len(bats_moved(lines + extra, flips.get(lower))) < 2:
            out.append("WARNING: the machine's %s coil (%s) moves nothing: the map's `flippers` "
                       "names no sub for %s" % (m["solenoids"][num].get("name", num), num, const))
    return out


#: a call of nFozzy's FlipperActivate as a statement: its bat and press flag
_NFZ_ARM = re.compile(r"(?:^|:|\bThen\b|\bElse\b)\s*(?:Call\s+)?FlipperActivate\s*\(?\s*(\w+)\s*,\s*(\w+)", re.I)
#: nFozzy's polarity objects name their flipper: `LF.SetObjects "LF", LeftFlipper, TriggerLF`
#: (newer), `LF.Object = LeftFlipper` (older)
_NFZ_ALIAS = re.compile(r"^\s*(\w+)\.(?:SetObjects\s+\"\w*\"\s*,\s*(\w+)|Object\s*=\s*(\w+)\s*$)", re.I)
#: the key a line of a key handler is about: `If keycode = LeftFlipperKey`, `Case LeftFlipperKey`,
#: or a key of the table's own (Harlem Globetrotters' KeyUpperLeft)
_NFZ_KEY = re.compile(r"(?:\bkeycode\s*=\s*|^\s*Case\s+)(\w+)", re.I)
#: a press flag set straight in a key handler (Hook: `If keycode = LeftFlipperKey Then LFPress = 1`)
_NFZ_FLAG = re.compile(r"(?:^|:|\bThen\b|\bElse\b)\s*(\w*F\w*Press\w*)\s*=\s*1\b", re.I)
#: the machine's flipper coils, by the cabinet button that fires them
_NFZ_SIDE = {"sLLFlipper": "leftflipperkey", "sULFlipper": "leftflipperkey",
             "sLRFlipper": "rightflipperkey", "sURFlipper": "rightflipperkey"}


def _code_only(ln):
    """`ln` without its comment: from the first ' outside a string literal on."""
    q = False
    for i, ch in enumerate(ln):
        if ch == '"':
            q = not q
        elif ch == "'" and not q:
            return ln[:i]
    return ln


def sub_chain(lines, sub, seen=None):
    """The code of `sub` and of every sub of the script it hands on to,
    comments stripped (the walk bats_moved makes)."""
    seen = set() if seen is None else seen
    if not sub or sub.lower() in seen:
        return []
    seen.add(sub.lower())
    start = re.compile(r"^\s*(?:Public\s+|Private\s+)?Sub\s+%s\b" % re.escape(sub), re.I)
    body, inside, calls = [], False, set()
    for ln in lines:
        if not inside:
            inside = bool(start.match(ln))
            if not inside:
                continue
            ln = start.sub("", ln)
        ln = _code_only(ln)
        body.append(ln)
        calls |= set(re.findall(r"(?:^|:|\bThen\b|\bElse\b)\s*(\w+)(?=\s|$)", ln, re.I))
        if re.search(r"(?:^|:)\s*End\s+Sub\b", ln, re.I):
            break
    for c in calls:
        if has_sub(lines, c):
            body += sub_chain(lines, c, seen)
    return body


def _nfz_key_pairs(lines):
    """The table's own arming, as its key handler does it: key (lower case)
    -> [(bat, press)], from the FlipperActivate calls under each key in its
    KeyDown sub (Table1_KeyDown, renamed `_orig` by now, or a table's own
    name: Tommy_KeyDown), and (None, press) for a press flag it sets itself
    (Hook: `LFPress = 1`)."""
    out, cur, inside = {}, None, False
    start = re.compile(r"^\s*(?:Public\s+|Private\s+)?Sub\s+\w+_KeyDown(?:_orig)?\b", re.I)
    for ln in lines:
        if not inside:
            inside = bool(start.match(ln))
            cur = None
            continue
        code = _code_only(ln)
        if re.search(r"(?:^|:)\s*End\s+Sub\b", code, re.I):
            inside = False
            continue
        k = _NFZ_KEY.search(code)
        if k:
            cur = k.group(1).lower()
        found = _NFZ_ARM.findall(code) + [(None, f) for f in _NFZ_FLAG.findall(code)]
        for bat, press in found:
            if cur:
                pr = out.setdefault(cur, [])
                if (bat, press) not in pr and not any(p.lower() == press.lower() for _, p in pr):
                    pr.append((bat, press))
    return out


def nfozzy_arming(m, had, lines):
    """nFozzy's flipper tricks, armed from the machine's flipper coils.

    An nFozzy table arms end-of-stroke torque, live catch and the cradle check
    (FlipperTricks) through the press flags (LFPress, RFPress) that its
    FlipperActivate / FlipperDeActivate set, and many tables call those from
    their own key handler, beside their SolLFlipper. A table the machine flips
    never reaches that handler for the flipper keys (gen's `skip`), so the
    tricks never arm: the flipper fires, as a plain flipper. PAD-1610 wrote the
    fix by hand in the Deadpool and Munsters mods' maps (PadLFlip / PadRFlip);
    this does it for every table, from the table's own code, since tables do
    it differently (names, upper flippers, polarity objects, their own edits).

    -> (const -> [(bat, press)], report lines). For each coil, the table's own
    `FlipperActivate <bat>, <press>` pairs: those whose bat the coil's flipper
    sub moves (through nFozzy's `LF.Object = LeftFlipper` too), else, for a
    lower flipper, those its key handler arms under that coil's button. A map
    names them outright with `"nfozzy_arm": {"sLLFlipper": [["LeftFlipper",
    "LFPress"]], ...}`, or turns this off with `"nfozzy_arm": false`.

    Left alone: a table without nFozzy (no FlipperActivate and
    FlipperDeactivate), and a flipper whose sub (or a sub it calls) arms
    already: calls FlipperActivate (a PAD-1610 map's PadLFlip, Jurassic Park,
    Rush, King Kong, a table someone fixed by hand) or sets its press flag
    itself (the Star Wars TFC mod's `lfpress = 1`)."""
    want = m.get("nfozzy_arm")
    if want is False:
        return {}, []
    if not (has_sub(lines, "FlipperActivate") and has_sub(lines, "FlipperDeactivate")):
        return {}, []
    extra = (m.get("extra_vbs") or "").split("\n")
    flips = flipper_subs(m, had)
    if isinstance(want, dict):
        arm = {c: [tuple(p) for p in v] for c, v in want.items() if c in flips and v}
        return arm, (["flippers: nFozzy's tricks armed from the machine's coils, as the map names "
                      "them (%s)" % "; ".join("%s: %s" % (c, ", ".join("%s/%s" % bp for bp in v))
                                              for c, v in arm.items())] if arm else [])
    pairs = {}
    for ln in lines:
        for bat, press in _NFZ_ARM.findall(_code_only(ln)):
            pairs.setdefault(bat.lower(), (bat, press))
    alias = {}
    for ln in lines:
        a = _NFZ_ALIAS.match(_code_only(ln))
        if a:
            alias[a.group(1).lower()] = (a.group(2) or a.group(3)).lower()
    keyed = _nfz_key_pairs(lines)
    chains = {c: sub_chain(lines + extra, s) for c, s in flips.items()}
    moved = {c: {alias.get(b, b) for b in bats_moved(lines + extra, s)} for c, s in flips.items()}

    def armed(body, press=None):
        if any(re.search(r"\bFlipperActivate\b", b, re.I) for b in body):
            return True
        flag = re.escape(press) if press else r"\w*F\w*Press\w*"
        return any(re.search(r"(?:^|:|\bThen\b|\bElse\b)\s*%s\s*=\s*1\b" % flag, b, re.I)
                   for b in body)

    arm, rep, unplaced = {}, [], []
    for const in flips:
        if armed(chains[const]):
            continue
        # the pairs for the bats this coil's sub moves
        got = [pairs[b] for b in sorted(moved[const]) if b in pairs]
        if not got and const in ("sLLFlipper", "sLRFlipper"):
            # else what the key handler arms under this coil's button, but not
            # a bat another coil's sub moves (an upper flipper on its own coil)
            others = set().union(*[moved[c] for c in flips if c != const])
            got = [bp for bp in keyed.get(_NFZ_SIDE[const], [])
                   if bp[0] is None or bp[0].lower() not in others]
        got = [bp for bp in got if not armed(chains[const], bp[1])]
        if got:
            arm[const] = got
        elif pairs or keyed:
            unplaced.append(const)
    if not pairs and not any(keyed.values()) and not any(armed(b) for b in chains.values()):
        rep.append("nfozzy: the table has FlipperActivate but never calls it, before the "
                   "patch or after: its flipper tricks are not armed")
    if arm:
        rep.append("flippers: nFozzy's tricks armed from the machine's coils (%s)" % "; ".join(
            "%s: %s" % (c, ", ".join("%s/%s" % (b or "flag", p) for b, p in v)) for c, v in arm.items()))
    if any(c in ("sLLFlipper", "sLRFlipper") for c in unplaced):
        rep.append("WARNING: nFozzy: no FlipperActivate pair found for %s; name them in the map's "
                   "`nfozzy_arm`" % ", ".join(unplaced))
    return arm, rep


def bats_moved(lines, sub, seen=None):
    """The flipper objects `sub` turns up (`X.RotateToEnd`, `X.Fire`), and
    those of the subs it hands on to (Bond's map: PadLFlip calls the table's
    SolLFlipper)."""
    seen = set() if seen is None else seen
    if not sub or sub.lower() in seen:
        return set()
    seen.add(sub.lower())
    start = re.compile(r"^\s*(?:Public\s+|Private\s+)?Sub\s+%s\b" % re.escape(sub), re.I)
    bats, inside, calls = set(), False, set()
    for ln in lines:
        if not inside:
            inside = bool(start.match(ln))
            if not inside:
                continue
            ln = start.sub("", ln)
        # code only: a comment names bats too (Rollercoaster Tycoon VPW's
        # `RightFlipper1.RotateToEnd 'rightflipper.rotatetoend`)
        ln = _code_only(ln)
        bats |= {b.lower() for b in re.findall(r"(\w+)\.(?:RotateToEnd|Fire)\b", ln, re.I)}
        calls |= set(re.findall(r"(?:^|:|\bThen\b|\bElse\b)\s*(\w+)(?=\s|$)", ln, re.I))
        if re.search(r"(?:^|:)\s*End\s+Sub\b", ln, re.I):
            break
    for c in calls:
        if has_sub(lines, c):
            bats |= bats_moved(lines, c, seen)
    return bats


def flipper_flag(m):
    """PAD-1096: the table's own game-running flag its flipper subs check
    before their sound and DOF (`"flipper_flag": {"flag": "bGameInPlay"}`, or
    the bare name), or None."""
    f = m.get("flipper_flag")
    if isinstance(f, dict):
        f = f.get("flag")
    if not f:
        return None
    if not re.match(r"^[A-Za-z_]\w*$", f):
        raise ValueError("flipper_flag %r is not a VBScript variable name" % (f,))
    return f


def ramp_roll_off(lines):
    """PAD-1622: a Fleep / nFozzy table's ramp-roll sounds. `WireRampOn` puts
    the ActiveBall on a RampBalls list of 5, `WireRampOff` takes it off; on its
    own a ball leaves the list only once it is down on the playfield (Z < 30).
    The table's own kicker subs up on a ramp call WireRampOff before they
    swallow the ball; the bridge's stand-ins must too, or each ball a lock on
    a ramp takes stays on the list for good (Deadpool Color Rush: the Katana
    lock's four balls, their wire loop never stopping, one slot left)."""
    pat = re.compile(r"^\s*(?:Public\s+)?Sub\s+WireRampOff\s*(?:\(\s*\))?\s*(?::|'|$)", re.I)
    return any(pat.match(ln) for ln in lines)


def has_sub(lines, name):
    pat = re.compile(r"^\s*(?:Public\s+|Private\s+)?(?:Sub|Function)\s+%s\b" % re.escape(name), re.I)
    return any(pat.match(ln) for ln in lines)


def dof_calls(lines, m):
    """Handler -> the table's DOF calls the bridge's own sub must make: what
    each stood-in event sub fires at its own level (gen uses it only where
    the original is not called), and per coil what the table fires beside
    kicking the trough's release, a saucer or the auto plunger. Read from the
    script as written, before any sub is renamed or line neutered."""
    stmts = list(_walk(lines))
    dof = {}
    snd = frozenset(n.lower() for n in m.get("_shapes", ())) or True
    for name, s in m["switches"].items():
        if name != "_":
            for ev in EVENT_SUBS[s.get("event", "hit")]:
                # `own_sound: false`: a coil's callback sounds it (Foo
                # Fighters' kick target), not the switch's own sub as well
                dof[name + ev] = dof_of_sub(stmts, name + ev, sounds=s.get("own_sound", True) and snd)
    for name in [m["trough"]["drain"]] + list(saucers(m)):
        # the drain's stand-in plays fx_drain itself; a saucer's Hit sub is
        # bsX.AddBall, which plays nothing (its kick sound is below)
        dof[name + "_Hit"] = dof_of_sub(stmts, name + "_Hit", sounds=name != m["trough"]["drain"] and snd)
    if m.get("plunger"):                 # PAD-1099: the lane's own subs no longer run
        for ev in ("_Hit", "_UnHit"):
            dof[m["plunger"]["lane_trigger"] + ev] = dof_of_sub(stmts, m["plunger"]["lane_trigger"] + ev,
                                                                sounds=snd)
    fires = {"bsTrough.SolOut": m["trough"]["release"]}
    fires.update({"bs%s.SolOut" % k: k for k in saucers(m)})
    if m.get("plunger"):
        fires["PadAutoPlunge"] = m["plunger"]["autoplunge"]
    for num, s in m["solenoids"].items():
        obj = fires.get(s.get("callback")) if num != "_" else None
        if obj:
            # a cvpmBallStack kicks without a sound (no InitExitSnd); the
            # impulse plunger plays its own (InitExitSnd), so not twice
            dof["sol:" + num] = dof_at_fire(stmts, obj, sounds=s["callback"] != "PadAutoPlunge" and snd)
    return {k: v for k, v in dof.items() if v}


def patch(script, m):
    rep = []
    lines = script.split("\n")
    dof = dof_calls(lines, m)
    for name in m["switches"]:
        if name != "_" and _calls_orig(m, name):   # its own sub runs and fires them
            for k in [k for k in dof if k.rsplit("_", 1)[0] == name]:
                del dof[k]
    if m.get("plunger") and _calls_orig(m, m["plunger"]["lane_trigger"]):
        for ev in ("_Hit", "_UnHit"):
            dof.pop(m["plunger"]["lane_trigger"] + ev, None)
    dofs = {k: [c for c in v if is_dof(c)] for k, v in dof.items()}
    if any(dofs.values()):
        rep.append("DOF carried into the bridge: %s" % ", ".join(
            "%s (%s)" % (k, ", ".join(c.split()[1].rstrip(",") for c in v)) for k, v in dofs.items() if v))
    snds = {k: [c for c in v if not is_dof(c) and c != "On Error Resume Next"] for k, v in dof.items()}
    if any(snds.values()):
        rep.append("sounds carried into the bridge: %s" % ", ".join(
            "%s (%s)" % (k, ", ".join(_sound_name(c) for c in v)) for k, v in snds.items() if v))
    if m.get("b2s_name"):
        rename_game(lines, m["b2s_name"], rep)
    had = {}
    for name in ("Table1_Init", "Table1_KeyDown", "Table1_KeyUp", "Table1_Exit",
                 "Table1_Paused", "Table1_UnPaused", m["trough"]["drain"] + "_Hit"):
        had[name] = rename_sub(lines, name, rep)
    p = m.get("plunger")
    if p:
        for ev in ("_Hit", "_UnHit"):
            had[p["lane_trigger"] + ev] = rename_sub(lines, p["lane_trigger"] + ev, rep)
    for name, s in m["switches"].items():
        if name == "_":
            continue
        for ev in EVENT_SUBS[s.get("event", "hit")]:
            had[name + ev] = rename_sub(lines, name + ev, rep)
    for name in m.get("replaced_subs", []):
        rename_sub(lines, name, rep)
    for k, sc in saucers(m).items():
        rename_sub(lines, k + "_Hit", rep)
        for f in sc.get("feeders", {}):
            rename_sub(lines, f + "_Hit", rep)
    for sub in ("SolLFlipper", "SolRFlipper", "SolULFlipper", "SolURFlipper"):
        had[sub] = has_sub(lines, sub)
    had["WireRampOff"] = ramp_roll_off(lines)
    if had["WireRampOff"] and saucers(m):
        rep.append("ramp sounds: each kicker takes the ball it holds off the table's "
                   "ramp-roll list first (WireRampOff), so no held ball stays on it")
    rep.extend(flipper_warnings(m, had, lines))
    had["_nfozzy"], nfz_rep = nfozzy_arming(m, had, lines)
    rep.extend(nfz_rep)
    quiet = {}
    for name in m.get("quiet_subs", []):
        args = quiet_sub(lines, name, rep)
        if args is not None:
            quiet[name] = args
    walks = empty_walks(lines, quiet, rep)
    if walks:
        lines.append("' PAD: what only a quieted Sub filled, empty, so its loops walk nothing (vpxshadow.py)")
        lines.extend("%s = Array()" % v for v in walks)
    neuter(lines, m.get("neuter", []), rep)
    route_b2s(lines, rep)
    had["PadLoadEM"] = early_b2s(lines, rep)
    own_lamp_reads(lines, rep)
    # PAD-1767: the map's `full_colour` overrules the guess - John Wick's
    # SetLightColor dims Color, but its arrows are white art, and a lit
    # colour came out a pale pink a player could not tell from white
    had["PadFullColour"] = bool(m.get("full_colour", full_colour_lights(script)))
    if had["PadFullColour"]:
        rep.append("lit RGB inserts take their colour whole (%s)" % (
            "the map's full_colour" if "full_colour" in m else "the script's SetLightColor sets Color = ColorFull"))
    stub = pup_stub(lines, rep, force=m.get("pup_stub") == "always") if m.get("pup_stub") else ""
    # PAD-1187: on by default for every table. A FlexDMD (or UltraDMD) a PC
    # has installed opens its own DMD window, and on John Wick it sat over
    # the machine's LCD, which is the only display behind a PAD table. A map
    # sets the key to false to keep the table's own library (then FlexDMD
    # is still made optional below, for a PC without it).
    for key, (progid, cls, label) in DMD_STUBS.items():
        if m.get(key, True):
            stub += flexdmd_stub(lines, rep, progid, cls, label)
    flex_optional(lines, rep)
    # what core.vbs's PinMAMETimer expects a VPM table to declare, at the TOP:
    # Iron Maiden loads core.vbs and controller.vbs itself near its start,
    # and they died on "Variable is undefined: 'UseSolenoids'" with this line
    # at the end of the script, not yet run
    # after Option Explicit wherever it is (Aerosmith's is on line 133, under
    # a long comment header): before it, VBScript refuses the whole script
    at = next((i + 1 for i, ln in enumerate(lines)
               if ln.strip().lower().startswith("option explicit")), 0)
    lines.insert(at, "Const UseSolenoids = 1, UseLamps = 0, UseGI = 0, UsePdbLeds = 0"
                     "   ' PAD: for core.vbs (vpxshadow.py)")
    if not re.search(r'GetTextFile\("core\.vbs"\)', "\n".join(lines), re.I):
        # PAD-943: a tribute on controller.vbs alone (Drummer72's Primus and Can
        # Crusher) never loads core.vbs, which the bridge's cvpmBallStack and
        # vpmTimer need: loaded before the table's Init sub, after its own
        # Consts (core.vbs after the table's Consts - see the README's "What
        # Visual Pinball itself turned up")
        init = next((i for i, ln in enumerate(lines)
                     if re.match(r"\s*Sub\s+Table1_Init\b", ln, re.I)), len(lines))
        lines.insert(init, 'ExecuteGlobal GetTextFile("core.vbs")   \' PAD: the bridge needs core.vbs (vpxshadow.py)')
    text = "\n".join(lines) + gen(m, had, quiet, dof) + stub
    return text, rep


def trigger_winding(points):
    """PAD-1904: a trigger's drag points in the order Visual Pinball's editor
    draws them (every trigger on the tables checked runs this way round). A
    trigger drawn the other way round lets a ball in and out over and over as
    it crosses the edge: John Wick's car nose sent CAR FRONT OPTO 14 times a
    shot. Same points, turned round when they run the other way."""
    n = len(points)
    area = sum(points[i][0] * points[(i + 1) % n][1] - points[(i + 1) % n][0] * points[i][1]
               for i in range(n))
    return list(reversed(points)) if area > 0 else list(points)


def retrofit_items(table, m):
    by_name, first = {}, {}
    for data in table.items:
        kind, name, pos = table.item_info(data)
        by_name[name.lower()] = (kind, data)
        first.setdefault(kind, data)

    def source(name, kind):
        # PAD-1127: the clone is only a template (its look; the copy gets its
        # own name and place), so a copy of the table without it, or naming it
        # in another case, takes any object of the kind instead of failing
        k, data = by_name.get((name or "").lower(), ("", None))
        if k == kind:
            return k, data
        assert kind in first, "the table has no %s to copy for %s" % (kind, name)
        return kind, first[kind]
    items = []
    rl = m.get("retrofit_lights", {})
    for name, v in rl.get("lights", {}).items():
        if name == "_":
            continue
        kind, src = source(v.get("clone", rl.get("clone")), "Light")
        item = vpxfile.clone_item(src, name, *v["at"])
        # PAD-1362: a clone keeps its source's outline and falloff - JAWS 50th's
        # deck lights were arrows lit over round red circles - so `fields` (as
        # item_fields) and `round` (as round_lights, after the fields so a new
        # falloff sizes the circle) give the copy a look of its own
        if v.get("fields"):
            item = vpxfile.set_fields(item, {
                tag: struct.pack("<f" if isinstance(x, float) else "<i", x) for tag, x in v["fields"].items()})
        if v.get("round"):
            item = round_light(item, tuple(v["at"]))
        items.append(item)
    # PAD-922: a switch where the table has no object - a Trigger cloned from
    # `clone`, given its own `shape` (drag points), switched on, drawn as
    # nothing and on the playfield (SURF: John Wick's arch triggers sit on a
    # ramp), so a ball reaching the spot reaches the machine's switch.
    # PAD-925: or on the ramp `surface` names - a trigger at playfield height
    # never meets a ball rolling 80 units up Rush's time machine ramp - and
    # `radius` is the reach of a cvpmMagnet built on it (core.vbs takes
    # the trigger's Radius as the magnet's size)
    for name, v in m.get("retrofit_triggers", {}).items():
        if name == "_":
            continue
        kind, src = source(v["clone"], "Trigger")
        surf = v.get("surface", "")
        assert not surf or by_name.get(surf.lower(), ("",))[0] in ("Ramp", "Wall"), surf
        fields = {"EBLD": struct.pack("<i", 1), "SHAP": struct.pack("<i", 0),
                  "SURF": struct.pack("<I", len(surf)) + surf.encode("latin1")}
        if "radius" in v:
            fields["RADI"] = struct.pack("<f", float(v["radius"]))
        item = vpxfile.reshape_item(vpxfile.clone_item(src, name, 0, 0), trigger_winding(v["shape"]))
        items.append(vpxfile.set_fields(item, fields))
    # PAD-1392: a drop target's look on a primitive the script can move - Visual
    # Pinball 10.8 bakes a drop target's place into its mesh when play starts
    # (put_X/put_Y move nothing), but redraws a non-static primitive where its
    # X, Y, Z and RotZ say every frame. JAWS 50th's fin glides along the chum
    # line on one of these while JP's seven targets stay its unseen physics.
    for name, v in m.get("retrofit_targets", {}).items():
        if name == "_":
            continue
        kind, src = source(v["clone"], "Primitive")
        k, look = by_name.get(v["look"].lower(), ("", None))
        assert k == "HitTarget", "%s: no drop target named %s to take the look of" % (name, v["look"])
        items.append(target_primitive(src, look, name))
    # PAD-1431: a ramp the table has none of: a copy of one of its own
    # (`clone`, which must be there: its wires, material and look) along drag
    # points of its own (`shape`, as many as the clone has; the first is the
    # ramp's foot at HTBT, the last its head at HTTP), given `fields` as
    # item_fields does. JAWS 50th's center ramp turnaround is a wire form,
    # as the machine's is, where JP's middle lane ran on to his wave ramp.
    for name, v in m.get("retrofit_ramps", {}).items():
        if name == "_":
            continue
        k, src = by_name.get(v["clone"].lower(), ("", None))
        assert k == "Ramp", "%s: the table has no ramp named %s to copy" % (name, v["clone"])
        item = vpxfile.reshape_item(vpxfile.clone_item(src, name, 0, 0), v["shape"])
        if v.get("fields"):
            item = vpxfile.set_fields(item, {tag: _field_bytes(x) for tag, x in v["fields"].items()})
        items.append(item)
    # PAD-1511: any other object the table lacks - a copy of its own `clone`
    # (which must be there, of the `kind` given), moved to `at` [x, y] or laid
    # along drag points of its own (`shape`), and given `fields` as item_fields
    # does. RebelB's JP 30th has its Newton ball only painted on the playfield:
    # two kickers hold real balls there and a wall round them takes the hit.
    for name, v in m.get("retrofit_items", {}).items():
        if name == "_":
            continue
        k, src = by_name.get(v["clone"].lower(), ("", None))
        assert k == v["kind"], "%s: the table has no %s named %s to copy" % (name, v["kind"], v["clone"])
        if "shape" in v:
            item = vpxfile.reshape_item(vpxfile.clone_item(src, name, 0, 0), v["shape"])
        else:
            item = vpxfile.clone_item(src, name, *v["at"])
        if v.get("fields"):
            item = vpxfile.set_fields(item, {tag: _field_bytes(x) for tag, x in v["fields"].items()})
        items.append(item)
    for name, v in m.get("retrofit_timers", {}).items():
        if name == "_":
            continue
        kind, src = source(v["clone"], "Timer")
        item = vpxfile.clone_item(src, name, 0, 0)
        items.append(vpxfile.set_fields(item, {"TMON": struct.pack("<i", 1),
                                               "TMIN": struct.pack("<i", int(v["interval_ms"]))}))
    return items


#: PAD-1392: a drop target's box, in the units Visual Pinball sizes one by
#: (x 1.05 wide, y 0.35 thick, z 0.135..1.735 high, times the target's size),
#: and where its faces sit on the target's picture: a simple drop target's
#: picture holds its face (u 0.0035..0.8274, v 0.2281 top .. 0.8545 bottom)
#: and plain colour above it (the band v 0.02..0.18), which the box's back,
#: ends and top take.
DROP_BOX = (0.525, 0.175, 0.135, 1.735)
DROP_FACE_UV = (0.0035, 0.8274, 0.2281, 0.8545)
DROP_SIDE_UV = (0.05, 0.75, 0.02, 0.18)


def drop_target_mesh():
    """(vertex bytes, index bytes, vertices, indices) of a drop target's box as
    a primitive's mesh: x, y, z, normal, u, v per vertex (Visual Pinball's
    Vertex3D_NoTex2), WORD indices, each triangle wound so its edges' cross
    product points along its face's normal (VPX's own meshes and a table's
    ball shadow quads are wound so; the other side is culled). The face
    towards the player (+y) shows the picture's face."""
    x, y, z0, z1 = DROP_BOX
    fu0, fu1, fvt, fvb = DROP_FACE_UV
    su0, su1, sv0, sv1 = DROP_SIDE_UV
    faces = [   # (normal, four corners going round, their (u, v))
        ((0, 1, 0), [(-x, y, z0), (x, y, z0), (x, y, z1), (-x, y, z1)],
         [(fu0, fvb), (fu1, fvb), (fu1, fvt), (fu0, fvt)]),
        ((0, -1, 0), [(x, -y, z0), (-x, -y, z0), (-x, -y, z1), (x, -y, z1)], None),
        ((1, 0, 0), [(x, y, z0), (x, -y, z0), (x, -y, z1), (x, y, z1)], None),
        ((-1, 0, 0), [(-x, -y, z0), (-x, y, z0), (-x, y, z1), (-x, -y, z1)], None),
        ((0, 0, 1), [(-x, y, z1), (x, y, z1), (x, -y, z1), (-x, -y, z1)], None),
    ]
    verts, idx = bytearray(), []
    for n, corners, uv in faces:
        uv = uv or [(su0, sv1), (su1, sv1), (su1, sv0), (su0, sv0)]
        base = len(verts) // 32
        for (px, py, pz), (u, v) in zip(corners, uv):
            verts += struct.pack("<8f", px, py, pz, n[0], n[1], n[2], u, v)
        a, b, c = corners[0], corners[1], corners[2]
        cross = ((b[1] - a[1]) * (c[2] - a[2]) - (b[2] - a[2]) * (c[1] - a[1]),
                 (b[2] - a[2]) * (c[0] - a[0]) - (b[0] - a[0]) * (c[2] - a[2]),
                 (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        tri = [0, 1, 2, 0, 2, 3]
        if sum(cross[i] * n[i] for i in range(3)) < 0:
            tri = [0, 2, 1, 0, 3, 2]
        idx += [base + i for i in tri]
    return bytes(verts), struct.pack("<%dH" % len(idx), *idx), len(verts) // 32, len(idx)


def target_primitive(src, look, name):
    """PAD-1392: primitive `src` (any of the table's: only its record layout
    is kept) remade as drop target `look` standing - its picture, material,
    size, place and turn on drop_target_mesh() - named `name`: shown, drawn
    every frame (not static), no collision, so a script can slide it."""
    rec = {}
    for tag, payload, _ in vpxfile.item_records(look, 4):
        rec.setdefault(tag, payload)
    prim = {}
    for tag, payload, _ in vpxfile.item_records(src, 4):
        prim.setdefault(tag, payload)
    vb, ib, nv, ni = drop_target_mesh()
    cx, ci = zlib.compress(vb), zlib.compress(ib)
    pos = rec["VPOS"][:12] + prim["VPOS"][12:]
    size = rec["VSIZ"][:12] + prim["VSIZ"][12:]
    fields = {"VPOS": pos, "VSIZ": size, "IMAG": rec["IMAG"], "MATR": rec["MATR"],
              "M3VN": struct.pack("<i", nv), "M3CY": struct.pack("<i", len(cx)), "M3CX": cx,
              "M3FN": struct.pack("<i", ni), "M3CJ": struct.pack("<i", len(ci)), "M3CI": ci,
              "TVIS": struct.pack("<i", 1), "STRE": struct.pack("<i", 0), "CLDR": struct.pack("<i", 0),
              "ISTO": struct.pack("<i", 1), "U3DM": struct.pack("<i", 1), "HTEV": struct.pack("<i", 0),
              "ADDB": struct.pack("<i", 0), "EBFC": struct.pack("<i", 0), "REEN": struct.pack("<i", 0)}
    for i in range(9):
        fields["RTV%d" % i] = struct.pack("<f", 0.0)
    fields["RTV2"] = rec["ROTZ"]
    return vpxfile.set_fields(vpxfile.clone_item(src, name, 0, 0), fields)


def auto_plunger_item(table, m):
    """PAD-960: {GameItem stream name: data} for a map whose `plunger` says
    `auto_plunger`: the table's own Plunger with its Auto Plunger box ticked
    (APLG), so PadAutoPlunge's Fire launches at full strength the moment the
    machine's launch coil fires. VPX fires a plain plunger "from the current
    position" and a script cannot tick the box (AutoPlunger is read-only):
    Alice Cooper's PullBack, 150 ms, Fire rolled the ball a little way up the
    lane and back. GameItems are not in the MAC, so the stream is replaced."""
    p = m.get("plunger") or {}
    if not p.get("auto_plunger"):
        return {}
    for i, data in enumerate(table.items):
        kind, name, _ = table.item_info(data)
        if name.lower() == p["autoplunge"].lower():
            assert kind == "Plunger", (name, kind)
            return {"GameItem%d" % i: vpxfile.set_fields(data, {"APLG": struct.pack("<i", 1)})}
    raise KeyError("the table has no plunger named %s" % p["autoplunge"])


def _field_bytes(v):
    if isinstance(v, list):
        # PAD-1366: a vector field, floats (a spinner's VCEN moved off the table)
        return struct.pack("<%df" % len(v), *[float(x) for x in v])
    if isinstance(v, str):
        # PAD-1511: a name (an image, a material), as VPX keeps one: its length, then its bytes
        b = v.encode("latin1")
        return struct.pack("<i", len(b)) + b
    return struct.pack("<f" if isinstance(v, float) else "<i", v)


def item_fields(table, m):
    """PAD-982: {GameItem stream name: data} for a map's `item_fields`, the
    table's own objects given new field values: {"LightningTarget": {"SLGF":
    300.0}} is Foo Fighters' kick target with a stronger slingshot kick. A
    JSON float is written as a float, an int as an int (VPX's bools are
    ints), a list as that many floats ({"VCEN": [-400.0, -400.0]}: JAWS
    50th's spinner the machine has not, moved off the table, PAD-1366), a
    string as a name ({"IMAG": "", "TOMA": "Metal"}: JP 30th's up posts with
    no playfield photo on top, PAD-1511).
    GameItems are not in the MAC, so each stream is replaced."""
    want = {k.lower(): v for k, v in m.get("item_fields", {}).items() if k != "_"}
    rounds = {k.lower() for k in m.get("round_lights", []) if k != "_"}
    out = {}
    for i, data in enumerate(table.items):
        kind, name, pos = table.item_info(data)
        fields = want.pop(name.lower(), None)
        if fields is not None:
            data = out["GameItem%d" % i] = vpxfile.set_fields(data, {
                tag: _field_bytes(v) for tag, v in fields.items()})
        if name.lower() in rounds:
            rounds.discard(name.lower())
            out["GameItem%d" % i] = round_light(data, pos)
    if want or rounds:
        raise KeyError("the table has no object named %s" % ", ".join(sorted(set(want) | rounds)))
    return out


def round_light(data, pos):
    """PAD-1331: a Light's drag points as a regular polygon about its centre
    whose inscribed circle is its falloff. A bulb's halo is drawn inside its
    outline, so a falloff reaching past a boxy outline stops dead at its
    edge: JAWS 50th's sling GI (gi001/gi006, halo 55 over the plastics,
    falloff 110 in an outline 33 from the centre) hung a square of light
    over each sling. Round, it fades out as the table's other GI bulbs do.
    The same number of points, so the item's records stay as they were."""
    n = 0
    radius = None
    depth = 0
    for tag, payload, _ in vpxfile.item_records(data, 4):
        if tag == "DPNT":
            depth += 1
            n += 1
        elif tag == "ENDB" and depth:
            depth -= 1
        elif tag == "RADI" and depth == 0:
            radius = struct.unpack_from("<f", payload)[0]
    if n < 3 or not radius or pos is None:
        raise ValueError("not a light with an outline and a falloff")
    r = radius / math.cos(math.pi / n)
    return vpxfile.reshape_item(data, [(pos[0] + r * math.cos(2 * math.pi * k / n),
                                        pos[1] + r * math.sin(2 * math.pi * k / n)) for k in range(n)])


SHAPELESS = ("Wall", "Ramp", "Rubber")


def sounds_at_shapes(script, info):
    """PAD-992: the objects `PlaySoundAt "...", <obj>` in a map's own code
    names that have no position. JP's PlaySoundAt pans by `obj.x`, which a
    wall, ramp or rubber has not: Foo Fighters' kick target (a slingshot wall)
    stopped Visual Pinball with "Object doesn't support this property or
    method: 'ball.x'" the first time its coil fired."""
    shapes = {n.lower(): n for k, n, _ in info if k in SHAPELESS}
    found = re.findall(r'PlaySoundAt\s+"[^"]*"\s*,\s*(\w+)', script, re.I)
    return sorted({shapes[o.lower()] for o in found if o.lower() in shapes})


def main(argv):
    if len(argv) != 4:
        print(__doc__)
        return 2
    mpath, src, outdir = argv[1:]
    m = json.load(open(mpath, encoding="utf-8"))
    os.makedirs(outdir, exist_ok=True)
    table = vpxfile.VpxTable(src)
    if not table.verify():
        print("refusing: %s does not verify against its own MAC" % src)
        return 1
    info = [table.item_info(d) for d in table.items]
    names = {n.lower() for _, n, _ in info} | {n.lower() for n in m.get("retrofit_triggers", {})} \
        | {n.lower() for n in m.get("retrofit_lights", {}).get("lights", {})} \
        | {n.lower() for n in m.get("retrofit_targets", {})} \
        | {n.lower() for n in m.get("retrofit_items", {})}
    unlit = drop_missing_lights(m, names)
    m["_names"] = names
    for name in list(m["switches"]) + list(saucers(m)):
        if name != "_" and name.lower() not in names:
            print("WARNING: the table has no object named %s" % name)
    for name in sounds_at_shapes(m.get("extra_vbs", ""), info):
        print("WARNING: a sound is played at %s, which has no position (PlaySoundAt reads its .x)" % name)
    m["_lightseqs"] = sorted(n for k, n, _ in info if k == "LightSeq")
    m["_shapes"] = sorted(n for k, n, _ in info if k in SHAPELESS)
    script, rep = patch(table.script(), m)
    if unlit:
        rep.insert(0, "left out light(s) this copy of the table does not have: %s"
                   % ", ".join(unlit))
    script, streams = vpxsounds.quiet(script, table.ole, rep,          # PAD-858
                                      m.get("mute_sounds", ()))     # PAD-1511
    items = retrofit_items(table, m)
    streams.update(auto_plunger_item(table, m))
    streams.update(item_fields(table, m))
    if m.get("plunger", {}).get("auto_plunger"):
        rep.append("%s made a solenoid launcher: the machine's launch coil fires it at full strength"
                   % m["plunger"]["autoplunge"])
    table.ole.close()
    dst = os.path.join(outdir, m["output"])
    mac = vpxfile.write_patched(src, dst, script=script, new_items=items, streams=streams)
    open(os.path.join(outdir, m["output"][:-4] + ".script.vbs"), "w", encoding="utf-8",
         newline="").write(script)
    ok = vpxfile.VpxTable(dst).verify()
    print("wrote %s\n  MAC %s  verify %s  +%d items" % (dst, mac.hex(), "OK" if ok else "MISMATCH", len(items)))
    for r in rep:
        print("  " + r)
    side = dst[:-4] + ".vbs"
    if os.path.exists(side):
        # Visual Pinball runs a script beside the table in place of the one in
        # it: a hand-edited or optimized copy of an older patch there keeps
        # whatever this patch changed (nFozzy's arming too) off the table
        print("  WARNING: %s is beside it: Visual Pinball runs that script, not this patch's"
              % os.path.basename(side))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
