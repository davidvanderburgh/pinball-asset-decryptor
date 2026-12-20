"""PAD-2221: a mode maker's own notes on a mode, for every mode maker.

Free text a person keeps on a mode they made, for themselves or for whoever they share it with:
what it does, how to set it up, what is left to do. Nothing reads it but the Notes page: not the
game, not the build, not the checks.

Where it lives:

- A maker that keeps each mode in a folder of its own (Stern's modes, every video mode):
  ``<mode folder>/notes.md``. Duplicate, Copy to, Save to a file and Load copy the whole folder,
  so the notes go wherever the mode goes.
- A maker that keeps a title's modes side by side as ``<name>.mode`` files (Jersey Jack, Spooky,
  Pinball Brothers): ``<title folder>/<name>.notes.md``, copied by Duplicate and removed by Delete.

The file is plain UTF-8 text with ``\\n`` line ends, named ``.md`` so it reads well in any editor.
Blank notes leave no file. A build's "has the mode changed?" checks skip it (:func:`is_notes_file`),
so writing notes never makes a mode build again.
"""

import os
import shutil

#: A folder-per-mode maker's notes file, in the mode's folder.
NOTES_NAME = "notes.md"
#: A side-by-side maker's notes file ends so: ``<name>.notes.md`` beside ``<name>.mode``.
SIDE_SUFFIX = ".notes.md"
#: Past this many characters the rest is not kept (a page of notes is a few thousand).
MAX_CHARS = 64 * 1024
#: The file being written, before it is put in place.
_SAVING = ".saving"


def notes_path(folder, mode_file=None):
    """The notes file of a mode: ``folder/notes.md`` for a mode with a folder of its own, or
    ``folder/<name>.notes.md`` for the mode file *mode_file* (``<name>.mode``) in a title folder."""
    if not mode_file:
        return os.path.join(folder, NOTES_NAME)
    stem = os.path.basename(mode_file)
    if stem.lower().endswith(".mode"):
        stem = stem[:-5]
    return os.path.join(folder, stem + SIDE_SUFFIX)


def is_notes_file(name):
    """True for a notes file (or one being written), by its file name: what a build never reads."""
    n = os.path.basename(str(name or "")).lower()
    if n.endswith(_SAVING):
        n = n[:-len(_SAVING)]
    return n == NOTES_NAME or n.endswith(SIDE_SUFFIX)


def clean(text):
    """*text* as it is kept: ``\\n`` line ends, at most :data:`MAX_CHARS` characters."""
    t = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    return t[:MAX_CHARS]


def read_notes(path):
    """The notes in *path*, or "" when there are none (or the file cannot be read)."""
    try:
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            return clean(f.read())
    except OSError:
        return ""


def write_notes(path, text):
    """*text* written as the notes in *path*, whole, then put in place; blank notes delete the
    file. Returns the text as kept. Raises OSError when it cannot be written."""
    t = clean(text)
    if not t.strip():
        if os.path.isfile(path):
            os.unlink(path)
        return ""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + _SAVING
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(t)
    os.replace(tmp, path)
    return t


def copy_notes(src, dst):
    """The notes in *src* copied to *dst*, when there are any (Duplicate of a side-by-side mode)."""
    if os.path.isfile(src):
        shutil.copyfile(src, dst)


def remove_notes(path):
    """The notes in *path* deleted, when there are any (Delete of a side-by-side mode)."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass


def save(path, text):
    """The Notes page's save: *text* written to *path*. ``{"ok", "error", "notes"}``, *notes* the
    text as kept."""
    try:
        return {"ok": True, "error": "", "notes": write_notes(path, text)}
    except OSError as e:
        return {"ok": False, "error": "The notes could not be saved: %s" % e, "notes": read_notes(path)}
