"""CGC installer `.img` detection.

The file's name is tried first.  CGC's installer images have always shipped
with the game's name in it, either run together
(``MedievalMadness300Installer.img``) or spaced (``Pulp Fiction v1.0.4.img``);
the match ignores case, spaces and punctuation.

A name that says nothing (a card saved with Save card as image is called after
the card reader) is settled by the game's own folder inside the image
(PAD-2386).  That reads a few directory blocks, not the payload.
"""

import os
import struct

from ...core import rawdevice
from .games import GAME_DB, asset_subtrees

MBR_MAGIC = b"\x55\xaa"


def open_card(path):
    """*path* open for reading: an image file, or the card in the reader (PAD-2504)."""
    if rawdevice.is_device_path(path):
        return rawdevice.RawDeviceFile(path)
    return open(path, "rb")


def is_img_file(path):
    """Loose probe: regular file ending in .img with a valid MBR signature."""
    if not os.path.isfile(path):
        return False
    if not path.lower().endswith(".img"):
        return False
    try:
        with open(path, "rb") as f:
            f.seek(510)
            return f.read(2) == MBR_MAGIC
    except OSError:
        return False


def detect_game(img_path):
    """Return the game key for a CGC installer `.img` or a card in the
    reader, or None.  A card that can't be read raises OSError."""
    if rawdevice.is_device_path(img_path):
        with open_card(img_path) as f:      # no permission is not "no game"
            f.read(512)
        try:
            return _read_game_inside(img_path)
        except Exception:               # noqa: BLE001 - not a card of ours
            return None
    if not is_img_file(img_path):
        return None
    name = _squash(os.path.basename(img_path))
    for key, info in GAME_DB.items():
        for hint in info["filename_hints"]:
            if _squash(hint) in name:
                return key
    return _game_inside(img_path)


_INSIDE = {}            # path -> ((mtime, size), key): the picker asks often


def _game_inside(img_path):
    """The game whose folder *img_path* holds, or None."""
    try:
        st = os.stat(img_path)
    except OSError:
        return None
    stamp = (st.st_mtime_ns, st.st_size)
    known = _INSIDE.get(img_path)
    if known is None or known[0] != stamp:
        try:
            key = _read_game_inside(img_path)
        except Exception:               # noqa: BLE001 - not an image of ours
            key = None
        known = _INSIDE[img_path] = (stamp, key)
    return known[1]


def _read_game_inside(img_path):
    from ...core.partition_image import PartitionImage
    with PartitionImage(img_path, images_inside=EMMC_PATHS) as image:
        parts = [p for p in image.partitions() if p.browsable]
        # the game's own partition before the installer around it
        for part in sorted(parts, key=lambda p: not p.inside):
            for key, info in GAME_DB.items():
                for folder in asset_subtrees(info):
                    try:
                        image.list_dir(part.index,
                                       folder + "/" + info["data_dir"])
                    except Exception:   # noqa: BLE001 - not in this one
                        continue
                    return key
    return None


def _squash(text):
    """Lower-case ``text`` and drop everything but letters and digits.

    CGC's own downloads are not consistent about spacing: the 1.0.2
    installer was ``PulpFiction102Installer.img`` but 1.0.4 ships as
    ``Pulp Fiction v1.0.4.img`` (PAD-2011).  Squashing both the filename
    and the hint means ``Pulp Fiction``, ``Pulp_Fiction``, ``pulp-fiction``
    and ``PulpFiction`` all match the one hint.
    """
    return "".join(ch for ch in text.lower() if ch.isalnum())


# ---------------------------------------------------------------------------
# MBR partition table parsing -- used by the pipeline to locate emmc.img's
# offset inside the installer .img without shelling out to fdisk.
# ---------------------------------------------------------------------------

def read_mbr_partitions(path):
    """Return a list of ``{index, boot, type, start_lba, sectors}`` dicts.

    Walks the 4 primary entries at offset 0x1BE.  Empty entries
    (``type == 0``) are omitted.  No support for extended/logical
    partitions -- CGC images don't use them.
    """
    with open_card(path) as f:
        return parse_mbr(f.read(512), path)


def parse_mbr(sector, path="this image"):
    """:func:`read_mbr_partitions` of a first *sector* already read."""
    parts = []
    table = sector[0x1BE:0x1BE + 64]
    if sector[510:512] != MBR_MAGIC:
        raise ValueError(f"{path}: not an MBR-partitioned image")
    for i in range(4):
        entry = table[i * 16:(i + 1) * 16]
        boot, _, _, _, ptype, _, _, _, start_lba, sectors = struct.unpack(
            "<BBBBBBBBII", entry)
        if ptype == 0 or sectors == 0:
            continue
        parts.append({
            "index": i + 1,
            "boot": boot == 0x80,
            "type": ptype,
            "start_lba": start_lba,
            "sectors": sectors,
            "start_bytes": start_lba * 512,
            "size_bytes": sectors * 512,
        })
    return parts


def find_data_partition(img_path):
    """Return the data partition (the one containing emmc.img + package.dat).

    CGC's installer convention is: P1=FAT16 boot, P2=installer rootfs,
    P3=data (emmc.img lives here).  Both P2 and P3 are type 0x83 ext4,
    so we can't pick by type alone -- and on MM/AFM/MB the installer
    rootfs is actually *larger* than the data partition, so "largest
    ext4" picks the wrong one.

    The data partition is consistently the highest-LBA Linux partition.
    Use that.
    """
    parts = [p for p in read_mbr_partitions(img_path) if p["type"] == 0x83]
    if not parts:
        raise ValueError(f"{img_path}: no Linux (0x83) partitions")
    return max(parts, key=lambda p: p["start_lba"])


#: Where CGC's installer cards keep the payload they copy to the machine: the
#: root of the data partition, or beside the installer program on the buildroot
#: cards (Cactus Canyon 1.1.7 by Lyman Sheats, PAD-2432).
EMMC_PATHS = ("/emmc.img", "/opt/pinstall/emmc.img")


def _ext4_lookup(reader, path):
    """Inode number of *path* in an ext4 :class:`Ext4Reader`, or None."""
    ino = 2
    for part in path.strip("/").split("/"):
        if not part:
            continue
        for name, child, _ft in reader._iter_dir(reader.read_inode(ino)):
            if name == part:
                ino = child
                break
        else:
            return None
    return ino


def find_card_layout(img_path, game_key=None):
    """Which kind of CGC card *img_path* is, read from what its partitions hold
    (PAD-2220).

    * ``{"kind": "installer", "part": p, "emmc_path": path}``: CGC's own
      installer card. Partition *p* holds the payload the machine's installer
      copies to its eMMC at *path*, one of :data:`EMMC_PATHS`.
    * ``{"kind": "direct", "part": p, "root": folder}``: a card that boots the
      game straight from partition *p*, which is the game partition itself (it
      holds the game's ``data_dir`` in *folder*, one of the title's
      ``asset_subtrees``): no installer, no emmc.img.
    * ``{"kind": "unknown"}``: the partitions could not be read (not an MBR
      image, or an ext4 feature the reader does not know). The caller falls
      back to the old rule, the highest-LBA Linux partition as an installer.

    Raises ValueError, naming each Linux partition and what its root holds, when
    every partition reads fine and none is either kind.
    """
    from ..stern.ext4 import Ext4Reader
    from .games import GAME_DB, asset_subtrees
    try:
        parts = [p for p in read_mbr_partitions(img_path) if p["type"] == 0x83]
    except (OSError, ValueError, struct.error):
        return {"kind": "unknown"}
    if not parts:
        return {"kind": "unknown"}
    keys = [game_key] if game_key in GAME_DB else list(GAME_DB)
    wants = []
    for k in keys:
        info = GAME_DB[k]
        for sub in asset_subtrees(info):
            wants.append(
                (sub, f"{sub}/{info.get('data_dir', '')}".rstrip("/")))
    seen = []
    direct = None
    with open_card(img_path) as f:
        for p in sorted(parts, key=lambda p: p["start_lba"], reverse=True):
            try:
                r = Ext4Reader(f, p["start_bytes"], p["size_bytes"])
                root = [n for n, _c, _t in r._iter_dir(r.read_inode(2))]
                for path in EMMC_PATHS:
                    if _ext4_lookup(r, path):
                        return {"kind": "installer", "part": p,
                                "emmc_path": path}
                for sub, w in wants if direct is None else ():
                    if _ext4_lookup(r, w):
                        # an installer partition elsewhere still wins
                        direct = {"kind": "direct", "part": p, "root": sub}
                        break
            except Exception:
                if direct:
                    break
                # A partition the pure-Python reader can't follow: say nothing
                # about the card, so the old installer rule still applies.
                return {"kind": "unknown"}
            seen.append((p, sorted(n for n in root if n not in (".", ".."))))
    if direct:
        return direct
    lines = []
    for p, names in sorted(seen, key=lambda s: s[0]["index"]):
        shown = ", ".join(names[:12]) or "nothing"
        if len(names) > 12:
            shown += f" and {len(names) - 12} more"
        lines.append(
            f"Partition {p['index']} ({p['size_bytes'] / 1024 ** 3:.2f} GiB at "
            f"sector {p['start_lba']}) holds {shown}.")
    raise ValueError(
        "This image isn't a CGC installer card or a CGC game card: none of its "
        "partitions holds emmc.img (" + " or ".join(EMMC_PATHS)
        + ") or the game's files ("
        + " or ".join(w for _s, w in wants) + ").\n"
        + "\n".join(lines))


def find_game_partition(emmc_img_path):
    """Return the (only) Linux partition inside an extracted emmc.img.

    emmc.img has 2 partitions: FAT16 boot + ext4 rootfs.  We want the
    ext4 one.
    """
    with open(emmc_img_path, "rb") as f:
        return game_partition_of(f.read(512), emmc_img_path)


def game_partition_of(sector, path="emmc.img"):
    """:func:`find_game_partition` of an emmc.img's first *sector*."""
    parts = [p for p in parse_mbr(sector, path) if p["type"] == 0x83]
    if not parts:
        raise ValueError(f"{path}: no Linux (0x83) partition")
    return parts[0]
