"""File-format detection + ZIP helpers for American Pinball game files."""

import os
import zipfile

from ...core.checksums import CHECKSUMS_FILE
from ...core.extract_feed import NO_FEED
from ...core.project_carrier import is_ours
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


def project_files(source_dir):
    """``[(path, name in the package)]`` of what a Write of the project folder *source_dir* packs: all of it but the
    baseline and what the app keeps there (``core.checksums.pad_entries_at_root``)."""
    from ...core.checksums import pad_entries_at_root
    skip = pad_entries_at_root(source_dir)
    files = []
    for root, dirs, names in os.walk(source_dir):
        if os.path.normcase(os.path.abspath(root)) == \
                os.path.normcase(os.path.abspath(source_dir)):
            dirs[:] = [d for d in dirs if d not in skip]
            names = [n for n in names if n not in skip]
        for name in names:
            if name == CHECKSUMS_FILE:
                continue
            full = os.path.join(root, name)
            files.append((full, os.path.relpath(full, source_dir).replace("\\", "/")))
    return files


def create_zip(source_dir, out_path, progress_cb=None, replace=None, extras=None):
    """Create a deflate ZIP from *source_dir*, preserving relative paths.

    Skips the ``.checksums.md5`` baseline so it doesn't end up inside the
    rebuilt package, and everything else the app keeps in the project folder
    (``core.checksums.pad_entries_at_root``: the build output, the log, the
    ``.orig/`` stock snapshots and the caches; PAD-2124).  *replace*
    (``{relative path: bytes}``, PAD-2140) puts those bytes in the package in
    place of the folder's own file, so the default settings ride in without
    the project folder being changed.
    PAD-2157: *extras* (``[(arcname, bytes, mode)]``, remote access's files,
    core/ssh_ap.py) are added, each in the place of the tree's file of that
    name (and of a *replace* of it).
    """
    extra = {name: (data, mode) for name, data, mode in (extras or ())}
    replace = {k.replace("\\", "/"): v for k, v in (replace or {}).items()
               if k.replace("\\", "/") not in extra}
    files = [(full, rel) for full, rel in project_files(source_dir) if rel not in extra]
    files += [(None, rel) for rel in extra]
    files.sort(key=lambda x: x[1])

    total = len(files)
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, (full, rel) in enumerate(files):
            if full is None:
                data, mode = extra[rel]
                info = zipfile.ZipInfo(rel, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = ((0o100000 | mode) & 0xFFFF) << 16
                zf.writestr(info, data)
            elif rel in replace:
                info = zipfile.ZipInfo.from_file(full, rel)
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, replace[rel])
            else:
                zf.write(full, rel)
            if progress_cb and (i % 50 == 0 or i == total - 1):
                progress_cb(i + 1, total, rel)
