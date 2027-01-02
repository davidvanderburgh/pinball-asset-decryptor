"""File-format detection + ZIP helpers for American Pinball game files."""

import os
import time
import zipfile

from ...core.checksums import CHECKSUMS_FILE
from ...core.extract_feed import NO_FEED
from ...core.project_carrier import is_ours
from ...core.zip_patch import ZipPlan, with_twins
from .crypto import looks_like_ap_pkg
from .games import GAME_DB, PKG_FILENAME_PATTERNS


class GameFile:
    """Detected game file metadata."""

    def __init__(self, path, game_key, game_name, format_type, ext, notes=""):
        self.path = path
        self.game_key = game_key
        self.game_name = game_name
        self.format_type = format_type
        self.ext = ext
        self.notes = notes


def detect_game(path):
    """Detect an American Pinball game file.

    Returns a :class:`GameFile` or ``None``.  Only ``.pkg`` game-code updates
    are recognised; the Clonezilla ``.iso`` images use a partclone ext4 layout
    that isn't wired up yet.
    """
    _, ext = os.path.splitext(path)
    if ext.lower() != ".pkg":
        return None
    return _detect_pkg(path, os.path.basename(path))


def _detect_pkg(path, basename):
    basename_lower = basename.lower()

    # 1. Filename hints encode the title directly (e.g. houdini-gamecode...).
    for pattern, game_key in PKG_FILENAME_PATTERNS:
        if pattern in basename_lower:
            display = GAME_DB[game_key]["display"]
            return GameFile(path, game_key, display, "aes_pkg", ".pkg")

    # 2. Unknown name — confirm it's ours with a key-validated probe so we
    #    don't false-claim another maker's AES .pkg.
    if looks_like_ap_pkg(path):
        return GameFile(path, None, "American Pinball (.pkg)", "aes_pkg",
                        ".pkg", notes="detected via universal key")

    return None


# ---------------------------------------------------------------------------
# ZIP helpers (extract / create)
# ---------------------------------------------------------------------------

def extract_zip(zip_path, output_dir, progress_cb=None, feed=NO_FEED):
    """Extract a ZIP archive into *output_dir*; return the member list.

    ``ZipFile.extract`` sanitises member paths (strips leading slashes and
    rejects ``..`` traversal), so this is safe against malicious archives.

    *feed* (:class:`core.extract_feed.ExtractFeed`) hears what is in the
    archive before any of it is unpacked, and may ask for a file sooner.
    """
    extracted = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [m for m in zf.namelist() if not is_ours(m)]    # PAD-2482: the project PAD put in it
        total = len(members)
        feed.plan((m.filename, m.file_size) for m in zf.infolist() if not is_ours(m.filename))
        for i, member in enumerate(feed.in_order(members, rel=str)):
            zf.extract(member, output_dir)
            if not member.endswith("/"):
                feed.landed(member, final=True)
            extracted.append(member)
            if progress_cb and (i % 50 == 0 or i == total - 1):
                progress_cb(i + 1, total, member)
    return extracted


def _tree_files(source_dir):
    """``{relative path: full path}`` of what goes in the package from *source_dir*: all but the ``.checksums.md5``
    baseline and everything else the app keeps in the project folder (``core.checksums.pad_entries_at_root``: the
    build output, the log, the ``.orig/`` stock snapshots and the caches; PAD-2124)."""
    from ...core.checksums import pad_entries_at_root
    skip = pad_entries_at_root(source_dir)
    files = {}
    for root, dirs, names in os.walk(source_dir):
        if os.path.normcase(os.path.abspath(root)) == \
                os.path.normcase(os.path.abspath(source_dir)):
            dirs[:] = [d for d in dirs if d not in skip]
            names = [n for n in names if n not in skip]
        for name in names:
            if name == CHECKSUMS_FILE:
                continue
            full = os.path.join(root, name)
            files[os.path.relpath(full, source_dir).replace("\\", "/")] = full
    return dict(sorted(files.items()))


def plan_tree(source_dir, src=None, same=(), replace=None, extras=None):
    """The package *source_dir* makes, as a :class:`core.zip_patch.ZipPlan` ready to be written (PAD-2768).

    *src* is the original package's open zip and *same* the names in it whose file in the folder is still that one
    (``core.zip_patch.unchanged``): those are copied over compressed as they are.  A file gone from the folder is left
    out; the maker's folder entries stay; a project PAD put in *src* does not go along.  *replace* (``{relative
    path: bytes}``, PAD-2140) puts those bytes in the package in place of the folder's own file, so the default
    settings ride in without the project folder being changed.  *extras* (``[(arcname, bytes, mode)]``, remote
    access's files, PAD-2157, core/ssh_ap.py) are added, each in the place of the tree's file of that name (and of a
    *replace* of it)."""
    extra = {name: (data, mode) for name, data, mode in (extras or ())}
    replace = {k.replace("\\", "/"): v for k, v in (replace or {}).items()}
    plan = ZipPlan(src)
    files, same, replace = with_twins(plan.namelist(), _tree_files(source_dir), same, replace)
    for name in plan.namelist():
        if is_ours(name) or not (name.endswith("/") or name in files or name in extra):
            plan.drop(name)
    for rel, full in files.items():
        if rel in extra:
            continue
        if rel in replace:
            plan.put(rel, replace[rel], date=time.localtime(os.path.getmtime(full))[:6])
        elif rel not in same or rel not in plan:
            plan.put_file(rel, full)
    for rel, (data, mode) in extra.items():
        plan.put(rel, data, mode, date=(2026, 1, 1, 0, 0, 0))
    return plan


def create_zip(source_dir, out_path, progress_cb=None, replace=None, extras=None):
    """The zip of *source_dir* alone, every file compressed (:func:`plan_tree` with no original)."""
    with open(out_path, "wb") as out:
        plan_tree(source_dir, replace=replace, extras=extras).write(out, progress_cb)
