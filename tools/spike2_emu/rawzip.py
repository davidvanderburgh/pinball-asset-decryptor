#!/usr/bin/env python3
"""rawzip.py - a zip made of other zips' members, moved over still compressed (American Pinball, The Big Lebowski and
the Spooky zips use it: tools/ap_emu, tools/dp_emu, tools/spooky_emu)."""
import os
import struct
import sys
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from mkmulticard import PROGRESS, Refused                           # noqa: E402

CHUNK = 1 << 20


def raw(info):
    """May the member be moved over as it is? (packed the usual way, or not at all, and not locked)"""
    return info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) and not info.flag_bits & 1


def copy_into(zout, zf, info, name, mode, check=False):
    """A member of *zf* into *zout*, a ZipFile being written, still compressed"""
    out = ZipOut(zout.fp)
    out.infos = zout.filelist
    zout.fp.seek(zout.start_dir)
    out.copy(zf, info, name, mode, check)
    zout.start_dir, zout._didModify = zout.fp.tell(), True


def name_of(zf):
    return getattr(zf, "pad_name", None) or os.path.basename(str(zf.filename or "the update"))


class _Info(zipfile.ZipInfo):
    """A member whose name goes out in the bytes it came in with (a maker's zip may say nothing of its encoding)"""
    raw_name = None

    def _encodeFilenameFlags(self):
        return self.raw_name, self.flag_bits


def _raw_name(info):
    return info.orig_filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437")


def _no_zip64(extra):
    """The extra fields without the zip64 one: it is written again when it is needed"""
    out, i = b"", 0
    while i + 4 <= len(extra):
        tag, n = struct.unpack_from("<HH", extra, i)
        if tag != 1:
            out += extra[i:i + 4 + n]
        i += 4 + n
    return out


class ZipOut:
    """A zip made of other zips' members, moved over still compressed, and a few new ones"""

    def __init__(self, w):
        """*w*: the open file the zip goes into (an encrypting one for American Pinball)"""
        self.w = w
        self.infos = []

    def _start(self, name_bytes, flags, src=None):
        zi = _Info(name_bytes.decode("latin-1"), src.date_time if src else time.localtime()[:6])
        zi.raw_name, zi.flag_bits, zi.header_offset = name_bytes, flags, self.w.tell()
        self.infos.append(zi)
        return zi

    def copy(self, zf, info, name=None, mode=None, check=False):
        """The member *info* of the open zip *zf*, under *name*, with the rights *mode*.  *check*: refuse it when what
        it unpacks to is not what the zip says"""
        flags = info.flag_bits & 0x800
        raw = _raw_name(info) if name is None else name.encode("utf-8" if flags else "cp437")
        zi = self._start(raw, flags, info)
        for k in ("compress_type", "CRC", "compress_size", "file_size", "external_attr", "internal_attr",
                  "create_system", "create_version", "extract_version"):
            setattr(zi, k, getattr(info, k))
        zi.extra = b"" if len(info.extra) < 4 or mode is not None else _no_zip64(info.extra)
        if mode is not None:
            zi.create_system, zi.external_attr = 3, (0o100000 | mode) << 16
        plain = zlib.decompressobj(-15) if info.compress_type == zipfile.ZIP_DEFLATED else None
        crc = 0
        self.w.write(zi.FileHeader(None))
        f = zf.fp
        f.seek(info.header_offset)
        head = f.read(30)
        if head[:4] != b"PK\3\4":
            raise Refused("%s: damaged at %s" % (name_of(zf), info.filename))
        f.seek(info.header_offset + 30 + sum(struct.unpack("<HH", head[26:30])))
        left = info.compress_size
        while left:
            data = f.read(min(CHUNK, left))
            if not data:
                raise Refused("%s is cut short at %s" % (name_of(zf), info.filename))
            self.w.write(data)
            left -= len(data)
            if check:
                try:
                    crc = zlib.crc32(plain.decompress(data) if plain else data, crc)
                except zlib.error:
                    crc = -1
                    break
            PROGRESS.add(len(data))
        if check and (crc if not plain or crc < 0 else zlib.crc32(plain.flush(), crc)) != info.CRC:
            raise Refused("%s: damaged at %s" % (name_of(zf), info.filename))

    def add(self, name, data, mode):
        """*data*: bytes, or a file's path"""
        if not isinstance(data, bytes):
            with open(data, "rb") as f:
                data = f.read()
        zi = self._start(name.encode("ascii"), 0)
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        body = c.compress(data) + c.flush()
        zi.compress_type, zi.create_system = zipfile.ZIP_DEFLATED, 3
        zi.CRC, zi.file_size, zi.compress_size = zlib.crc32(data), len(data), len(body)
        zi.external_attr = (0o100000 | mode) << 16
        self.w.write(zi.FileHeader(None))
        self.w.write(body)

    def close(self):
        """The central directory, by zipfile itself"""
        z = zipfile.ZipFile(self.w, "w")
        z.filelist, z.start_dir, z._didModify = self.infos, self.w.tell(), True
        z.close()
        self.w.close()
