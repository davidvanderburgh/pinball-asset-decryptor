"""AUDIO PROFILES (PAD-1908): several named sets of the Audio tab's loudness and EQ; the operator picks one.

An owner rebuilding Godzilla plays the same card on stock speakers and on a cabinet with a
subwoofer, and asked for "different audio adjustment profiles": Profile A, B, C... each named by the
user ("Standard Audio Hardware", "Pinwoofer Audio"), each with its own "Loudness for this clip" and
EQ on every replacement and every music mode's file, and "a service menu setting ... where the Audio
Profile can be selected by the operator", the pick kept until it is changed.

What a profile holds: every per-clip loudness and EQ the Audio tab sets on the game's sounds - the
slot's own replacement (``audio_levels`` / ``audio_eq``), each music mode's file, each file in turn
and each music mode's own file in turn (``sound_modes`` ``levels`` / ``turn_levels`` /
``mode_turn_levels`` / ``eqs``). The files themselves, the music modes and everything else are the
project's, shared by every profile. Profile 1 is the project as it always was (those keys, where
every other part of the app reads them); profiles 2.. are kept beside it in ``.staged_changes.json``
``audio_profiles``::

    {"names": ["Standard Audio Hardware", "Pinwoofer Audio"], "shown": 2,
     "sets": {"2": {"levels": {rel: dB}, "eq": {rel: eq},
                    "mode_levels": {rel: {"2": dB}}, "turn_levels": {rel: {"2": dB}},
                    "mode_turn_levels": {rel: {"2": {"3": dB}}}, "mode_eqs": {rel: {key: eq}}}}}

``shown`` is the profile the Audio tab shows (and edits); a new profile starts as a copy of the one
shown.

ON THE CARD: the machine has no live volume or EQ of a sound, so a profile's sounds are records of
their own, made as a music mode's files are (:func:`.sound_modes.convert`, matched to the slot's
loudness and moved by the file's own offset). The runtime folds the AUDIO PROFILE setting into the
music mode it swaps records by: music mode m in profile p is mode ``(p - 1) * n + m`` (:func:`combined`,
n the card's music modes, 1 with none), so a build adds, for every profile 2.., the slots whose sounds
in it differ from profile 1's as that mode's files (:func:`expand`): its own sound at that profile's
loudness and EQ (and its files in turn as that mode's own), and every music mode's file again, at
the profile's. One file at one loudness and EQ is one record, so a profile that only changes a few
sounds costs those few. ``sounds.cfg`` gets a ``profile`` line (where the setting's value lives, the
profiles, the music modes) and the menu an AUDIO PROFILE row (:mod:`.menu_settings` ``AUDIO_PROFILE``).
"""
import copy
import os

#: the most profiles a project may have (the menu row's values; MUSIC MODE's 8 times these stay
#: below the files in turn's pseudo modes, sound_modes.TURN_BASE, and in pad_mode_runtime.c SNDM_COMBINED)
MAX = 8
#: ``.staged_changes.json`` key
STAGED_KEY = "audio_profiles"
#: a profile name's length at most (the operator menu shows it as the row's value)
NAME_MAX = 32
#: the parts of a profile (see the module doc)
PARTS = ("levels", "eq", "mode_levels", "turn_levels", "mode_turn_levels", "mode_eqs")
#: the Service menu tab's caption of the row
ROW_CAPTION = "AUDIO PROFILE"


def default_name(p):
    """Profile *p*'s name before the user gives one: "Profile A", "Profile B"..."""
    return "Profile %s" % chr(ord("A") + int(p) - 1)


def _int(v, lo=-12, hi=12):
    try:
        v = int(round(float(v)))
    except (TypeError, ValueError):
        return 0
    return max(min(v, hi), lo)


def _eq(v):
    from ...core import audio_eq
    return audio_eq.compact(v) if isinstance(v, dict) else {}


def clean_set(raw):
    """A profile's settings (JSON form: string keys) with bad values dropped and zeros left out."""
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    lv = {r: _int(v) for r, v in (raw.get("levels") or {}).items() if isinstance(r, str)}
    out["levels"] = {r: v for r, v in lv.items() if v}
    eq = {r: _eq(v) for r, v in (raw.get("eq") or {}).items() if isinstance(r, str)}
    out["eq"] = {r: v for r, v in eq.items() if v}
    for part in ("mode_levels", "turn_levels"):
        d = {}
        for r, by in (raw.get(part) or {}).items():
            if isinstance(r, str) and isinstance(by, dict):
                keep = {str(k): _int(v) for k, v in by.items() if str(k).isdigit() and _int(v)}
                if keep:
                    d[r] = keep
        out[part] = d
    d = {}
    for r, by in (raw.get("mode_turn_levels") or {}).items():
        if isinstance(r, str) and isinstance(by, dict):
            keep = {}
            for m, ks in by.items():
                if str(m).isdigit() and isinstance(ks, dict):
                    kk = {str(k): _int(v) for k, v in ks.items() if str(k).isdigit() and _int(v)}
                    if kk:
                        keep[str(m)] = kk
            if keep:
                d[r] = keep
    out["mode_turn_levels"] = d
    d = {}
    for r, by in (raw.get("mode_eqs") or {}).items():
        if isinstance(r, str) and isinstance(by, dict):
            keep = {str(k): _eq(v) for k, v in by.items()}
            keep = {k: v for k, v in keep.items() if v}
            if keep:
                d[r] = keep
    out["mode_eqs"] = d
    return out


def clean(raw):
    """``{"names": [...], "shown": p, "sets": {p: set}}`` (int *p*, 2..) from a sidecar value; ``None``
    when the project has no profiles (one profile is no profiles)."""
    if not isinstance(raw, dict):
        return None
    names = raw.get("names")
    names = [" ".join(str(n).split())[:NAME_MAX] if isinstance(n, str) else "" for n in names][:MAX] \
        if isinstance(names, (list, tuple)) else []
    n = len(names)
    if n < 2:
        return None
    sets = {}
    for p, s in (raw.get("sets") or {}).items():
        try:
            p = int(p)
        except (TypeError, ValueError):
            continue
        if 2 <= p <= n:
            sets[p] = clean_set(s)
    for p in range(2, n + 1):
        sets.setdefault(p, clean_set({}))
    shown = raw.get("shown")
    shown = shown if isinstance(shown, int) and 1 <= shown <= n else 1
    return {"names": names, "shown": shown, "sets": sets}


def to_json(prof):
    """The sidecar value of *prof* (:func:`clean`'s shape), or ``None`` with fewer than two profiles."""
    if not prof or len(prof.get("names") or ()) < 2:
        return None
    n = len(prof["names"])
    return {"names": list(prof["names"]), "shown": int(prof.get("shown") or 1),
            "sets": {str(p): clean_set(s) for p, s in sorted(prof["sets"].items()) if 2 <= p <= n}}


def carry(src_raw, tgt_raw, remap):
    """Transfer Mods: *tgt_raw* (the target sidecar's ``audio_profiles``) with *src_raw*'s per-sound
    settings brought over, each under the sound it moved to. *remap* maps ``src_rel -> [tgt_rel, ...]``
    for the sounds the transfer carries. The target's own profile names win; a profile it lacks comes
    with the source's name. A carried sound's settings replace the target's for it, as its loudness
    does. Returns the new sidecar value (``None``: no profiles)."""
    src, tgt = clean(src_raw), clean(tgt_raw)
    if not src:
        return to_json(tgt)
    if not tgt:
        tgt = {"names": list(src["names"]), "shown": 1, "sets": {}}
    else:
        tgt["names"] = tgt["names"] + src["names"][len(tgt["names"]):]
    n = len(tgt["names"])
    for p in range(2, n + 1):
        tgt["sets"].setdefault(p, clean_set({}))
    for p, s in src["sets"].items():
        out = tgt["sets"][p]
        for part in PARTS:
            for rel, v in s[part].items():
                for t in remap.get(rel) or ():
                    out[part][t] = copy.deepcopy(v)
    return to_json(tgt)


def drop_rel(raw, rel):
    """*raw* (a sidecar ``audio_profiles``) without any setting of *rel*'s, for a replacement taken off."""
    prof = clean(raw)
    if not prof:
        return raw
    for s in prof["sets"].values():
        for part in PARTS:
            s[part].pop(rel, None)
    return to_json(prof)


def load(project):
    """The project's profiles (:func:`clean`), or ``None``."""
    if not project:
        return None
    from ...core import staged_changes
    try:
        return clean(staged_changes.load(project).get(STAGED_KEY))
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: none
        return None


def name(prof, p):
    names = (prof or {}).get("names") or []
    n = names[p - 1] if 0 < p <= len(names) else ""
    return n or default_name(p)


def menu_names(prof):
    return [name(prof, p) for p in range(1, len((prof or {}).get("names") or ()) + 1)]


def combined(p, m, n):
    """The mode the runtime swaps records by for music mode *m* in profile *p*, *n* music modes."""
    return (int(p) - 1) * max(int(n), 1) + int(m)


def split(mode, n):
    """``(profile, music mode)`` of a combined *mode* (:func:`combined`)."""
    n = max(int(n), 1)
    return (int(mode) - 1) // n + 1, (int(mode) - 1) % n + 1


def base_set(staged):
    """Profile 1's settings in a profile's shape, from the sidecar *staged* (the project's own keys)."""
    sm = staged.get("sound_modes") if isinstance(staged.get("sound_modes"), dict) else {}
    return clean_set({"levels": staged.get("audio_levels") or {}, "eq": staged.get("audio_eq") or {},
                      "mode_levels": sm.get("levels") or {}, "turn_levels": sm.get("turn_levels") or {},
                      "mode_turn_levels": sm.get("mode_turn_levels") or {}, "mode_eqs": sm.get("eqs") or {}})


def shown_set(staged):
    """PAD-2124: the loudness and EQ of the profile the Audio tab shows, ``(levels, eq)`` as the
    sidecar's ``audio_levels`` / ``audio_eq``: what a build of a maker with no machine menu for the
    profiles takes (``Capabilities.audio_level_at_staging``). Profile 1 is the sidecar's own keys."""
    prof = clean(staged.get(STAGED_KEY))
    if prof and prof.get("shown", 1) != 1:
        s = prof["sets"].get(prof["shown"]) or prof["sets"].get(str(prof["shown"]))
        if s:
            return dict(s.get("levels") or {}), dict(s.get("eq") or {})
    return dict(staged.get("audio_levels") or {}), dict(staged.get("audio_eq") or {})


def _own(s, rel):
    """Slot *rel*'s own sound in profile set *s*: ``(dB, eq, {k: dB} of its files in turn, {k: eq})``."""
    eqs = s["mode_eqs"].get(rel) or {}
    return (int(s["levels"].get(rel, 0)), dict(s["eq"].get(rel) or {}),
            {int(k): v for k, v in (s["turn_levels"].get(rel) or {}).items()},
            {k: v for k, v in eqs.items() if k.startswith("t")})


def _mode(s, rel, m):
    """Music mode *m*'s file of slot *rel* in profile set *s*: ``(dB, eq, {k: dB}, {k: eq})``."""
    eqs = s["mode_eqs"].get(rel) or {}
    pre = "m%dt" % m
    return (int((s["mode_levels"].get(rel) or {}).get(str(m), 0)), dict(eqs.get(str(m)) or {}),
            {int(k): v for k, v in ((s["mode_turn_levels"].get(rel) or {}).get(str(m)) or {}).items()},
            {k[len(pre):]: v for k, v in eqs.items() if k.startswith(pre)})


def expand(modes, staged, project, log=None):
    """Add the profiles' sounds to *modes* (a build's :class:`.sound_modes.Modes`, after MUSIC MODE's
    tick) as the combined modes of :func:`combined`; returns the number of profiles it carries (0:
    none). *staged* is the project's sidecar (its replacements and profile 1's settings)."""
    from . import sound_modes as SMo
    prof = clean(staged.get(STAGED_KEY))
    modes.music_n = modes.count
    SMo.PROFILE_LAYOUT = None
    if not prof:
        return 0
    n = max(modes.count, 1)
    np_ = len(prof["names"])
    base = base_set(staged)
    assign = staged.get("audio") if isinstance(staged.get("audio"), dict) else {}
    if modes.levels is None:                            # a project from before mode files had their own
        modes.levels = {rel: {m: int(base["levels"].get(rel, 0)) for m in by}
                        for rel, by in modes.slots.items()}
    slots = {rel: dict(by) for rel, by in modes.slots.items()}
    rels = set(slots) | set(modes.turns) | set(base["levels"]) | set(base["eq"])
    for s in prof["sets"].values():
        rels |= set(s["levels"]) | set(s["eq"]) | set(s["turn_levels"]) | set(s["mode_eqs"])
    made = 0
    for p in range(2, np_ + 1):
        s = prof["sets"][p]
        for rel in sorted(rels):
            # its own sound (and its files in turn), where this profile has it otherwise than profile 1
            mine, first = _own(s, rel), _own(base, rel)
            turns = list(modes.turns.get(rel) or [])
            if not turns:
                mine, first = mine[:2], first[:2]
            if mine != first:
                src = assign.get(rel) if isinstance(assign.get(rel), str) else ""
                if not (src and os.path.isfile(src)):
                    try:
                        src = SMo._pristine(project, rel)
                    except Exception:               # noqa: BLE001 - no sound of its own to remake
                        src = ""
                if src and os.path.isfile(src):
                    c = combined(p, 1, n)
                    _put(modes, rel, c, src, mine[0], mine[1])
                    if turns:
                        _put_turns(modes, rel, c, turns, mine[2], mine[3], rel in modes.random)
                    made += 1
            # every music mode's file again, at this profile's
            for m, f in sorted(slots.get(rel, {}).items()):
                if not 2 <= m <= n:
                    continue
                lv, eq, tl, teq = _mode(s, rel, m)
                c = combined(p, m, n)
                _put(modes, rel, c, f, lv, eq)
                mt = list((modes.mode_turns.get(rel) or {}).get(m) or [])
                if mt:
                    _put_turns(modes, rel, c, mt, tl, teq, m in (modes.mode_random.get(rel) or ()))
                made += 1
    modes.profile_n = np_
    modes.profile_names = menu_names(prof)
    SMo.PROFILE_LAYOUT = (n, np_)                       # the build's log lines name these records by profile
    if log:
        log("Audio profiles: %d (%s); %d sound(s) of profiles 2-%d are made as records of their own."
            % (np_, ", ".join("%d %s" % (p, name(prof, p)) for p in range(1, np_ + 1)), made, np_), "info")
    return np_


def _put(modes, rel, c, f, lv, eq):
    modes.slots.setdefault(rel, {})[c] = f
    if lv:
        modes.levels.setdefault(rel, {})[c] = int(lv)
    if eq:
        modes.eqs.setdefault(rel, {})[str(c)] = dict(eq)


def _put_turns(modes, rel, c, files, levels, eqs, rnd):
    modes.mode_turns.setdefault(rel, {})[c] = list(files)
    lv = {int(k): int(v) for k, v in levels.items() if v}
    if lv:
        modes.mode_turn_levels.setdefault(rel, {})[c] = lv
    for k, v in eqs.items():
        if v:
            modes.eqs.setdefault(rel, {})["m%dt%s" % (c, k)] = dict(v)
    if rnd:
        modes.mode_random.setdefault(rel, set()).add(c)


# -- the Audio tab: the profile shown is in the tab's own dicts; the others wait here -----------------

def snapshot(tab):
    """The Audio tab's per-clip loudness and EQ now (its in-memory form), to keep while another
    profile is shown."""
    return copy.deepcopy({"levels": tab._level, "eq": tab._eq, "mode_levels": tab._mode_levels,
                          "turn_levels": tab._turn_levels, "mode_turn_levels": tab._mode_turn_levels,
                          "mode_eqs": tab._mode_eqs})


def restore(tab, snap):
    """Put *snap* (:func:`snapshot`) back as the tab's loudness and EQ."""
    snap = copy.deepcopy(snap)
    tab._level, tab._eq = snap["levels"], snap["eq"]
    tab._mode_levels, tab._turn_levels = snap["mode_levels"], snap["turn_levels"]
    tab._mode_turn_levels, tab._mode_eqs = snap["mode_turn_levels"], snap["mode_eqs"]


def set_to_snapshot(s):
    """A profile set (JSON form) as the tab's in-memory form."""
    s = clean_set(s)
    return {"levels": dict(s["levels"]), "eq": dict(s["eq"]),
            "mode_levels": {r: {int(m): v for m, v in by.items()} for r, by in s["mode_levels"].items()},
            "turn_levels": {r: {int(k): v for k, v in by.items()} for r, by in s["turn_levels"].items()},
            "mode_turn_levels": {r: {int(m): {int(k): v for k, v in ks.items()} for m, ks in by.items()}
                                 for r, by in s["mode_turn_levels"].items()},
            "mode_eqs": {r: dict(by) for r, by in s["mode_eqs"].items()}}


def snapshot_to_set(snap):
    """The tab's in-memory form as a profile set (JSON form)."""
    return clean_set({
        "levels": snap["levels"], "eq": snap["eq"],
        "mode_levels": {r: {str(m): v for m, v in by.items()} for r, by in snap["mode_levels"].items()},
        "turn_levels": {r: {str(k): v for k, v in by.items()} for r, by in snap["turn_levels"].items()},
        "mode_turn_levels": {r: {str(m): {str(k): v for k, v in ks.items()} for m, ks in by.items()}
                             for r, by in snap["mode_turn_levels"].items()},
        "mode_eqs": snap["mode_eqs"]})
