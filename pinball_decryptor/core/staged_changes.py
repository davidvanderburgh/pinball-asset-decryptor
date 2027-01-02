"""Persists the user's pending (un-written) Replace-Audio/Video/Image
assignments into the assets folder, so they survive quitting and re-opening
the app.

The Replace tabs hold each assignment in memory only — ``rel_path ->
replacement source file`` — and apply them at Write time; there is no manual
"stage" step.  Without this, quitting the app loses every assignment and the
user has to re-pick each replacement folder by folder.  This drops a small JSON
sidecar (:data:`SIDE_CAR`) at the root of the assets folder recording those
assignments (plus the per-slot audio Loop flags, the per-slot audio loudness
offsets under ``"audio_levels"``, and the trim toggles).

``"audio_levels"`` (``{rel path -> dB}``) is also read by the Stern write
pipeline itself (``engine._slot_gain_maps``) rather than passed to it, the same
way the video path reads its originals map back out of here.

The sidecar is keyed implicitly by the folder it lives in: each Replace tab only
restores it when it scans that same folder, and the assets folder's identity vs
its source image is already tracked separately by ``.extract_source.json``.
(Replace Text already persists via ``text/strings.tsv``, so it isn't included
here.)
"""

import contextlib
import json
import marshal
import os
import re
import threading
import time

from . import checksums
from .atomic_file import write_text_atomic
from .one_look import once

# Sidecar written at the root of the assets folder.  Dotfile so the
# audio/video/image slot scanners (which skip dot-entries) ignore it — same
# rule the ``.extract_source.json`` / ``.checksums.md5`` sidecars rely on.
SIDE_CAR = ".staged_changes.json"

#: Extensions the extractor's own bookkeeping files carry — ``manifest.txt``,
#: ``radium_images.txt``, ``glyph_images.txt``, ``glyph_scope.txt`` and
#: ``images/scene_textures/scene_layout.json``.  NO replaceable slot ever has
#: one (audio slots are ``.wav``, video slots a movie container, image slots an
#: image format), so an assignment keyed on one can only have come from a byte
#: diff that mistook a manifest for an asset — which is exactly what Mod
#: Transfer's no-baseline compare used to do with ``scene_layout.json``
#: (PAD-107).  Also the skip list for walking an extract's asset folders (see
#: ``mod_transfer._walk_rels``): these files name content-hashed filenames and
#: per-version offsets, so they ALWAYS differ between two extracts.
NON_SLOT_EXTS = (".txt", ".json")


def _prune_non_slot_keys(data):
    """Drop assignment entries keyed on a :data:`NON_SLOT_EXTS` file, in place.

    Self-heal for a sidecar an affected version already wrote: the entry can
    never match a slot, so the Replace tab reported it as an unrestorable
    replacement on every single scan.  Pruning at load means the next save
    writes it out for good.
    """
    for kind in ("audio", "video", "image"):
        m = data.get(kind)
        if not isinstance(m, dict):
            continue
        for rel in [r for r in m if isinstance(r, str)
                    and r.lower().endswith(NON_SLOT_EXTS)]:
            del m[rel]
    return data


# -- the file as last read (PAD-464) ------------------------------------------
#
# DragonRR: "Color profiling is very slow again".  One slider move in the
# Colors bar read and parsed this file some 90 to 150 times (every switch,
# count and profile asks it again), ~5 ms each once a project's files carry
# profiles of their own: most of a second with the window waiting.  So each
# folder's file is parsed once and kept until it changes on disk.  A change
# is seen by its time and size, and where a write could have kept both (one
# made in the same clock tick as the one read) by its bytes too, the way git
# guards its index against "racy" writes.

class _Entry:
    """One folder's file as last read: its *stamp* (time, size), when it was
    read (*read_ns*), its bytes, the parsed *data*, the same data marshalled
    (a fresh copy for :func:`load` in a third of the time json takes), and
    what callers worked out from it (:func:`derived`).  *elsewhere*: a setting
    names a file in another project's folder, so :func:`load` looks whether it
    is still there (:func:`_own_files`)."""
    __slots__ = ("stamp", "read_ns", "raw", "data", "frozen", "derived", "elsewhere")

    def __init__(self, stamp, read_ns, raw, data, frozen=None, derived=None, elsewhere=False):
        self.elsewhere = elsewhere
        self.stamp, self.read_ns, self.raw, self.data = stamp, read_ns, raw, data
        self.frozen = marshal.dumps(data) if frozen is None else frozen
        self.derived = {} if derived is None else derived


#: ``{path: _Entry}``, the newest last
_CACHE = {}
_CACHE_LOCK = threading.Lock()
#: a file read within this long of its last change is checked byte for byte:
#: a later write in the same tick of the file system's clock (up to 2 s on
#: FAT) keeps the time and maybe the size
_RACY_NS = 2_000_000_000
_CACHE_MAX = 16


def _cache_path(assets_dir):
    return os.path.normcase(os.path.abspath(os.path.join(assets_dir,
                                                         SIDE_CAR)))


def _parsed(raw):
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        return {}
    return _prune_non_slot_keys(data) if isinstance(data, dict) else {}


def _read_entry(assets_dir, stamp, now, raw):
    data, elsewhere = _own_files(_parsed(raw), os.path.abspath(assets_dir))
    return _Entry(stamp, now, raw, data, elsewhere=elsewhere)


def _remember(path, entry):
    with _CACHE_LOCK:
        _CACHE.pop(path, None)
        _CACHE[path] = entry
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
    return entry


_HELD = threading.local()


@contextlib.contextmanager
def held():
    """While this is open, this thread checks each project's file once and
    keeps what it found: thousands of look-ups for one answer are one read.
    A file saved less than :data:`_RACY_NS` ago is otherwise read again for
    every look-up (PAD-2312).  This thread's own :func:`save` is seen at once,
    another's change by the next one opened, or after :func:`look_again`.
    :func:`load`, what a change starts from, always checks the file."""
    if getattr(_HELD, "got", None) is not None:          # one is open already
        yield
        return
    _HELD.got = {}
    try:
        yield
    finally:
        _HELD.got = None


def look_again():
    """Let go of what :func:`held` keeps: for a reader that may save what it
    reads next, so another thread's save is not undone."""
    if getattr(_HELD, "got", None):
        _HELD.got.clear()


def _entry(assets_dir):
    """The cache entry of *assets_dir*'s file, read again only when it
    changed; ``None`` when there is no file to read."""
    kept = getattr(_HELD, "got", None)
    if kept is None:
        return _fresh_entry(assets_dir)
    key = str(assets_dir)
    if key not in kept:
        kept[key] = _fresh_entry(assets_dir)
    return kept[key]


def _fresh_entry(assets_dir):
    path = _cache_path(assets_dir)
    try:
        st = os.stat(path)
    except OSError:
        with _CACHE_LOCK:
            _CACHE.pop(path, None)
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    with _CACHE_LOCK:
        hit = _CACHE.get(path)
    if hit is not None and hit.stamp == stamp \
            and hit.read_ns - st.st_mtime_ns > _RACY_NS:
        return hit
    now = time.time_ns()
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None
    if hit is not None and hit.raw == raw:
        # the same bytes: the same data, and what was worked out from it
        return _remember(path, _Entry(stamp, now, raw, hit.data, hit.frozen,
                                      hit.derived, hit.elsewhere))
    return _remember(path, _read_entry(assets_dir, stamp, now, raw))


def peek(assets_dir):
    """:func:`load`, shared and never to be changed: the caller only reads it
    (PAD-464: no copy is made, so a look-up costs next to nothing)."""
    if not assets_dir:
        return {}
    got = _entry(assets_dir)
    return got.data if got is not None else {}


def derived(assets_dir, name, build):
    """``build(data)`` (*data* :func:`peek`'s) for the file as it is now,
    worked out once and kept with it until the file changes (PAD-464: a
    project's colour profiles, parsed once rather than for every look-up).
    What it returns is shared too, never to be changed."""
    got = _entry(assets_dir) if assets_dir else None
    if got is None:
        return build({})
    try:
        return got.derived[name]
    except KeyError:
        pass
    out = got.derived[name] = build(got.data)
    return out


def load(assets_dir):
    """Return the staged-changes mapping recorded for *assets_dir*, or ``{}``.

    Best-effort: a missing/old/corrupt sidecar simply yields ``{}`` (the same
    empty state a folder that was never edited has), so callers never need to
    special-case "no file yet".  The caller's own copy, free to change (one
    only read is :func:`peek`'s).
    """
    if not assets_dir:
        return {}
    look_again()
    got = _entry(assets_dir)
    if got is None:
        return {}
    if not got.elsewhere:
        return marshal.loads(got.frozen)
    # looking for each of the other project's files on disk is the slow part: once a refresh (PAD-2581)
    return marshal.loads(once(("own files", str(assets_dir), got.raw), lambda: marshal.dumps(
        _own_files(marshal.loads(got.frozen), assets_dir)[0])))


#: the project folders the app keeps the user's files in, whichever setting uses them (PAD-2419)
OWN_DIRS = frozenset({
    checksums.PIXEL_EDITS_DIR, checksums.VOICE_STUDIO_DIR, checksums.SPLIT_SONGS_DIR, checksums.CUT_SONGS_DIR, checksums.MIX_DESK_DIR,
    checksums.MADE_PICTURES_DIR, checksums.MADE_SOUNDS_DIR, checksums.APRON_DIR, checksums.TRANSLITE_DIR,
    checksums.CUT_CLIPS_DIR, checksums.RECORDED_CLIPS_DIR, checksums.CUTOUTS_DIR, checksums.STILL_CLIPS_DIR, checksums.CUTTING_ROOM_DIR, checksums.CLIP_SOUNDS_DIR, checksums.FILM_LINES_DIR, checksums.RESTORED_FILES_DIR, checksums.MERGED_FILES_DIR,
    checksums.MUSIC_MODE_FILES_DIR, checksums.RANDOM_CLIP_FILES_DIR, checksums.ATTRACT_FILES_DIR,
    checksums.SHARED_PICTURES_DIR, checksums.TEAM_FILES_DIR, checksums.SHARED_GAME_DIR, "card_files"})
_OWN_DIR = re.compile(r"[\\/](?:%s)[\\/]" % "|".join(re.escape(d) for d in sorted(OWN_DIRS)))


def _root_key(path):
    return os.path.normcase(os.path.abspath(path))


def _strings(obj):
    """Every text value in *obj* (settings), however deep."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            yield from _strings(v)


def _swapped(obj, new):
    if isinstance(obj, str):
        return new.get(obj, obj)
    if isinstance(obj, dict):
        return {k: _swapped(v, new) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_swapped(v, new) for v in obj]
    return obj


def _file_check():
    """``os.path.isfile`` for many files of a few folders: each folder is listed once.  Asking for each file by itself
    took seconds on the app's own thread while a tab's reader was busy beside it (PAD-2581)."""
    listed = {}

    def is_file(path):
        d, name = os.path.split(path)
        if d not in listed:
            try:
                with os.scandir(d) as it:
                    listed[d] = {e.name for e in it if e.is_file()}
            except OSError:
                listed[d] = None                        # no such folder: none of its files
        names = listed[d]
        # not under that very name: the file system says whether it is the same one (a capital, say)
        return names is not None and (name in names or os.path.isfile(path))
    return is_file


def _own_files(data, assets_dir):
    """A project that was renamed, moved or copied (PAD-2284, PAD-2419): a file that is gone from where a setting
    names it, but which is inside this project, is the one in this folder.  ``(data, look again)``: the second is
    True while a setting still names a file in another project's folder.

    The old project folder is what stands before one of :data:`OWN_DIRS` in a path.  A folder of the user's own
    inside it follows too, but never a file the Extract made: one picked from another project that is gone now is
    not this project's file of that name."""
    home = _root_key(assets_dir)
    texts = set(_strings(data))
    roots = set()
    for s in texts:
        m = _OWN_DIR.search(s)
        if m and m.start():
            roots.add(s[:m.start()])
    roots = {r for r in roots if _root_key(r) != home}
    if not roots:
        return data, False
    new, left, stock = {}, False, None
    is_file = _file_check()
    for s in texts:
        root = next((r for r in roots if s.startswith(r) and s[len(r):len(r) + 1] in ("/", "\\")), None)
        if root is None:
            continue
        parts = [p for p in re.split(r"[\\/]", s[len(root):]) if p]
        here = os.path.join(assets_dir, *parts)
        if not parts or ".." in parts or is_file(s) or not is_file(here):
            left = True
            continue
        if parts[0] not in OWN_DIRS:
            if stock is None:
                stock = checksums.read_baseline_any(assets_dir)
            if not stock or "/".join(parts) in stock:   # no baseline: nothing says whose file it is
                left = True
                continue
        new[s] = here
    return (_swapped(data, new) if new else data), left


#: Called with the folder after each :func:`save` (any thread)
_WATCHERS = []


def watch(fn):
    """Have *fn(assets_dir)* called whenever a folder's sidecar was saved:
    every pick and every option of the Replace tabs goes through it."""
    _WATCHERS.append(fn)


def unwatch(fn):
    if fn in _WATCHERS:
        _WATCHERS.remove(fn)


def save(assets_dir, payload, *, strict=False):
    """Write *payload* (a JSON-able dict) to ``assets_dir``/:data:`SIDE_CAR`.

    Best-effort: silently no-ops if the folder doesn't exist or isn't writable.
    """
    if not assets_dir or not os.path.isdir(assets_dir):
        if strict:
            raise FileNotFoundError('The project folder does not exist.')
        return
    text = json.dumps(payload, indent=2)
    path = _cache_path(assets_dir)
    look_again()
    now = time.time_ns()
    try:
        write_text_atomic(os.path.join(assets_dir, SIDE_CAR), text)
        st = os.stat(path)
    except OSError:
        with _CACHE_LOCK:
            _CACHE.pop(path, None)
        if strict:
            raise
        return
    # the bytes on disk: text mode wrote each newline as the system's
    raw = text.replace("\n", os.linesep).encode("utf-8")
    _remember(path, _read_entry(assets_dir, (st.st_mtime_ns, st.st_size), now, raw))
    for fn in list(_WATCHERS):
        fn(assets_dir)


def live_assignments(saved, slots_by_rel):
    """Filter a saved ``{rel: replacement_path}`` map down to the entries that
    are still applicable: the slot still exists in *slots_by_rel* and the
    replacement source file is still present on disk.

    Used when a tab restores from the sidecar so a since-deleted replacement
    file or a slot that vanished from a re-extract is dropped quietly rather
    than surfacing as a broken assignment.
    """
    out = {}
    for rel, path in (saved or {}).items():
        if (rel in slots_by_rel and isinstance(path, str)
                and os.path.isfile(path)):
            out[rel] = path
    return out


def missing_picks(saved, slots_by_rel):
    """The recorded picks :func:`live_assignments` leaves out because their
    FILE can't be reached right now (the slot is still in this folder), as
    ``{rel: path}``.

    Simon (2026-12-21, the save audit): a pick whose drive was unplugged, NAS
    off or folder moved was dropped on open and the tab's next save wrote the
    list back without it - "loses work".  The tabs keep these beside their
    live picks (:func:`with_missing`) so the record survives until the file is
    back, the project is relinked, or the user clears or re-picks the slot."""
    out = {}
    for rel, path in (saved or {}).items():
        if (rel in slots_by_rel and isinstance(path, str) and path.strip()
                and not os.path.isfile(path)):
            out[rel] = path
    return out


def with_missing(live, missing):
    """The ``{rel: path}`` map a tab saves: its live picks, plus the recorded
    picks whose file is missing (:func:`missing_picks`) for slots it has not
    re-picked."""
    out = {rel: path for rel, path in (missing or {}).items()
           if rel not in (live or {})}
    out.update(live or {})
    return out


#: The words a missing pick's row shows after its file name.
MISSING_MARK = "(file not found)"


def missing_tip(path):
    """The tooltip on a missing pick's row."""
    return ("This replacement's file can't be found:\n%s\n\nIt is kept in the "
            "project. It comes back when the drive is connected again and you "
            'press Scan or reopen the project, or after Project > "Relink moved '
            'files". Pick another file or clear it to change it.' % path)


#: The sidecar sections :func:`missing_files` looks through, with their words.
PICK_KINDS = (("image", "Images"), ("video", "Video"), ("audio", "Audio"))


def missing_files(assets_dir):
    """Every recorded pick in *assets_dir*'s sidecar whose file can't be
    found, as ``[(words for its tab, slot rel, path)]``.

    Simon (2026-12-21): the tabs keep these in the project
    (:func:`missing_picks`); a Write names them before it builds without
    them."""
    data = load(assets_dir) if assets_dir else {}
    out = []
    for kind, words in PICK_KINDS:
        picks = data.get(kind)
        for rel, path in sorted((picks if isinstance(picks, dict) else {}).items()):
            if isinstance(path, str) and path.strip() and not os.path.isfile(path):
                out.append((words, rel, path))
    return out


def missing_files_message(gone, most=8):
    """The question a Write asks when *gone* (:func:`missing_files`) is not
    empty."""
    n = len(gone)
    lines = ["  %s: %s" % (words, os.path.basename(path) or path)
             for words, _rel, path in gone[:most]]
    if n > most:
        lines.append("  ...and %d more" % (n - most))
    return ("%s can't be found, so this Write would leave %s out:\n\n%s\n\n"
            "%s kept in the project. Connect the drive %s on, or use "
            'Project > "Relink moved files", then Write again.\n\n'
            "Write without %s?"
            % ("1 replacement file" if n == 1 else "%d replacement files" % n,
               "it" if n == 1 else "them", "\n".join(lines),
               "It is" if n == 1 else "They are",
               "it is" if n == 1 else "they are",
               "it" if n == 1 else "them"))


def dropped_assignments(saved, slots_by_rel):
    """The entries :func:`live_assignments` would drop, as ``[(rel, path,
    reason)]`` — the slot no longer exists in this folder, or the replacement
    source file isn't reachable.

    A disconnected NAS share / mapped drive looks exactly like a missing
    source file, so callers must WARN with these instead of quietly building
    or exporting without a recorded replacement (a tester).

    The two missing-file cases get different words (batch 24: a tester read
    "NAS/drive disconnected?" as the app failing to load a clip that was fine):
    when the file's own folder still answers, the drive is clearly connected —
    the file itself was moved, renamed or deleted since it was picked.  Only
    when the folder doesn't answer either is a disconnected share the likely
    story.
    """
    out = []
    for rel, path in (saved or {}).items():
        if not path or not isinstance(path, str):
            continue
        if rel not in slots_by_rel:
            out.append((rel, path, "its slot isn't in this folder"))
        elif not os.path.isfile(path):
            if os.path.isdir(os.path.dirname(path) or "."):
                out.append((rel, path,
                            "the file is no longer in its folder (moved, "
                            "renamed or deleted since it was picked)"))
            else:
                out.append((rel, path,
                            "its folder isn't reachable right now "
                            "(NAS/drive disconnected?)"))
    return out


def same_stem_sibling(path):
    """A file beside the missing *path* with the same name but another
    extension (``clip.mp4`` recorded, only ``clip.mov`` on disk), or ``None``.

    The usual story behind "the file is no longer in its folder": the clip
    was re-exported in a new container and the old file deleted, so only the
    extension differs — a difference invisible in a full NAS path (batch 25:
    A tester saw ``26s_..._Promos2.mov`` sitting right there and read the
    note about the recorded ``...Promos2.mp4`` as a false alarm).  Callers
    surface it next to the missing path so the note explains itself."""
    folder = os.path.dirname(path) or "."
    base = os.path.basename(path)
    stem = os.path.splitext(base)[0]
    if not stem:
        return None
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return None
    for name in names:
        if (name.lower() != base.lower()
                and os.path.splitext(name)[0].lower() == stem.lower()
                and os.path.isfile(os.path.join(folder, name))):
            return name
    return None


#: PAD-2112: what the Defaults tab stages for the next Write (webui/tabs/defaults.py keeps the same keys), each
#: ``(key, the value that means "on", or None for a non-empty record, its words for the Write tab)``.  The app bakes
#: them into the card after the build, so the build itself has nothing to change for them.
DEFAULTS_STAGED = (
    ("settings", None, "default settings"),
    ("setting_ranges", None, "setting ranges"),
    ("high_scores", None, "high score names"),
    ("menu_expose_through", None, "more operator menu settings shown"),
    ("coin_door", "fitted", "coin door fitted"),
    ("final_wizard", "plays_on", "final wizard plays on"),
    ("topper", "unlocked", "topper treated as installed"),
)


def defaults_staged(assets_dir, data=None):
    """PAD-2112: the Defaults tab's changes staged for *assets_dir*, ``[(words, count)]`` in
    :data:`DEFAULTS_STAGED`'s order (*count* the settings in a record, 1 for an on/off one); ``[]`` when none."""
    if data is None:
        if not assets_dir:
            return []
        try:
            data = load(assets_dir)
        except Exception:                               # noqa: BLE001 - an unreadable record stages nothing
            return []
    out = []
    for key, on, words in DEFAULTS_STAGED:
        val = data.get(key)
        if on is not None:
            if val == on:
                out.append((words, 1))
        elif isinstance(val, dict) and val:
            out.append((words, len(val)))
        elif isinstance(val, str) and val:
            out.append((words, 1))
    return out


#: PAD-494: a Stern project's music modes (``plugins.stern.sound_modes``):
#: ``{"names": [...], "slots": {rel: {"2": file}}, "levels": {rel: {"2": dB}}}``
#: and (PAD-565) its sounds in turn, ``"turns": {rel: [file 2, file 3, ...]}``,
#: (PAD-638) the slots of them that play at random, ``"random": [rel, ...]``,
#: and each such file's own loudness, ``"turn_levels": {rel: {"2": dB}}``
#: (PAD-1774: and each mode file's own EQ, ``"eqs": {rel: {key: eq}}``, keyed as the
#: mod routes carry the file: "2", "t3", "m2t3"; carried and merged as ``levels``)
SOUND_MODES_KEY = "sound_modes"
#: PAD-565: the mod routes carry a slot's file k in turn as one more of its
#: files, under this mode key + k ("t2"), so it travels wherever its slot's
#: music mode files do; :func:`merge_sound_modes` puts it back in ``turns``
#: (PAD-638: its loudness rides ``levels`` under the same key)
TURN_KEY = "t"


#: PAD-638: music mode m's own file k in turn is carried under "m<m>t<k>"
#: ("m2t3"), its loudness under the same key in ``levels``, and the modes of a
#: slot whose own files play at random in ``"mode_random": {rel: ["2"]}``
_MODE_TURN_RE = re.compile(r"^m(\d+)t(\d+)$")


def _mode_turn_k(m):
    """``(mode, k)`` for a carried key "m2t3", else None."""
    hit = _MODE_TURN_RE.match(str(m))
    return (int(hit.group(1)), int(hit.group(2))) if hit else None


def _turn_k(m):
    """File k in turn for a carried mode key ("t2" -> 2), else None."""
    m = str(m)
    if m.startswith(TURN_KEY) and m[len(TURN_KEY):].isdigit():
        return int(m[len(TURN_KEY):])
    return None


def _carried_eqs(raw, slots):
    """PAD-1774: the mode files' EQs in *raw* (``{rel: {key: eq}}``) for the files *slots*
    (carried keys) has."""
    out = {}
    for rel, by in (raw.items() if isinstance(raw, dict) else ()):
        if rel in slots and isinstance(by, dict):
            keep = {str(k): dict(v) for k, v in by.items()
                    if str(k) in slots[rel] and isinstance(v, dict) and v}
            if keep:
                out[rel] = keep
    return out


def _carried_attract_eqs(raw, n):
    """PAD-1781: the flipper sounds' EQs in *raw* (``{"k": eq}``) for files 1..*n*."""
    out = {}
    for k, v in (raw.items() if isinstance(raw, dict) else ()):
        if str(k).isdigit() and 1 <= int(k) <= n and isinstance(v, dict) and v:
            out[str(int(k))] = dict(v)
    return out


def sound_modes_of(data):
    """The music modes record in sidecar *data* as the mod routes carry it:
    ``{"names", "slots", "levels"}`` with every slot's files (and PAD-638
    ``"random"``, the slots whose files in turn play at random), or ``None`` when
    there are none.  A record saved before mode files had a loudness of their
    own (no ``"levels"``) gave each one its slot's ``audio_levels`` offset, so
    those come out as the files' own levels: carried anywhere, they build the
    same."""
    raw = (data or {}).get(SOUND_MODES_KEY)
    if not isinstance(raw, dict):
        return None
    slots = {}
    for rel, files in (raw.get("slots") or {}).items():
        if isinstance(rel, str) and isinstance(files, dict):
            keep = {str(m): f for m, f in files.items()
                    if isinstance(f, str) and f.strip()}
            if keep:
                slots[rel] = keep
    names = raw.get("names")
    names = ([n if isinstance(n, str) else "" for n in names]
             if isinstance(names, list) else [])
    turns = {}
    for rel, files in (raw.get("turns") or {}).items():
        if isinstance(rel, str) and isinstance(files, list):
            keep = {"%s%d" % (TURN_KEY, k): f for k, f in enumerate(
                [f for f in files if isinstance(f, str) and f.strip()], 2)}
            if keep:
                turns[rel] = keep
    # PAD-641: the flipper buttons' sounds in attract belong to no slot: they go as they are
    attract = [f for f in (raw.get("attract") or []) if isinstance(f, str) and f.strip()] \
        if isinstance(raw.get("attract"), list) else []
    # PAD-945: the sounds on the shots of the game's modes belong to no slot either
    shots = [dict(r) for r in (raw.get("shots") or []) if isinstance(r, dict)
             and isinstance(r.get("file"), str) and r["file"].strip()] \
        if isinstance(raw.get("shots"), list) else []
    if not slots and not any(names) and not turns and not attract and not shots:
        return None
    levels = raw.get("levels")
    if isinstance(levels, dict):
        levels = {rel: {str(m): db for m, db in v.items() if str(m) in slots[rel]}
                  for rel, v in levels.items()
                  if rel in slots and isinstance(v, dict)}
    else:
        own = (data or {}).get("audio_levels") or {}
        levels = {rel: {m: own[rel] for m in files}
                  for rel, files in slots.items() if own.get(rel)}
    # PAD-638: a file in turn's own loudness, under its carried key ("t2")
    for rel, v in ((raw.get("turn_levels") or {}).items()
                   if isinstance(raw.get("turn_levels"), dict) else ()):
        if rel in turns and isinstance(v, dict):
            for k, db in v.items():
                key = "%s%s" % (TURN_KEY, k)
                if key in turns[rel] and db:
                    levels.setdefault(rel, {})[key] = db
    # PAD-638: a music mode's own files in turn, and their loudness, under "m<m>t<k>"
    mturns, mrandom = {}, {}
    mt = raw.get("mode_turns") if isinstance(raw.get("mode_turns"), dict) else {}
    ml = raw.get("mode_turn_levels") if isinstance(raw.get("mode_turn_levels"), dict) else {}
    for rel, by in mt.items():
        if not isinstance(rel, str) or rel not in slots or not isinstance(by, dict):
            continue
        for m, files in by.items():
            if str(m) not in slots[rel] or not isinstance(files, list):
                continue
            for k, f in enumerate([f for f in files if isinstance(f, str) and f.strip()], 2):
                key = "m%st%d" % (m, k)
                mturns.setdefault(rel, {})[key] = f
                db = ((ml.get(rel) or {}).get(str(m)) or {}).get(str(k)) \
                    if isinstance(ml.get(rel), dict) else None
                if db:
                    levels.setdefault(rel, {})[key] = db
        ms = (raw.get("mode_random") or {}).get(rel) \
            if isinstance(raw.get("mode_random"), dict) else None
        keep = sorted(str(m) for m in (ms or ()) if any(
            _mode_turn_k(k)[0] == int(m) for k in mturns.get(rel, {})))
        if keep:
            mrandom[rel] = keep
    for rel, files in turns.items():
        slots.setdefault(rel, {}).update(files)
    for rel, files in mturns.items():
        slots.setdefault(rel, {}).update(files)
    out = {"names": names, "slots": slots,
           "levels": {rel: v for rel, v in levels.items() if v}}
    eqs = _carried_eqs(raw.get("eqs"), slots)           # PAD-1774
    if eqs:
        out["eqs"] = eqs
    rnd = sorted(rel for rel in (raw.get("random") or ())
                 if isinstance(rel, str) and rel in turns)
    if rnd:
        out["random"] = rnd
    if mrandom:
        out["mode_random"] = mrandom
    if attract:
        out["attract"] = attract
        if raw.get("attract_gap"):
            out["attract_gap"] = raw["attract_gap"]      # PAD-641 round 2
        aq = _carried_attract_eqs(raw.get("attract_eqs"), len(attract))   # PAD-1781
        if aq:
            out["attract_eqs"] = aq
    if shots:
        out["shots"] = shots
    return out


def merge_sound_modes(data, rec):
    """Merge a carried music modes record *rec* (``{"names", "slots",
    "levels"}``, files as local paths) into *data*, a project's staged changes.
    A slot's file for a mode the record names wins, with its level; the
    project's own names win where it has them (the user named its modes);
    everything else here is left alone.  Returns how many slots it gave files.
    The record here becomes the kind with levels of their own, its older
    files' levels carried from their slots first (see
    :func:`sound_modes_of`)."""
    here = sound_modes_of(data) or {
        "names": [], "slots": {}, "levels": {}}
    slots = {rel: dict(v) for rel, v in here["slots"].items()}
    random = set(here.get("random") or ())
    mrandom = {rel: set(ms) for rel, ms in (here.get("mode_random") or {}).items()}
    # PAD-565: a slot the record gives files in turn takes the record's, in its order (PAD-638:
    # and its order, at random or not)
    for rel, by_mode in (rec.get("slots") or {}).items():
        if isinstance(by_mode, dict) and any(_turn_k(m) is not None for m in by_mode):
            if rel in slots:
                slots[rel] = {m: f for m, f in slots[rel].items() if _turn_k(m) is None}
            if rel in (rec.get("random") or ()):
                random.add(rel)
            else:
                random.discard(rel)
        # PAD-638: a mode the record gives files in turn of its own takes the record's
        given = {_mode_turn_k(m)[0] for m in (by_mode if isinstance(by_mode, dict) else ())
                 if _mode_turn_k(m)}
        if given:
            if rel in slots:
                slots[rel] = {m: f for m, f in slots[rel].items()
                              if not (_mode_turn_k(m) and _mode_turn_k(m)[0] in given)}
            ms = mrandom.setdefault(rel, set())
            for g in given:
                if str(g) in ((rec.get("mode_random") or {}).get(rel) or ()):
                    ms.add(str(g))
                else:
                    ms.discard(str(g))
    levels = {rel: dict(v) for rel, v in here["levels"].items()}
    eqs = {rel: dict(v) for rel, v in (here.get("eqs") or {}).items()}     # PAD-1774
    n = 0
    for rel, by_mode in (rec.get("slots") or {}).items():
        if not isinstance(by_mode, dict) or not by_mode:
            continue
        got = slots.setdefault(rel, {})
        lv = levels.setdefault(rel, {})
        qv = eqs.setdefault(rel, {})
        for m, path in by_mode.items():
            got[str(m)] = path
            db = (rec.get("levels") or {}).get(rel, {}).get(str(m))
            if db:
                lv[str(m)] = db
            else:
                lv.pop(str(m), None)
            eq = ((rec.get("eqs") or {}).get(rel) or {}).get(str(m))
            if isinstance(eq, dict) and eq:
                qv[str(m)] = dict(eq)
            else:
                qv.pop(str(m), None)
        n += 1
    names = list(here["names"])
    for i, name in enumerate(rec.get("names") or []):
        if i >= len(names):
            names.append(name)
        elif not str(names[i] or "").strip():
            names[i] = name
    # PAD-641: the record's flipper sounds in attract, when it has any, in place of these
    attract, gap = list(here.get("attract") or []), here.get("attract_gap")
    attract_eqs = here.get("attract_eqs")               # PAD-1781: their EQs go with them
    if rec.get("attract"):
        attract = [f for f in rec["attract"] if isinstance(f, str) and f.strip()]
        gap = rec.get("attract_gap")
        attract_eqs = rec.get("attract_eqs")
        n += 1
    # PAD-945: the record's sounds on the shots of the game's modes, when it has any, in place of these
    shots = list(here.get("shots") or [])
    if rec.get("shots"):
        shots = [dict(r) for r in rec["shots"] if isinstance(r, dict)]
        n += 1
    if not n and names == here["names"]:
        return 0
    turns, turn_levels = {}, {}
    new_eqs = {}                                        # PAD-1774: renumbered as the files are
    for rel, by_mode in slots.items():
        got = sorted((_turn_k(m), f) for m, f in by_mode.items() if _turn_k(m) is not None)
        for i, (k, _f) in enumerate(got, 2):
            eq = (eqs.get(rel) or {}).get("%s%d" % (TURN_KEY, k))
            if eq:
                new_eqs.setdefault(rel, {})["%s%d" % (TURN_KEY, i)] = eq
        if got:
            turns[rel] = [f for _k, f in got]
            # PAD-638: each file's own loudness, by where it now stands in the list
            tl = {str(i): (levels.get(rel) or {}).get("%s%d" % (TURN_KEY, k))
                  for i, (k, _f) in enumerate(got, 2)}
            tl = {i: db for i, db in tl.items() if db}
            if tl:
                turn_levels[rel] = tl
    # PAD-638: a music mode's own files in turn, for a mode the slot still has a file for
    mode_turns, mode_levels = {}, {}
    for rel, by_mode in slots.items():
        got = sorted((_mode_turn_k(m), f) for m, f in by_mode.items() if _mode_turn_k(m))
        for (m, k), f in got:
            if str(m) in by_mode:
                mode_turns.setdefault(rel, {}).setdefault(str(m), []).append((k, f))
        for m, kf in (mode_turns.get(rel) or {}).items():
            for i, (k, _f) in enumerate(kf, 2):
                db = (levels.get(rel) or {}).get("m%st%d" % (m, k))
                if db:
                    mode_levels.setdefault(rel, {}).setdefault(m, {})[str(i)] = db
                eq = (eqs.get(rel) or {}).get("m%st%d" % (m, k))
                if eq:
                    new_eqs.setdefault(rel, {})["m%st%d" % (m, i)] = eq
    mode_turns = {rel: {m: [f for _k, f in kf] for m, kf in by.items()}
                  for rel, by in mode_turns.items()}
    slots = {rel: {m: f for m, f in v.items() if _turn_k(m) is None and not _mode_turn_k(m)}
             for rel, v in slots.items()}
    levels = {rel: {m: db for m, db in v.items() if m in slots.get(rel, {})}
              for rel, v in levels.items()}
    for rel, v in eqs.items():
        for m, eq in v.items():
            if m in slots.get(rel, {}):
                new_eqs.setdefault(rel, {})[m] = eq
    out = {"names": names, "slots": {rel: v for rel, v in slots.items() if v},
           "levels": {rel: v for rel, v in levels.items() if v}}
    if new_eqs:
        out["eqs"] = new_eqs
    if turns:
        out["turns"] = turns
        if random & set(turns):
            out["random"] = sorted(random & set(turns))
        if turn_levels:
            out["turn_levels"] = turn_levels
    if mode_turns:
        out["mode_turns"] = mode_turns
        mr = {rel: sorted(m for m in ms if m in mode_turns.get(rel, {}))
              for rel, ms in mrandom.items()}
        mr = {rel: ms for rel, ms in mr.items() if ms}
        if mr:
            out["mode_random"] = mr
        if mode_levels:
            out["mode_turn_levels"] = mode_levels
    if attract:
        out["attract"] = attract
        if gap:
            out["attract_gap"] = gap
        aq = _carried_attract_eqs(attract_eqs, len(attract))       # PAD-1781
        if aq:
            out["attract_eqs"] = aq
    if shots:
        out["shots"] = shots
    data[SOUND_MODES_KEY] = out
    return n
