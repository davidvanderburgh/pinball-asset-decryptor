"""The game ROM in a Williams project: its pictures and its words (PAD-2782).

Extract keeps the game's zip unpacked in ``<game>/roms``, as it was: the Images and Text tabs read the game ROM there,
and Write makes its new one from the zip, never from this copy.
"""

import os

from ...core.longpath import ext as _lp
from . import wpc_art, wpc_images, wpc_words
from .games import GAME_DB

PICTURES_DIR = "pictures"
_SIZES = (0x40000, 0x80000, 0x100000)


def _game_rom(key, folder):
    """The name of the game ROM of *key* in *folder* (``<key>/roms``), or None.  Of two versions, the one that was
    extracted last."""
    known = {n.lower() for n in GAME_DB[key]["game_roms"]}
    found = []
    for top, _dirs, names in os.walk(_lp(folder)):
        for n in names:
            path = os.path.join(top, n)
            st = os.stat(path)
            if st.st_size not in _SIZES:
                continue
            rel = os.path.relpath(path, _lp(folder)).replace(os.sep, "/")
            found.append((n.lower() in known, st.st_mtime_ns, rel, path))
    for right, _when, rel, path in sorted(found, reverse=True):
        if not right:
            with open(path, "rb") as f:
                right = wpc_words.is_wpc_rom(f.read())
        if right:
            return rel
    return None


def roms(project):
    """``[(game key, path of its game ROM in the project, "/"-separated)]``, one per game extracted into it."""
    out = []
    for key in GAME_DB:
        folder = os.path.join(project, key, "roms")
        name = _game_rom(key, folder) if os.path.isdir(_lp(folder)) else None
        if name:
            out.append((key, "%s/roms/%s" % (key, name)))
    return out


def homes(project):
    """The games' pictures, as :mod:`.wpc_images` takes them."""
    return [(key + "/" + PICTURES_DIR, os.path.join(project, *rel.split("/"))) for key, rel in roms(project)
            if os.path.isdir(_lp(os.path.join(project, key, PICTURES_DIR)))]


def picture_dirs(project):
    """The folders of pictures alone: a pack of changes (Compare) has no game ROM beside them."""
    return [d for d in (os.path.join(project, key, PICTURES_DIR) for key in GAME_DB) if os.path.isdir(_lp(d))]


# -- words ------------------------------------------------------------------

def _rows(raw):
    """:func:`.wpc_words.spans` without the runs of letters that happen to be in a picture."""
    try:
        used = wpc_art.read_art(raw).used
    except wpc_art.ArtError:
        used = []
    return [(at, text) for at, text in wpc_words.spans(raw)
            if not any(a < at + len(text) and at < b for a, b in used)]


def extract_text(project, log):
    """The lines of every game of the project to ``text/strings.tsv``, keeping what is already typed.  Their number;
    never raises."""
    from ...core import text_manifest
    rows = []
    try:
        kept = {(r["path"].split("/")[0], r["original"]): r["replacement"]
                for r in text_manifest.load(project) if r["replacement"]}
    except (OSError, ValueError):
        kept = {}
    try:
        for key, rel in roms(project):
            with open(_lp(os.path.join(project, *rel.split("/"))), "rb") as f:
                raw = f.read()
            for r in wpc_words.scan(raw, _rows(raw)):
                rows.append(dict(r, path=rel, replacement=kept.get((key, r["original"]), "")))
        if rows:
            text_manifest.save(project, rows)
    except Exception as e:                                  # noqa: BLE001 - the pictures and sounds are still good
        log("Couldn't read the game's text (%s)." % e, "warning")
        return 0
    if rows:
        log("  %d lines of text you can change -> text/strings.tsv" % len(rows), "success")
    return len(rows)


def _typed(project, key):
    """``{original: new}`` typed on the Text tab for the game *key*."""
    from ...core import text_manifest
    try:
        edits = text_manifest.changed(project)
    except (OSError, ValueError):
        return {}
    return {a: b for rel, lines in edits.items() if rel.split("/")[0] == key for a, b in dict(lines).items()}


# -- write ------------------------------------------------------------------

def new_rom(project, key, raw, log):
    """``(the game ROM *raw* with the project's changes, pictures written, lines written, left out)``."""
    files = wpc_images.changed(project, key + "/" + PICTURES_DIR)
    want = _typed(project, key)
    out, pictures, left_out = wpc_images.put(raw, files, log)
    out, lines = bytearray(out), set()
    if want:
        lines, refused = wpc_words.put(out, want, _rows(raw))
        log("Changed lines of text: %d" % len(lines), "info")
        for text, why in refused:
            log("  ! \"%s\" %s. The game keeps its own line." % (want[text], why), "warning")
        for text in sorted(set(want) - lines - {t for t, _w in refused}):
            log("  ! \"%s\" is not in this game file, so its new text is left out." % text, "warning")
        left_out += len(want) - len(lines)
    if bytes(out) == raw:
        return raw, 0, 0, left_out
    if not wpc_words.is_wpc_rom(raw):
        log("This game ROM's checksum did not match before the change either, so it is left as it was.", "warning")
    elif not wpc_words.balance(out):
        raise ValueError("The game ROM's checksum can't be made right again")
    return bytes(out), pictures, len(lines), left_out
