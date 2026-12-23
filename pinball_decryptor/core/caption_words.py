"""PAD-2337: which recording a sound's words are for.

A sound the user replaced still has the old recording's words in ``callouts.csv`` until someone transcribes it again
or types the new ones. :func:`mark` stores the file's md5 whenever its words are transcribed, typed or confirmed;
:func:`stale` says which replaced sounds have words of the old recording."""
import re

#: the sidecar's marks: ``{"<idx>": md5 of the wav its words were written for}``
MARKS_KEY = "caption_words"
_IDX = re.compile(r"idx(\d+)", re.IGNORECASE)


def _idx(path):
    m = _IDX.search(re.split(r"[\\/]", str(path or ""))[-1])
    return int(m.group(1)) if m else None


def load_marks(project):
    """``{idx: md5}``: the recording each sound's words were last written or confirmed for."""
    if not project:
        return {}
    from . import staged_changes
    try:
        raw = staged_changes.load(project).get(MARKS_KEY)
        return {int(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except Exception:                                   # noqa: BLE001 - an unreadable sidecar: nothing marked
        return {}


def mark(project, paths):
    """The words of *paths* (wav files of the project) are the words of the recordings they hold now. Only a replaced
    sound needs that said, so one that is still the card's own is left out (and an older mark of it dropped)."""
    from . import staged_changes
    from .checksums import read_baseline_any
    from .name_memory import file_md5
    paths = [p for p in paths if _idx(p) is not None]
    if not paths:
        return load_marks(project)
    base = {}
    for rel, md5 in (read_baseline_any(project) or {}).items():
        idx = _idx(rel)
        if idx is not None:
            base[idx] = md5
    if not base:                                        # an extract still being written: nothing can be replaced yet
        return load_marks(project)
    marks = load_marks(project)
    was = dict(marks)
    for path in paths:
        idx, md5 = _idx(path), file_md5(path)
        if md5 is None:
            continue
        if base.get(idx) == md5:
            marks.pop(idx, None)
        else:
            marks[idx] = md5
    if marks != was:
        data = staged_changes.load(project)
        if marks:
            data[MARKS_KEY] = {str(k): v for k, v in sorted(marks.items())}
        else:
            data.pop(MARKS_KEY, None)
        staged_changes.save(project, data)
    return marks


def stale(project, edits):
    """The sounds of *edits* (``{idx: wav}``, the replaced ones) whose words are not known to be the new recording's."""
    from .name_memory import file_md5
    marks = load_marks(project)
    return {i for i, wav in (edits or {}).items() if i not in marks or marks[i] != file_md5(wav)}
