"""PAD-2685: the game's own sounds a project leaves out of the game.

A game carries all of Stern's audio even when a project replaces the whole game: D&D LE 1.11's
``image.bin`` is 2,142 MB, 5 MB under the 2 GiB the game can map, so new speech and music have
nowhere to go.  A marked sound's audio comes out of ``image.bin`` before the build sizes
anything (:mod:`.image_compact`), and every play table that named it names one short silent
recording instead (:func:`.engine._plan_descriptor_repoint`), so the game asking for it hears
nothing.

This module is the part that needs no card: the saved mark, which sounds the project's modes
ask for, what of the marks a build can use, and how much space they free (the Audio tab's line
and the build's log use the same sum).
"""

import collections
import os
import re

#: ``.staged_changes.json``'s list of the marked sounds' rel paths.
KEY = "audio_unused"
#: The silent recording's length.  A looping music request plays it over and over: long enough
#: that the game is not starting a voice every few ms.
SILENCE_SECONDS = 0.5
#: ... and how loud its 20 Hz tone is, in counts of 32,768 (:func:`silence_pcm`)
SILENCE_PEAK = 200


def _idx(rel):
    from .engine import _wav_idx
    return _wav_idx(os.path.splitext(os.path.basename(str(rel)))[0])


def can_mark(rel):
    """Is *rel* one of ``image.bin``'s own sounds (``idxNNNN``), the ones a mark is about?  The
    songs of a game's own sound banks (``music_catNN_*``) are files of their own on the card."""
    stem = os.path.splitext(os.path.basename(str(rel)))[0]
    return not re.match(r"music_cat\d+_\d+", stem) and _idx(rel) is not None


def marked(project):
    """``{record: rel path}`` of the sounds *project* marks not used."""
    from ...core import staged_changes
    out = {}
    for rel in (staged_changes.load(project) or {}).get(KEY) or []:
        if can_mark(rel):
            out.setdefault(_idx(rel), str(rel))
    return out


# --------------------------------------------------------------------------
# What the project's modes ask the game to play
# --------------------------------------------------------------------------
_C_COMMENT = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
#: A call of the mode SDK that starts a sound request (pad_mode.h); its first argument.
_C_CALL = re.compile(r"\bpm_(?:sound|callout|callout_nth|callout_own_sound|sound_swap|"
                     r"sound_sid)\s*\(\s*([^,()]*(?:\([^()]*\))?[^,()]*)")
_C_SID = re.compile(r"\bpm_sound_sid\s*\(\s*[^,]*,\s*(\w+)")
_C_ROLE = re.compile(r"\bpm_callout_id\s*\(\s*\"(\w+)\"")
_C_INT = re.compile(r"^(0[xX][0-9a-fA-F]+|\d+)[uUlL]*$")
#: A mode file's lines that name a request.
_CFG_LINE = re.compile(r"^\s*(?:callout_at\s+\d+|callout_count|callout_end|sound_callout|"
                       r"roster_callout)\s+(\d+)", re.M)
#: A port's requests the runtime plays by itself.
_PORT_LINE = re.compile(r"^\s*value\s+(?:hit_sound_\d+|serve_music|roster_left_sound|"
                        r"roster_right_sound)\s+(0[xX][0-9a-fA-F]+|\d+)", re.M)


def _c_values(src, word):
    """The numbers the C name *word* is given anywhere in *src*, or None for none found."""
    out = set()
    for m in re.finditer(r"#\s*define\s+%s\s+\(?\s*(\w+)" % re.escape(word), src):
        if _C_INT.match(m.group(1)):
            out.add(int(_C_INT.match(m.group(1)).group(1), 0))
    for m in re.finditer(r"\b%s\s*(?:\[[^\]]*\]\s*)*=\s*(\{[^;]*\}|[^;,{}]+)" % re.escape(word), src):
        out.update(int(v, 0) for v in re.findall(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b", m.group(1)))
    return out or None


def source_requests(src):
    """``(requests, sids, roles, unread)`` a mode's C source asks for: the numbers its SDK calls
    name, straight or through a constant or a table of the same file; the port roles it looks
    up; and the arguments that could not be read as numbers."""
    src = _C_COMMENT.sub(" ", src)
    requests, sids, unread = set(), set(), set()
    roles = set(_C_ROLE.findall(src))

    def read(arg, into):
        arg = arg.strip()
        if not arg or "pm_callout_id" in arg:
            return
        m = _C_INT.match(arg)
        if m:
            into.add(int(m.group(1), 0))
            return
        got = set()
        for word in re.findall(r"[A-Za-z_]\w*", arg):
            got |= _c_values(src, word) or set()
        if got:
            into.update(got)
        elif not re.match(r"^(?:const\s+)?(?:unsigned|int)\b", arg):   # (not a declaration)
            unread.add(arg)

    for arg in _C_CALL.findall(src):
        read(arg, requests)
    for arg in _C_SID.findall(src):
        read(arg, sids)
    return requests, sids, roles, unread


Asked = collections.namedtuple("Asked", "requests sids unread")
"""``{request: [mode name, ...]}``, ``{sound id: [mode name, ...]}`` and the names of the modes
that pick a sound as they run, which nothing here can list."""


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def modes_ask(project, forms=(), code=(), profile=None):
    """The stock sounds the project's modes play, :data:`Asked`.  *forms* ``[(slug, ModeSpec)]``,
    *code* ``[(slug, CodeAssets)]``, *profile* the card's title profile (its callout roles)."""
    from . import mode_project as MP
    asked, sids, unread = {}, {}, []

    def add(into, number, who):
        try:
            number = int(number or 0)
        except (TypeError, ValueError):
            return
        if number > 0 and who not in into.setdefault(number, []):
            into[number].append(who)

    root = MP.modes_dir(project) if project else ""
    for slug, spec in forms:
        try:
            p = MP.profile(spec.title)
        except Exception:                                   # noqa: BLE001
            p = profile
        profile = profile or p
        if p is not None:
            if getattr(spec, "countdown", False):
                add(asked, p.callout_ten_seconds, spec.name)
                add(asked, p.callout_countdown, spec.name)
            add(asked, p.callout_time_up, spec.name)
        for row in getattr(spec, "callout_at", None) or ():
            if len(row) > 1:
                add(asked, row[1], spec.name)
    for slug, assets in code:
        who = getattr(assets, "name", "") or slug
        folder = os.path.join(root, slug)
        try:
            names = sorted(os.listdir(folder))
        except OSError:
            names = []
        for name in names:
            if name.lower().endswith((".c", ".h")):
                reqs, ids, roles, odd = source_requests(_read_text(os.path.join(folder, name)))
                for r in reqs:
                    add(asked, r, who)
                for s in ids:
                    add(sids, s, who)
                for role in roles:
                    add(asked, getattr(profile, "callout_" + role, 0), who)
                if odd and who not in unread:
                    unread.append(who)
    for slug in {s for s, _x in forms} | {s for s, _x in code}:
        folder = os.path.join(root, slug)
        try:
            names = [n for n in sorted(os.listdir(folder)) if n.lower().endswith((".mode", ".cfg"))]
        except OSError:
            names = []
        for name in names:
            for r in _CFG_LINE.findall(_read_text(os.path.join(folder, name))):
                add(asked, r, slug)
    if (forms or code) and profile is not None:
        try:
            port = MP.port_path(profile)
        except Exception:                                   # noqa: BLE001
            port = ""
        for r in _PORT_LINE.findall(_read_text(port)) if port else ():
            add(asked, int(r, 0), "the mode runtime")
    return Asked(asked, sids, unread)


# --------------------------------------------------------------------------
# What of the marks a build can use
# --------------------------------------------------------------------------
Plan = collections.namedtuple("Plan", "drop silent donors kept")
"""*drop* the records whose audio comes out, *silent* the ones the play tables name, which play
the silence, *donors* ``{channels: record}`` whose records the silence is made from, and *kept*
``{record: reason}`` the marks left out."""

REPLACED = "it has a replacement, which plays"


def plan(params, sites, mask, marks, replaced=(), used=None, wide=None):
    """The :data:`Plan` for the marked records *marks*.

    *replaced* are the records with a file of the project's, *used* ``{record: who}`` the ones a
    mode plays or swaps by.  *sites* are the play tables' names for records under *mask*;
    *wide* ``{sid: (descriptor, [record, ...])}`` the same read whole
    (:func:`.engine._wide_descriptors_once`): a record one of them names past the part a build
    can re-point stays, since the game could still ask for it there.  A body another record
    shares stays in the file (:func:`.image_compact.compact`), and so does one too short to
    gain anything; both still play the silence."""
    from . import image_compact as IC
    from .engine import _play_key
    from .spike2.emulator import bands_of
    used = used or {}
    by = {int(p["idx"]): p for p in params}
    keys = collections.Counter(bytes(p.get("findkey") or b"") for p in params)
    named = collections.Counter()
    for s in sites:
        named[(s.sid, _play_key(s.payload, s.sid, mask))] += 1
    past = set()
    for sid, (_desc, idxs) in (wide or {}).items():
        for i, n in collections.Counter(x for x in idxs if x is not None).items():
            p = by.get(i)
            if p is not None and named[(sid, bytes(p.get("findkey") or b""))] < n:
                past.add(i)
    tabled = {k for _sid, k in named}
    kept, good = {}, []
    for i in sorted(marks):
        p = by.get(i)
        if p is None:
            kept[i] = "this card has no such sound"
        elif i in replaced:
            kept[i] = REPLACED
        elif i in used:
            kept[i] = "%s plays it" % used[i]
        elif p.get("shadows") is not None:
            kept[i] = "an earlier build gave it another length"
        elif i in past:
            kept[i] = "the game also plays it from a list this app cannot change"
        elif not p.get("findkey") or keys[bytes(p["findkey"])] != 1:
            kept[i] = "the game cannot tell it from another sound"
        else:
            good.append(i)
    silent = [i for i in good if bytes(by[i]["findkey"]) in tabled]
    donors = {}
    for i in sorted(silent, key=lambda i: (int(by[i]["length"]), i)):
        if bands_of(by[i]) == 1:
            donors.setdefault(int(by[i].get("chan") or 1), i)
    return Plan([i for i in good if _bytes_of(by[i]) > 4 * IC.MARGIN], silent, donors, kept)


def _bytes_of(p):
    from .spike2.emulator import frame_bytes
    return frame_bytes(p) * int(p["length"])


# --------------------------------------------------------------------------
# The space
# --------------------------------------------------------------------------
#: The derive reads two windows of this many bytes from a body, a quarter and three quarters of
#: the way in: they stay (:mod:`.image_compact`).
WINDOW = 512


def silence_pcm(channels):
    """The silent recording's samples (16-bit, *channels* interleaved), :data:`SILENCE_SECONDS` long.

    The codec can't store digital silence: it decodes to loud noise, so the encoder mixes a 150 Hz
    tone into any sound quieter than about 184 counts (``_encode_seed_for``). One such sound is
    fine; one at every request of hundreds is a hum that comes and goes. A 20 Hz tone just above
    that level keeps the codec the same company and is some 40 dB under what an ear can hear."""
    import numpy as np
    n = int(44100 * SILENCE_SECONDS)
    fade = np.minimum(1.0, np.minimum(np.arange(n), np.arange(n)[::-1]) / (0.05 * 44100))
    tone = np.round(SILENCE_PEAK * fade * np.sin(2 * np.pi * 20.0 * np.arange(n) / 44100)).astype("<i2")
    return np.repeat(tone, channels).tobytes()


def freed_bytes(sizes):
    """How much smaller ``image.bin`` gets without bodies of these *sizes* in bytes: the bodies,
    less what stays of each (the bytes at its ends and its two windows) and the spread of the
    longest one's windows, which all the others' are placed inside."""
    from . import image_compact as IC
    sizes = [int(n) for n in sizes if n > 4 * IC.MARGIN]
    if not sizes:
        return 0
    each = 2 * IC.MARGIN + 2 * (WINDOW + IC.WINDOW_GAP)
    return max(0, sum(sizes) - each * len(sizes) - max(sizes) // 2 - WINDOW - IC.DESC_ALIGN)


def wav_bytes(seconds, channels):
    """The bytes a sound that extracts to *seconds* on *channels* takes in ``image.bin``."""
    return int(float(seconds or 0) * 44100) * 2 * max(1, int(channels or 1))


def overlaid(params):
    """The records whose audio lies partly over another's, or another's over theirs: none on a
    stock card (two records of the very same audio do not count)."""
    from .spike2.emulator import frame_bytes
    spans = {}
    for p in params:
        if p.get("body_off") and p.get("length"):
            at = int(p["body_off"])
            spans.setdefault((at, at + frame_bytes(p) * int(p["length"])), []).append(int(p["idx"]))
    out, last, end = set(), None, -1
    for span in sorted(spans):
        if span[0] < end:
            out.update(spans[span], spans[last])
        if span[1] > end:
            last, end = span, span[1]
    return out


# --------------------------------------------------------------------------
# What the user is told before a build
# --------------------------------------------------------------------------
def conflict_notes(project):
    """Plain sentences for the sounds *project* leaves out that a mode of its own plays: the
    build keeps those in the game.  Read from the project alone (its modes and Extract's
    ``sound_requests.tsv``), so the Write tab can say it before a build; ``[]`` for none."""
    marks = marked(project)
    if not marks:
        return []
    from . import clip_sounds, mode_write as MW
    try:
        forms = MW.project_modes(project)
    except MW.ModeWriteError:                               # (the build says what is wrong with it)
        forms = []
    code = MW.code_mode_list(project)
    if not forms and not code:
        return []
    requests = clip_sounds.read_requests(project) or {}
    from . import code_modes as CM
    asked = modes_ask(project, forms, code, CM.profile_for(project, code) if code and not forms else None)
    by_sid = {}
    for line in _read_text(os.path.join(project, clip_sounds.REQUESTS_TSV)).splitlines():
        cols = line.split("\t")
        if len(cols) > 3 and cols[0].isdigit():
            idxs = [int(x) for x in cols[1].split(",") if x.isdigit()]
            sids = [int(x) for x in cols[2].split(",") if x.isdigit()]
            for sid in sids:                                # (several: any of them may be the one)
                by_sid.setdefault(sid, set()).update(idxs if len(sids) != len(idxs)
                                                     else [idxs[sids.index(sid)]])
    found = {}
    for req, who in asked.requests.items():
        v = requests.get(req) or {}
        for i in list(v.get("idx") or ()) + list(v.get("also") or ()):
            if i in marks:
                found.setdefault(who[0], set()).add(i)
    for sid, who in asked.sids.items():
        for i in by_sid.get(sid, ()):
            if i in marks:
                found.setdefault(who[0], set()).add(i)
    out = []
    for who, idxs in sorted(found.items()):
        names = [os.path.splitext(os.path.basename(marks[i]))[0] for i in sorted(idxs)]
        shown = ", ".join(names[:4]) + (" and %d more" % (len(names) - 4) if len(names) > 4 else "")
        out.append("%s plays %s, which you set to leave out of the game. %s in the game." % (
            who[0].upper() + who[1:], shown, "It stays" if len(names) == 1 else "They stay"))
    if asked.unread:
        out.append("%s pick%s sounds while the game runs, so a sound you left out may be one of them. "
                   "It would play as silence." % (", ".join(asked.unread), "s" if len(asked.unread) == 1 else ""))
    return out
