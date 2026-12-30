"""PAD-2482: the project a card or update was built from, inside that card or update, for every maker.

Stern's cards have carried it since Simon's December rounds (plugins/stern/project_on_card.py, in the card's games
partition). Everyone else ships a file: an update archive, an ISO or a card image. The bundle is the same one
(:mod:`.project_bundle`), packed into ONE file, :data:`NAME`, a zip of stored pieces with its manifest first. Where that
file goes depends on the container:

* a zip update takes it as one more member (:func:`add_member`);
* a tar update takes it after the archive's own end, where tar has stopped reading (:func:`append_tail`): the machine's
  updater never unpacks it. A small locator at the very end finds it again without reading the archive;
* an ISO or a card image takes it as a file (the maker's own Write puts it there).

:func:`open_bundle` finds it in any of them with a few small reads. A card can come from anyone, so nothing in the
bundle is trusted: names, sizes and hashes are checked before a byte is written.

The choice of what goes on is the project's (:data:`LEVELS`); :class:`Carrier` makes the bundle for a Write, and
:func:`restore` lays it over a finished Extract.
"""
import bisect
import contextlib
import glob
import hashlib
import io
import json
import os
import re
import shutil
import struct
import tempfile
import zipfile
import zlib

from . import checksums, pad_temp, project_bundle as PB

#: the bundle's one file name in every container: no leading dot, some updaters copy with a plain ``*``
NAME = "pad_project.zip"
#: under the project while an Extract that had to decrypt first is asked about; a dot-entry, never an asset
STASH_DIR = checksums.FROM_CARD_DIR

SWITCH_KEY = "project_on_card"
#: "minimum": nothing beside the game; "standard": the settings and the title's modes; "full": the whole project
LEVELS = ("minimum", "standard", "full")
DEFAULT_LEVEL = "standard"

#: maker (:func:`slot`) -> what its Write makes, in the words the person reads
WHERE = {"ap": "update", "dp": "update", "spooky": "update", "pb": "update", "bof": "update", "pedretti": "update",
         "jjp": "update", "cgc": "card", "spike1": "card"}
#: the project folders Standard carries besides the shared ones: these makers' cards hold a video mode only as
#: compiled code, which an Extract can't turn back into the mode
_DIRS = {"cgc": ("modes",), "spike1": ("modes",)}
#: titles whose container cannot take it: ``{maker key: {game key: why}}``
CANNOT = {
    "bof": {"bonjovi": "its update is signed as a whole, so nothing can be added to it"},
    "dp": {"aaiw": "the machine unpacks its update on the USB stick and would leave the project there"},
}

#: :func:`peek` could not tell without decrypting the whole file
UNKNOWN = "unknown"

#: a project's setting: it was restored from a Spike 1 card with modes in its game program, so a Write of it without
#: any takes them off (plugins/stern/spike1_video_modes.take_modes_off)
CAME_WITH_MODES = "card_modes_restored"

_MANIFEST_MAX = 64 << 20
_CHUNK = 1 << 20


# ---- the project's choice ------------------------------------------------------------------
def level(project):
    """The level a Write of *project* carries: the author's choice, else :data:`DEFAULT_LEVEL`."""
    from . import staged_changes
    try:
        v = staged_changes.load(project).get(SWITCH_KEY)
    except Exception:                                   # noqa: BLE001
        v = None
    if v is True:
        return "full"                                   # the tick before the levels: the whole project
    if v is False:
        return "minimum"
    return v if v in LEVELS else DEFAULT_LEVEL


def set_level(project, lvl):
    if lvl not in LEVELS:
        raise ValueError("no such level: %r" % (lvl,))
    from . import staged_changes
    data = staged_changes.load(project)
    data[SWITCH_KEY] = lvl
    staged_changes.save(project, data)


def wanted(project):
    """Whether a Write of *project* puts anything of the project on the card (any level but "minimum")."""
    return level(project) != "minimum"


def set_wanted(project, on):
    """The old on/off tick: on is the whole project, off is nothing."""
    set_level(project, "full" if on else "minimum")


def replaced_rels(project):
    """The project's extracted files a Write stages from a picked file (the Replace tabs' picks)."""
    from . import staged_changes
    try:
        data = staged_changes.load(project)
    except Exception:                                   # noqa: BLE001
        return set()
    out = set()
    for k in ("audio", "video", "image"):
        v = data.get(k)
        if isinstance(v, dict):
            out |= {str(r).replace("\\", "/") for r in v}
    return out


# ---- who carries it ------------------------------------------------------------------------
def _key(mfr):
    return str(getattr(mfr, "key", "") or "")


def slot(mfr):
    """The maker as :data:`WHERE` names it: its key, and Stern's Spike 1 on its own (PAD-2533)."""
    # parity: dispatch, a Spike 1 card takes the one-file carrier, Stern's later cards have their own
    return "spike1" if _key(mfr) == "stern" and getattr(mfr, "current_era", "") == "spike1" else _key(mfr)


def has_own(mfr):
    """Whether *mfr*'s cards have a carrier of their own (plugins/stern/project_on_card), not this one."""
    # parity: dispatch, Stern's Spike 2 and Spike 3 cards
    return _key(mfr).startswith("stern") and slot(mfr) != "spike1"


def offered(mfr):
    """Whether a Write by *mfr* can carry the project."""
    if mfr is None:
        return False
    if has_own(mfr):
        from ..plugins.stern import project_on_card
        return project_on_card.offered(mfr)
    return slot(mfr) in WHERE


def cannot(mfr, game_key):
    """Why the title *game_key* of *mfr* cannot carry it, or ""."""
    return CANNOT.get(_key(mfr), {}).get(game_key or "", "")


def where(mfr):
    """"card" or "update": what this maker's Write makes."""
    return WHERE.get(slot(mfr), "card")


# ---- the one file --------------------------------------------------------------------------
def pack(bundle_dir, out):
    """The bundle folder as one zip of stored pieces, the manifest first. Returns its size."""
    names = sorted(n for n in os.listdir(bundle_dir) if n != PB.MANIFEST)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as z:
        for n in [PB.MANIFEST] + names:
            info = zipfile.ZipInfo(n, (2020, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.file_size = os.path.getsize(os.path.join(bundle_dir, n))
            with open(os.path.join(bundle_dir, n), "rb") as src, z.open(info, "w") as dst:
                shutil.copyfileobj(src, dst, _CHUNK)
    return os.path.getsize(out)


def _manifest_of(z):
    try:
        info = z.getinfo(PB.MANIFEST)
    except KeyError:
        raise PB.BundleError("the project in it has no list of files") from None
    if info.compress_type != zipfile.ZIP_STORED or info.file_size > _MANIFEST_MAX:
        raise PB.BundleError("the project in it is not one PAD made")
    man = json.loads(z.read(info).decode("utf-8"))
    if not isinstance(man, dict):
        raise PB.BundleError("the project in it is not one PAD made")
    return man


def unpack(f, dst):
    """The bundle in the open file *f* into the folder *dst*; returns its manifest. Only the manifest and pieces named
    by their own hash come out, stored (so nothing can unpack to more than is there), each checked against its name."""
    os.makedirs(dst, exist_ok=True)
    with zipfile.ZipFile(f) as z:
        man = _manifest_of(z)
        for info in z.infolist():
            if info.filename == PB.MANIFEST:
                continue
            if not PB._PIECE.match(info.filename) or info.compress_type != zipfile.ZIP_STORED:
                raise PB.BundleError("the project in it holds a file PAD did not put there")
            h = hashlib.sha256()
            with z.open(info) as src, open(os.path.join(dst, info.filename), "wb") as out:
                for chunk in iter(lambda: src.read(_CHUNK), b""):
                    h.update(chunk)
                    out.write(chunk)
            if h.hexdigest() != info.filename:
                raise PB.BundleError("the project in it is damaged")
    with open(os.path.join(dst, PB.MANIFEST), "w", encoding="utf-8") as out:
        json.dump(man, out, ensure_ascii=False)
    return PB.read_manifest(dst)


class Pieces(io.RawIOBase):
    """A read-only, seekable file made of stretches of another: ``[(offset or None, length)]``, None reading as
    zeros (a hole in a card's file)."""

    def __init__(self, f, segments):
        super().__init__()
        self._f = f
        self._segs = [(o, n) for o, n in segments if n > 0]
        self._starts, pos = [], 0
        for _o, n in self._segs:
            self._starts.append(pos)
            pos += n
        self.size, self._pos = pos, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def seek(self, off, whence=0):
        self._pos = max(0, off + (0, self._pos, self.size)[whence])
        return self._pos

    def tell(self):
        return self._pos

    def readinto(self, b):
        if self._pos >= self.size or not len(b):
            return 0
        i = bisect.bisect_right(self._starts, self._pos) - 1
        off, n = self._segs[i]
        into = self._pos - self._starts[i]
        want = min(n - into, len(b))
        if off is None:
            data = bytes(want)
        else:
            self._f.seek(off + into)
            data = self._f.read(want)
        b[:len(data)] = data
        self._pos += len(data)
        return len(data)


# ---- after a tar's end ---------------------------------------------------------------------
_MAGIC = b"PADPROJ1"
_STORED = 65535
_GZ_HEAD = b"\x1f\x8b\x08\x00\0\0\0\0\x00\xff"
#: the gzip locator: an empty member whose extra field is as long as one can be, so the project's own zip ends further
#: from the end of the file than anything looking for a zip there looks
_XLEN = 65535
_GZ_LOCATOR = 12 + _XLEN + 2 + 8
#: the plain-tar locator: zero blocks, which tar takes for more of its own end, with the same distance
_TAR_LOCATOR = 129 * 512


#: a gzip tail's last bytes: the mark and the size, then the empty member's two bytes and its checksum
GZ_MARK = 16 + 10


def gz_tail_size(mark):
    """From the first 16 of a tar.gz's last :data:`GZ_MARK` bytes: how long the tail is (the project's own gzip member
    and the locator), 0 for none. For an archive only a shell can reach."""
    if len(mark) != 16 or mark[:8] != _MAGIC:
        return 0
    size = struct.unpack("<Q", mark[8:])[0]
    return len(_GZ_HEAD) + size + 5 * (-(-size // _STORED) or 1) + 8 + _GZ_LOCATOR


def _is_gzip(path):
    with open(path, "rb") as f:
        return f.read(3) == b"\x1f\x8b\x08"


def _tail_at(f):
    """``(where the tail starts, [(offset, length)] of the zip in it)`` of an open file, or None."""
    end = f.seek(0, io.SEEK_END)
    if end > _GZ_LOCATOR:
        f.seek(end - _GZ_LOCATOR)
        loc = f.read(_GZ_LOCATOR)
        if loc[:4] == b"\x1f\x8b\x08\x04" and loc[12 + _XLEN - 16:12 + _XLEN - 8] == _MAGIC:
            size = struct.unpack("<Q", loc[12 + _XLEN - 8:12 + _XLEN])[0]
            blocks = -(-size // _STORED) or 1
            start = end - _GZ_LOCATOR - (len(_GZ_HEAD) + size + 5 * blocks + 8)
            if start >= 0:
                f.seek(start)
                if f.read(len(_GZ_HEAD)) == _GZ_HEAD:
                    pos, left, segs = start + len(_GZ_HEAD), size, []
                    while left > 0:
                        n = min(left, _STORED)
                        segs.append((pos + 5, n))
                        pos += 5 + n
                        left -= n
                    return start, segs
    if end > _TAR_LOCATOR:
        f.seek(end - 16)
        loc = f.read(16)
        if loc[:8] == _MAGIC:
            size = struct.unpack("<Q", loc[8:])[0]
            start = end - _TAR_LOCATOR - (-(-size // 512) * 512)
            if start >= 0:
                return start, [(start, size)]
    return None


def drop_tail(path):
    """Take a project an earlier Write put after the archive's end off again. Returns whether there was one."""
    with open(path, "r+b") as f:
        found = _tail_at(f)
        if found:
            f.truncate(found[0])
    return bool(found)


def write_tail(src, out, gz):
    """The bytes that go after an archive's end for the packed bundle *src*, to the open file *out*."""
    size = os.path.getsize(src)
    with open(src, "rb") as f:
        if not gz:
            shutil.copyfileobj(f, out, _CHUNK)
            out.write(bytes(-size % 512))
            out.write(bytes(_TAR_LOCATOR - 16) + _MAGIC + struct.pack("<Q", size))
            return
        out.write(_GZ_HEAD)
        crc, left = 0, size
        while True:
            chunk = f.read(min(left, _STORED))
            left -= len(chunk)
            crc = zlib.crc32(chunk, crc)
            out.write(struct.pack("<BHH", 0 if left else 1, len(chunk), len(chunk) ^ 0xFFFF))
            out.write(chunk)
            if not left:
                break
        out.write(struct.pack("<II", crc, size & 0xFFFFFFFF))
    extra = b"PD" + struct.pack("<H", _XLEN - 4)
    extra += bytes(_XLEN - 4 - 16) + _MAGIC + struct.pack("<Q", size)
    out.write(b"\x1f\x8b\x08\x04\0\0\0\0\x00\xff" + struct.pack("<H", _XLEN) + extra + b"\x03\x00" + bytes(8))


def append_tail(path, zip_path):
    """Put the packed bundle *zip_path* after the end of the tar or tar.gz *path*, in place of one already there."""
    drop_tail(path)
    gz = _is_gzip(path)
    with open(path, "ab") as out:
        write_tail(zip_path, out, gz)


def is_ours(name):
    """Whether an archive member or file named *name* is the project PAD put there (never one of the game's)."""
    return str(name).replace("\\", "/").rsplit("/", 1)[-1] == NAME


def add_member(path, zip_path, arcname=NAME):
    """Put the packed bundle into the zip *path* as one stored member."""
    with zipfile.ZipFile(path, "a", allowZip64=True) as z:
        if any(is_ours(n) for n in z.namelist()):
            raise PB.BundleError("the update already holds a project")
        info = zipfile.ZipInfo(arcname, (2020, 1, 1, 0, 0, 0))
        info.external_attr = 0o644 << 16
        info.file_size = os.path.getsize(zip_path)
        with open(zip_path, "rb") as src, z.open(info, "w") as dst:
            shutil.copyfileobj(src, dst, _CHUNK)


# ---- finding it ----------------------------------------------------------------------------
def _in_zip(f):
    """The bundle's stretch of an open zip update, or None."""
    with zipfile.ZipFile(f) as z:
        hits = [i for i in z.infolist() if is_ours(i.filename) and i.filename.count("/") <= 1]
        if not hits or hits[0].compress_type != zipfile.ZIP_STORED:
            return None
        info = hits[0]
    f.seek(info.header_offset)
    head = f.read(30)
    if len(head) < 30 or head[:4] != b"PK\x03\x04":
        return None
    n, x = struct.unpack("<HH", head[26:30])
    return [(info.header_offset + 30 + n + x, info.file_size)]


def _in_iso(f):
    from . import iso9660
    parts = sorted((e for e in iso9660.list_files(f)
                    if e.path.count("/") == 1 and (is_ours(e.path) or e.path.startswith("/" + NAME + "."))),
                   key=lambda e: e.path)
    return [s for e in parts for s in e.segments] or None


def _in_ext(f, base, size):
    from .ext4_reader import Ext4Reader
    r = Ext4Reader(f, base, size)
    for name, ino, _t in r._iter_dir(r.read_inode(2)):
        if name != NAME:
            continue
        node = r.read_inode(ino)
        out, pos = [], 0
        for off, disk, n in sorted(r.mapped_ranges(node)):
            if off > pos:
                out.append((None, off - pos))
            out.append((disk, n))
            pos = off + n
        if pos < node["size"]:
            out.append((None, node["size"] - pos))
        return out or None
    return None


def _in_disk(f):
    from . import partition_image as PI
    gpt = PI.gpt_partitions(f)
    spots = ([(e.lba_start, e.sectors) for e in gpt] if gpt is not None
             else [(lba, n) for _i, _t, lba, n in PI.mbr_partitions(f)])
    for lba, n in spots or [(0, f.seek(0, io.SEEK_END) // PI.SECTOR)]:
        base = lba * PI.SECTOR
        try:
            if PI.has_ext_magic(f, base):
                segs = _in_ext(f, base, n * PI.SECTOR)
                if segs:
                    return segs
        except Exception:                               # noqa: BLE001 - a partition that does not read has none
            continue
    return None


def _aes_keys(mfr):
    if _key(mfr) == "ap":
        from ..plugins.ap.crypto import AP_AES_KEY
        return [AP_AES_KEY]
    if _key(mfr) == "spooky":
        from ..plugins.spooky.crypto import AES_KEYS
        return list(AES_KEYS.values())
    return []


@contextlib.contextmanager
def open_bundle(mfr, path):
    """The packed bundle inside the card or update *path* as an open, seekable file; None when it has none;
    :data:`UNKNOWN` when the file is encrypted in a way only a whole decrypt can tell."""
    from . import iso9660
    if os.path.basename(path) == NAME:                  # kept by :func:`stash`: the bundle itself
        with open(path, "rb") as f:
            yield f
        return
    held = []
    try:
        f = open(path, "rb")
        held.append(f)
        # parity: dispatch, a Spike 1 file is always a card: a zip near its end is some file of the game's
        if slot(mfr) == "spike1":
            segs = _in_disk(f)
            yield io.BufferedReader(Pieces(f, segs), _CHUNK) if segs else None
            return
        found, src = _tail_at(f), f
        segs = found[1] if found else None
        if segs is None:
            f.seek(0)
            head = f.read(4)
            if head[:2] == b"PK" or zipfile.is_zipfile(f):
                segs = _in_zip(f)
            elif head[:3] == b"\x1f\x8b\x08":
                segs = None                             # a tar.gz with nothing after its end
            elif iso9660.is_iso(f):
                segs = _in_iso(f)
            elif _key(mfr) in ("jjp", "cgc"):
                # parity: dispatch, the makers whose game file is a whole card
                segs = _in_disk(f)
            else:
                for key in _aes_keys(mfr):
                    from ..plugins.ap.crypto import AesPkgReader
                    r = AesPkgReader(path, key)
                    held.append(r)
                    if r.size > os.path.getsize(path):
                        continue                        # no such header: another maker's or an OpenPGP file
                    if zipfile.is_zipfile(r):
                        segs, src = _in_zip(r), r
                        break
                else:
                    if _key(mfr) in ("bof", "spooky") and head[:1] and head[0] & 0x80:
                        # parity: dispatch, the makers whose update is an OpenPGP message
                        yield UNKNOWN
                        return
        yield io.BufferedReader(Pieces(src, segs), _CHUNK) if segs else None
    finally:
        for h in reversed(held):
            with contextlib.suppress(Exception):
                h.close()


def peek(mfr, path):
    """The manifest of the project the card or update *path* carries, None, or :data:`UNKNOWN`. Never raises."""
    if not os.path.isfile(path or "") or slot(mfr) not in WHERE:
        return None
    try:
        with open_bundle(mfr, path) as b:
            if b is None or b == UNKNOWN:
                return b
            with zipfile.ZipFile(b) as z:
                man = _manifest_of(z)
            return None if _other_system(mfr, man) else man
    except Exception:                                   # noqa: BLE001 - not a project PAD can read
        return None


def _other_system(mfr, man):
    """Is the project of the manifest *man* another system's than *mfr*'s picked one?"""
    mine = slot(mfr) if slot(mfr) != _key(mfr) else ""
    return (man.get("era") or "") != mine


def read(mfr, path, dst):
    """The project the card or update *path* carries, into the folder *dst*; returns its manifest."""
    with open_bundle(mfr, path) as b:
        if b is None or b == UNKNOWN:
            raise PB.BundleError("there is no project in it")
        return unpack(b, dst)


def stash_path(project):
    return os.path.join(project, STASH_DIR, NAME)


def stash(mfr, archive, project, log=None):
    """For an update only a whole decrypt opens: keep the project found in the decrypted *archive* beside the
    extract, so the app can ask about it once the Extract is done. Never fails an Extract."""
    dst = stash_path(project)
    try:
        with open_bundle(mfr, archive) as b:
            if b is None or b == UNKNOWN:
                return False
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "wb") as out:
                shutil.copyfileobj(b, out, _CHUNK)
        return True
    except Exception as e:                              # noqa: BLE001
        if log:
            log("The project in this update could not be read: %s" % e, "warning")
        return False


def drop_stash(project):
    shutil.rmtree(os.path.join(project, STASH_DIR), ignore_errors=True)


# ---- making it -----------------------------------------------------------------------------
def _add_modes(project, mfr, source, bundle_dir, manifest):
    """The title's own modes into the bundle: off Stern they are kept per title in the app's settings folder, not in
    the project (core/title_modes). Returns how many files went in."""
    from . import title_modes as TM
    home = TM.title_of(mfr, project, source)
    rec = TM.record_of(home) if home else None
    if not rec:
        return 0
    pieces = PB._Pieces(bundle_dir)
    for f in rec["files"]:
        e = pieces.add_file(TM._path(home.folder, f["path"]), f["path"])
        f["piece"] = e["piece"]
    groups = TM.groups_of(home)
    manifest[TM.RECORD_KEY] = dict(rec, groups=groups) if groups else rec
    return len(rec["files"])


class Carrier:
    """What a Write needs to carry its project: set on the pipeline by the app (``pipeline.carry``), asked for the
    packed bundle by the pipeline once it knows where that goes."""

    def __init__(self, project, mfr, source="", log=None):
        self.project, self.mfr, self.source = project, mfr, source
        self.log = log or (lambda *a, **k: None)
        self.root = None                                # the folder the bundle is made in (None: the temp folder)
        self._work = None
        self._made = {}
        self.said = {}                                  # the pipeline's own facts about the card, for the manifest

    def close(self):
        if self._work:
            shutil.rmtree(self._work, ignore_errors=True)
        self._work, self._made = None, {}

    def _build(self, lvl):
        """The packed bundle at *lvl*, or None when there is nothing to carry."""
        if lvl in self._made:
            return self._made[lvl]
        if self._work is None:
            if self.root:                               # not the temp folder, so nothing else clears a killed run's
                for old in glob.glob(os.path.join(glob.escape(self.root), "pad_project_*")):
                    shutil.rmtree(old, ignore_errors=True)
            self._work = pad_temp.mkdtemp(prefix="pad_project_", dir=self.root)
        folder, to, keep = os.path.join(self._work, lvl), where(self.mfr), None
        out = folder + ".zip"
        quiet = lambda *a, **k: None                    # noqa: E731
        if lvl == "full":
            man, folder, keep = PB.assemble_kept(self.project, folder, replaced=replaced_rels(self.project), log=quiet)
        else:
            man = PB.assemble_settings(self.project, folder, log=self.log, elsewhere=True, where=to,
                                       dirs=PB.SETTINGS_DIRS + _DIRS.get(slot(self.mfr), ()))
        try:
            return self._finish(lvl, folder, out, man, to, keep)
        finally:
            if keep is not None:                        # the project's kept bundle: let go, not removed
                keep.close()
            else:
                shutil.rmtree(folder, ignore_errors=True)

    def _finish(self, lvl, folder, out, man, to, keep):
        """:meth:`_build`, from the project's bundle in *folder* (*keep*: core/kept_bundle) to the packed one *out*."""
        from . import title_modes as TM
        words = PB.personal_words()
        clean = set() if keep is None else keep.clean(words)    # each piece is searched once, not at every look
        n = 0
        plain = dict(man)
        try:
            n = _add_modes(self.project, self.mfr, self.source, folder, man)
            why = ""
            if n:
                PB._write_json(os.path.join(folder, PB.MANIFEST), man)
                why = PB.privacy_problems(folder, words, clean)
        except Exception as e:                          # noqa: BLE001 - the settings still go
            n, why = 0, str(e)
        if why:
            self.log("The modes were not put in the %s for PAD: %s" % (to, why), "warning")
            man, n = plain, 0
            used = {e["piece"] for e in (man.get("files") or []) + (man.get("outside") or [])}
            for name in os.listdir(folder):
                if name != PB.MANIFEST and name not in used:
                    os.remove(os.path.join(folder, name))
        if lvl == "standard" and not n and not man.get("settings") and not PB.carries_files(man):
            self._made[lvl] = None                      # nothing PAD would give back: the output stays as it was
            return None
        man["maker"], man["level"] = _key(self.mfr), lvl
        if slot(self.mfr) != _key(self.mfr):
            man["era"] = slot(self.mfr)
        man.update(self.said)
        if self.source and os.path.isfile(self.source):
            man["original"] = {"name": os.path.basename(self.source), "size": os.path.getsize(self.source)}
        PB._write_json(os.path.join(folder, PB.MANIFEST), man)
        why = PB.privacy_problems(folder, words, clean)
        if why and man.pop("original", None):           # a card saved under its owner's name
            PB._write_json(os.path.join(folder, PB.MANIFEST), man)
            why = PB.privacy_problems(folder, words, clean)
        if why:
            raise PB.BundleError(why)
        pack(folder, out)
        man["modes"] = len(((man.get(TM.RECORD_KEY) or {}).get("names")) or ()) + (
            _video_modes(man) if _DIRS.get(slot(self.mfr)) else 0)
        self._made[lvl] = (out, man)
        return self._made[lvl]

    def packed(self, room=None):
        """The packed bundle's path, or None. *room*: the bytes there is space for (None: no limit). A whole project
        that does not fit goes as its settings, those that do not are left out. Never fails a Write: the log says."""
        lvl, to = level(self.project), where(self.mfr)
        if lvl != "full":
            from . import kept_bundle
            kept_bundle.drop(self.project)              # the whole project no longer goes: gigabytes for nothing
        for at in {"full": ("full", "standard"), "standard": ("standard",)}.get(lvl, ()):
            try:
                got = self._build(at)
            except Exception as e:                      # noqa: BLE001
                self.log("The %s was not put in the %s for PAD: %s"
                         % ("whole project" if at == "full" else "project", to, e), "warning")
                continue
            if got is None:
                return None
            out, man = got
            size = os.path.getsize(out)
            if room is not None and size > room:
                self.log("The %s and the %s has %s to spare, so %s." % (
                    ("whole project needs " if at == "full" else "project's settings need ") + PB._size_words(size), to,
                    PB._size_words(room) if room > 0 else "nothing",
                    "only its settings go on (Standard)" if at == "full" else "nothing goes on for PAD"), "warning")
                continue
            modes = man.get("modes") or 0
            self.log("Put in the %s for PAD: %s%s, %s." % (
                to, "the whole project" if at == "full" else "%d setting(s)" % len(man.get("settings") or ()),
                " and %d mode(s)" % modes if modes else "", PB._size_words(size)), "info")
            return out
        return None

    # -- the two simple containers, whole
    def tail(self, path):
        """Put it after the end of the tar *path*. Returns whether anything went on."""
        got = self.packed()
        if got:
            append_tail(path, got)
        return bool(got)

    def member(self, path, arcname=NAME):
        """Put it into the zip *path*. Returns whether anything went in."""
        got = self.packed()
        if got:
            add_member(path, got, arcname)
        return bool(got)


# ---- putting it back -----------------------------------------------------------------------
def bring_back(mfr, path, project, source="", log=None):
    """The project the card, update or stash *path* carries, laid over *project*, freshly extracted. Returns its
    manifest."""
    with tempfile.TemporaryDirectory(prefix="pad_project_") as tmp:
        folder = os.path.join(tmp, "bundle")
        read(mfr, path, folder)
        return restore(folder, project, mfr, source, log=log)


def restore(bundle_dir, project, mfr, source="", log=None):
    """Lay the project in *bundle_dir* over *project*, freshly extracted: its settings (Standard) or all of it (Full),
    and the title's modes beside the person's own on this PC."""
    log = log or (lambda *a, **k: None)
    man = PB.read_manifest(bundle_dir)
    if _other_system(mfr, man):
        raise PB.BundleError("the project in it was made for another pinball system")
    if man.get("kind") == "settings":
        PB.restore_settings(bundle_dir, project, log=log, elsewhere=True, where=where(mfr))
    else:
        PB.restore_files(bundle_dir, project, log=log)
    back = _modes_back(bundle_dir, man, project, mfr, source, log)
    if slot(mfr) == "spike1" and (back or _video_modes(man)):  # parity: dispatch, only there are they in the program
        from . import staged_changes
        data = staged_changes.load(project)
        data[CAME_WITH_MODES] = True
        staged_changes.save(project, data)
    return man


def _video_modes(man):
    """How many video modes the project of the manifest *man* holds."""
    return sum(bool(re.match(r"modes/[^/]+/video_mode\.json$", str(e.get("rel")))) for e in man.get("files") or ())


def _modes_back(bundle_dir, man, project, mfr, source, log):
    """Put the title's modes back beside the person's own. Returns whether the title has them now."""
    from . import title_modes as TM
    rec = man.get(TM.RECORD_KEY)
    if not isinstance(rec, dict) or not isinstance(rec.get("files"), list):
        return False
    with tempfile.TemporaryDirectory(prefix="pad_project_") as tmp:
        for f in rec["files"]:
            if not isinstance(f, dict) or not TM.may_travel(f.get("path")) or not PB._PIECE.match(str(f.get("piece"))):
                continue
            src = os.path.join(bundle_dir, f["piece"])
            if os.path.isfile(src):
                TM._copy(src, TM._path(tmp, f["path"]))
        try:
            home = TM.home_for(mfr, project, rec, source)
            res = TM.put(home, rec, tmp, groups=rec.get("groups"))
        except (TM.TitleModesError, OSError) as e:
            log(str(e), "warning")
            return False
        for line in TM.result_lines(rec, res):
            log(line, "info")
        kept = res["kept"] + res["left_out"]
        if kept:                                        # the person's own stay; the other version is not lost
            to = os.path.join(project, "Restored files", TM.DIR_NAME)
            for rel in kept:
                TM._copy(TM._path(tmp, rel), TM._path(to, rel))
            log("The %s's own version of them is in %s." % (where(mfr), to), "info")
    return True
