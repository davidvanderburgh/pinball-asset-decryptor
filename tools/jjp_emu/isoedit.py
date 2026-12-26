#!/usr/bin/env python3
"""Change files inside an install ISO without writing the ISO again (PAD-2454).

A Jersey Jack multi-boot ISO is ~13 GB, nearly all of it the two games' packed roots.
xorriso can only write a whole new one, so changing one game used to cost all 13 GB.
This edits the file in place:

    ed = IsoEdit(path)
    ed.remove("/home/partimag/img/sda5.ext4-ptcl-img.gz.aa")
    ed.put([("/home/partimag/img/sda5.ext4-ptcl-img.gz.aa", Source(other_iso, offset, size))])
    ed.commit()

``put`` writes the data into space no file uses (the holes removed files left, then the end)
and ``commit`` writes both directory trees (Rock Ridge and Joliet) and their path tables into
free space too, then flips the volume descriptors to them in one small write.  So the ISO
reads as the OLD one until the flip and as the NEW one after it, whatever stops the run in
between; ``remove`` + ``commit`` first is how a caller gives up the old data's space.

What it relies on, checked on the stock JJP ISOs and on what xorriso writes from them: both
trees point at the same file extents, the boot records are El Torito images the catalog
names (never moved here), and the isohybrid MBR has one partition, sector 0 to the volume's
end, with no GPT.  Anything else is refused before a byte is written.

Standard library only; no mount, no root, runs on Windows too.
"""
import collections
import concurrent.futures
import errno
import hashlib
import os
import struct
import threading
import time

SECTOR = 2048
CHUNK = 1 << 20
#: 64 KB at a time (xorriso's) goes through WSL's drive share at ~93 MB/s; four threads of
#: 1 MB each at ~580 MB/s, and eight are no faster
WRITERS = 4
#: xorriso and mkisofs pad an ISO's end by 150 sectors: drives read ahead past the volume
PAD_SECTORS = 150
#: xorriso leaves a copy of the descriptors here ("sbsector" of session 1)
COPY_AT = 48


class IsoError(Exception):
    pass


Source = collections.namedtuple("Source", "path offset size")


def file_source(path):
    return Source(path, 0, os.path.getsize(path))


def _sectors(n):
    return (n + SECTOR - 1) // SECTOR


def _both32(n):
    return struct.pack("<I", n) + struct.pack(">I", n)


def _stamp7(t):
    g = time.gmtime(t)
    return bytes([g.tm_year - 1900, g.tm_mon, g.tm_mday, g.tm_hour, g.tm_min, g.tm_sec, 0])


def _susp(rec):
    """The system-use entries [(signature, offset in rec, length)] of a directory record."""
    n = rec[32]
    o = 33 + n + (1 - n % 2)
    out = []
    while o + 4 <= len(rec):
        ln = rec[o + 2]
        if ln < 4 or o + ln > len(rec):
            break
        out.append((bytes(rec[o:o + 2]), o, ln))
        o += ln
    return out


class Rec:
    """One name in one tree: its raw directory record, and the folder behind it when it is one."""
    __slots__ = ("raw", "name", "node")

    def __init__(self, raw, name, node=None):
        self.raw, self.name, self.node = bytearray(raw), name, node

    lba = property(lambda s: struct.unpack_from("<I", s.raw, 2)[0])
    size = property(lambda s: struct.unpack_from("<I", s.raw, 10)[0])
    ident = property(lambda s: bytes(s.raw[33:33 + s.raw[32]]))

    def aim(self, lba, size):
        self.raw[2:10] = _both32(lba)
        self.raw[10:18] = _both32(size)


class Node:
    """A folder: its own '.' and '..' records and what is in it."""
    __slots__ = ("dot", "dotdot", "recs", "lba", "size")

    def __init__(self, dot, dotdot):
        self.dot, self.dotdot, self.recs, self.lba, self.size = dot, dotdot, [], 0, 0

    def packed_size(self):
        used = 0
        for r in [self.dot, self.dotdot] + self.recs:
            n = len(r.raw)
            if used % SECTOR + n > SECTOR:
                used = _sectors(used) * SECTOR
            used += n
        return _sectors(used) * SECTOR

    def packed(self):
        out = bytearray()
        for r in [self.dot, self.dotdot] + self.recs:
            if len(out) % SECTOR + len(r.raw) > SECTOR:
                out += bytes(-len(out) % SECTOR)
            out += r.raw
        out += bytes(-len(out) % SECTOR)
        return bytes(out)

    def walk(self, path=""):
        """Every record under here: ``(path, rec)``."""
        for r in self.recs:
            p = path + "/" + r.name
            yield p, r
            if r.node is not None:
                yield from r.node.walk(p)


def _iso_sort_key(ident):
    """ECMA-119 9.3: the file name padded with spaces, then the extension."""
    body = ident.split(b";", 1)[0]
    name, _dot, ext = body.partition(b".")
    return name.ljust(40), ext.ljust(40)


class Tree:
    """One volume descriptor and the directory tree under it."""

    def __init__(self, ed, sector, joliet):
        self.sector, self.joliet = sector, joliet
        self.vd = bytearray(ed.read_at(sector * SECTOR, SECTOR))
        if struct.unpack_from("<H", self.vd, 128)[0] != SECTOR:
            raise IsoError("%s does not use 2048 byte sectors" % ed.path)
        root = self.vd[156:190]
        self.root = self._load(ed, struct.unpack_from("<I", root, 2)[0], struct.unpack_from("<I", root, 10)[0], 0)
        self.tables = self._table_extents()

    def _table_extents(self):
        size = struct.unpack_from("<I", self.vd, 132)[0]
        lbas = [struct.unpack_from("<I", self.vd, o)[0] for o in (140, 144)]
        lbas += [struct.unpack_from(">I", self.vd, o)[0] for o in (148, 152)]
        return [(lba, _sectors(size)) for lba in lbas if lba]

    def _name(self, raw):
        if self.joliet:
            return bytes(raw[33:33 + raw[32]]).decode("utf-16-be", "replace").split(";", 1)[0]
        nm, found = b"", False
        for sig, o, ln in _susp(raw):
            if sig == b"NM":
                nm += raw[o + 5:o + ln]
                found = True
            elif sig in (b"CL", b"PL", b"RE"):
                raise IsoError("this ISO moves deep folders around (Rock Ridge relocation), which is not handled")
        if found:
            return nm.decode("utf-8", "surrogateescape")
        return bytes(raw[33:33 + raw[32]]).decode("latin-1").split(";", 1)[0].rstrip(".")

    def _load(self, ed, lba, size, depth):
        if depth > 32:
            raise IsoError("%s: its folders go round in a circle" % ed.path)
        data = ed.read_at(lba * SECTOR, size)
        if len(data) < size:
            raise IsoError("%s is cut short" % ed.path)
        recs, o = [], 0
        while o < size:
            n = data[o]
            if n == 0:
                o = (o // SECTOR + 1) * SECTOR
                continue
            if n < 34 or o + n > size:
                raise IsoError("%s: a folder in it is damaged" % ed.path)
            recs.append(data[o:o + n])
            o += n
        if len(recs) < 2:
            raise IsoError("%s: a folder in it is damaged" % ed.path)
        node = Node(Rec(recs[0], "."), Rec(recs[1], ".."))
        node.lba, node.size = lba, size
        for raw in recs[2:]:
            r = Rec(raw, self._name(raw))
            if raw[25] & 2:
                r.node = self._load(ed, r.lba, r.size, depth + 1)
            node.recs.append(r)
        return node

    # ---- names
    def find(self, path):
        """The Rec at *path*, or None."""
        node, rec = self.root, None
        for part in [p for p in path.split("/") if p]:
            if node is None:
                return None
            rec = next((r for r in node.recs if r.name == part), None)
            if rec is None:
                return None
            node = rec.node
        return rec

    def folder(self, path):
        if not path.strip("/"):
            return self.root
        rec = self.find(path)
        return rec.node if rec is not None else None

    def _ident(self, node, name, is_dir):
        if self.joliet:
            raw = name.encode("utf-16-be")
            if len(raw) > 128:
                raise IsoError("the name %s is too long for an ISO" % name)
            return raw
        body, _dot, ext = name.rpartition(".") if "." in name and not is_dir else (name, "", "")
        clean = lambda s: "".join(c if c.isascii() and c.isalnum() else "_" for c in s).upper()
        body, ext = clean(body), clean(ext)[:12]
        room = 30 - len(ext)
        taken = set(r.ident for r in node.recs)
        for n in range(1000):
            tail = "" if n == 0 else "%03d" % n
            stem = body[:room - len(tail)] + tail
            ident = stem.encode() if is_dir else ("%s.%s;1" % (stem, ext)).encode()
            if ident not in taken:
                return ident
        raise IsoError("no free ISO name for %s" % name)

    def _record(self, ident, name, flags, mode, links, when):
        """A new directory record, shaped as xorriso writes them (PX TF NM in the Rock Ridge tree)."""
        raw = bytearray(33) + ident
        raw[18:25] = _stamp7(when)
        raw[25] = flags
        raw[28:32] = struct.pack("<H", 1) + struct.pack(">H", 1)
        raw[32] = len(ident)
        if len(raw) % 2:
            raw += b"\0"
        if not self.joliet:
            raw += b"PX" + bytes([36, 1]) + _both32(mode) + _both32(links) + _both32(0) + _both32(0)
            raw += b"TF" + bytes([26, 1, 0x0E]) + _stamp7(when) * 3
            if name is not None:
                nm = name.encode("utf-8", "surrogateescape")
                if len(nm) > 120:
                    raise IsoError("the name %s is too long for an ISO" % name)
                raw += b"NM" + bytes([5 + len(nm), 1, 0]) + nm
            if len(raw) % 2:
                raw += b"\0"
        if len(raw) > 254:
            raise IsoError("the name %s is too long for an ISO" % name)
        raw[0] = len(raw)
        return bytes(raw)

    def _insert(self, node, rec):
        key = (lambda r: r.ident) if self.joliet else (lambda r: _iso_sort_key(r.ident))
        node.recs.append(rec)
        node.recs.sort(key=key)                 # stable, and the rest are in this order already

    def add_file(self, path, lba, size, mode, when):
        folder, _s, name = path.rpartition("/")
        node = self.make_folder(folder, when)
        node.recs = [r for r in node.recs if r.name != name]
        rec = Rec(self._record(self._ident(node, name, False), name, 0, 0o100000 | mode, 1, when), name)
        rec.aim(lba, size)
        self._insert(node, rec)

    def make_folder(self, path, when):
        node = self.root
        for part in [p for p in path.split("/") if p]:
            rec = next((r for r in node.recs if r.name == part), None)
            if rec is None:
                sub = Node(Rec(self._record(b"\0", None, 2, 0o040755, 2, when), "."),
                           Rec(self._record(b"\1", None, 2, 0o040755, 2, when), ".."))
                rec = Rec(self._record(self._ident(node, part, True), part, 2, 0o040755, 2, when), part, sub)
                self._insert(node, rec)
            elif rec.node is None:
                raise IsoError("%s is a file" % part)
            node = rec.node
        return node

    def drop(self, path):
        """True when *path* (a file, or a folder with everything in it) was there."""
        folder, _s, name = path.rstrip("/").rpartition("/")
        node = self.folder(folder)
        if node is None:
            return False
        kept = [r for r in node.recs if r.name != name]
        gone = len(kept) != len(node.recs)
        node.recs = kept
        return gone

    # ---- laying it out again
    def _folders(self):
        """Path-table order: level by level, each level in its parents' order, then by name."""
        level = [(self.root, 1, b"\0")]
        out = []
        while level:
            nxt = []
            for node, parent, ident in level:
                out.append((node, parent, ident))
                num = len(out)
                nxt += [(r.node, num, r.ident) for r in node.recs if r.node is not None]
            level = nxt
        return out

    def layout_size(self):
        """Sectors the tree takes: every folder and the two path tables."""
        folders = self._folders()
        table = sum(8 + len(i) + len(i) % 2 for _n, _p, i in folders)
        return sum(_sectors(n.packed_size()) for n, _p, _i in folders) + 2 * _sectors(table)

    def lay_out(self, lba):
        """The tree's bytes for sector *lba* on, and the descriptor that points at it."""
        folders = self._folders()
        at = lba
        for node, _p, _i in folders:
            node.size = node.packed_size()
            node.lba = at
            at += _sectors(node.size)

        def aim(node, parent):
            node.dot.aim(node.lba, node.size)
            node.dotdot.aim(parent.lba, parent.size)
            for r in node.recs:
                if r.node is not None:
                    r.aim(r.node.lba, r.node.size)
                    aim(r.node, node)
        aim(self.root, self.root)
        blob = bytearray()
        for node, _p, _i in folders:
            blob += node.packed()
        tables = []
        for e in ("<", ">"):
            t = bytearray()
            for node, parent, ident in folders:
                t += bytes([len(ident), 0]) + struct.pack(e + "IH", node.lba, parent) + ident + bytes(len(ident) % 2)
            tables.append(bytes(t))
        size = len(tables[0])
        vd = bytearray(self.vd)
        vd[158:166] = _both32(self.root.lba)
        vd[166:174] = _both32(self.root.size)
        vd[132:140] = _both32(size)
        vd[140:148] = struct.pack("<II", at, 0)
        vd[148:156] = struct.pack(">II", at + _sectors(size), 0)
        for t in tables:
            blob += t + bytes(-len(t) % SECTOR)
        return bytes(blob), vd

    def extents(self):
        """Every (sector, count) the tree uses: its folders, path tables and files."""
        out = [(self.root.lba, _sectors(self.root.size))] + list(self.tables)
        for r in [self.root.dot] + [r for _p, r in self.root.walk()]:
            for sig, o, _ln in _susp(r.raw) if not self.joliet else ():
                if sig == b"CE":
                    out.append((struct.unpack_from("<I", r.raw, o + 4)[0], 1))
        for _p, r in self.root.walk():
            out.append((r.node.lba, _sectors(r.node.size)) if r.node is not None else (r.lba, _sectors(r.size)))
        return [(a, n) for a, n in out if n]


class IsoEdit:
    """An ISO file open for reading and, unless ``readonly``, for changing in place."""

    def __init__(self, path, readonly=False):
        self.path, self.readonly = os.path.abspath(path), readonly
        self._f = open(self.path, "rb" if readonly else "r+b", buffering=0)
        try:
            self._read()
        except Exception:
            self._f.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def close(self):
        self._f.close()

    def read_at(self, offset, n):
        self._f.seek(offset)
        out = b""
        while len(out) < n:
            b = self._f.read(n - len(out))
            if not b:
                break
            out += b
        return out

    def _write_at(self, offset, data):
        self._f.seek(offset)
        view = memoryview(data)
        while view:
            view = view[write_some(self._f, view):]

    def _read(self):
        rr = jo = boot = None
        sec = 16
        while True:
            d = self.read_at(sec * SECTOR, SECTOR)
            if len(d) < SECTOR or d[1:6] != b"CD001":
                raise IsoError("%s is not an ISO" % self.path)
            if d[0] == 255:
                break
            if d[0] == 0 and d[7:30] == b"EL TORITO SPECIFICATION":
                boot = struct.unpack_from("<I", d, 71)[0]
            elif d[0] == 1 and rr is None:
                rr = sec
            elif d[0] == 2 and d[88:91] in (b"%/@", b"%/C", b"%/E"):
                jo = sec
            sec += 1
            if sec > 32:
                raise IsoError("%s: too many volume descriptors" % self.path)
        if rr is None:
            raise IsoError("%s is not an ISO" % self.path)
        self.first_free = sec + 1
        self.trees = [Tree(self, rr, False)] + ([Tree(self, jo, True)] if jo else [])
        # xorriso's copy of the descriptors, kept in step with the real ones
        self.copy_at = COPY_AT if self.first_free <= COPY_AT and \
            self.read_at(COPY_AT * SECTOR, 7) == b"\x01CD001\x01" else None
        self.fixed = [(0, self.first_free)]
        if self.copy_at:
            self.fixed.append((COPY_AT, self.first_free - 16))
        self.boot = []
        self.catalog = boot
        if boot is not None:
            self.boot = self._boot_images(boot)
            self.fixed += [(boot, 1)] + self.boot
        self.mbr = self._check_mbr()
        self.live = self._used()                 # what the ISO on the drive points at right now

    def _boot_images(self, catalog):
        d, out = self.read_at(catalog * SECTOR, SECTOR), []
        for o in range(0, SECTOR, 32):
            if d[o] == 0x88:
                count, lba = struct.unpack_from("<HI", d, o + 6)
                size = max(1, _sectors(count * 512))
                # the file it is part of may be longer than the part the BIOS loads
                size = max([size] + [_sectors(r.size) for _p, r in self.trees[0].root.walk()
                                     if r.node is None and r.lba == lba])
                out.append((lba, size))
        return out

    def _check_mbr(self):
        """True when sector 0 is an isohybrid MBR whose one partition is the volume."""
        d = self.read_at(0, 520)
        if d[510:512] != b"\x55\xaa":
            return False
        if d[512:520] == b"EFI PART":
            raise IsoError("%s carries a GPT partition table, which is not handled" % self.path)
        parts = [d[446 + 16 * i:462 + 16 * i] for i in range(4)]
        if any(any(p) for p in parts[1:]) or struct.unpack_from("<I", parts[0], 8)[0] != 0:
            raise IsoError("%s carries a partition table that is not the usual one" % self.path)
        return any(parts[0]) and struct.unpack_from("<I", parts[0], 12)[0] > 1

    # ---- what is in it
    def files(self):
        """``OrderedDict {path: (offset, size)}`` in the Rock Ridge tree's names."""
        return collections.OrderedDict((p, (r.lba * SECTOR, r.size)) for p, r in self.trees[0].root.walk()
                                       if r.node is None)

    def exists(self, path):
        return self.trees[0].find(path) is not None

    def source(self, path):
        """A Source for a file inside this ISO."""
        r = self.trees[0].find(path)
        if r is None or r.node is not None:
            raise IsoError("%s holds no %s" % (self.path, path))
        return Source(self.path, r.lba * SECTOR, r.size)

    def read(self, path):
        """A small file's bytes, or None when it is not there."""
        r = self.trees[0].find(path)
        return self.read_at(r.lba * SECTOR, r.size) if r is not None and r.node is None else None

    def is_boot(self, path):
        """Whether *path* is one of the files the machine boots from (never moved)."""
        r = self.trees[0].find(path)
        return r is not None and any(lba <= r.lba < lba + n for lba, n in self.boot)

    def catalog_path(self):
        """The boot catalog's own file, when the ISO shows it as one: it says where this ISO's boot files are."""
        return next((p for p, r in self.trees[0].root.walk() if r.node is None and r.lba == self.catalog), None)

    # ---- space
    def _used(self):
        out = list(self.fixed)
        for t in self.trees:
            out += t.extents()
        return _merge(out)

    def holes(self):
        """Free runs ``[(sector, count)]`` before the end, and the end: free is what neither the
        ISO on the drive nor the changes made since point at."""
        used = _merge(self.live + self._used())
        out, at = [], self.first_free
        for a, n in used:
            if a > at:
                out.append((at, a - at))
            at = max(at, a + n)
        return out, at

    def hole_bytes(self):
        return sum(n for _a, n in self.holes()[0]) * SECTOR

    def _claim(self, counts):
        """Room for each of *counts* sectors: the smallest hole it fits, else the end."""
        holes, end = self.holes()
        out = {}
        # the big ones first, so a small one never spoils the only hole a big one fits
        for i in sorted(range(len(counts)), key=lambda i: -counts[i]):
            n = counts[i]
            fit = [h for h in holes if h[1] >= n]
            if fit and n:
                h = min(fit, key=lambda x: (x[1], x[0]))
                holes.remove(h)
                if h[1] > n:
                    holes.append((h[0] + n, h[1] - n))
                out[i] = h[0]
            else:
                out[i] = end
                end += n
        return [out[i] for i in range(len(counts))]

    def claim(self, sizes):
        """Where files of *sizes* bytes would go, and how big the ISO would be then (no write)."""
        lbas = self._claim([_sectors(s) for s in sizes])
        end = max([self.holes()[1]] + [a + _sectors(s) for a, s in zip(lbas, sizes)])
        return lbas, self._file_size(end)

    @staticmethod
    def _file_size(end):
        return (end + PAD_SECTORS + 31) // 32 * 32 * SECTOR

    # ---- changing it
    def remove(self, path):
        """Take a file or a folder out of both trees (its space is free after the next commit)."""
        return any([t.drop(path) for t in self.trees])

    def put(self, items, progress=None, workers=WRITERS, mode=0o644):
        """Write ``[(path, Source or bytes[, mode])]`` into free space and name them (replacing
        what had the name).  -> ``{path: sha256}`` of what was written.  Not live until commit."""
        items = [(it[0], it[1], it[2] if len(it) > 2 else mode) for it in items]
        sizes = [len(s) if isinstance(s, (bytes, bytearray)) else s.size for _p, s, _m in items]
        for (p, _s, _m), n in zip(items, sizes):
            if n >= 4 << 30:
                raise IsoError("%s is 4 GiB or more, too big for a USB stick" % p)
        lbas = self._claim([_sectors(n) for n in sizes])
        shas = self.write([(lba * SECTOR, s) for lba, (_p, s, _m) in zip(lbas, items)], progress, workers)
        when = time.time()
        for (p, _s, m), n, lba in zip(items, sizes, lbas):
            for t in self.trees:
                t.add_file(p, lba if n else 0, n, m, when)
        return collections.OrderedDict((p, h) for (p, _s, _m), h in zip(items, shas))

    def write(self, jobs, progress=None, workers=WRITERS):
        """``[(offset, Source or bytes)]`` written, several at once, a sha256 of each returned."""
        return run_copies(jobs, self.path, progress, workers)

    def commit(self):
        """Make the changes the ISO's own: the trees into free space, flushed, then the flip."""
        sizes = [t.layout_size() for t in self.trees]
        lba = self._claim([sum(sizes)])[0]
        blobs, vds, at = [], [], lba
        for t, n in zip(self.trees, sizes):
            blob, vd = t.lay_out(at)
            if len(blob) != n * SECTOR:
                raise IsoError("a folder of %s did not lay out as measured" % self.path)
            blobs.append(blob)
            vds.append(vd)
            at += n
        for t, vd in zip(self.trees, vds):
            t.vd = vd
            t.tables = t._table_extents()
        new = self._used()
        end = max(a + n for a, n in new)
        size = self._file_size(end)
        self._write_at(lba * SECTOR, b"".join(blobs))
        if os.fstat(self._f.fileno()).st_size < size:
            self._f.truncate(size)
        os.fsync(self._f.fileno())
        first = self.trees[0].sector
        block = bytearray(self.read_at(first * SECTOR, (self.first_free - first) * SECTOR))
        for t, vd in zip(self.trees, vds):
            vd[80:88] = _both32(end)
            t.vd = vd
            o = (t.sector - first) * SECTOR
            block[o:o + SECTOR] = vd
        self._write_at(first * SECTOR, block)                        # the flip
        os.fsync(self._f.fileno())
        if self.copy_at:
            self._write_at(self.copy_at * SECTOR, block)
        if self.mbr:
            self._write_at(446 + 12, struct.pack("<I", end * 4))
        self.live = new
        if os.fstat(self._f.fileno()).st_size != size:
            # past the volume: old data, then the pad as zeros
            self._f.truncate(end * SECTOR)
            self._f.truncate(size)
        os.fsync(self._f.fileno())

    def compact(self, slack=0, progress=None):
        """Move files from the end down into the holes until no more than *slack* bytes are free,
        a commit after each round, so a stop loses nothing.  -> bytes moved."""
        moved = 0
        while True:
            holes, _end = self.holes()
            if sum(n for _a, n in holes) * SECTOR <= slack:
                return moved
            batch, seen = [], set()
            rows = sorted(((r.lba, r.size, p) for p, r in self.trees[0].root.walk() if r.node is None and r.size),
                          reverse=True)
            for lba, size, p in rows:
                if lba in seen or self.is_boot(p) or len(batch) == WRITERS:
                    continue
                n = _sectors(size)
                fit = [h for h in holes if h[1] >= n and h[0] + n <= lba]
                if not fit:
                    continue
                h = min(fit, key=lambda x: x[0])
                holes.remove(h)
                if h[1] > n:
                    holes.append((h[0] + n, h[1] - n))
                seen.add(lba)
                batch.append((lba, size, h[0]))
            if not batch:
                return moved
            base = moved
            self.write([(to * SECTOR, Source(self.path, lba * SECTOR, size)) for lba, size, to in batch],
                       (lambda n: progress(base + n)) if progress else None)
            to = {lba: t for lba, _s, t in batch}
            for t in self.trees:
                for _p, r in t.root.walk():
                    if r.node is None and r.size and r.lba in to:
                        r.aim(to[r.lba], r.size)
            self.commit()
            moved += sum(s for _l, s, _t in batch)


def _merge(extents):
    out = []
    for a, n in sorted(extents):
        if out and a <= out[-1][0] + out[-1][1]:
            out[-1][1] = max(out[-1][1], a + n - out[-1][0])
        else:
            out.append([a, n])
    return [tuple(x) for x in out]


def _pieces_of(jobs):
    """*jobs* cut into CHUNKs, in order: ``(job, where to, source, where from, length)``."""
    for i, (offset, src) in enumerate(jobs):
        size = len(src) if isinstance(src, (bytes, bytearray)) else src.size
        for at in range(0, size, CHUNK):
            yield i, offset + at, src, at, min(CHUNK, size - at)


#: how long a read or write the system has no memory for right now is tried again, and in what pieces
NO_MEMORY_WAIT, SMALL = 120.0, 128 << 10


def patiently(call, view, stop=None):
    """``call(view)``, tried again in small pieces while the system says it has no memory for it (PAD-2500).

    WSL's bridge to a Windows drive needs its buffers in one stretch of memory, and on a busy computer it answers
    "Cannot allocate memory" for a moment.  One such answer used to end an update half way."""
    end, pause = time.monotonic() + NO_MEMORY_WAIT, 0.05
    while True:
        try:
            return call(view)
        except OSError as e:
            if e.errno != errno.ENOMEM or time.monotonic() > end or (stop is not None and stop.is_set()):
                raise
        view = view[:SMALL]
        time.sleep(pause)
        pause = min(2.0, pause * 2)


def write_some(f, view, stop=None):
    """How much of *view* the raw file *f* took, waiting out a moment without memory."""
    return patiently(f.write, view, stop)


def run_copies(jobs, out, progress=None, workers=WRITERS):
    """``[(offset in out, Source or bytes)]`` copied by *workers* threads -> their sha256s in
    order.  ``out`` None only reads and hashes.  Ctrl+C stops every thread before it returns.

    The threads take turns chunk by chunk, so the data goes out nearly in order: a hard drive
    is not sent back and forth, and a file that grows is not filled with zeros first (Windows
    does that before any write far past the end)."""
    shas = [hashlib.sha256() for _ in jobs]
    todo = enumerate(_pieces_of(jobs))
    stop, take, turn = threading.Event(), threading.Lock(), threading.Condition()
    state = {"next": 0, "done": 0}

    def work():
        files, buf = {}, bytearray(CHUNK)
        w = open(out, "r+b", buffering=0) if out is not None else None
        try:
            while not stop.is_set():
                with take:
                    num, (i, to, src, at, n) = next(todo, (None, (None,) * 5))
                if num is None:
                    return
                if isinstance(src, (bytes, bytearray)):
                    view = memoryview(src)[at:at + n]
                else:
                    if src.path not in files:
                        files[src.path] = open(src.path, "rb", buffering=0)
                    files[src.path].seek(src.offset + at)
                    view, got = memoryview(buf)[:n], 0
                    while got < n:
                        k = patiently(files[src.path].readinto, view[got:], stop)
                        if not k:
                            raise IsoError("%s ends too soon" % src.path)
                        got += k
                with turn:
                    while state["next"] != num:
                        if stop.is_set():
                            return
                        turn.wait(0.5)
                shas[i].update(view)            # in order, and outside the lock: no one else's turn yet
                with turn:
                    state["next"] = num + 1
                    turn.notify_all()
                if w is not None:
                    w.seek(to)
                    part = view
                    while part:
                        part = part[write_some(w, part, stop):]
                with take:
                    state["done"] += n
        except BaseException:
            stop.set()
            raise
        finally:
            for f in list(files.values()) + ([w] if w is not None else []):
                f.close()

    pool = concurrent.futures.ThreadPoolExecutor(max(1, workers))
    try:
        waiting = set(pool.submit(work) for _ in range(max(1, workers)))
        while waiting:
            finished, waiting = concurrent.futures.wait(waiting, timeout=0.5,
                                                        return_when=concurrent.futures.FIRST_EXCEPTION)
            for f in finished:
                f.result()
            if progress is not None:
                progress(state["done"])
        return [h.hexdigest() for h in shas]
    finally:
        stop.set()
        pool.shutdown(wait=True)


def hash_sources(sources, progress=None, workers=WRITERS):
    """The sha256 of each Source, several read at once."""
    return run_copies([(0, s) for s in sources], None, progress, workers)
