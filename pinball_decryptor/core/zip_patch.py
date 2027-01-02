"""A zip written again with a few members changed, in one pass (PAD-2768, PAD-2811).

An update that is a zip (American Pinball's .pkg, other makers' game code)
mostly goes back as it came: one sound changed out of 5000 files.
:class:`ZipPlan` starts from the original zip, is told what to replace, add,
drop or rename, and then writes the whole result front to back:

* an unchanged member goes over as its compressed bytes, with the name bytes,
  date and file mode the maker gave it;
* a replaced or added one is compressed, several at a time.

The output only needs ``write`` and ``tell``, so it can be encrypted on the
way to the disk.  The original may be decrypted on the way in: its bytes are
read on a thread of their own, in the order they lie in the file.

:func:`unchanged` answers which files of a project folder ARE the original
zip's members.  It never takes the baseline's word for it, since a project can
be written against another version's update: the size and CRC of the file must
be the ones in THIS zip.  The CRCs are kept in a sidecar, so that costs
nothing after the first time.
"""

import collections
import json
import os
import queue
import struct
import tempfile
import threading
import time
import zipfile
import zlib

CRC_FILE = ".zipcrc.json"

_CHUNK = 4 << 20                # raw bytes handed from the reader at a time
_QUEUE = 16                     # ... and how many of those wait at most
_READ = 1 << 20
_SPOOL = 8 << 20                # a compressed file larger than this waits on disk, not in memory
_WAIT = 0.2
_CHECKERS = 4                   # threads that unpack the copied members to check them
_UNCHECKED = 64 << 20           # ... and how many of their bytes may wait for that
ZIP64_LIMIT = zipfile.ZIP64_LIMIT
COUNT_LIMIT = zipfile.ZIP_FILECOUNT_LIMIT


class Cancelled(Exception):
    """*cancelled()* went true while the zip was being written."""


class SourceError(Exception):
    """The original zip could not be read where a member was to be copied."""


class _Member:
    __slots__ = ("name", "raw_name", "flag", "order", "info", "data", "path", "stored", "date", "attr", "system",
                 "extra", "comment")

    def size(self):
        """Its weight for the progress bar."""
        if self.info is not None:
            return self.info.compress_size
        if self.data is not None:
            return len(self.data)
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0


def _encoded(name):
    try:
        return name.encode("ascii"), 0
    except UnicodeEncodeError:
        return name.encode("utf-8"), 0x800


def _unicode_path(extra):
    """The Info-ZIP Unicode path field alone: the other extras (times, zip64) belong to the old file's layout."""
    at = 0
    while at + 4 <= len(extra):
        tag, n = struct.unpack_from("<HH", extra, at)
        if tag == 0x7075:
            return extra[at:at + 4 + n]
        at += 4 + n
    return b""


def _from_source(info):
    m = _Member()
    m.name, m.order, m.info = info.filename, info.header_offset, info
    m.data = m.path = None
    m.stored = info.compress_type == zipfile.ZIP_STORED
    m.flag = info.flag_bits & 0x800
    # the maker's own bytes: a name not flagged UTF-8 is read as cp437, which goes back the same way
    m.raw_name = info.orig_filename.encode("utf-8" if m.flag else "cp437")
    m.date, m.attr, m.system = info.date_time, info.external_attr, info.create_system
    m.extra, m.comment = _unicode_path(info.extra), info.comment
    return m


class PartialFile:
    """The file *path*, made as ``<path>.partial`` and given its name once it is whole (PAD-2811): a build that stops
    leaves the one that was there alone, which may be the original it is made from.  As a context manager: an
    exception throws the partial away, a clean exit puts it in place (close every reader of *path* before that)."""

    def __init__(self, path):
        self.path, self.partial = path, path + ".partial"
        if os.path.exists(path):                        # one that cannot be replaced says so now, not at the end
            open(path, "r+b").close()
        self._f = open(self.partial, "wb")
        self.write, self.tell = self._f.write, self._f.tell

    def __enter__(self):
        return self

    def __exit__(self, exc_type, *_exc):
        whole = False
        try:
            self._f.close()
            if exc_type is None:
                os.replace(self.partial, self.path)
                whole = True
        finally:
            if not whole:
                try:
                    os.remove(self.partial)
                except OSError:
                    pass


def case_twins(names, files):
    """{name: the name in *files* it is the same file as}, for the zip *names* that differ from it only in case.

    Rick and Morty's update holds ``E_close.mp4`` and ``e_close.mp4``, and the game asks for both.  A disk that
    ignores case keeps one file of the two, which then is not one the person took out (PAD-2811).  *files*:
    {name: full path} of what the folder lists; whether the disk ignores case is asked of those paths."""
    low = {}
    for name in files:
        low.setdefault(name.casefold(), name)
    twins = {}
    for name in names:
        listed = low.get(name.casefold())
        if listed is None or name in files:
            continue
        full = files[listed]
        try:
            if os.path.samefile(full, full[:len(full) - len(name)] + name.replace("/", os.sep)):
                twins[name] = listed
        except OSError:
            pass                                        # a disk that minds case: that file is gone
    return twins


def with_twins(names, files, same, replace):
    """*files* ({name: path}), *same* (a set) and *replace* ({name: bytes}) with the :func:`case_twins` of *names* in
    them: what becomes of the one file becomes of both names."""
    files, same, replace = dict(files), set(same), dict(replace)
    for name, listed in case_twins(names, files).items():
        files[name] = files[listed]
        if name in same or listed in same:              # as it was unpacked, so neither has been changed
            same |= {name, listed}
        if listed in replace:
            replace.setdefault(name, replace[listed])
    return files, same, replace


class ZipPlan:
    """What the new zip will hold.  *src*: the open original ``ZipFile``, or None to start empty.  Of a name the
    original holds twice only the last counts, as when it is unpacked."""

    def __init__(self, src=None):
        self.src = src
        self._members = {}
        for info in (src.infolist() if src is not None else ()):
            self._members[info.filename] = _from_source(info)
        self._next = max([m.order for m in self._members.values()] or [0]) + 1

    # -- what is in it ------------------------------------------------------
    def namelist(self):
        return list(self._members)

    def __contains__(self, name):
        return name in self._members

    def source(self, name):
        """The original's ``ZipInfo`` of a member that goes over as it is, else None."""
        m = self._members.get(name)
        return m.info if m else None

    def copied(self):
        """How many members go over as they are (folders not counted)."""
        return sum(1 for m in self._members.values() if m.info is not None and not m.name.endswith("/"))

    def packed(self):
        """How many members are written anew."""
        return sum(1 for m in self._members.values() if m.info is None)

    def mode(self, name):
        """A member's Unix permissions, 0 when the zip does not say."""
        return (self._members[name].attr >> 16) & 0o7777

    def read(self, name):
        m = self._members[name]
        if m.info is not None:
            try:
                return self.src.read(m.info)
            except (OSError, ValueError, zipfile.BadZipFile, zlib.error, EOFError) as e:
                raise SourceError("%s: %s" % (name, e)) from e
        if m.data is not None:
            return m.data
        with open(m.path, "rb") as f:
            return f.read()

    # -- changing it --------------------------------------------------------
    def drop(self, name):
        self._members.pop(name, None)

    def _new(self, name, mode, date, stored):
        """A member without its content: the one of that name's place, name bytes and (with no *mode*) file mode."""
        old, m = self._members.get(name), _Member()
        m.name, m.info, m.data, m.path, m.stored = name, None, None, None, stored
        if old is not None:
            m.raw_name, m.flag, m.order, m.extra, m.comment = old.raw_name, old.flag, old.order, old.extra, old.comment
            m.attr, m.system = old.attr, old.system
        else:
            m.raw_name, m.flag = _encoded(name)
            m.order, m.extra, m.comment = self._next, b"", b""
            self._next += 1
        if mode is not None or old is None:
            m.attr, m.system = ((0o100000 | (0o644 if mode is None else mode)) & 0xFFFF) << 16, 3
        m.date = tuple(date or time.localtime()[:6])
        if m.date[0] < 1980:                    # before the zip calendar starts
            m.date = (1980, 1, 1, 0, 0, 0)
        elif m.date[0] > 2107:
            m.date = (2107, 12, 31, 23, 59, 58)
        self._members[name] = m
        return m

    def put(self, name, data, mode=None, date=None, stored=False):
        """*data* (bytes) as the member *name*.  One that was there keeps its place, and its file mode when *mode*
        is None."""
        self._new(name, mode, date, stored).data = bytes(data)

    def put_folder(self, name):
        """A folder entry of its own; *name* without the slash at the end."""
        name += "/"
        self._new(name, 0, None, True).data = b""
        self._members[name].attr = (0o40755 << 16) | 0x10

    def put_file(self, name, path, mode=None, date=None, stored=False):
        """The file *path* as the member *name*; it is read only as the zip is written."""
        st = os.stat(path)
        if mode is None and name not in self._members:
            mode = 0o755 if os.name != "nt" and st.st_mode & 0o111 else 0o644
        self._new(name, mode, date or time.localtime(st.st_mtime)[:6], stored).path = path

    def rename(self, old, new, mode=None):
        """The member *old* under the name *new*, its content as it is."""
        m = self._members.pop(old)
        m.name, (m.raw_name, m.flag), m.extra = new, _encoded(new), b""
        if mode is not None:
            m.attr, m.system = (0o100000 | mode) << 16, 3
        self._members[new] = m

    # -- writing it ---------------------------------------------------------
    def write(self, out, progress=None, cancelled=None, threads=None, spool_dir=None, check=False):
        """Write the zip to *out* (``write`` and ``tell``), which is left for the caller to close.
        *progress(bytes done, bytes in all, the member's name)*.  Raises :class:`Cancelled` once *cancelled()* is
        true and :class:`SourceError` when the original cannot be read; no thread is left running either way.
        *spool_dir*: where a large compressed file waits for its turn.
        *check*: also unpack each copied member on the way, so a damaged original is a :class:`SourceError` and not
        a damaged copy."""
        cancelled = cancelled or (lambda: False)
        order = sorted(self._members.values(), key=lambda m: m.order)
        total, done, said = sum(m.size() for m in order), 0, 0.0
        directory, start = [], out.tell()
        raws = [m for m in order if m.info is not None]
        todo = collections.deque(m for m in order if m.info is None)
        ahead = collections.deque()                 # the futures of the next members to pack, in order
        stop, fed = threading.Event(), queue.Queue(_QUEUE)
        threads = threads or min(16, os.cpu_count() or 1)
        reader = pool = None

        def go_on():
            if cancelled():
                raise Cancelled()

        def told(name, force=False):
            nonlocal said
            now = time.monotonic()
            if progress and (force or now - said > 0.05):
                said = now
                progress(done, total, name)

        try:
            if raws:
                reader = threading.Thread(target=self._feed, args=(raws, fed, stop, check), name="zip-copy", daemon=True)
                reader.start()
            if todo:
                from concurrent.futures import ThreadPoolExecutor
                pool = ThreadPoolExecutor(max_workers=min(threads, len(todo)), thread_name_prefix="zip-pack")
            for m in order:
                go_on()
                while todo and len(ahead) < threads * 2:
                    ahead.append(pool.submit(_pack, todo.popleft(), stop, spool_dir))
                at = out.tell() - start
                if m.info is not None:
                    i = m.info
                    method, crc, csize, size = i.compress_type, i.CRC, i.compress_size, i.file_size
                    out.write(_local(m, method, crc, csize, size))
                    left = csize
                    while left:
                        b = _next(fed, go_on)
                        if isinstance(b, BaseException):
                            raise b
                        out.write(b)
                        left -= len(b)
                        done += len(b)
                        told(m.name)
                else:
                    got = _result(ahead[0], go_on)
                    ahead.popleft()
                    try:
                        method, crc, csize, size = got.method, got.crc, got.csize, got.size
                        out.write(_local(m, method, crc, csize, size))
                        for b in got.chunks():
                            go_on()
                            out.write(b)
                    finally:
                        got.close()
                    done += m.size()
                    told(m.name)
                directory.append((m, method, crc, csize, size, at))
            if raws and isinstance(b := _next(fed, go_on), BaseException):      # the reader's last word
                raise b
            where = out.tell() - start
            for e in directory:
                out.write(_central(*e))
            out.write(_end(len(directory), out.tell() - start - where, where))
            done = total
            told("", force=True)
        finally:
            stop.set()
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)
                for f in ahead:
                    if not f.cancelled() and f.exception() is None:
                        f.result().close()
            if reader is not None:
                reader.join()

    def _feed(self, raws, fed, stop, check):
        """The reader thread: every copied member's compressed bytes, in the order they are wanted."""
        def give(b):
            while not stop.is_set():
                try:
                    fed.put(b, timeout=_WAIT)
                    return True
                except queue.Full:
                    pass
            return False

        from concurrent.futures import ThreadPoolExecutor
        name, held, checks = "", 0, collections.deque()
        pool = ThreadPoolExecutor(_CHECKERS, thread_name_prefix="zip-check") if check else None
        try:
            fp = self.src.fp
            for m in raws:
                name = m.name
                info = m.info
                if info.flag_bits & 1:
                    raise ValueError("it is password protected")
                left = info.compress_size
                crc = _Crc(info) if check and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) else None
                apart = [] if crc and left <= _UNCHECKED else None      # checked on the pool; a huge one as it goes
                fp.seek(info.header_offset)
                head = fp.read(30)
                if len(head) < 30 or head[:4] != b"PK\x03\x04":
                    raise ValueError("damaged zip entry")
                n, x = struct.unpack("<HH", head[26:30])
                fp.seek(info.header_offset + 30 + n + x)
                while left:
                    b = fp.read(min(_CHUNK, left))
                    if not b:
                        raise ValueError("the file ends inside it")
                    if apart is not None:
                        apart.append(b)
                    elif crc:
                        crc.add(b)
                        if len(b) == left:
                            crc.done()
                    if not give(b):
                        return
                    left -= len(b)
                if apart is not None:
                    checks.append((name, info.compress_size, pool.submit(crc.all, apart)))
                    held += info.compress_size
                    while held > _UNCHECKED:
                        name, n, f = checks.popleft()
                        f.result()
                        held -= n
            while checks:
                name, n, f = checks.popleft()
                f.result()
            give(b"")
        except Exception as e:                      # noqa: BLE001 - told to the writing thread, which raises it
            err = SourceError("%s: %s" % (name, e))
            err.__cause__ = e
            give(err)
        finally:
            if pool is not None:
                pool.shutdown(wait=True, cancel_futures=True)


class _Crc:
    """Whether a copied member's compressed bytes still unpack to the size and CRC the zip gives for it."""

    def __init__(self, info):
        self.info, self.crc, self.size = info, 0, 0
        self.z = zlib.decompressobj(-15) if info.compress_type == zipfile.ZIP_DEFLATED else None

    def _count(self, b):
        self.crc, self.size = zlib.crc32(b, self.crc), self.size + len(b)

    def add(self, b):
        if self.z is None:
            return self._count(b)
        while b:
            self._count(self.z.decompress(b, _CHUNK))
            b = self.z.unconsumed_tail

    def all(self, chunks):
        for b in chunks:
            self.add(b)
        self.done()

    def done(self):
        if self.z is not None:
            self._count(self.z.flush())
        if (self.crc, self.size) != (self.info.CRC, self.info.file_size) or (self.z and not self.z.eof):
            raise ValueError("its content is damaged")


def _next(fed, go_on):
    while True:
        try:
            return fed.get(timeout=_WAIT)
        except queue.Empty:
            go_on()


def _result(future, go_on):
    from concurrent.futures import TimeoutError as Slow
    while True:
        try:
            return future.result(timeout=_WAIT)
        except Slow:
            if future.done():                       # just now, or the work itself raised a TimeoutError
                return future.result()
            go_on()


class _Packed:
    """One member ready to go out: its sizes, its CRC and where its bytes are."""

    def __init__(self, method, crc, csize, size, f):
        self.method, self.crc, self.csize, self.size, self._f = method, crc, csize, size, f

    def chunks(self):
        self._f.seek(0)
        left = self.csize
        while left:
            b = self._f.read(min(_READ, left))
            if not b:
                raise OSError("a file changed while it was being packed")
            left -= len(b)
            yield b

    def close(self):
        self._f.close()


def _pack(m, stop, spool_dir):
    """A pool thread: *m* read, its CRC taken and (unless it is stored) compressed."""
    import io
    src = io.BytesIO(m.data) if m.data is not None else open(m.path, "rb")
    dst = None
    crc = size = csize = 0
    try:
        if not m.stored:
            dst = tempfile.SpooledTemporaryFile(max_size=_SPOOL, dir=spool_dir)
            z = zlib.compressobj(zlib.Z_DEFAULT_COMPRESSION, zlib.DEFLATED, -15)
        while True:
            if stop.is_set():
                raise Cancelled()
            b = src.read(_READ)
            if not b:
                break
            crc = zlib.crc32(b, crc)
            size += len(b)
            if dst is not None:
                csize += dst.write(z.compress(b))
        if dst is None:
            return _Packed(zipfile.ZIP_STORED, crc, size, size, src)
        csize += dst.write(z.flush())
    except BaseException:
        src.close()
        if dst is not None:
            dst.close()
        raise
    src.close()
    return _Packed(zipfile.ZIP_DEFLATED, crc, csize, size, dst)


# ---- the format ---------------------------------------------------------------------------
def _dos(date):
    y, mo, d, h, mi, s = date
    return h << 11 | mi << 5 | s // 2, (y - 1980) << 9 | mo << 5 | d


def _local(m, method, crc, csize, size):
    t, d = _dos(m.date)
    extra, need = m.extra, 20
    if size > ZIP64_LIMIT or csize > ZIP64_LIMIT:
        extra, need = struct.pack("<HHQQ", 1, 16, size, csize) + extra, 45
        size = csize = 0xFFFFFFFF
    return struct.pack("<4s5H3L2H", b"PK\x03\x04", need, m.flag, method, t, d, crc, csize, size,
                       len(m.raw_name), len(extra)) + m.raw_name + extra


def _central(m, method, crc, csize, size, at):
    t, d = _dos(m.date)
    big = []
    if size > ZIP64_LIMIT or csize > ZIP64_LIMIT:
        big += [size, csize]
        size = csize = 0xFFFFFFFF
    if at > ZIP64_LIMIT:
        big.append(at)
        at = 0xFFFFFFFF
    extra, need = m.extra, 20
    if big:
        extra, need = struct.pack("<HH%dQ" % len(big), 1, 8 * len(big), *big) + extra, 45
    return struct.pack("<4s4B4H3L5H2L", b"PK\x01\x02", need, m.system, need, 0, m.flag, method, t, d, crc, csize, size,
                       len(m.raw_name), len(extra), len(m.comment), 0, 0, m.attr, at) + m.raw_name + extra + m.comment


def _end(count, size, at):
    out = b""
    if count > COUNT_LIMIT or size > ZIP64_LIMIT or at > ZIP64_LIMIT:
        out = struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, count, count, size, at)
        out += struct.pack("<4sLQL", b"PK\x06\x07", 0, at + size, 1)
        count, size, at = min(count, 0xFFFF), min(size, 0xFFFFFFFF), min(at, 0xFFFFFFFF)
    return out + struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, count, count, size, at, 0)


# ---- which files are still the original's -------------------------------------------------
def _load(folder):
    try:
        with open(os.path.join(folder, CRC_FILE), encoding="utf-8") as f:
            data = json.load(f)
        return {k: v for k, v in data.items() if isinstance(v, list) and len(v) == 3}
    except (OSError, ValueError, AttributeError):
        return {}


def _save(folder, kept):
    if os.environ.get("PAD_UI_CAPTURE"):
        return
    path = os.path.join(folder, CRC_FILE)
    try:
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(kept, f)
        os.replace(path + ".part", path)
    except OSError:                                 # only costs the next Write a read of the files
        pass


def note(folder, baseline, infos):
    """An Extract's record: the CRC of every file it unpacked, from the zip's own directory.  Each one counts only
    while the md5 *baseline* ({rel: md5}) holds for it stays the same."""
    _save(folder, {i.filename: [baseline[i.filename], i.file_size, i.CRC] for i in infos if i.filename in baseline})


def _crc(path, size, cancel):
    """The CRC of the file *path*, or None when its size is not *size* or it cannot be read."""
    try:
        if os.path.getsize(path) != size:
            return None
        crc = 0
        with open(path, "rb") as f:
            while b := f.read(_READ):
                if cancel():
                    return None
                crc = zlib.crc32(b, crc)
        return crc
    except OSError:
        return None


def unchanged(folder, baseline, changed, src, cancel=None, plan=None):
    """The names in the open zip *src* whose file in *folder* holds the same bytes as that member.

    *baseline*: {rel: md5} of the Extract.  *changed*: the rels whose md5 is another one now.  A baselined file's CRC
    comes from the sidecar; one that is not in it is read once and remembered (*plan(n)* is told how many of those).  A file
    the baseline does not list is read every time."""
    cancel = cancel or (lambda: False)
    infos = {i.filename: i for i in src.infolist() if not i.filename.endswith("/")}
    kept, same, todo = _load(folder), set(), []
    for rel, info in infos.items():
        if rel in changed:
            continue
        ent = kept.get(rel)
        if ent and rel in baseline and ent[0] == baseline[rel]:
            if ent[1] == info.file_size and ent[2] == info.CRC:
                same.add(rel)
            continue
        todo.append((rel, os.path.join(folder, *rel.split("/")), info))
    if not todo:
        return same
    once = sum(1 for rel, _path, _info in todo if rel in baseline)
    if plan and once:
        plan(once)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=8) as pool:
        found = list(pool.map(lambda t: _crc(t[1], t[2].file_size, cancel), todo))
    new = False
    for (rel, _path, info), crc in zip(todo, found):
        if crc is None:
            continue
        if crc == info.CRC:
            same.add(rel)
        if rel in baseline:
            kept[rel] = [baseline[rel], info.file_size, crc]
            new = True
    if new and not cancel():
        _save(folder, kept)
    return same
