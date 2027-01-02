"""File-format detection + archive helpers for Spooky game files."""

import io
import os
import time
import struct
import tarfile
import zipfile

from ...core.checksums import NON_ASSET_DIRS
from ...core import fast_deflate
from ...core.extract_feed import NO_FEED
from ...core.fat_fs import FatError, is_system_file
from ...core.longpath import ext as _lp
from ...core.project_carrier import is_ours, stash_path
from ...core.zip_patch import PartialFile, ZipPlan, case_twins, with_twins
from .games import (CARD_PROGRAMS, GAME_DB, KNOWN_GAMES, PKG_FILENAME_PATTERNS,
                    ZIP_GAME_PATTERNS)

# Folders the app writes into a project that were never in the game archive:
# the engine derivatives Extract generates (Unity/Godot/P3 loose assets) and
# the raw Godot PCK dump they are converted from, plus the project-level
# scratch every plugin shares (``core.checksums.NON_ASSET_DIRS`` — the build
# output, the hydrate parking lot, the mod-pack import copies, the session
# log).  A repack has to leave all of it out: the derivatives are our copies
# of bytes that already live inside a container in the same tree (gigabytes
# of them on a Unity title), and "build" is where Write puts its own output,
# so packing it would fold the previous update file into the next one.
# ``GENERATED_DIRS`` is also what the Replace-Video scan skips, for the
# matching reason — nothing writes those files back.
GENERATED_DIRS = frozenset(NON_ASSET_DIRS) | {"_extracted_assets",
                                              "_pck_contents",
                                              # PAD-2125: the Godot editor
                                              # project; Write builds it
                                              # into main.x86_64
                                              "godot_project"}


def generated_at_root(source_dir):
    """Names at the root of *source_dir* that the app put there, not the game.

    :data:`GENERATED_DIRS` always, plus the project sidecars — which are all
    dot-entries (``.checksums.md5``, ``.spooky_meta``, ``.hashcache.json``,
    ``.staged_changes.json``, ``.extract_source.json``, ``.modpack.json``,
    ``.pinproj``, ``.orig/``, ``.modpack_card/``) and none of which the
    Extract baseline knows about, since they are written outside it.  So a
    root dot-entry the baseline doesn't list is ours.

    The baseline check is what keeps that from being a guess: no Spooky game
    archive ships a root dotfile today, but a blanket "dots at the root are
    ours" would silently drop one from the update the day a game does, and
    that failure surfaces on the machine rather than here.
    """
    from ...core.checksums import pad_entries_at_root
    return pad_entries_at_root(source_dir, GENERATED_DIRS)


class GameFile:
    """Detected game file metadata."""

    #: PAD-2439: the file is a copy of the game's whole SD card.  Its format is
    #: the game's update ZIP all the same, as that is what Write builds from it.
    card_image = False

    def __init__(self, path, game_key, game_name, format_type, ext):
        self.path = path
        self.game_key = game_key
        self.game_name = game_name
        self.format_type = format_type
        self.ext = ext


def detect_game(path):
    """Detect game type from file extension, filename, and magic bytes.

    Returns ``GameFile`` or ``None`` if unrecognized.
    """
    _, ext = os.path.splitext(path)
    ext = ext.lower()
    basename = os.path.basename(path)

    # 1. Unique extensions (.ed, .scooby, .beetlejuice, .looney)
    if ext in KNOWN_GAMES:
        game_key, fmt = KNOWN_GAMES[ext]
        display = GAME_DB[game_key]["display"]
        return GameFile(path, game_key, display, fmt, ext)

    # 2. .pkg files — filename + magic byte detection
    if ext == ".pkg":
        return _detect_pkg(path, basename)

    # 3. .zip files — could be game update (P3) or Clonezilla image
    if ext == ".zip":
        return _detect_zip(path, basename)

    # 4. .iso files — always Clonezilla
    if ext == ".iso":
        return GameFile(path, None, "Restore Image", "clonezilla", ext)

    # 5. .img files — a copy of a pinHeck game's SD card (PAD-2439)
    if ext == ".img":
        return _detect_card(path)

    return None


def _open_card(path):
    from ...core.partition_image import PartitionImage
    return PartitionImage(path, fat=True)


def _card_game(reader, folder=1, deeper=True):
    """The game key of the pinHeck card whose files are in *folder* or, as on
    a card The Jetsons' update was copied to whole, one folder down."""
    files, folders = [], {}
    for name, ino, kind in reader._iter_dir(reader.read_inode(folder)):
        if is_system_file(name):
            continue
        if kind == 2:
            folders[name.upper()] = ino
        else:
            files.append(name.upper())
    programs = [n for n in files if n.endswith(".PRG")]
    for prefix, key in CARD_PROGRAMS:
        if any(n.startswith(prefix) for n in programs):
            return key
    if not programs and "DMD" in folders:
        # America's Most Haunted keeps its program inside the board, so the
        # card is known by the display program beside its pictures
        dmd = reader.read_inode(folders["DMD"])
        if any(n.upper().startswith("PROP_") and n.upper().endswith(".BIN")
               for n, _i, _k in reader._iter_dir(dmd)):
            return "americas_most_haunted"
    if deeper:
        for ino in folders.values():
            key = _card_game(reader, ino, deeper=False)
            if key:
                return key
    return None


def _game_partition(image):
    """``(partition index, game key)`` of the game on an open card image, or
    ``None``."""
    for p in image.partitions():
        if p.kind == "fat" and p.browsable:
            try:
                key = _card_game(image.reader(p.index))
            except (FatError, OSError):
                continue
            if key:
                return p.index, key
    return None


def _detect_card(path):
    try:
        with _open_card(path) as image:
            found = _game_partition(image)
    except Exception:                                # noqa: BLE001
        return None
    if found is None:
        return None
    key = found[1]
    game = GameFile(path, key, GAME_DB[key]["display"], "plain_zip", ".zip")
    game.card_image = True
    return game


def _detect_pkg(path, basename):
    basename_lower = basename.lower()

    # Filename patterns first (they encode the right key for decryption)
    for pattern, game_key, fmt in PKG_FILENAME_PATTERNS:
        if pattern.lower() in basename_lower:
            display = GAME_DB[game_key]["display"]
            return GameFile(path, game_key, display, fmt, ".pkg")

    # Fall back to magic bytes
    try:
        with open(path, "rb") as f:
            magic = f.read(16)
    except OSError:
        return None

    fmt = detect_pkg_format_from_magic(magic)
    if fmt == "tar_gz":
        return GameFile(path, None, "Unknown Game (.pkg tar.gz)", "tar_gz",
                        ".pkg")
    if fmt == "gpg_symmetric":
        return GameFile(path, None, "Unknown Game (.pkg GPG encrypted)",
                        "gpg_symmetric", ".pkg")
    if fmt == "aes_pkg":
        return GameFile(path, None, "Unknown Game (.pkg AES encrypted)",
                        "aes_pkg", ".pkg")

    return None


def detect_pkg_format_from_magic(magic_bytes):
    """Determine .pkg format from the first 16 bytes."""
    if len(magic_bytes) < 2:
        return None

    # gzip magic
    if magic_bytes[:2] == b"\x1f\x8b":
        return "tar_gz"

    # GPG symmetric: tag 3 (Symmetric-Key Encrypted Session Key)
    if magic_bytes[0] in (0x8c, 0x8d, 0xc3):
        return "gpg_symmetric"

    # AES-CBC .pkg: [8-byte LE uint64 orig_size][16-byte IV]
    if len(magic_bytes) >= 8:
        upper = struct.unpack("<I", magic_bytes[4:8])[0]
        if upper == 0:
            return "aes_pkg"

    return None


def _detect_zip(path, basename):
    basename_lower = basename.lower()

    # Known P3 game update ZIPs
    for pattern, game_key, fmt in ZIP_GAME_PATTERNS:
        if pattern.lower() in basename_lower:
            display = GAME_DB[game_key]["display"]
            return GameFile(path, game_key, display, fmt, ".zip")

    if _is_clonezilla_zip(path):
        return GameFile(path, None, "Restore Image", "clonezilla", ".zip")

    key = card_update_game(path)            # a pinHeck update under another name (PAD-2504)
    if key:
        return GameFile(path, key, GAME_DB[key]["display"], "plain_zip", ".zip")
    return GameFile(path, None, "Unknown Game (ZIP)", "plain_zip", ".zip")


_CARD_UPDATES = {}


def card_update_game(path):
    """The game key of the pinHeck update ZIP *path*, by what is in it, when it holds everything the game's SD card
    does; else ``None``.  Remembered per file: the Write tab asks on every change."""
    try:
        st = os.stat(path)
        stamp = (os.path.abspath(path), st.st_mtime_ns, st.st_size)
        if stamp not in _CARD_UPDATES:
            _CARD_UPDATES.clear()
            _CARD_UPDATES[stamp] = _card_update_game(path)
        return _CARD_UPDATES[stamp]
    except (OSError, ValueError, zipfile.BadZipFile, NotImplementedError):
        return None


def _card_update_game(path):
    from ...core import fat32_card
    with zipfile.ZipFile(path) as zf:
        names = [e[0].upper() for e in fat32_card.clean_entries(
            [(i.filename,) for i in zf.infolist() if not i.is_dir()])]
    # a card needs both: an update with only some of the files would leave a card the game can't run from
    if not (any(n.startswith("DMD/") for n in names) and any(n.startswith("SFX/") for n in names)):
        return None
    programs = [n for n in names if "/" not in n and n.endswith(".PRG")]
    for prefix, key in CARD_PROGRAMS:
        if any(n.startswith(prefix) for n in programs):
            return key
    if not programs and any(n.startswith("DMD/PROP_") and n.endswith(".BIN") for n in names):
        return "americas_most_haunted"
    return None


def _is_clonezilla_zip(path):
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                if "partimag" in name or "ptcl-img" in name:
                    return True
    except (zipfile.BadZipFile, OSError):
        pass
    return False


# ---------------------------------------------------------------------------
# Archive helpers (extract / create)
# ---------------------------------------------------------------------------

def extract_zip(zip_path, output_dir, progress_cb=None, only=None,
                feed=NO_FEED):
    """Extract a ZIP archive to *output_dir* (*zip_path* a path or an open
    file).  *only(name)* picks the members to extract (PAD-2127: just the
    clips, for the Video tab's quality report and source search).  *feed*
    lists the files before they are unpacked, and may ask for one sooner."""
    with zipfile.ZipFile(zip_path, "r") as zf:
        members = [m for m in zf.namelist() if not is_ours(m) and (only is None or only(m))]
        total = len(members)
        extracted = []
        feed.plan((m, zf.getinfo(m).file_size) for m in members)
        for i, member in enumerate(feed.in_order(members, rel=str)):
            zf.extract(member, output_dir)
            if not member.endswith("/"):
                feed.landed(member, final=True)
            extracted.append(member)
            if progress_cb:
                progress_cb(i + 1, total, member)
    return extracted


def extract_card(path, output_dir, progress_cb=None, only=None, feed=NO_FEED,
                 cancelled=None):
    """Copy a pinHeck game's files off an image of its SD card (PAD-2439), as
    :func:`extract_zip` does its update ZIP.  What Windows and macOS leave on
    a card stays out.  *cancelled()* stops it between pieces of a file."""
    from ...core.partition_image import host_name

    class Stop(Exception):
        pass

    def step(*_a):
        if cancelled is not None and cancelled():
            raise Stop

    with _open_card(path) as image:
        found = _game_partition(image)
        if found is None:
            raise FatError("No game was found on this card image.")
        reader = image.reader(found[0])
        nodes, project = {}, None
        for rel, _ino, node in reader.iter_regular_files(max_depth=64, min_size=0):
            if is_system_file(rel):
                continue
            rel = "/".join(host_name(p) for p in rel.strip("/").split("/"))
            if is_ours(rel):
                project = node                          # PAD-2482: what an update from PAD left on the card
            elif only is None or only(rel):
                nodes[rel] = node
        names = sorted(nodes)
        feed.plan((n, nodes[n]["size"]) for n in names)
        extracted = []
        try:
            for i, rel in enumerate(feed.in_order(names, rel=str)):
                step()
                out = os.path.join(output_dir, *rel.split("/"))
                os.makedirs(_lp(os.path.dirname(out)), exist_ok=True)
                reader.extract_file(nodes[rel], _lp(out), progress=step)
                feed.landed(rel, final=True)
                extracted.append(rel)
                if progress_cb:
                    progress_cb(i + 1, len(names), rel)
            if project is not None and only is None:
                os.makedirs(_lp(os.path.dirname(stash_path(output_dir))), exist_ok=True)
                reader.extract_file(project, _lp(stash_path(output_dir)), progress=step)
        except Stop:
            pass
    return extracted


def extract_tar_gz(tar_path, output_dir, progress_cb=None, only=None,
                   feed=NO_FEED):
    """Extract a tar.gz (or plain tar) archive with path-traversal protection.
    *only(name)* picks the members, and *feed* lists them, as
    :func:`extract_zip`."""
    abs_output = os.path.abspath(output_dir)
    with tarfile.open(tar_path, "r:*") as tf:
        members = [m for m in tf.getmembers()
                   if only is None or (m.isfile() and only(m.name))]
        total = len(members)
        extracted = []
        feed.plan((m.name, m.size) for m in members if m.isfile())
        for i, member in enumerate(members):
            member_path = os.path.normpath(
                os.path.join(abs_output, member.name))
            if not member_path.startswith(abs_output):
                continue  # skip suspicious paths
            tf.extract(member, output_dir)
            if member.isfile():
                feed.landed(member.name, final=True)
            extracted.append(member.name)
            if progress_cb:
                progress_cb(i + 1, total, member.name)
    return extracted


def plan_tree(source_dir, src=None, same=(), pad_modes=None, replace=None, extras=None):
    """The ZIP *source_dir* makes, as a :class:`core.zip_patch.ZipPlan` ready to be written (PAD-2811).

    *src* is the original update's open zip and *same* the names in it whose file in the folder is still that one
    (``core.zip_patch.unchanged``): those are copied over compressed as they are, and the maker's folder entries
    stay.  A file gone from the folder is left out.

    *pad_modes* as :func:`create_tar_gz` (PAD-1420: Rick and Morty's game code is a ZIP; its ``pad/`` goes in the
    game's folder, and the rewrite adds the runtime's line to its config.yaml).  A pinHeck card (PAD-1422, PAD-1423)
    has no ``pad/`` folder: its ``rewrite(rel, data)`` turns the card's PRG into the modes PRG (``rewrite.names``:
    the file names it takes, matched whatever their case), and its *pad_modes* files (PAD-2134: the person's sounds)
    go beside the PRG, in place of any there already.
    *replace*: ``{relative path: bytes}`` written in place of those files (PAD-2140: the Default Settings tab's
    templates).  *extras*: ``[(name, bytes or path, mode)]``, each in place of the tree's file of that name."""
    plan = ZipPlan(src)
    all_files, _all_dirs = _scan_for_modes(source_dir, pad_modes)
    folder = pad_modes[2] if pad_modes else None
    extras = list(extras or ())
    if pad_modes and not folder:
        extras += _pinheck_card_files(all_files, pad_modes)
    replace = _less_extras(replace, extras)
    files, same, replace = with_twins(plan.namelist(), {rel.replace("\\", "/"): full for full, rel in all_files},
                                      same, replace)
    for arc, _src, _mode in extras:
        files.pop(arc, None)
    for name in plan.namelist():
        if is_ours(name) or (name not in files and not name.endswith("/")) or (folder and name.startswith(folder + "/")):
            plan.drop(name)
    now = time.localtime()[:6]
    if folder:
        plan.put_folder(folder)
        plan.put_folder(folder + "/modes")
        extras = ([(folder + "/" + rel, data, mode) for rel, data, mode in pad_modes[0]]
                  + list(pad_modes[3] if len(pad_modes) > 3 else ()) + extras)
    for arc, data, mode in extras:
        if isinstance(data, (bytes, bytearray)):
            plan.put(arc, data, mode, now)
        else:
            plan.put_file(arc, data, mode, now)
    names = {n.upper() for n in getattr(pad_modes[1], "names", ())} if pad_modes else set()
    for arc, full in files.items():
        data = replace.get(arc)
        if data is None and arc.rsplit("/", 1)[-1].upper() in names:
            with open(full, "rb") as fh:
                old = fh.read()
            data = bytes(pad_modes[1](arc, old))
            if data == old:
                data = None
        st = os.stat(full)
        mode = None if arc in plan else st.st_mode & 0o777      # the maker's, or this computer's for a new one
        if data is not None:
            plan.put(arc, data, mode, time.localtime(st.st_mtime)[:6])
        elif arc not in same or arc not in plan:
            plan.put_file(arc, full, mode)
    return plan


def create_zip(source_dir, out_path, progress_cb=None, pad_modes=None, replace=None, extras=None):
    """The ZIP of *source_dir* alone, every file compressed (:func:`plan_tree` with no original)."""
    with PartialFile(out_path) as out:
        plan_tree(source_dir, pad_modes=pad_modes, replace=replace, extras=extras).write(out, progress_cb)


def lay_changes(lay, source_dir, changed, removed, pad_modes=None, replace=None, swaps=None, zipped=False, original=()):
    """PAD-2770: what :func:`create_zip` (*zipped*) or :func:`create_tar` would pack that the original game has not,
    into *lay* (core/lay_over.py).  *changed*, *removed*: the project's files against its baseline.  *original*: the
    names in the original update, for a file it has under two names that differ only in case (PAD-2811)."""
    all_files, _dirs = _scan_for_modes(source_dir, pad_modes)
    at = {rel.replace("\\", "/"): full for full, rel in all_files}
    twins = case_twins(original, at)
    all_files = all_files + [(at[old], new) for new, old in twins.items()]
    changed = set(changed) | {new for new, old in twins.items() if old in changed}
    gone = {r.casefold() for r in removed}
    removed = list(removed) + [n for n in original if n not in removed and n.casefold() in gone]
    all_files, replace = _swap(all_files, swaps), _less_extras(replace, None)
    changed = set(changed) | set(swaps or ())
    names = set(getattr(pad_modes[1], "names", ())) if pad_modes else set()
    if zipped:
        names = {n.upper() for n in names}
    have = set()
    for full, rel in all_files:
        arc, base = rel.replace("\\", "/"), os.path.basename(rel)
        have.add(arc)
        if arc in replace:
            lay.put(arc, replace[arc])
            continue
        if (base.upper() if zipped else base) in names:
            with open(full, "rb") as fh:
                data = fh.read()
            new = pad_modes[1](arc, data)
            if new != data:
                lay.put(arc, new)
                continue
        if arc in changed:
            lay.put(arc, full)
    for arc in removed:
        if arc not in have and arc != "text/strings.tsv":       # the Text tab's own list, never in a game
            lay.remove(arc)
    if not zipped:
        for arc in sorted(set(replace) - have):
            lay.put(arc, replace[arc], 0o644)
    if not pad_modes:
        return
    if not pad_modes[2]:                                    # a pinHeck card
        for arc, src, fmode in _pinheck_card_files(all_files, pad_modes):
            lay.put(arc, src, fmode)
        return
    lay.remove(pad_modes[2])
    lay.folder_entry(pad_modes[2] + "/modes")
    for rel, src, fmode in pad_modes[0]:
        lay.put(pad_modes[2] + "/" + rel, src, fmode)
    for rel, src, fmode in pad_modes[3] if len(pad_modes) > 3 else ():
        lay.put(rel, src, fmode)


def _pinheck_card_files(all_files, pad_modes):
    """[(arc, file, mode)]: a pinHeck card's new sound files (PAD-2134), in the folder its PRG is in."""
    names = {n.upper() for n in getattr(pad_modes[1], "names", ())}
    prg = next((rel.replace("\\", "/") for _full, rel in all_files if os.path.basename(rel).upper() in names), "")
    base = prg.rsplit("/", 1)[0] + "/" if "/" in prg else ""
    return [(base + f[0], f[1], f[2] if len(f) > 2 else 0o644) for f in pad_modes[0]]


def create_tar_gz(source_dir, out_path, progress_cb=None, pad_modes=None,
                  replace=None, swaps=None, extras=None):
    """Create a tar.gz archive from *source_dir*, all of it packed again.

    parity: a tar.gz is one compressed stream over the whole game, so there are no separately packed files a Write
    could copy from the original the way it does for the zips (:func:`plan_tree`); it is packed on every core instead
    (PAD-2767).

    *pad_modes* (PAD-1417): ``(files, rewrite,
    folder[, top])`` - the custom modes' ``pad/`` files (``[(rel, bytes or path, mode)]``) added
    under *folder* (beside main.x86_64: ``pad`` or ``uptest/pad``), any ``pad/`` the source has
    left out, and ``rewrite(rel, data) -> data`` run on every file (the launch lines, a Mono
    config); ``top`` (PAD-1419) files added at the archive's top in place of the source's own
    (Looney Tunes' override.cfg).  *replace* (PAD-2140): ``{relative path: bytes}`` written in
    place of those files (the Default Settings tab's high-score file).  *swaps* (PAD-2125)
    ``{rel: file}``: files packed in place of the source's own (main.x86_64 rebuilt from the
    Godot project).  *extras* (PAD-2157, the remote access core/ssh_spooky.py adds):
    ``[(arcname, bytes or a file's path, mode)]``, each in place of the source's file of that
    name (and of a *replace* of it)."""
    all_files, all_dirs = _scan_for_modes(source_dir, pad_modes)
    all_files = _without_extras(_swap(all_files, swaps), extras)
    total = len(all_files) + len(all_dirs)
    with fast_deflate.GzipWriter(out_path) as gz:          # on every core (PAD-2767)
        _create_tar_impl(gz, all_files, all_dirs, total, progress_cb, pad_modes,
                         _less_extras(replace, extras), extras)


def create_tar(source_dir, out_path, progress_cb=None, pad_modes=None, replace=None,
               swaps=None, extras=None):
    """Create a plain (uncompressed) tar archive from *source_dir*; *pad_modes*, *replace*,
    *swaps* and *extras* as :func:`create_tar_gz` (Looney Tunes' update is a plain tar, PAD-1419)."""
    all_files, all_dirs = _scan_for_modes(source_dir, pad_modes)
    all_files = _without_extras(_swap(all_files, swaps), extras)
    total = len(all_files) + len(all_dirs)
    with open(out_path, "wb") as out:
        _create_tar_impl(out, all_files, all_dirs, total, progress_cb, pad_modes,
                         _less_extras(replace, extras), extras)


def _swap(all_files, swaps):
    """*all_files* with each ``(full, rel)`` whose rel *swaps* names read from its file."""
    if not swaps:
        return all_files
    return [(swaps.get(rel.replace("\\", "/"), full), rel) for full, rel in all_files]


def _scan_for_modes(source_dir, pad_modes):
    """:func:`_scan_for_tar` without what the custom modes replace: the source's ``pad/`` folder
    and, at its top, the files the modes put there."""
    all_files, all_dirs = _scan_for_tar(source_dir)
    if pad_modes and pad_modes[2]:                 # a pinHeck card has no pad/ (PAD-1422)
        folder = pad_modes[2]
        tops = {t[0] for t in (pad_modes[3] if len(pad_modes) > 3 else ())}
        def inside(rel):                            # folder may be nested (uptest/pad, PAD-1418)
            rel = rel.replace("\\", "/")         # (a pinHeck card has none: no folder to leave out)
            return bool(folder) and (rel == folder or rel.startswith(folder + "/"))
        all_files = [x for x in all_files if not inside(x[1]) and x[1].replace("\\", "/") not in tops]
        all_dirs = [x for x in all_dirs if not inside(x[1])]
    return all_files, all_dirs


def _scan_for_tar(source_dir):
    """``(files, dirs)`` to pack, each a list of ``(abs_path, arcname)``.

    What the app generated (:func:`generated_at_root`) is dropped — but only
    where the app puts it, at the root of the project, so a game that happens
    to ship a folder of the same name deeper in its tree still packs.
    """
    root_key = os.path.normcase(os.path.normpath(os.path.abspath(source_dir)))
    skips = generated_at_root(source_dir)
    all_files = []
    all_dirs = []
    for root, dirs, files in os.walk(source_dir):
        if os.path.normcase(os.path.normpath(os.path.abspath(root))) == root_key:
            dirs[:] = [d for d in dirs if d not in skips]
            files = [f for f in files if f not in skips]
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, source_dir)
            all_files.append((full, rel))
        for d in dirs:
            full = os.path.join(root, d)
            rel = os.path.relpath(full, source_dir)
            all_dirs.append((full, rel))
    return all_files, all_dirs


def _without_extras(all_files, extras):
    """The source's files to pack, less those *extras* take the place of."""
    if not extras:
        return all_files
    arcs = {arc for arc, _src, _mode in extras}
    return [x for x in all_files if x[1].replace("\\", "/") not in arcs]


def _add_extras(tf, extras):
    """PAD-2157: *extras* into the tar, their folders first."""
    now = int(time.time())
    folders = sorted({arc.rsplit("/", 1)[0] for arc, _s, _m in extras if "/" in arc})
    for d in folders:
        ti = tarfile.TarInfo(d)
        ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, now
        tf.addfile(ti)
    for arc, src, fmode in extras:
        if isinstance(src, bytes):
            ti = tarfile.TarInfo(arc)
            ti.size, ti.mode, ti.mtime = len(src), fmode, now
            tf.addfile(ti, io.BytesIO(src))
        else:
            ti = tf.gettarinfo(src, arcname=arc)
            ti.mode, ti.uid, ti.gid, ti.uname, ti.gname = fmode, 0, 0, "", ""
            with open(src, "rb") as fh:
                tf.addfile(ti, fh)


def _less_extras(replace, extras):
    """*replace* less the files *extras* take the place of (PAD-2157: an extra wins)."""
    replace = {k.replace("\\", "/"): v for k, v in (replace or {}).items()}
    if extras:
        arcs = {arc for arc, _src, _mode in extras}
        replace = {k: v for k, v in replace.items() if k not in arcs}
    return replace


def _create_tar_impl(out, all_files, all_dirs, total, progress_cb, pad_modes=None,
                     replace=None, extras=None):
    count = 0
    replace = replace or {}
    with tarfile.open(fileobj=out, mode="w:", copybufsize=1 << 20) as tf:
        if pad_modes:
            _add_pad_modes(tf, pad_modes)
        if extras:
            _add_extras(tf, extras)
        for full, rel in all_dirs:
            # recursive=False: the directory entry only.  tarfile.add()
            # recurses by default, so leaving it on wrote every file once per
            # ancestor folder AND again in the file loop below — a 5-deep
            # tree came out several times its real size, which for Halloween
            # is the difference between a 0.8 GB update file and a multi-GB
            # one the machine has to swallow off a USB stick.
            tf.add(full, arcname=rel, recursive=False)
            count += 1
            if progress_cb:
                progress_cb(count, total, rel + "/")
        added = set()
        for full, rel in all_files:
            new = replace.get(rel.replace("\\", "/"))
            if new is not None:
                added.add(rel.replace("\\", "/"))
                ti = tf.gettarinfo(full, arcname=rel)
                ti.size = len(new)
                tf.addfile(ti, io.BytesIO(new))
                count += 1
                if progress_cb:
                    progress_cb(count, total, rel)
                continue
            if pad_modes and os.path.basename(rel) in getattr(pad_modes[1], "names", ()):
                with open(full, "rb") as fh:
                    data = fh.read()
                new = pad_modes[1](rel.replace("\\", "/"), data)
                if new != data:
                    ti = tf.gettarinfo(full, arcname=rel)
                    ti.size = len(new)
                    tf.addfile(ti, io.BytesIO(new))
                    count += 1
                    if progress_cb:
                        progress_cb(count, total, rel)
                    continue
            tf.add(full, arcname=rel)
            count += 1
            if progress_cb:
                progress_cb(count, total, rel)
        for arc in sorted(set(replace) - added):
            # a baked file the project doesn't have (PAD-2140: Halloween's
            # config/_machine_*.json starting settings)
            ti = tarfile.TarInfo(arc)
            ti.size, ti.mode, ti.mtime = len(replace[arc]), 0o644, int(time.time())
            tf.addfile(ti, io.BytesIO(replace[arc]))


def _add_pad_modes(tf, pad_modes):
    """The custom modes' folder, first in the archive (PAD-1417), and their top files."""
    import time
    files, _rewrite, folder = pad_modes[:3]
    now = int(time.time())
    for d in (folder, folder + "/modes"):              # folder: "pad", or "uptest/pad"
        ti = tarfile.TarInfo(d)
        ti.type, ti.mode, ti.mtime = tarfile.DIRTYPE, 0o755, now
        tf.addfile(ti)
    for rel, src, fmode in files:
        if isinstance(src, bytes):
            data = src
        else:
            with open(src, "rb") as fh:
                data = fh.read()
        ti = tarfile.TarInfo(folder + "/" + rel)
        ti.size, ti.mode, ti.mtime = len(data), fmode, now
        tf.addfile(ti, io.BytesIO(data))
    for rel, data, fmode in (pad_modes[3] if len(pad_modes) > 3 else ()):
        ti = tarfile.TarInfo(rel)
        ti.size, ti.mode, ti.mtime = len(data), fmode, now
        tf.addfile(ti, io.BytesIO(data))
