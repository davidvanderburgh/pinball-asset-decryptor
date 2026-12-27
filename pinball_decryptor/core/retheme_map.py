"""How much of a game a retheme has replaced, and what is left (PAD-2288).

:func:`gather` reads a project, off the UI thread, into one record per asset.  :func:`summary` counts those records and
:func:`pick` lists them.  Every number on the Retheme map page is the length of one :func:`pick`, so a number and the
list it opens cannot disagree.

An asset is *replaced* when a file or words of the user's are picked for it, when its file is not the extract's any
more, or when it came off the card already changed (``asset_origin``).  It is *left* until it is replaced or marked
Checked; one marked Needs work is left either way.  One the game is known never to use is in no share, only in its own
number.
"""
from __future__ import annotations

import os

from . import asset_marks

CALLOUTS, MUSIC, SOUNDS, CLIPS, PICTURES, TEXT = "callouts", "music", "sounds", "clips", "pictures", "text"
KINDS = (CALLOUTS, MUSIC, SOUNDS, CLIPS, PICTURES, TEXT)
LABELS = {CALLOUTS: "Callouts", MUSIC: "Music", SOUNDS: "Other sounds", CLIPS: "Clips", PICTURES: "Pictures",
          TEXT: "Text"}
#: the kind -> the tab (ns) that lists it
TAB_OF = {CALLOUTS: "audio", MUSIC: "audio", SOUNDS: "audio", CLIPS: "video", PICTURES: "images", TEXT: "text"}
TOTAL, REPLACED, LEFT, CHECKED, NEEDS, UNUSED = "total", "replaced", "left", "checked", "needs", "unused"
WHATS = (TOTAL, REPLACED, LEFT, CHECKED, NEEDS, UNUSED)
#: the mode of an asset no mode is known for
NO_MODE = ""


class Cancelled(Exception):
    pass


def _is(a, what):
    if what == UNUSED:
        return a["unused"]
    if a["unused"]:
        return False
    if what == TOTAL:
        return True
    if what == REPLACED:
        return a["replaced"]
    if what == LEFT:
        return a["mark"] == asset_marks.NEEDS or not (a["replaced"] or a["mark"] == asset_marks.CHECKED)
    return a["mark"] == {CHECKED: asset_marks.CHECKED, NEEDS: asset_marks.NEEDS}[what]


def _in_mode(a, mode):
    return mode is None or (mode in a["modes"] if mode else not a["modes"])


def pick(assets, what=TOTAL, kind=None, mode=None):
    """The keys of the assets of *kind* (None: every kind) in *mode* (None: any, ``""``: no mode known)."""
    return [a["key"] for a in assets
            if (kind is None or a["kind"] == kind) and _in_mode(a, mode) and _is(a, what)]


def counts(assets, kind=None, mode=None):
    return {w: len(pick(assets, w, kind, mode)) for w in WHATS}


def summary(assets, labels=None):
    """``{"all": counts, "kinds": [{"kind", "label", counts...}], "modes": [{"mode", "label", counts..., "kinds":
    {kind: counts}}]}``.  A kind the game has none of is left out; ``modes`` is empty when no asset has one, and its
    last row is the assets no mode is known for."""
    labels = labels or {}
    by_kind, by_mode = {}, {}
    for a in assets:
        by_kind.setdefault(a["kind"], []).append(a)
        for m in a["modes"] or (NO_MODE,):
            by_mode.setdefault(m, []).append(a)
    kinds = [dict(counts(by_kind[k]), kind=k, label=LABELS[k]) for k in KINDS if k in by_kind]
    modes = []
    if any(by_mode):
        for m in sorted(by_mode, key=lambda m: (m == NO_MODE, labels.get(m, m).lower(), m)):
            mine = by_mode[m]
            row = dict(counts(mine), mode=m, label=labels.get(m, m) if m else "Mode not known")
            row["kinds"] = {k: counts(mine, k) for k in KINDS if any(a["kind"] == k for a in mine)}
            modes.append(row)
    return {"all": counts(assets), "kinds": kinds, "modes": modes}


def with_marks(assets, marks):
    """*assets* with the marks as they are now."""
    return [dict(a, mark=marks.get(a["key"], asset_marks.TODO)) for a in assets]


# ---- reading a project -------------------------------------------------------------------------
def _hook(fn, *args, default=None):
    try:
        return fn(*args)
    except Exception:                                   # noqa: BLE001 - a maker without it
        return default


def _scan(scan, mfr, project, what):
    return scan(project, roots=_hook(getattr(mfr, what + "_slot_dirs", None), project),
                exts=_hook(getattr(mfr, what + "_slot_exts", None), project),
                keep_dirs=_hook(getattr(mfr, "slot_keep_dirs", None), project, default=()) or (), probe=False)


def _sound_kinds(project, mfr, slots, check):
    """``{rel: callouts / music / sounds}``, the Audio tab's Type column."""
    from . import audio_categories as AC
    rels = [s.rel_path for s in slots]
    cats = AC.classify(project, rels)
    by_length = AC.needs_length_fallback(cats, AC.partial_songs(project, rels))
    variants = _hook(mfr.sound_variant_counts, project, rels, default={}) or {}
    here = os.path.join(project, "")
    for path in [p for p in list(_lengths) if not p.startswith(here)]:
        _lengths.pop(path, None)
    out = {}
    for s in slots:
        rel, cat, dur = s.rel_path, cats.get(s.rel_path, AC.OTHER), 0.0
        if by_length and cat not in (AC.CALLOUTS, AC.MUSIC):
            check()
            dur = s.duration or AC.name_duration_seconds(os.path.basename(rel)) or _length(project, rel)
            dur /= variants.get(rel, 1) or 1
        got = AC.effective_category(cat, dur, by_length)
        out[rel] = {AC.CALLOUTS: CALLOUTS, AC.MUSIC: MUSIC}.get(got, SOUNDS)
    return out


_lengths = {}                                           # {path: (size, mtime_ns, seconds)}, one project's


def _length(project, rel):
    """How long the sound is.  Remembered while the file stays as it is: the map counts again each time it is opened,
    and thousands of files opened for their headers crawl while a new pick is being converted (PAD-2563)."""
    from .audio import detect_audio_info
    path = os.path.join(project, *rel.split("/"))
    try:
        st = os.stat(path)
    except OSError:
        return 0.0
    had = _lengths.get(path)
    if had and had[:2] == (st.st_size, st.st_mtime_ns):
        return had[2]
    got = getattr(_hook(detect_audio_info, path), "duration", 0) or 0.0
    _lengths[path] = (st.st_size, st.st_mtime_ns, got)
    return got


def _changed(project, rels, check):
    """The *rels* whose bytes are not the extract's any more (the Replace tabs' Changed)."""
    from . import hashcache
    from .checksums import read_baseline_any
    baseline = {k.replace("\\", "/"): v for k, v in (_hook(read_baseline_any, project) or {}).items()}
    if not baseline:
        return set()
    cache = hashcache.load(project)
    out = set()
    try:
        for i, rel in enumerate(rels):
            check(i, len(rels))
            md5 = baseline.get(rel)
            got = md5 and hashcache.md5_for(os.path.join(project, *rel.split("/")), rel, cache)
            if got and got != md5:
                out.add(rel)
    finally:
        _hook(hashcache.save, project, cache)
    return out


def _touched(staged, *keys):
    out = set()
    for k in keys:
        sec = staged.get(k)
        if isinstance(sec, dict):
            out.update(rel for rel, v in sec.items() if v)
    return out


def kinds_of(mfr):
    """The kinds of asset a project of the maker *mfr* can have, known before one is read.  What :func:`gather` finds
    is one of these."""
    caps = mfr.capabilities
    on = {"audio": caps.replace_audio, "video": caps.replace_video, "images": caps.replace_image,
          "text": caps.replace_text}
    return [k for k in KINDS if on[TAB_OF[k]]]


def tells_modes(mfr):
    """Whether *mfr* can say which mode uses an asset, so a map by mode is to be expected."""
    from .registry import Manufacturer
    return bool(mfr.capabilities.modes and getattr(type(mfr), "asset_modes", None) is not Manufacturer.asset_modes)


def gather(project, mfr, cancel=None, progress=None):
    """Read *project* for the maker *mfr* (:class:`.registry.Manufacturer`): ``{"assets": [{"key", "rel", "kind",
    "replaced", "unused", "modes", "mark"}], "labels": {mode: name}, "known": [kinds of file whose own state on the
    card could be told], "against": str, "mode_note": why no asset has a mode}``.  Raises :class:`Cancelled`.
    *progress(done, total)* follows the check of the files."""
    from . import asset_origin, staged_changes, text_manifest

    def check(done=None, total=None):
        if cancel is not None and cancel():
            raise Cancelled()
        if progress is not None and done is not None and done % 50 == 0:
            progress(done, total)

    caps = mfr.capabilities
    staged = staged_changes.load(project) or {}
    rows = []                                           # (rel, kind, picked)
    uses = {}
    check()
    if caps.replace_audio:
        from .audio_slots import scan_audio_slots
        slots = _scan(scan_audio_slots, mfr, project, "audio")
        kinds = _sound_kinds(project, mfr, slots, check)
        modes = staged_changes.sound_modes_of(staged) or {}
        picked = _touched(staged, "audio") | set(modes.get("slots") or ()) | set(modes.get("turns") or ())
        rows += [(s.rel_path, kinds[s.rel_path], s.rel_path in picked) for s in slots]
        uses = _hook(mfr.sound_request_uses, project, [s.rel_path for s in slots]) or {}
    check()
    if caps.replace_video:
        from .video_slots import scan_video_slots
        picked = _touched(staged, "video", "video_variants")
        rows += [(s.rel_path, CLIPS, s.rel_path in picked) for s in _scan(scan_video_slots, mfr, project, "video")]
    check()
    if caps.replace_image:
        from .image_slots import scan_image_slots
        picked = _touched(staged, "image")
        rows += [(s.rel_path, PICTURES, s.rel_path in picked) for s in _scan(scan_image_slots, mfr, project, "image")]
    check()
    lines = []
    if caps.replace_text:
        _hook(mfr.ensure_text_manifest, project)
        lines = _hook(text_manifest.load, project) or []
    check()
    changed = _changed(project, [r[0] for r in rows if not r[2]], check)
    origin = asset_origin.origins(project)
    modes = _hook(mfr.asset_modes, project, [r[0] for r in rows], cancel) or {}
    check()
    of, idle = modes.get("modes") or {}, modes.get("unused") or set()
    labels = dict(modes.get("labels") or {})
    marks = asset_marks.load(project)
    assets = []
    for rel, kind, picked in rows:
        assets.append({
            "key": rel, "rel": rel, "kind": kind, "modes": list(of.get(rel) or ()),
            "replaced": bool(picked or rel in changed or asset_origin.origin_of(origin, rel) == asset_origin.CUSTOM),
            "unused": rel in idle or uses.get(rel) == [], "mark": marks.get(rel, asset_marks.TODO)})
    for key, r in zip(asset_marks.text_keys(lines), lines):
        part = text_manifest.split_part(r.get("path"))[1]
        new = r.get("replacement")
        assets.append({
            "key": key, "rel": r.get("path") or "", "kind": TEXT,
            "modes": [part] if part else list(r.get("modes") or ()),
            "replaced": bool(new and new != r["original"]) or asset_origin.text_origin_of(
                origin, r.get("path") or "", r["original"]) == asset_origin.CUSTOM,
            "unused": bool(r.get("unused")), "mark": marks.get(key, asset_marks.TODO)})
    missing = {m for a in assets for m in a["modes"]} - set(labels)
    for m in missing:
        labels[m] = _hook(mfr.mode_name, m, default=m) or m
    return {"assets": assets, "labels": labels, "known": sorted(k for k, v in origin["known"].items() if v),
            "official": bool(origin.get("official")), "against": origin.get("against") or "",
            "mode_note": modes.get("note") or ""}
