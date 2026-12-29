"""PAD-2260: a renamed sound keeps everything the project has set on it.

A project's settings name a sound by its path in the folder (``audio/idx0836 -
music.wav``), so a rename has to move them along with the file. Every pass that
renames extracted sounds (Audio Properties, callouts.csv, the DJ Mixer names,
Auto-name, Music ID, saved names) reports what it did to :func:`renamed`, which
moves the Extract baseline, the staged changes, the ``.orig`` snapshots and
leaves a note (:func:`since`) an open Audio tab reads to move what it holds in
memory.

:func:`lost_modes` finds the music modes an earlier version left behind under a
sound's old name, and :func:`restore_modes` puts them back.
"""

import copy
import json
import os
import re
import threading

from . import asset_marks, checksums, staged_changes, staged_originals

#: the staged changes' sections that are ``{sound: value}``
MAP_KEYS = ("audio", "audio_loop", "audio_keep", "audio_levels", "audio_eq", "replacement_names")
#: and those that are lists of sounds
LIST_KEYS = ("audio_cut_rels", "audio_unused", "grow_keep_whole", "jukebox_music")
#: the parts of ``sound_modes`` keyed by sound ("random" is a list of them)
MODE_PARTS = ("slots", "levels", "turns", "turn_levels", "mode_turns", "mode_random",
              "mode_turn_levels", "eqs")

_IDX_RE = re.compile(r"(?:^|\s)(idx\d+|music_cat\d+_\d+)\b", re.IGNORECASE)


def _clean(renames):
    """*renames* with ``/`` separators, without the ones that change nothing."""
    out = {}
    for old, new in (renames or {}).items():
        old, new = str(old).replace("\\", "/"), str(new).replace("\\", "/")
        if old != new:
            out[old] = new
    return out


def _fill(mine, theirs):
    """*mine* with what only *theirs* has (dicts merged all the way down)."""
    if isinstance(mine, dict) and isinstance(theirs, dict):
        out = dict(mine)
        for k, v in theirs.items():
            out[k] = _fill(out[k], v) if k in out else v
        return out
    return mine


def move_keys(d, renames):
    """Move the keys of *d* in place, all at once (a -> b with b -> c is no clash). Where the new
    name has settings of its own already they win, and the old one's fill what they leave out."""
    if not isinstance(d, dict):
        return
    taken = [(renames[k], d.pop(k)) for k in list(renames) if k in d]
    for new, v in taken:
        d[new] = _fill(d[new], v) if new in d else v


def move_items(items, renames):
    """The list *items* of sounds under their new names, in order, each once."""
    out = []
    for r in items:
        r = renames.get(r, r) if isinstance(r, str) else r
        if r not in out:
            out.append(r)
    return out


def move_all(obj, renames):
    """A copy of *obj* (what a tab read about the sounds) with every key and value in it that is a
    renamed sound under its new name."""
    if isinstance(obj, str):
        return renames.get(obj, obj)
    if isinstance(obj, dict):
        return {move_all(k, renames): move_all(v, renames) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return type(obj)(move_all(v, renames) for v in obj)
    return obj


def _path_map(folder, renames):
    return {os.path.normcase(os.path.abspath(os.path.join(folder, *old.split("/")))):
            os.path.join(folder, *new.split("/")) for old, new in renames.items()}


def move_paths(obj, folder, renames):
    """*obj* with every full path of a renamed file of the project (one sound can be another's
    replacement) naming it as it is now."""
    from .project_carry import repoint
    return repoint(obj, _path_map(folder, _clean(renames)))


def rekey(data, renames, folder=None):
    """Move every per-sound setting of *data* (a folder's staged changes, changed in place) to the
    sounds' new names. Returns whether anything changed."""
    renames = _clean(renames)
    if not renames or not isinstance(data, dict):
        return False
    before = _dump(data)
    for key in MAP_KEYS:
        move_keys(data.get(key), renames)
    for key in LIST_KEYS:
        if isinstance(data.get(key), list):
            data[key] = move_items(data[key], renames)
    sm = data.get("sound_modes")
    if isinstance(sm, dict):
        for part in MODE_PARTS:
            move_keys(sm.get(part), renames)
        if isinstance(sm.get("random"), list):
            sm["random"] = move_items(sm["random"], renames)
    prof = data.get("audio_profiles")
    for s in ((prof.get("sets") or {}).values() if isinstance(prof, dict)
              and isinstance(prof.get("sets"), dict) else ()):
        for part in (s.values() if isinstance(s, dict) else ()):
            move_keys(part, renames)
    transfers = data.get("transfers")
    for rec in (transfers.values() if isinstance(transfers, dict) else ()):
        if isinstance(rec, dict):
            move_keys(rec.get("audio"), renames)
            move_keys(rec.get("sound_modes"), renames)
    if folder:
        for key in list(data):
            data[key] = move_paths(data[key], folder, renames)
    return _dump(data) != before


def _dump(data):
    return json.dumps(data, sort_keys=True, default=str)


def _move_snapshots(folder, renames):
    """The kept originals of the renamed sounds, moved with them. One the new name already has is
    never overwritten."""
    root = os.path.join(folder, staged_originals.ORIG_DIR)
    if not os.path.isdir(root):
        return
    held = []
    for old, new in renames.items():
        src = staged_originals.snapshot_path(folder, old)
        if not src:
            continue
        part = src + ".renaming"               # aside first: a -> b with b -> c
        try:
            os.replace(src, part)
            held.append((src, part, staged_originals._orig_abs(folder, new)))
        except OSError:
            continue
    for src, part, dst in held:
        try:
            if os.path.exists(dst):
                os.replace(part, src)
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            os.replace(part, dst)
        except OSError:
            try:
                os.replace(part, src)
            except OSError:
                pass


# -- what was renamed, for an open Audio tab -----------------------------------

_LOCK = threading.Lock()
_JOURNAL = {}                   # folder -> [renames, ...]


def _norm(folder):
    return os.path.normcase(os.path.abspath(folder))


def note(folder, renames):
    """Tell an open Audio tab that *renames* happened in *folder*."""
    with _LOCK:
        _JOURNAL.setdefault(_norm(folder), []).append(dict(renames))


def since(folder, seen):
    """``(renames, mark)``: what was renamed in *folder* after the mark *seen* (0: ever, in this
    run), each sound's old names to the one it has now, and the mark to pass next time. Only names
    that hold on disk are in it, so asking twice, or after a new Extract, does no harm."""
    with _LOCK:
        got = _JOURNAL.get(_norm(folder), [])
        batches, seen = got[seen:], len(got)
    out = {}
    for batch in batches:
        out = {old: batch.get(new, new) for old, new in out.items()}
        out.update(batch)

    def there(rel):
        return os.path.isfile(os.path.join(folder, *rel.split("/")))

    return {old: new for old, new in out.items()
            if old != new and not there(old) and there(new)}, seen


class Batch:
    """A run of renames in one folder, all recorded when it ends, however it ends::

        with slot_rename.Batch(folder) as batch:
            batch.rename("audio/idx0001.wav", "audio/idx0001 - music.wav")
    """

    def __init__(self, folder):
        self.folder, self.done = folder, {}

    def __enter__(self):
        return self

    def rename(self, old, new):
        """Rename one file of the folder. Raises OSError when it can't be."""
        old, new = old.replace("\\", "/"), new.replace("\\", "/")
        os.replace(os.path.join(self.folder, *old.split("/")),
                   os.path.join(self.folder, *new.split("/")))
        for was, now in self.done.items():
            if now == old:                      # renamed twice: from its first name to this one
                self.done[was] = new
                break
        else:
            self.done[old] = new
        note(self.folder, {old: new})

    def __exit__(self, *_exc):
        _record(self.folder, _clean(self.done))


def renamed(folder, renames):
    """The sounds of *folder* in *renames* (``{old_rel: new_rel}``) were renamed on disk: move the
    baseline, the staged changes and the kept originals with them. Raises OSError when one of the
    records can't be written, after trying them all."""
    renames = _clean(renames)
    if renames:
        note(folder, renames)
        _record(folder, renames)


def _record(folder, renames):
    if not renames:
        return
    failed = None
    _move_snapshots(folder, renames)
    try:
        data = staged_changes.load(folder)
        if data and rekey(data, renames, folder):
            staged_changes.save(folder, data, strict=True)
    except OSError as e:
        failed = e
    try:
        checksums.rename_in_baseline(folder, renames)
    except OSError as e:
        failed = failed or e
    try:
        asset_marks.rekey(folder, renames)
    except OSError as e:
        failed = failed or e
    if failed is not None:
        raise failed


# -- music modes an earlier version left under an old name ----------------------

def sound_id(rel):
    """``audio/idx0836`` for a decoded sound under any name, else None."""
    folder, _s, base = rel.rpartition("/")
    m = _IDX_RE.search(base)
    return (folder + "/" + m.group(1)).lower() if m else None


#: a project's staged changes: what the user was told about lost music modes, so opening it does
#: not ask again (``{"at": the newest log line, "gone": [files]}``)
LET_GO_KEY = "modes_let_go"


def _by_id(rels):
    out = {}
    for rel in rels:
        i = sound_id(rel)
        if i:
            out.setdefault(i, []).append(rel)
    return out


def names_now(held, rels):
    """``{old: new}`` for each name in *held* that is none of *rels* (the folder's sounds), where
    just one of them has its idx number."""
    rels = set(rels)
    ids = _by_id(rels)
    out = {}
    for rel in held:
        got = ids.get(sound_id(rel) or "") or () if rel not in rels else ()
        if len(got) == 1:
            out[rel] = got[0]
    return out


def lost_modes(data, rels, log=None, again=False):
    """The music modes in *data* (a folder's staged changes) recorded under a name no sound in
    *rels* (the folder's sounds) has now: ``{"renames": {old: new}, "sounds": [the ones that would
    get modes back], "slots": {new: {mode: file}} (from mod transfers), "gone": [files that are
    not there any more], "levels", "random", "mode_random" (of the slots), "at"}``, or None when
    nothing is under an old name.

    A sound is matched on its idx number, and only when one sound has it. Records come from the
    settings themselves and from what earlier mod transfers wrote down. Only modes the sound has
    no file for now count.

    *log* (:func:`.mode_log.read`) adds what the project's log says a sound was given under an
    old name and nothing else remembers. What the user already answered (:data:`LET_GO_KEY`) is
    left out, unless they ask *again*: then a sound that still has its old name counts too."""
    from . import mode_log
    data = data if isinstance(data, dict) else {}
    rels = set(rels)
    told = data.get(LET_GO_KEY) if not again and isinstance(data.get(LET_GO_KEY), dict) else {}
    have = (staged_changes.sound_modes_of(data) or {}).get("slots") or {}
    transfers = data.get("transfers")
    carried = [rec["sound_modes"] for rec in
               (transfers.values() if isinstance(transfers, dict) else ())
               if isinstance(rec, dict) and isinstance(rec.get("sound_modes"), dict)]
    renames = names_now([rel for src in [have] + carried for rel, files in src.items()
                         if isinstance(rel, str) and isinstance(files, dict)], rels)
    # what the settings alone bring back, then what only a transfer's record still has
    trial = {"sound_modes": copy.deepcopy(data.get("sound_modes")),
             "audio_levels": dict(data.get("audio_levels") or {})}
    rekey(trial, renames)
    held = (staged_changes.sound_modes_of(trial) or {}).get("slots") or {}
    sounds = {new for new in renames.values() if set(held.get(new) or ()) - set(have.get(new) or ())}
    slots, gone = {}, []
    for src in carried:
        for rel in [r for r in src if r in renames]:
            new = renames[rel]
            for m, f in src[rel].items():
                if not isinstance(f, str) or not f.strip() or m in (held.get(new) or ()) \
                        or m in slots.get(new, ()):
                    continue
                if not os.path.isfile(f):
                    f, was = mode_log.path_of(log, re.split(r"[\\/]", f)[-1]), f
                    if not f:
                        gone.append(was)
                        continue
                slots.setdefault(new, {})[m] = f
    more = _logged(log, rels, held, slots, told.get("at") or "", again, gone)
    slots = {new: _playable(files, held.get(new) or {}) for new, files in slots.items()}
    slots = {new: files for new, files in slots.items() if files}
    gone = [f for f in dict.fromkeys(gone) if f not in (told.get("gone") or ())]
    if not renames and not slots and not gone:
        return None
    return dict(more, renames=renames, sounds=sorted(sounds | set(slots)), slots=slots, gone=gone)


def _logged(log, rels, held, slots, told, again, gone):
    """Add to *slots* the modes of *log* that neither *held* nor *slots* has, and to *gone* the
    names of files that can't be found. Returns their ``levels``, ``random``, ``mode_random`` and
    the time of the newest line used (``at``)."""
    from . import mode_log
    out = {"levels": {}, "random": [], "mode_random": {}, "at": told}
    ids = _by_id(rels)
    for sound, by_mode in ((log or {}).get("sounds") or {}).items():
        now = ids.get(sound) or ()
        if len(now) != 1:
            continue
        new = now[0]
        taken = set(held.get(new) or ()) | set(slots.get(new) or ())
        for mode, p in sorted(by_mode.items()):
            if not again and (p["rel"] == new or p["at"] <= told):
                continue
            lead = "m%dt" % mode if mode else "t"
            if (str(mode) in taken) if mode else any(re.match(r"^t\d+$", t) for t in taken):
                continue
            if mode and not p["file"]:
                continue                        # the line that gave it is not in the log any more
            out["at"] = max(out["at"], p["at"])
            files = [(str(mode), p["file"], p["db"])] if mode else []
            files += [(None, f, db) for f, db in p["turns"]]
            k = 2
            for key, name, db in files:
                path = mode_log.path_of(log, name)
                if not path:
                    gone.append(name)
                    if key:
                        gone.extend(f for f, _db in p["turns"] if not mode_log.path_of(log, f))
                        break                   # its files in turn play with it only
                    continue
                if key is None:
                    key, k = "%s%d" % (lead, k), k + 1
                slots.setdefault(new, {})[key] = path
                if db:
                    out["levels"].setdefault(new, {})[key] = db
            if p["random"] and k > 2:
                if mode:
                    out["mode_random"].setdefault(new, []).append(str(mode))
                else:
                    out["random"].append(new)
    return out


def _playable(files, held):
    """*files* without the files in turn of a list the sound has its own of (*held*), or of a
    music mode it has no file for."""
    out = {}
    for m, f in files.items():
        turn = re.match(r"^(?:m(\d+))?t\d+$", m)
        if turn:
            mode = turn.group(1)
            lead = "m%st" % mode if mode else "t"
            if any(re.match(r"^%s\d+$" % lead, h) for h in held) \
                    or (mode and mode not in held and mode not in files):
                continue
        out[m] = f
    return out


def let_go(data, lost):
    """Write down in *data* that the user was told of *lost*."""
    was = data.get(LET_GO_KEY) if isinstance(data.get(LET_GO_KEY), dict) else {}
    data[LET_GO_KEY] = {"at": max(was.get("at") or "", lost["at"]),
                        "gone": list(dict.fromkeys(list(was.get("gone") or ()) + lost["gone"]))}


def restore_modes(data, lost, put_back=True):
    """Settle *lost* (:func:`lost_modes`) in *data*, so it is found once only: with *put_back* the
    sounds get their modes back, without it the old records of them are let go."""
    renames = lost["renames"]
    let_go(data, lost)
    if put_back:
        rekey(data, renames)
        if lost["slots"]:
            staged_changes.merge_sound_modes(data, dict(
                {k: lost[k] for k in ("slots", "levels", "random", "mode_random")}, names=[]))
        return
    held = [data["sound_modes"].get(p) for p in MODE_PARTS] \
        if isinstance(data.get("sound_modes"), dict) else []
    transfers = data.get("transfers")
    held += [rec.get("sound_modes") for rec in
             (transfers.values() if isinstance(transfers, dict) else ()) if isinstance(rec, dict)]
    for d in held:
        for rel in ([r for r in d if r in renames] if isinstance(d, dict) else ()):
            del d[rel]
