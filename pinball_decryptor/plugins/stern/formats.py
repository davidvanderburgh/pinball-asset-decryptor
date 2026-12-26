"""Detection for Stern Spike disk images.

A Spike card is a raw disk image with an MBR partition table: a small
boot/data partition plus one or more Linux (ext) partitions.  The game data
partition contains ``image.bin`` (the packed asset container); Spike 2 keeps
the ``game_real`` firmware on the rootfs partition, Spike 1 keeps its ``game``
ELF next to ``image.bin``.

Two SD-card generations are recognised, each by its fixed partition shape:

* **Spike 2** (2016+, i.MX6): an 8 MB FAT boot partition at LBA 8192 followed
  by a Linux partition at LBA 24576.  Rootfs + data are primary partitions.
* **Spike 1** (2015-2016, WrestleMania/KISS/GOT/Spider-Man/Ghostbusters): a
  FAT12 boot at LBA 35, a raw ``STRN``-headered kernel partition (type 0xDA)
  at LBA 7000, the OS rootfs at LBA 14000, and an extended partition whose
  *logical* members hold NVRAM + the game data — so Spike 1 needs the EBR
  chain walked (:func:`parse_all_partitions`), which Spike 2 never does.

Detection is deliberately cheap — it reads only the 512-byte MBR and (when a
filename hint is absent) confirms the Spike partition *shape*.  Confirming the
exact title requires reading inside an ext partition, which the extract
pipeline does; ``detect`` stays lightweight so the picker is responsive.

A *card in a reader* is detected too (PAD-191: "i have several SD Cards on my
desk and like to simply check, what game it belongs to... without copying it
extra to the harddisk").  The card itself is the same MBR + partition shape,
so the only differences are that a block device must be read through
:class:`..core.rawdevice.RawDeviceFile` (sector-aligned) and that it has no
filename to take the extension gate, the title or the version from — so the
title comes off the card's own game folder instead (:func:`title_from_card`).
"""

import os
import struct

from ...core.longpath import ext as _lp

from .games import GAME_DB, SPIKE1_GAME_DB

_MBR_SIG = b"\x55\xaa"
_MBR_LINUX = 0x83          # Linux native (ext2/3/4)
_MBR_FAT = (0x0b, 0x0c, 0x0e, 0x06, 0x04)   # FAT boot partition variants
_MBR_EXTENDED = (0x05, 0x0f)                # extended (EBR chain container)

# Returned by detect_game for any Spike 2 card whose filename doesn't hint at a
# specific title.  The audio engine is fully title-agnostic (every sound's
# params are derived from the card's own firmware), so every Spike 2 card is
# supported — recognition must not depend on the title being in GAME_DB.
SPIKE2_GENERIC_KEY = "spike2"

# Same idea for Spike 1: the master directory is plaintext and every sound is
# raw PCM, so any Spike 1 card extracts without being in SPIKE1_GAME_DB.
SPIKE1_GENERIC_KEY = "spike1"


def open_card(path):
    """A seekable, read-only byte stream over a card image — or the card ITSELF.

    A block device refuses a read that is not a whole number of sectors, so a
    device path goes through :class:`..core.rawdevice.RawDeviceFile` (which
    aligns underneath); a file is opened normally.  The caller closes it (it is
    a context manager either way).
    """
    from ...core.rawdevice import RawDeviceFile, is_device_path
    if is_device_path(path):
        return RawDeviceFile(path)
    return open(_lp(path), "rb")


def title_from_card(path):
    """The game's title read off the CARD — its own game-folder name, e.g.
    ``"Godzilla Pro"`` — or ``""`` when this isn't a Spike 2 games card.

    A card in a reader has no filename to read a title out of, and the game
    folder is the name every Spike 2 path on the card already starts with.
    Costs a handful of directory reads (see :mod:`.multiimage`), no extract.
    """
    from .multiimage import images_for_path, pretty
    try:
        images = images_for_path(path)
    except Exception:
        return ""
    return pretty(images[0]) if images else ""


def _filename_hint(path, key, db=GAME_DB):
    name = os.path.basename(path).lower()
    return any(h in name for h in db[key]["filename_hints"])


def display_for_key(key, path):
    """Human title for a detected key: the named-title display when ``key`` is
    in GAME_DB, otherwise a title derived from the card itself (a card in a
    reader) or from its filename (the generic Spike 2 case)."""
    info = GAME_DB.get(key)
    return info["display"] if info else _title_for_path(path)


def spike1_display_for_key(key, path):
    """Spike 1 twin of :func:`display_for_key`."""
    from ...core.rawdevice import is_device_path
    if is_device_path(path):
        from . import spike1
        return spike1.card_name(path) or "Stern Spike 1 card"
    info = SPIKE1_GAME_DB.get(key)
    return info["display"] if info else _title_from_filename(path, "Spike 1")


def spike1_folder_title(folder):
    """The title for a Spike 1 card's game folder: ``GOT_LE`` ->
    ``Game of Thrones LE (Spike 1)``."""
    probe = folder + "-"                # the hints are spelled as filenames
    for key, info in SPIKE1_GAME_DB.items():
        if _filename_hint(probe, key, SPIKE1_GAME_DB):
            edition = folder.rpartition("_")[2].upper()
            if edition in ("LE", "PRO"):
                return info["display"].replace(
                    " (Spike 1)",
                    " %s (Spike 1)" % ("Pro" if edition == "PRO" else "LE"))
            return info["display"]
    return _title_from_filename(folder, "Spike 1")


def _title_for_path(path, era="Spike 2"):
    r"""The generic title for *path* — off the card when it is a raw device
    (``\\.\PHYSICALDRIVE2`` is not a name anyone wants to read), else off the
    filename Stern shipped it under."""
    from ...core.rawdevice import is_device_path
    if not is_device_path(path):
        return _title_from_filename(path, era)
    title = title_from_card(path)
    return "%s (%s)" % (title, era) if title else "Stern %s card" % era


def _title_from_filename(path, era="Spike 2"):
    """Readable title from a Stern card filename, e.g.
    ``munsters_le-1_27_0.Release.8G.sdcard.raw`` -> ``Munsters LE (Spike 2)``
    or ``GOT_LE-1_37.iso`` -> ``GOT LE (Spike 1)``.
    Stern names cards ``<title>_<edition>-<version>…``, so drop everything from
    the first ``.`` (the extension / .Release… tail) and the ``-`` version,
    then prettify the remaining title_edition words."""
    stem = os.path.basename(path).split(".", 1)[0].split("-", 1)[0]
    words = [w for w in stem.replace("_", " ").split() if w]
    if not words:
        return f"Stern {era} card"
    pretty = " ".join(w.upper() if w.lower() in ("le", "pro", "se")
                      else w.capitalize() for w in words)
    return f"{pretty} ({era})"


def parse_mbr_partitions_bytes(mbr):
    """Parse the four primary MBR entries from the first 512 bytes of a disk.

    Returns ``[(index, type, lba_start, sectors), ...]``.  Pure (no I/O), so it
    serves both a file path and a raw device (which is read sector-aligned via
    :class:`.rawdevice.RawDeviceFile` before being handed here)."""
    if len(mbr) < 512 or mbr[510:512] != _MBR_SIG:
        return []
    parts = []
    for i in range(4):
        entry = mbr[446 + i * 16: 446 + i * 16 + 16]
        ptype = entry[4]
        lba_start, sectors = struct.unpack_from("<II", entry, 8)
        if ptype != 0 and sectors > 0:
            parts.append((i, ptype, lba_start, sectors))
    return parts


def parse_mbr_partitions(path):
    """Return ``[(index, type, lba_start, sectors), ...]`` from the MBR.

    Reads only the first 512 bytes; never touches the filesystem.  *path* may
    be a card image or the card itself (:func:`open_card`).
    """
    try:
        with open_card(path) as f:
            mbr = f.read(512)
    except (OSError, ValueError):
        return []
    return parse_mbr_partitions_bytes(mbr)


def linux_partitions_from_parts(parts, sector_size=512):
    """``[(byte_offset, byte_size), ...]`` for every ext partition in *parts*
    (the output of :func:`parse_mbr_partitions*`), largest first."""
    linux = [p for p in parts if p[1] == _MBR_LINUX]
    linux.sort(key=lambda p: p[3], reverse=True)
    return [(lba * sector_size, sectors * sector_size)
            for (_i, _t, lba, sectors) in linux]


def linux_partitions(path, sector_size=512):
    """Return ``[(byte_offset, byte_size), ...]`` for every ext partition,
    largest first.  Used to locate the rootfs (game_real) and data (image.bin)
    partitions on a Spike card."""
    return linux_partitions_from_parts(parse_mbr_partitions(path), sector_size)


def is_spike_card_parts(parts):
    """True if *parts* carry the Stern Spike 2 firmware partition signature:
    an 8 MB FAT boot partition (type 0x0c) at LBA 8192, immediately followed by
    a Linux (ext) partition at LBA 24576.  This boot/first-ext layout is fixed
    by the firmware across every title, edition and card size (only the data and
    extended partitions grow), so it identifies a Spike 2 card without needing a
    per-title filename hint, while staying specific enough not to grab generic
    Linux SBC images (which don't place a fixed 8 MB FAT boot at exactly LBA
    8192 followed by an ext partition at 24576)."""
    if len(parts) < 2:
        return False
    p0, p1 = parts[0], parts[1]
    return (p0[1] in _MBR_FAT and p0[2] == 8192 and p0[3] == 16384
            and p1[1] == _MBR_LINUX and p1[2] == 24576)


def _is_spike_card(path):
    """:func:`is_spike_card_parts` over a file path's MBR."""
    return is_spike_card_parts(parse_mbr_partitions(path))


def detect_game(path):
    """Return a Spike game key for *path*, or None.

    Any raw ``.img``/``.bin``/``.raw`` with the Spike 2 partition signature
    (:func:`_is_spike_card`) is claimed: a known title's key when the filename
    hints at one, otherwise :data:`SPIKE2_GENERIC_KEY` (the engine decodes every
    Spike 2 title generically, so the card needn't be in GAME_DB).  Non-Spike
    images are declined so other manufacturers' cards aren't grabbed.

    A raw device (the card in a reader) skips the extension gate — it has no
    name to carry one — and is claimed on the partition signature alone.
    """
    from ...core.rawdevice import is_device_path
    low = path.lower()
    if not (is_device_path(path) or low.endswith(".img")
            or low.endswith(".bin") or low.endswith(".raw")):
        return None
    if not _is_spike_card(path):
        return None
    for key in GAME_DB:
        if _filename_hint(path, key):
            return key
    return SPIKE2_GENERIC_KEY


# --------------------------------------------------------------------------
# Spike 1 (2015-2016 DMD generation)
# --------------------------------------------------------------------------

def parse_all_partitions_file(f, sector_size=512, max_logical=32):
    """Primary MBR entries plus every logical partition from the EBR chain.

    Returns ``[(index, type, lba_start, sectors), ...]`` — primaries keep
    their MBR slot index 0-3, logicals are numbered 4, 5, … in chain order
    (the extended container entry itself is not listed).  *f* is any seekable
    binary file (an image or a sector-aligned raw device).  Spike 1 cards keep
    their game-data partition inside the extended partition, which the plain
    :func:`parse_mbr_partitions` never sees.
    """
    f.seek(0)
    mbr = f.read(512)
    if len(mbr) < 512 or mbr[510:512] != _MBR_SIG:
        return []
    parts = []
    ext_base = None
    for i, ptype, lba, sectors in parse_mbr_partitions_bytes(mbr):
        if ptype in _MBR_EXTENDED:
            ext_base = lba
        else:
            parts.append((i, ptype, lba, sectors))
    if ext_base is None:
        return parts
    ebr_lba = ext_base
    idx = 4
    seen = set()
    for _ in range(max_logical):
        if ebr_lba in seen:      # cyclic / self-referencing chain: corrupt
            break
        seen.add(ebr_lba)
        f.seek(ebr_lba * sector_size)
        ebr = f.read(512)
        if len(ebr) < 512 or ebr[510:512] != _MBR_SIG:
            break
        link = None
        for _i, ptype, rel, sectors in parse_mbr_partitions_bytes(ebr):
            if ptype in _MBR_EXTENDED:
                link = rel
            elif sectors > 0:
                # partition entry LBA is relative to THIS EBR sector;
                # the chain link is relative to the extended base.
                parts.append((idx, ptype, ebr_lba + rel, sectors))
                idx += 1
        if link is None:
            break
        ebr_lba = ext_base + link
    return parts


def parse_all_partitions(path, sector_size=512):
    """:func:`parse_all_partitions_file` over a card image or the card itself."""
    try:
        with open_card(path) as f:
            return parse_all_partitions_file(f, sector_size)
    except (OSError, ValueError):
        return []


def is_spike1_card_parts(parts):
    """True if *parts* (primary entries suffice) carry the Spike 1 firmware
    partition signature: a FAT12 boot partition (type 0x01) at LBA 35, the raw
    ``STRN``-headered kernel partition (type 0xDA) at LBA 7000, and the Linux
    rootfs at LBA 14000.  This layout is fixed by the Spike 1 installer across
    every title and edition (verified identical on WrestleMania, KISS, Game of
    Thrones and Ghostbusters cards); the 0xDA kernel partition in particular
    never appears on generic Linux SBC images."""
    by_type = {(p[1], p[2]) for p in parts}
    return ((0x01, 35) in by_type and (0xda, 7000) in by_type
            and (_MBR_LINUX, 14000) in by_type)


def is_spike1_early_parts(parts):
    """Stern's first Spike 1 card, Transformers The Pin (PAD-2516, :mod:`.spike1_early`): the same three kinds of
    partition at their own places."""
    by_type = {(p[1], p[2]) for p in parts}
    return {(0x01, 63), (0xda, 48195), (_MBR_LINUX, 80325)} <= by_type


def _is_spike1_card(path):
    return is_spike1_card_parts(parse_mbr_partitions(path))  # parity: dispatch, each era has its own card detection


def spike1_linux_partitions(path, sector_size=512):
    """``[(byte_offset, byte_size), ...]`` for every ext partition of a Spike 1
    card *including logicals*, largest first — the game data partition (the one
    holding ``<TITLE>/image.bin``) is a logical partition inside the extended
    one, so :func:`linux_partitions` never finds it."""
    parts = parse_all_partitions(path, sector_size)
    linux = [p for p in parts if p[1] == _MBR_LINUX]
    linux.sort(key=lambda p: p[3], reverse=True)
    return [(lba * sector_size, sectors * sector_size)
            for (_i, _t, lba, sectors) in linux]


def detect_spike1_game(path):
    """Return a Spike 1 game key for *path*, or None.

    Any raw ``.iso``/``.img``/``.bin``/``.raw`` with the Spike 1 partition
    signature is claimed (Stern shipped Spike 1 updates as ``.iso`` files that
    are really raw MBR SD-card images, but a card dumped by other tools can
    carry any raw extension): a known title's key when the filename hints at
    one, else :data:`SPIKE1_GENERIC_KEY`.  A raw device — the card in a reader
    — skips the extension gate, as it does for Spike 2.
    """
    from ...core.rawdevice import is_device_path
    low = path.lower()
    if not (is_device_path(path) or low.endswith((".iso", ".img", ".bin",
                                                  ".raw"))):
        return None
    parts = parse_mbr_partitions(path)
    if is_spike1_early_parts(parts):  # parity: dispatch, the 2012 card has its own layout
        return "transformers_pin"
    if not is_spike1_card_parts(parts):  # parity: dispatch, each era has its own card detection
        return None
    for key in SPIKE1_GAME_DB:
        if _filename_hint(path, key, SPIKE1_GAME_DB):
            return key
    return SPIKE1_GENERIC_KEY
