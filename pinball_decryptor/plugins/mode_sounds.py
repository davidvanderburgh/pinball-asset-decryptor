"""Music modes and sound options kept in a title's mode folder (PAD-2134): every maker but Stern whose games run modes.

Stern's Audio-tab sound features (:mod:`.stern.sound_modes`, :mod:`.stern.jukebox`) on the makers whose games carry
PAD's mode runtime:

* music modes: up to 8 sets of sounds, the operator's MUSIC MODE row picks which plays, a LOUDNESS row each;
* sounds in turn (or at random, never the same twice in a row), in each music mode too;
* sounds on shots (a switch, in one of the game's modes or any time);
* sounds for the flipper buttons in attract mode;
* a jukebox: the game sounds the person marks as songs play one of the person's songs, drawn by weight.

The Audio tab keeps the picks in the project as it does on Stern (the sidecar's ``sound_modes`` and ``jukebox``; the
songs a jukebox plays in place of are :data:`MUSIC_KEY`).  The Write converts each file, loudness-matched to the game's
own sound, in the game sound's own format, NOT cut to its length (the runtime plays the whole file), and keeps them in
the title's mode folder, so they go to the machine with the title's custom modes, as random clips do
(:mod:`.mode_clips`)::

    <mode folder>/sounds.cfg     what plays where (the grammar: tools/jjp_emu/MODES.md, "Music modes and sounds")
    <mode folder>/sounds/        the files, converted

A game sound is keyed by its path in the project, which is the end of the game's own path on the machine; the runtime
matches the sound the game plays by that end, as ``clips.cfg`` does.  The data model and its cleaners are Stern's
(pure, maker-neutral: the sidecar keys are the same on every maker); only the build side is here."""
import hashlib
import os
import shutil

CFG_NAME = "sounds.cfg"
DIR_NAME = "sounds"
CACHE_DIR = os.path.join(".write_cache", "mode_sounds")
#: the sidecar key of the game sounds the jukebox plays a song in place of (``[rel, ...]``)
MUSIC_KEY = "jukebox_music"
MUSIC_MAX = 64
#: the one jukebox pool off Stern: the game's songs (a Stern title's own pools are its song modes)
POOL = {"key": "songs", "name": "Songs",
        "about": "Your songs play in place of the game's sounds you marked as songs.", "intro": False}
#: what the runtimes can play: the formats the games ship their sounds in
SOUND_EXT = (".wav", ".ogg", ".mp3", ".flac", ".opus")
#: the shots window's "any mode" (a shot's sound plays whatever the game is doing)
ANY_MODE = (0, "Any mode")
SHOT_MODES_MAX = 127

#: the refusals the makers share
NO_TITLE = ("The app cannot tell which game and version this project is, so it cannot give its sounds music modes "
            "or the other sound options.")
NO_PORT = "Music modes and the other sound options do not work on %s yet: the app has no mode runtime for it."
NO_SWITCHES = ("Sounds on shots do not work on %s yet: the app does not know the names of its switches.")


def cfg_path(mode_dir):
    return os.path.join(mode_dir, CFG_NAME)


def wanted(mode_dir):
    """True when *mode_dir* holds sounds for the machine (so a build with no modes still goes)."""
    return bool(mode_dir) and os.path.isfile(cfg_path(mode_dir))


def is_sound(rel):
    return os.path.splitext(rel)[1].lower() in SOUND_EXT


def _stem(name):
    return os.path.splitext(os.path.basename(str(name)))[0].casefold()


# ---- which game ---------------------------------------------------------------------------------
def port_sound_names(port):
    """The casefolded names of a port report's sounds and music (JJP's ``se_`` prefix taken off)."""
    out = set()
    for n in list((port or {}).get("sounds") or ()) + list((port or {}).get("music") or ()):
        n = str(n).casefold()
        out.add(n[3:] if n.startswith("se_") else n)
    for n in ((port or {}).get("sound_paths") or {}).values() if isinstance((port or {}).get("sound_paths"), dict) \
            else ():
        out.add(_stem(n))
    return out


def guess_label(rels, ports, share=4):
    """The label of the port in *ports* (``{label: port report}``) whose sounds the project's sound files (*rels*)
    match best, or ``""`` when none matches well.  JJP and Pinball Brothers projects say nothing of the game they came
    from; their sound files' names do.  Well: one in *share* of them."""
    stems = {_stem(r) for r in rels or () if is_sound(r)}
    if not stems:
        return ""
    best, best_n = "", 0
    for label, port in sorted((ports or {}).items()):
        names = port_sound_names(port)
        if not names:
            continue
        n = len(stems & names)
        # ties go to the later version (sorted labels: the newer one last)
        if n >= best_n and n >= max(3, min(len(names), len(stems)) // share):
            best, best_n = label, n
    return best


def shot_lists(port):
    """``(modes, switches)`` for the Sounds on shots window from a port report: ``[(id, name)]`` each, the game's
    modes after :data:`ANY_MODE`, its switches as the game names them (the runtimes match a switch by that name)."""
    modes = [ANY_MODE]
    seen = set()
    for n in (port or {}).get("game_modes") or (port or {}).get("mode_classes") or ():
        n = " ".join(str(n.get("name") if isinstance(n, dict) else n).split())
        if n and n not in seen and len(modes) <= SHOT_MODES_MAX:
            seen.add(n)
            modes.append((len(modes), n))
    switches, seen = [], set()
    for n in (port or {}).get("switches") or ():
        n = " ".join(str(n.get("name") if isinstance(n, dict) else n).split())
        if n and n not in seen and len(switches) < 1000:
            seen.add(n)
            switches.append((len(switches) + 1, n))
    return modes, switches


# ---- the Audio tab's offer ----------------------------------------------------------------------
def songs_of(project):
    """The game sounds the person marked as songs (the jukebox plays one of theirs in place of each)."""
    if not project:
        return []
    from ..core import staged_changes
    try:
        raw = staged_changes.load(project).get(MUSIC_KEY)
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return []
    out = []
    for r in raw if isinstance(raw, (list, tuple)) else ():
        if isinstance(r, str) and r.strip() and r not in out:
            out.append(r.strip())
    return out[:MUSIC_MAX]


def mark_song(project, rel, on=True):
    """Mark (or unmark) the game sound *rel* as one the jukebox plays a song in place of.  Returns the marks."""
    from ..core import staged_changes
    marks = [r for r in songs_of(project) if r != rel]
    if on and len(marks) < MUSIC_MAX:
        marks.append(rel)
    side = staged_changes.load(project)
    if marks:
        side[MUSIC_KEY] = sorted(marks)
    else:
        side.pop(MUSIC_KEY, None)
    staged_changes.save(project, side)
    return sorted(marks)


def offer(rels, why="", slot_why=None, port=None, attract_why="", shots_why=None, jukebox=True, project=None,
          picks="", modes_only=""):
    """The Audio tab's ``sound_modes_offer`` for a maker.

    *why*: why none of the project's sounds can (``""`` when they can); *slot_why*: rel -> why that one can't (or
    ``""``); *port*: the game's port report, for the shots window's lists; *attract_why* / *shots_why*: why the
    flipper sounds / the sounds on shots can't (``None``: say why from *port*); *jukebox*: offer the jukebox (its
    songs play in place of the game sounds the person marks, :func:`songs_of`); *picks*: how the operator picks the
    music mode on this machine, said in the row's words; *modes_only*: why a sound can change with the music mode
    and nothing else here can (``""`` when the rest can too)."""
    if modes_only and not why:
        attract_why, shots_why, jukebox = attract_why or modes_only, modes_only, False
    from .stern.sound_modes import MAX_MODES
    out = {"why": why, "slots": {}, "max": MAX_MODES, "turns_why": why or modes_only, "turn_slots": {},
           "attract_why": why or attract_why, "picks": picks,
           # parity: the insert-light condition reads Spike 2 lamp objects; these runtimes have none
           "shot_lit": False}
    if not why:
        slots = {}
        for rel in rels or ():
            if is_sound(rel):
                slots[rel] = (slot_why(rel) if slot_why else "") or ""
        out["slots"] = slots
        out["turn_slots"] = dict.fromkeys(slots, modes_only) if modes_only else dict(slots)
    modes, switches = shot_lists(port)
    if shots_why is None:
        shots_why = "" if switches else NO_SWITCHES % ((port or {}).get("title") or (port or {}).get("game")
                                                        or "this game")
    out["shots_why"] = why or shots_why
    out["shot_modes"] = modes if not out["shots_why"] else []
    out["shot_switches"] = switches if not out["shots_why"] else []
    if jukebox:
        out["jukebox_why"] = why
        out["jukebox_pools"] = [dict(POOL)]
        out["jukebox_slots"] = {} if why else {r: POOL["key"] for r in songs_of(project)}
        out["jukebox_mark"] = not why
    return out


# ---- the Write: files into the mode folder ------------------------------------------------------
def level_rule():
    """The Advanced audio options' loudness rule (the app mirrors it into the environment for its builds):
    ``{"how", "project"}``."""
    from ..core import audio_balance as AB
    try:
        ldb = int(os.environ.get("PAD_STERN_MATCH_GAIN_DB") or 0)
    except ValueError:
        ldb = 0
    return {"how": AB.how_from_env(),
            "project": max(min(ldb, AB.OFFSET_MAX), -AB.OFFSET_MAX)}


def _pristine(project, rel):
    from .stern.sound_modes import _pristine as P
    return P(project, rel)


def _template(project, rels):
    """A game sound of the project to make files like when they have no sound of their own (attract, shots): the
    first of *rels* on disk, else the project's first sound file."""
    for rel in rels:
        p = _pristine(project, rel)
        if os.path.isfile(p):
            return rel
    for root, dirs, fns in os.walk(project):
        dirs[:] = sorted(d for d in dirs if not d.startswith((".", "_pck")))
        for fn in sorted(fns):
            if is_sound(fn):
                return os.path.relpath(os.path.join(root, fn), project).replace("\\", "/")
    return ""


class SoundError(Exception):
    pass


def convert(project, rel, src, db=0, eq=None, rule=None, match=True):
    """*src* made like the game sound *rel* (its format; loudness matched to it, plus *db*, unless *match* is False
    or the rule says full scale or the file's own level), NOT cut to its length.  Returns the converted file in the project's
    write cache (made again only when its inputs change)."""
    from ..core import audio_balance as AB
    from ..core.audio_slots import AudioSlot, detect_audio_info, stage_replacement
    if not os.path.isfile(src):
        raise SoundError("its file %s is not on this PC" % src)
    game = _pristine(project, rel)
    if not os.path.isfile(game):
        raise SoundError("the game's sound %s is not in the project" % rel)
    rule = dict(rule or level_rule())
    if not match:
        rule["how"] = AB.OWN
    ext = os.path.splitext(rel)[1].lower() or ".wav"
    st = os.stat(src)
    key = repr((os.path.abspath(src), st.st_size, int(st.st_mtime), rel, os.path.getsize(game), int(db or 0),
                sorted((eq or {}).items()), rule.get("how"), rule.get("project")))
    cache = os.path.join(project, CACHE_DIR)
    os.makedirs(cache, exist_ok=True)
    out = os.path.join(cache, hashlib.md5(key.encode("utf-8")).hexdigest() + ext)
    if os.path.isfile(out) and os.path.getsize(out) > 0:
        return out
    tmp = out + ".tmp" + ext
    shutil.copy2(game, tmp)
    level = {"stock": game, "clip": int(db or 0), "project": rule.get("project") or 0, "how": rule.get("how")}
    ok, detail = stage_replacement(AudioSlot(rel, tmp, ext, detect_audio_info(game), 0), src,
                                   trim_to_length=False, eq=eq or None, level=level)
    if not ok:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise SoundError(detail)
    os.replace(tmp, out)
    return out


def clear(mode_dir):
    """Take the sounds out of *mode_dir* (the project has none now)."""
    if not mode_dir:
        return
    try:
        os.remove(cfg_path(mode_dir))
    except OSError:
        pass
    shutil.rmtree(os.path.join(mode_dir, DIR_NAME), ignore_errors=True)


def _mode_names(modes):
    top = max([len(modes.names)] + [m for v in modes.slots.values() for m in v]
              + [m for v in modes.mode_turns.values() for m in v] + [1])
    from .stern.sound_modes import MAX_MODES
    top = min(top, MAX_MODES)
    names = []
    for m in range(1, top + 1):
        n = modes.names[m - 1] if m - 1 < len(modes.names) else ""
        n = " ".join(str(n or "").replace("|", "/").split())[:20] or ("Original" if m == 1 else "Mode %d" % m)
        names.append(n)
    return names


def names_on_form(page):
    """The music modes a mode's form offers sounds for (PAD-2492): the open project's, their names in order, mode 1
    the game's own; [] when it has one set of sounds only.  *page* is the Modes tab (its ``project()``)."""
    from .stern import sound_modes as SM
    try:
        names = _mode_names(SM.load(page.project()))
    except Exception:                                   # noqa: BLE001 - no project open: nothing to offer
        return []
    return names if len(names) > 1 else []


def plan(project):
    """What the project asks of the machine: ``(modes, box, marks)`` (:class:`.stern.sound_modes.Modes`, the
    :class:`.stern.jukebox.Jukebox`, the game sounds marked as songs)."""
    from ..core import staged_changes
    from .stern import jukebox as JB, sound_modes as SM
    try:
        side = staged_changes.load(project) or {}
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        side = {}
    try:
        modes = SM.clean(side.get(SM.STAGED_KEY))
    except Exception:                                   # noqa: BLE001
        modes = SM.Modes()
    try:
        box = JB.clean(side.get(JB.STAGED_KEY))
    except Exception:                                   # noqa: BLE001
        box = JB.Jukebox()
    return modes, box, songs_of(project)


def any_wanted(project):
    modes, box, marks = plan(project)
    return bool(modes.slots or modes.turns or modes.mode_turns or modes.attract or modes.shots
                or (box.songs and marks))


def for_card(project):
    """PAD-2482: the project's sound choices as a card or update carries them: ``(values, [(rel, path)], lost)``.

    Off Stern no Extract reads the added sounds back, so each goes along in the form the machine plays it (what
    :func:`sync` puts in ``sounds/``), never the author's own file: under ``Restored files/`` by a name of PAD's own.
    Its EQ, and its level when files keep their own loudness, are in it already and not carried a second time; a level
    over the matched loudness stays, since the next Write matches the file again. *lost*: the files that could not be
    made."""
    from ..core import audio_balance as AB
    from .stern import jukebox as JB, sound_modes as SM
    modes, box, marks = plan(project)
    rule = level_rule()
    keep_db = rule["how"] != AB.OWN
    files, lost = {}, [0]

    def made(rel, src, db=0, eq=None, match=True):
        try:
            got = convert(project, rel, src, db=db, eq=eq, rule=rule, match=match)
        except SoundError:
            lost[0] += 1
            return ""
        h = hashlib.sha256()
        with open(got, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        to = "Restored files/sound-%s%s" % (h.hexdigest()[:12], os.path.splitext(got)[1].lower())
        files[to] = got
        return os.path.join(project, *to.split("/"))

    def several(rel, srcs, levels, eq_key):
        """The sounds in turn, numbered from 2, without the ones that could not be made: ``(files, levels)``."""
        out, db = [], {}
        for k, f in enumerate(srcs, 2):
            lv = (levels or {}).get(k) or 0
            got = made(rel, f, lv, eqs.get(rel, {}).get(eq_key % k))
            if got:
                out.append(got)
                if lv and keep_db:
                    db[len(out) + 1] = lv
        return out, db

    eqs = modes.eqs or {}
    out = SM.Modes()
    out.names = list(modes.names)
    out.random = set(modes.random)
    out.mode_random = dict(modes.mode_random or {})
    for rel, by in modes.slots.items():
        got = {m: made(rel, f, ((modes.levels or {}).get(rel) or {}).get(m) or 0, eqs.get(rel, {}).get(str(m)))
               for m, f in by.items()}
        got = {m: f for m, f in got.items() if f}
        if got:
            out.slots[rel] = got
            db = {m: v for m, v in ((modes.levels or {}).get(rel) or {}).items() if m in got and v}
            if db and keep_db:
                out.levels[rel] = db
    for rel, srcs in modes.turns.items():
        got, db = several(rel, srcs, (modes.turn_levels or {}).get(rel), "t%d")
        if got:
            out.turns[rel] = got
            if db:
                out.turn_levels[rel] = db
    for rel, by in modes.mode_turns.items():
        for m, srcs in by.items():
            got, db = several(rel, srcs, ((modes.mode_turn_levels or {}).get(rel) or {}).get(m), "m%dt%%d" % m)
            if got:
                out.mode_turns.setdefault(rel, {})[m] = got
                if db:
                    out.mode_turn_levels.setdefault(rel, {})[m] = db
    tpl = _template(project, sorted(modes.slots) + sorted(modes.turns)) if modes.shots or modes.attract else ""
    if tpl:
        for r in modes.shots:
            f = made(tpl, r["file"], eq=r.get("eq"), match=False)
            if f:
                out.shots.append(dict({k: v for k, v in r.items() if k != "eq"}, file=f))
        for k, f in enumerate(modes.attract, 1):
            f = made(tpl, f, eq=(modes.attract_eqs or {}).get(k), match=False)
            if f:
                out.attract.append(f)
        out.attract_gap = modes.attract_gap
    songs = []
    slots = [r for r in marks if is_sound(r)]
    for s in box.songs if slots else ():
        f = made(slots[0], s.audio, eq=s.eq)
        if f:
            songs.append(JB.Song(audio=f, video="", weight=s.weight, pool=s.pool, eq={}))
    values = {SM.STAGED_KEY: SM.to_json(out), JB.STAGED_KEY: JB.to_json(JB.Jukebox(songs=songs)), MUSIC_KEY: marks}
    return values, sorted(files.items()), lost[0]


def sync(project, mode_dir, log=None, cancel=None, can=None, rule=None, at=None, modes_only="", player=""):
    """Make *mode_dir*'s sounds the project's: every file converted (:func:`convert`) into ``sounds/`` and said in
    ``sounds.cfg``; files no longer wanted taken out.  *can* (rel -> why not, or ``""``) leaves out the game sounds
    the runtime cannot swap; *at* (rel -> the end of the game's own path) names each sound as the game does where a
    project's path is not the end of it already.  *modes_only*: why the runtime changes a sound with the music mode
    and does nothing else (turns, shots, flippers and the jukebox stay out); *player*: the program that plays them, for
    the runtime.  Returns the number of files the machine gets."""
    log = log or (lambda *a, **k: None)
    if not project or not mode_dir:
        return 0
    n = _sync(project, mode_dir, log, cancel, can, rule, at or (lambda rel: rel), modes_only, player)
    from . import maker_lights
    maker_lights.resolve(mode_dir, log=log)             # PAD-2639: the light shows of the added songs, to their files
    return n


def _sync(project, mode_dir, log, cancel, can, rule, at, modes_only, player):
    from .maker_lights import placed_line
    modes, box, marks = plan(project)
    if modes_only:
        if modes.turns or modes.mode_turns or modes.attract or modes.shots or (box.songs and marks):
            log("Sounds: the ones played in turn, on shots, by the flippers or by the jukebox left out - " + modes_only,
                "warning")
        modes = type(modes)(names=modes.names, slots=modes.slots, levels=modes.levels, eqs=modes.eqs)
        marks = []
    lines, keep, noted = [], {}, []
    made = {"n": 0}

    def ok(rel):
        why = can(rel) if can else ""
        if why:
            log("Sounds: %s keeps its own sound - %s" % (rel, why), "warning")
        return not why

    def add(rel, src, db=0, eq=None, match=True, what=""):
        """The file's name in sounds/, or "" when it could not be made."""
        if cancel and cancel():
            raise SoundError("cancelled")
        try:
            got = convert(project, rel, src, db=db, eq=eq, rule=rule, match=match)
        except SoundError as e:
            log("Sounds: %s left out - %s" % (what or os.path.basename(src), e), "warning")
            return ""
        if got in keep:
            return keep[got]
        made["n"] += 1
        name = "s%03d%s" % (made["n"], os.path.splitext(got)[1])
        keep[got] = name
        return name

    def song(ver, rel, src, *a, **k):
        """:func:`add`, and a note for the light shows of which added file it is (PAD-2639)."""
        n = add(rel, src, *a, **k)
        if n:
            noted.append(placed_line(ver, at(rel), n, src))
        return n

    def level(rel, key):
        return ((modes.levels or {}).get(rel) or {}).get(key) or 0

    def turn_level(rel, k):
        return ((modes.turn_levels or {}).get(rel) or {}).get(k) or 0

    def eq(rel, key):
        return ((modes.eqs or {}).get(rel) or {}).get(key)

    try:
        names = _mode_names(modes)
        if len(names) > 1 or modes.slots or modes.mode_turns:
            lines.append("modes\t%d\t%s" % (len(names), "|".join(names)))
        for rel, files in sorted(modes.slots.items()):
            if not ok(rel):
                continue
            for m, f in sorted(files.items()):
                n = song(str(int(m)), rel, f, level(rel, m), eq(rel, str(m)), what="mode %d's sound for %s" % (m, rel))
                if n:
                    lines.append("set\t%d\t%s\t%s" % (m, at(rel), n))
        for rel, files in sorted(modes.turns.items()):
            if not ok(rel):
                continue
            got = [song("t%d" % k, rel, f, turn_level(rel, k), eq(rel, "t%d" % k), what="a sound in turn for %s" % rel)
                   for k, f in enumerate(files, 2)]
            got = [g for g in got if g]
            if got:
                lines.append("\t".join(["turn", at(rel)] + got))
                if rel in modes.random:
                    lines.append("random\t%s" % at(rel))
        for rel, by_mode in sorted(modes.mode_turns.items()):
            if not ok(rel):
                continue
            for m, files in sorted(by_mode.items()):
                lv = ((modes.mode_turn_levels or {}).get(rel) or {}).get(m) or {}
                got = [song("m%dt%d" % (m, k), rel, f, lv.get(k) or 0, eq(rel, "m%dt%d" % (m, k)),
                           what="mode %d's sound in turn for %s" % (m, rel)) for k, f in enumerate(files, 2)]
                got = [g for g in got if g]
                if got:
                    lines.append("\t".join(["mturn", str(m), at(rel)] + got))
                    if m in ((modes.mode_random or {}).get(rel) or ()):
                        lines.append("mrandom\t%d\t%s" % (m, at(rel)))
        tpl = _template(project, sorted(modes.slots) + sorted(modes.turns))
        for r in modes.shots:
            if not tpl:
                break
            n = add(tpl, r["file"], eq=r.get("eq"), match=False, what="the sound on %s" % r["switch_name"])
            if n:
                mode = "" if int(r.get("mode") or 0) == ANY_MODE[0] else r.get("mode_name") or ""
                lines.append("\t".join(["shot", " ".join(r["switch_name"].split()), n] + ([mode] if mode else [])))
        for k, f in enumerate(modes.attract, 1):
            if not tpl:
                break
            n = add(tpl, f, eq=(modes.attract_eqs or {}).get(k), match=False, what="flipper sound %d" % k)
            if n:
                lines.append("attract\t%s" % n)
        if modes.attract and modes.attract_gap:
            lines.append("agap\t%d" % int(modes.attract_gap))
        songs = [r for r in marks if is_sound(r) and ok(r)]
        if box.songs and songs:
            lines.append("\t".join(["jpool", POOL["key"]] + [at(r) for r in songs]))
            for s in box.songs:
                n = add(songs[0], s.audio, eq=s.eq, what="the song %s" % os.path.basename(s.audio))
                if n:
                    lines.append("jsong\t%s\t%d\t%s" % (POOL["key"], int(s.weight), n))
    except SoundError:
        return 0
    if not keep and not any(l.startswith("modes") for l in lines):
        if os.path.exists(cfg_path(mode_dir)) or os.path.isdir(os.path.join(mode_dir, DIR_NAME)):
            clear(mode_dir)
            log("Sounds: none in this project now; taken out of the game's mode folder", "info")
        return 0
    out = os.path.join(mode_dir, DIR_NAME)
    os.makedirs(out, exist_ok=True)
    for src, name in keep.items():
        dst = os.path.join(out, name)
        try:
            same = os.path.getsize(dst) == os.path.getsize(src) and os.path.getmtime(dst) >= os.path.getmtime(src)
        except OSError:
            same = False
        if not same:
            shutil.copy2(src, dst)
    names_kept = set(keep.values())
    for fn in os.listdir(out):
        if fn not in names_kept:
            try:
                os.remove(os.path.join(out, fn))
            except OSError:
                pass
    with open(cfg_path(mode_dir), "w", encoding="utf-8", newline="\n") as f:
        f.write("# PAD-2134: music modes and sounds (the Audio tab). TAB-separated; the grammar is in "
                "tools/jjp_emu/MODES.md\n")
        f.write("\n".join(lines) + "\n")
        if player:
            f.write("player\t%s\n" % player)
        f.write("".join(l + "\n" for l in noted))
    log("Sounds: %d file(s) for music modes and sound options go with this game's modes" % len(keep), "success")
    return len(keep)


def files(mode_dir):
    """``[(path in the mode folder, file)]``: what a build copies to the machine with the modes."""
    if not wanted(mode_dir):
        return []
    out = [(CFG_NAME, cfg_path(mode_dir))]
    d = os.path.join(mode_dir, DIR_NAME)
    if os.path.isdir(d):
        out += [(DIR_NAME + "/" + fn, os.path.join(d, fn)) for fn in sorted(os.listdir(d))
                if os.path.isfile(os.path.join(d, fn))]
    return out


# ---- the cfg, read back (the runtimes' rules, for tests and the P-ROC runtime) ------------------
def parse(text):
    """``sounds.cfg`` text -> ``{"names", "set": {(m, key): file}, "turn": {key: [files]}, "random": set,
    "mturn": {(m, key): [files]}, "mrandom": set of (m, key), "shot": [(switch, file, mode)], "attract": [files],
    "agap": s, "jpool": {pool: [keys]}, "jsong": [(pool, weight, file)]}``."""
    out = {"names": [], "set": {}, "turn": {}, "random": set(), "mturn": {}, "mrandom": set(), "shot": [],
           "attract": [], "agap": 0, "jpool": {}, "jsong": []}
    for line in str(text or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        f = line.rstrip("\n").split("\t")
        k, a = f[0], f[1:]
        try:
            if k == "modes":
                out["names"] = a[1].split("|")[:int(a[0])]
            elif k == "set":
                out["set"][(int(a[0]), a[1])] = a[2]
            elif k == "turn":
                out["turn"][a[0]] = a[1:]
            elif k == "random":
                out["random"].add(a[0])
            elif k == "mturn":
                out["mturn"][(int(a[0]), a[1])] = a[2:]
            elif k == "mrandom":
                out["mrandom"].add((int(a[0]), a[1]))
            elif k == "shot":
                out["shot"].append((a[0], a[1], a[2] if len(a) > 2 else ""))
            elif k == "attract":
                out["attract"].append(a[0])
            elif k == "agap":
                out["agap"] = int(a[0])
            elif k == "jpool":
                out["jpool"][a[0]] = a[1:]
            elif k == "jsong":
                out["jsong"].append((a[0], int(a[1]), a[2]))
        except (IndexError, ValueError):
            continue
    return out


def matches(key, path):
    """True when the game's sound at *path* is the cfg's *key* (a project path, matched by its end, case ignored, as
    clips.cfg is)."""
    key = str(key).replace("\\", "/").strip("/").casefold()
    path = str(path).replace("\\", "/").casefold()
    return bool(key) and (path == key or path.endswith("/" + key))
