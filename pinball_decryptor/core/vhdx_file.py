"""The app's own virtual disk FILES: their block size, made right, and rebuilt
when they were made wrong (PAD-1708).

WHY.  A dynamic VHDX hands space back to Windows a whole BLOCK at a time: a
compact drops only the blocks with nothing left in them.  ``diskpart create
vdisk`` - how the app made its disks until PAD-1708 - gives 32 MB blocks, and
a card store full of reflinked cards frees its space in scattered extents, so
most freed space sits in blocks something else still touches.  Measured on
David's card store on 2026-11-29 (XFS free-space map): 153.7 GB free inside,
76.2 GB of it in wholly free 32 MB blocks - 77.5 GB that no compact could
ever return - against 136.0 GB in wholly free 1 MB blocks.  WSL makes its own
distro disks with 1 MB blocks, and those came back in full.

So the app's disks are created with 1 MB blocks (:func:`create`), and one
made with 32 MB blocks is rebuilt once (:func:`rebuild`): Windows' own
virtual-disk API copies it into a new file with 1 MB blocks, the copy is read
back against the original block by block (:func:`same_content`) before it
replaces it, and the original goes.  Neither needs Administrator.

The reader here is the VHDX format's own (MS-VHDX): headers, region table,
metadata, block allocation table.  It reads fixed and dynamic disks the app
made, never differencing ones.
"""

from __future__ import annotations

import os
import struct
import sys
import uuid

MB = 1024 * 1024
#: what the app's disks are made with: WSL's own distro disks use the same
BLOCK = 1 * MB
#: room left on the drive while a rebuild's copy exists beside the original
MARGIN = 10 * 1024 ** 3

_REGION_BAT = uuid.UUID("2DC27766-F623-4200-9D64-115E9BFD4A08")
_REGION_META = uuid.UUID("8B7CA206-4790-4B9A-B8FE-575F050F886E")
_META_FILEPARAM = uuid.UUID("CAA16737-FA36-4D43-B3B6-33F0AA44E76B")
_META_VSIZE = uuid.UUID("2FA54224-CD1B-4876-B211-5DBED83BF4B8")
_META_LSS = uuid.UUID("8141BF1D-A96F-4709-BA47-F233A8FAAB5F")
_META_PSS = uuid.UUID("CDA348C7-445D-4471-9CC9-E9885251C556")

#: BAT payload block states (MS-VHDX 2.5.1.1)
_FULLY_PRESENT = 6
_PARTIALLY_PRESENT = 7


class VhdxError(OSError):
    pass


class Vhdx:
    """One VHDX file opened for reading: ``block``, ``size`` (virtual),
    ``logical`` / ``physical`` sector sizes, and :meth:`read_block`."""

    def __init__(self, path):
        self.path = path
        self.f = open(path, "rb")
        try:
            self._parse()
        except Exception:
            self.f.close()
            raise

    def close(self):
        self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()

    def _read(self, off, n):
        self.f.seek(off)
        b = self.f.read(n)
        if len(b) != n:
            raise VhdxError("%s: short read at %d" % (self.path, off))
        return b

    def _parse(self):
        if self._read(0, 8) != b"vhdxfile":
            raise VhdxError("%s is not a VHDX file" % self.path)
        heads = []
        for off in (64 * 1024, 128 * 1024):
            h = self._read(off, 80)
            if h[:4] == b"head":
                heads.append(h)
        if not heads:
            raise VhdxError("%s: no header" % self.path)
        head = max(heads, key=lambda h: struct.unpack_from("<Q", h, 8)[0])
        # a log still to replay means the file is not consistent on its own
        # (WSL still holds it, or it was not let go cleanly)
        self.dirty = head[48:64] != bytes(16)
        rt = self._read(192 * 1024, 64 * 1024)
        if rt[:4] != b"regi":
            raise VhdxError("%s: no region table" % self.path)
        regions = {}
        for i in range(struct.unpack_from("<I", rt, 8)[0]):
            e = rt[16 + i * 32:48 + i * 32]
            off, ln = struct.unpack_from("<QI", e, 16)
            regions[uuid.UUID(bytes_le=e[:16])] = (off, ln)
        moff, mlen = regions[_REGION_META]
        m = self._read(moff, mlen)
        items = {}
        for i in range(struct.unpack_from("<H", m, 10)[0]):
            e = m[32 + i * 32:64 + i * 32]
            off, ln = struct.unpack_from("<II", e, 16)
            items[uuid.UUID(bytes_le=e[:16])] = m[off:off + ln]
        self.block, flags = struct.unpack_from("<II", items[_META_FILEPARAM])
        if flags & 2:
            raise VhdxError("%s is a differencing disk" % self.path)
        self.size = struct.unpack_from("<Q", items[_META_VSIZE])[0]
        self.logical = struct.unpack_from("<I", items[_META_LSS])[0]
        self.physical = struct.unpack_from("<I", items[_META_PSS])[0]
        self.chunk_ratio = (1 << 23) * self.logical // self.block
        boff, blen = regions[_REGION_BAT]
        raw = self._read(boff, blen)
        self.bat = struct.unpack_from("<%dQ" % (blen // 8), raw)
        self.blocks = -(-self.size // self.block)

    def entry(self, i):
        return self.bat[i + i // self.chunk_ratio]

    def present(self, i):
        """Block *i* holds data in the file (else it reads as zeros)."""
        st = self.entry(i) & 7
        if st == _PARTIALLY_PRESENT:
            raise VhdxError("%s: partially present block" % self.path)
        return st == _FULLY_PRESENT

    def allocated(self):
        """Bytes of the virtual disk the file stores."""
        return sum(self.block for i in range(self.blocks) if self.present(i))

    def read_block(self, i):
        """Block *i*'s bytes, or None when it reads as zeros."""
        if not self.present(i):
            return None
        n = min(self.block, self.size - i * self.block)
        return self._read((self.entry(i) >> 20) * MB, n)


def block_size(path):
    """The VHDX file's block size in bytes."""
    with Vhdx(path) as v:
        return v.block


def same_content(a, b, progress=None):
    """True when two VHDX files hold the same virtual disk, byte for byte.
    Blocks that read as zeros on one side are compared as zeros."""
    with Vhdx(a) as va, Vhdx(b) as vb:
        if va.dirty or vb.dirty:
            raise VhdxError("a disk was not closed cleanly")
        if va.size != vb.size:
            return False
        big, small = (va, vb) if va.block >= vb.block else (vb, va)
        per = big.block // small.block
        for i in range(big.blocks):
            data = big.read_block(i)
            for j in range(per):
                k = i * per + j
                if k >= small.blocks:
                    break
                other = small.read_block(k)
                if data is None and other is None:
                    continue
                n = min(small.block, small.size - k * small.block)
                mine = (bytes(n) if data is None
                        else data[j * small.block:j * small.block + n])
                if (bytes(n) if other is None else other) != mine:
                    return False
            if progress and i % 256 == 0:
                progress(i, big.blocks)
        return True


# ---------------------------------------------------------------------------
# virtdisk.dll: create (empty or from another disk), no Administrator
# ---------------------------------------------------------------------------

_VENDOR_MS = uuid.UUID("EC984AEC-A0F9-47E9-901F-71415A66345B")
_VHDX = 3


def _virtdisk_create(path, max_bytes=0, source=None, block=BLOCK,
                     logical=0, physical=0):
    if sys.platform != "win32":
        raise VhdxError("virtual disks are made on Windows only")
    import ctypes
    from ctypes import wintypes

    class _GUID(ctypes.Structure):
        _fields_ = [("b", ctypes.c_ubyte * 16)]

    def guid(u):
        g = _GUID()
        ctypes.memmove(g.b, u.bytes_le, 16)
        return g

    class _StorageType(ctypes.Structure):
        _fields_ = [("DeviceId", ctypes.c_uint32), ("VendorId", _GUID)]

    class _V2(ctypes.Structure):
        _fields_ = [("UniqueId", _GUID),
                    ("MaximumSize", ctypes.c_uint64),
                    ("BlockSizeInBytes", ctypes.c_uint32),
                    ("SectorSizeInBytes", ctypes.c_uint32),
                    ("PhysicalSectorSizeInBytes", ctypes.c_uint32),
                    ("ParentPath", ctypes.c_wchar_p),
                    ("SourcePath", ctypes.c_wchar_p),
                    ("OpenFlags", ctypes.c_uint32),
                    ("ParentVirtualStorageType", _StorageType),
                    ("SourceVirtualStorageType", _StorageType),
                    ("ResiliencyGuid", _GUID)]

    class _Params(ctypes.Structure):
        _fields_ = [("Version", ctypes.c_uint32), ("V2", _V2)]

    st = _StorageType(DeviceId=_VHDX, VendorId=guid(_VENDOR_MS))
    p = _Params(Version=2)
    p.V2.UniqueId = guid(uuid.uuid4())
    p.V2.MaximumSize = max_bytes
    p.V2.BlockSizeInBytes = block
    p.V2.SectorSizeInBytes = logical
    p.V2.PhysicalSectorSizeInBytes = physical
    if source:
        p.V2.SourcePath = source
        p.V2.SourceVirtualStorageType = _StorageType(
            DeviceId=_VHDX, VendorId=guid(_VENDOR_MS))
    vd = ctypes.WinDLL("virtdisk")
    k32 = ctypes.WinDLL("kernel32")
    h = wintypes.HANDLE()
    rc = vd.CreateVirtualDisk(ctypes.byref(st), ctypes.c_wchar_p(path), 0,
                              None, 0, 0, ctypes.byref(p), None,
                              ctypes.byref(h))
    if rc:
        raise VhdxError(rc, "could not make the virtual disk %s (Windows "
                            "error %d)" % (path, rc))
    k32.CloseHandle(h)


def create(path, max_mb):
    """An empty expandable VHDX of *max_mb* with 1 MB blocks."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    _virtdisk_create(path, max_bytes=max_mb * MB)


def needs_rebuild(path):
    """True when *path* is a VHDX with blocks bigger than :data:`BLOCK`."""
    try:
        return block_size(path) > BLOCK
    except (OSError, KeyError, struct.error):
        return False


def rebuild(path, free_bytes=None, progress=None):
    """Copy *path* into a 1 MB-block VHDX and put it in its place.

    The file must be free (WSL let go of it).  Returns ``(before, after)``
    file sizes, or None when it was not rebuilt: already 1 MB blocks, or the
    drive has no room for the copy (it needs as much as the file stores).
    Raises :class:`VhdxError` when the copy fails or does not read back the
    same; the original is then untouched."""
    with Vhdx(path) as v:
        if v.block <= BLOCK:
            return None
        if v.dirty:
            raise VhdxError("%s was not let go cleanly" % path)
        need = v.allocated()
        logical, physical = v.logical, v.physical
    if free_bytes is None:
        import shutil
        free_bytes = shutil.disk_usage(os.path.dirname(path)).free
    # the copy, and room left on the drive while it exists
    if free_bytes < need + MARGIN:
        return None
    before = os.path.getsize(path)
    tmp = path + ".rebuild.vhdx"
    if os.path.exists(tmp):
        os.remove(tmp)
    try:
        if progress:
            progress("Rebuilding %s with 1 MB blocks..."
                     % os.path.basename(path))
        _virtdisk_create(tmp, source=path, logical=logical, physical=physical)
        if progress:
            progress("Checking the copy of %s..." % os.path.basename(path))
        if not same_content(path, tmp):
            raise VhdxError("the copy of %s did not read back the same"
                            % path)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass
    return before, os.path.getsize(path)
