"""A whole FAT32 card image made from files, every file and folder in one unbroken piece (PAD-2504).

For machines that read a card without a real filesystem driver.  The pinHeck board takes the start of partition 1
from the partition table, counts 32 KB clusters, and reads a file from its first cluster on without looking at the
FAT, so formatting and copying by hand only works on a fresh card and a cluster size the formatter happened to pick.
The layout here is always the same: partition 1 at sector 8192, type 0x0C, 32 reserved sectors, 2 FATs, 64 sectors to
a cluster, the root folder in cluster 2, then the other folders, then the files.

The image FILE ends after the last cluster in use, while the partition and its FAT describe the whole volume: what
follows is free space nothing reads.  :func:`volume_end` says how big a card it needs.
"""
import math
import os
import re
import struct
import zipfile
import zlib

from .fat_fs import is_system_file

SECTOR = 512
PER_CLUSTER = 64
CLUSTER = SECTOR * PER_CLUSTER
START = 8192                    # partition 1's first sector
RESERVED = 32
#: fewer clusters than 65,525 is FAT16 by definition, whatever the headers say
MIN_CLUSTERS = 65600
MAX_FILE = 0xFFFFFFFF
_END = 0x0FFFFFFF
_CHUNK = 4 << 20
_SHORT = re.compile(r"[A-Z0-9!#$%&'()@^_`{}~-]{1,8}(\.[A-Z0-9!#$%&'()@^_`{}~-]{1,3})?\Z")
_BAD = re.compile(r'[\x00-\x1f<>:"|?*\\]')


class CardError(Exception):
    """The files can't be made into a card, in words for the user."""


class CardCancelled(Exception):
    """*cancel()* said stop."""


class CardInfo:
    """What :func:`build` made."""

    def __init__(self, files, content, size, end):
        self.files = files              # how many
        self.content = content          # their bytes
        self.size = size                # the image file's length
        self.end = end                  # the smallest card it fits, in bytes


class _Node:
    def __init__(self, name, when=None, size=0, opener=None):
        self.name, self.when, self.size, self.opener = name, when, size, opener
        self.children = {} if opener is None else None
        self.short = b""
        self.cluster = self.clusters = 0

    @property
    def is_dir(self):
        return self.children is not None

    def ordered(self):
        """The folder's entries: the machine's own 8.3 names first, a long name (PAD's copy of the project) after."""
        return sorted(self.children.values(), key=lambda n: (not _SHORT.match(n.name.upper()), n.name.upper()))


def zip_entries(zf):
    """``[(path, size, opener, time)]`` of the open ZipFile *zf*, as :func:`build` takes them."""
    out = []
    for info in zf.infolist():
        if info.is_dir():
            continue
        if info.flag_bits & 1:
            raise CardError("%s in the update is password protected." % info.filename)
        out.append((info.filename, info.file_size, lambda i=info: zf.open(i), info.date_time))
    return out


def clean_entries(entries):
    """*entries* less what Windows and macOS leave behind, and out of the one folder they are all in, if they are."""
    out = [(e[0].replace("\\", "/"),) + tuple(e[1:]) for e in entries]
    out = [e for e in out if not is_system_file(e[0]) and not e[0].startswith("__MACOSX/")]
    tops = {e[0].split("/", 1)[0] if "/" in e[0] else "" for e in out}
    # PAD's copy of the project sits beside the folder, not in it
    ours = [e for e in out if "/" not in e[0] and not _SHORT.match(e[0].upper())]
    if len(tops) == 2 and "" in tops and len(ours) == sum("/" not in e[0] for e in out):
        tops.discard("")
    if len(tops) == 1 and "" not in tops:
        top = tops.pop() + "/"
        inside = [e for e in out if e[0].startswith(top)]
        # DMD/ alone is a game's own folder; a wrapper has folders of its own
        if any("/" in e[0][len(top):] for e in inside):
            out = [(e[0][len(top):],) + e[1:] if e[0].startswith(top) else e for e in out]
    return out


def _tree(entries):
    root = _Node("")
    for path, size, opener, when in entries:
        parts = path.split("/")
        for p in parts:
            if not p or p in (".", "..") or _BAD.search(p) or p != p.rstrip(". ") or len(p) > 255:
                raise CardError("A file in the update has a name an SD card can't hold: %r" % path)
        if size > MAX_FILE:
            raise CardError("%s is over 4 GB, more than an SD card in this format can hold." % path)
        at = root
        for p in parts[:-1]:
            at = at.children.setdefault(p.upper(), _Node(p, when))
            if not at.is_dir:
                raise CardError("The update has both a file and a folder called %s." % p)
        if parts[-1].upper() in at.children:
            raise CardError("The update has two files called %s." % path)
        at.children[parts[-1].upper()] = _Node(parts[-1], when, size, opener)
    return root


def _padded(name):
    stem, _, ext = name.partition(".")
    return stem.encode("ascii").ljust(8) + ext.encode("ascii").ljust(3)


def _name_all(folder):
    """The 11-byte short name of everything in *folder*."""
    nodes = folder.ordered()
    used = set()
    for n in nodes:
        if _SHORT.match(n.name.upper()):
            n.short = _padded(n.name.upper())
            used.add(n.short)
    for n in nodes:
        if not n.short:
            stem, _, ext = n.name.upper().rpartition(".")
            if not stem:
                stem, ext = ext, ""
            stem, ext = (re.sub(r"[^A-Z0-9_-]", "_", s) for s in (stem, ext))
            for i in range(1, 1000000):
                tail = "~%d" % i
                n.short = _padded(stem[:8 - len(tail)] + tail + ("." + ext[:3] if ext else ""))
                if n.short not in used:
                    break
            used.add(n.short)
    return nodes


def _long_entries(node):
    """The long-name entries before *node*'s own, or none for a plain 8.3 name."""
    if _SHORT.match(node.name.upper()):
        return b""
    total = 0
    for c in node.short:
        total = ((total & 1) << 7) + (total >> 1) + c & 0xFF
    raw = node.name.encode("utf-16-le")
    count = math.ceil(len(raw) / 26)
    if len(raw) < count * 26:
        raw = (raw + b"\0\0").ljust(count * 26, b"\xff")
    out = b""
    for i in range(count, 0, -1):
        part = raw[(i - 1) * 26:i * 26]
        out += (bytes([i | (0x40 if i == count else 0)]) + part[:10] + b"\x0f\0" + bytes([total]) + part[10:22]
                + b"\0\0" + part[22:26])
    return out


def _entry(short, attr, when, cluster, size):
    y, mo, d, h, mi, s = tuple(when or (1980, 1, 1, 0, 0, 0))[:6]
    if not 1980 <= y <= 2107:
        y, mo, d = 1980, 1, 1
    date = (y - 1980) << 9 | mo << 5 | d
    clock = h << 11 | mi << 5 | min(s, 59) // 2
    return struct.pack("<11sBBBHHHHHHHI", short, attr, 0, 0, clock, date, date, cluster >> 16, clock, date,
                       cluster & 0xFFFF, size)


def _dir_bytes(folder, parent):
    out = b""
    if parent is not None:
        up = 0 if parent.cluster == 2 else parent.cluster       # 0 is how FAT32 names the root here
        out = (_entry(b".          ", 0x10, folder.when, folder.cluster, 0)
               + _entry(b"..         ", 0x10, folder.when, up, 0))
    for n in folder.ordered():
        out += _long_entries(n) + _entry(n.short, 0x10 if n.is_dir else 0x20, n.when, n.cluster, n.size)
    return out


def _volume(clusters):
    """``(sectors per FAT, sectors)`` of a volume of *clusters*."""
    fat_len = math.ceil((clusters + 2) * 4 / SECTOR)
    return fat_len, RESERVED + 2 * fat_len + clusters * PER_CLUSTER


def _headers(clusters, used, serial):
    """``(partition table sector, reserved sectors, sectors per FAT, volume sectors)``."""
    fat_len, total = _volume(clusters)
    mbr = bytearray(SECTOR)
    struct.pack_into("<I", mbr, 440, serial)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, b"\xfe\xff\xff", 0x0C, b"\xfe\xff\xff", START, total)
    mbr[510:] = b"\x55\xaa"
    boot = bytearray(SECTOR)
    struct.pack_into("<3s8sHBHBHHBHHHII", boot, 0, b"\xeb\x58\x90", b"MSDOS5.0", SECTOR, PER_CLUSTER, RESERVED, 2,
                     0, 0, 0xF8, 0, 63, 255, START, total)
    struct.pack_into("<IHHIHH", boot, 36, fat_len, 0, 0, 2, 1, 6)
    struct.pack_into("<BBBI11s8s", boot, 64, 0x80, 0, 0x29, serial, b"NO NAME    ", b"FAT32   ")
    boot[510:] = b"\x55\xaa"
    info = bytearray(SECTOR)
    struct.pack_into("<I", info, 0, 0x41615252)
    struct.pack_into("<III", info, 484, 0x61417272, clusters - used, used + 2)
    info[510:] = b"\x55\xaa"
    reserved = bytearray(RESERVED * SECTOR)
    for at in (0, 6):
        reserved[at * SECTOR:(at + 2) * SECTOR] = boot + info
    return bytes(mbr), bytes(reserved), fat_len, total


def _plan(entries):
    """``(folders, files, used clusters, clusters)`` of the card for *entries*, everything given its place."""
    entries = clean_entries(entries)
    if not entries:
        raise CardError("There are no files in the update to put on a card.")
    root = _tree(entries)
    folders, files = [], []

    def walk(folder, parent):
        nodes = _name_all(folder)
        folder.clusters = 1             # sized below, once the names are known
        folders.append((folder, parent))
        files.extend(n for n in nodes if not n.is_dir)
        for n in nodes:
            if n.is_dir:
                walk(n, folder)

    walk(root, None)
    at = 2
    for folder, parent in folders:
        folder.cluster = at
        folder.clusters = max(1, math.ceil(len(_dir_bytes(folder, parent)) / CLUSTER))
        at += folder.clusters
    for n in files:
        n.clusters = math.ceil(n.size / CLUSTER)
        n.cluster = at if n.clusters else 0
        at += n.clusters
    used = at - 2
    # the free space is for looks (and a card reader that dislikes a full volume): nothing is ever added to the card
    clusters = max(MIN_CLUSTERS, used + used // 10)
    return folders, files, used, clusters


def card_size(entries):
    """The smallest card, in bytes, that takes the card made from *entries*."""
    clusters = _plan(entries)[3]
    return (START + _volume(clusters)[1]) * SECTOR


def build(entries, out_path, progress=None, cancel=None):
    """Write the card image *out_path* from *entries* ``[(path, size, opener, time)]`` and return its
    :class:`CardInfo`.  *progress(done, total, text)* counts the files' bytes.  The caller removes the file when
    this raises."""
    folders, files, used, clusters = _plan(entries)
    # the same files make the same card, so writing it again only checks it
    dirs = b"".join(_dir_bytes(f, p).ljust(f.clusters * CLUSTER, b"\0") for f, p in folders)
    mbr, reserved, fat_len, total = _headers(clusters, used, zlib.crc32(dirs))

    fat = bytearray(fat_len * SECTOR)
    struct.pack_into("<II", fat, 0, 0x0FFFFFF8, _END)
    for n in [f for f, _p in folders] + files:
        if n.clusters:
            struct.pack_into("<%dI" % n.clusters, fat, n.cluster * 4,
                             *range(n.cluster + 1, n.cluster + n.clusters), _END)

    content, done = sum(n.size for n in files), 0
    with open(out_path, "wb") as out:
        out.write(mbr)
        out.write(bytes((START - 1) * SECTOR))
        out.write(reserved)
        out.write(fat)
        out.write(fat)
        out.write(dirs)
        for n in files:
            got = 0
            with n.opener() as src:
                while True:
                    if cancel is not None and cancel():
                        raise CardCancelled()
                    data = src.read(_CHUNK)
                    if not data:
                        break
                    got += len(data)
                    if got > n.size:
                        break
                    out.write(data)
                    if progress is not None:
                        progress(done + got, content, n.name)
            if got != n.size:
                raise CardError("%s in the update is damaged: its size does not match." % n.name)
            out.write(bytes(-got % CLUSTER))
            done += got
        size = out.tell()
    return CardInfo(len(files), content, size, (START + total) * SECTOR)


def build_from_zip(zip_path, out_path, progress=None, cancel=None):
    """:func:`build` from the update *zip_path*."""
    try:
        with zipfile.ZipFile(zip_path) as zf:
            return build(zip_entries(zf), out_path, progress, cancel)
    except (zipfile.BadZipFile, EOFError, NotImplementedError) as e:
        raise CardError("The update can't be read, it is damaged: %s" % e) from e


def volume_end(path):
    """Where the last partition of the card image *path* ends, in bytes: the smallest card it fits.  At least the
    file's own length; 0 for no partition table."""
    with open(path, "rb") as f:
        mbr = f.read(SECTOR)
        size = f.seek(0, os.SEEK_END)
    if len(mbr) < SECTOR or mbr[510:] != b"\x55\xaa":
        return 0
    ends = [sum(struct.unpack_from("<II", mbr, 446 + 16 * i + 8)) for i in range(4) if mbr[446 + 16 * i + 4]]
    return max([size] + [e * SECTOR for e in ends]) if ends else 0
