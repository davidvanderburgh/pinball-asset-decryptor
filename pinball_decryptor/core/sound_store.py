"""Decoded sounds kept for the next extract of the same card (PAD-2326).

A Deadpool Pro extract spent 530 of its 746 seconds decoding the same sounds it
had decoded the last time.  An extract now keeps what it decoded, and the next
one of that card copies it.

No maker is named here.  A *key* is whatever the caller says the decoded files
are a function of (:func:`key_of`): the decoder's own code and every byte it
reads.  Under a key sits ONE file, ``<key>.pack``::

    the kept files, end to end
    the index, JSON: {"v", "files": {name: [offset, length, sha256]}}
    the footer: magic, the index's offset, length and sha256

One file, so no two can disagree; the footer last, so a pack cut short has
none and is no pack.  Each file's sha256 is checked as it is copied out, and
one that does not match is not given out: the caller decodes it again and the
next commit replaces it.

``<card sha256>.card`` names the keys a whole card file led to, so an extract
of the same file need not read off the card what the keys are made of.

RULES.  Nothing here ever fails an extract: every trouble (a full disk, a
locked or damaged file) means "not kept", and the caller decodes.  Kept files
are copied out, never linked: people edit the sounds in their project in place.
The folder is one of the app's kept temp folders (:mod:`.pad_temp`): listed in
Settings > Manage disk space, its entries dropped after 30 days unused.  Its
size counts under the Emulate tab's card cache limit, of which it takes a
quarter at most (:func:`limit_bytes`).
"""

import hashlib
import io
import json
import os
import re
import shutil
import struct
import threading

from . import config, pad_temp

FOLDER = "pad_kept_sounds"

#: The share of the card cache's limit kept sounds may take, and what they may
#: take when that cache has no limit or this PC no such cache.
SHARE = 4
DEFAULT_LIMIT = 10 << 30
#: Never fill the drive for this: what stays free.
KEEP_FREE = 15 << 30

_VERSION = 1
_MAGIC = b"PADSND01"
_FOOTER = struct.Struct("<8sQQ32s")
_CHUNK = 1 << 20
_PACK, _CARD = ".pack", ".card"
_KEY_RE = re.compile(r"[0-9a-f]{64}\Z")

_lock = threading.Lock()
_writing = set()                    # the half-written packs of this process


def enabled():
    """``PAD_KEEP_SOUNDS=0`` turns keeping and copying off."""
    return os.environ.get("PAD_KEEP_SOUNDS") != "0"


def root():
    return os.path.join(pad_temp.temp_dir(), FOLDER)


def key_of(*parts):
    """The key of what *parts* (strings) decide together."""
    return hashlib.sha256("\0".join(parts).encode("utf-8")).hexdigest()


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(_CHUNK), b""):
            h.update(block)
    return h.hexdigest()


def _path(key, ext):
    return os.path.join(root(), key + ext)


def _touch(path):
    """Used now: the least recently used goes first."""
    try:
        os.utime(path, None)
    except OSError:
        pass


def _remove(path):
    try:
        os.remove(path)
        return True
    except OSError:                 # gone, or another extract is reading it
        return False


# --------------------------------------------------------------------------
# reading
# --------------------------------------------------------------------------
class Pack:
    """An open pack.  :meth:`restore` may be called from several threads."""

    def __init__(self, path, files):
        self.path, self.files = path, files
        self._local = threading.local()
        self._open, self._lock = [], threading.Lock()

    def names(self):
        return list(self.files)

    def _handle(self):
        f = getattr(self._local, "f", None)
        if f is None:
            f = self._local.f = open(self.path, "rb")
            with self._lock:
                self._open.append(f)
        return f

    def copy_to(self, name, out):
        """Write kept file *name* to the open file *out*.  Returns its
        ``(length, sha256)``; raises ValueError when it is damaged."""
        offset, length, want = self.files[name]
        f = self._handle()
        f.seek(offset)
        h, left = hashlib.sha256(), length
        while left:
            block = f.read(min(_CHUNK, left))
            if not block:
                raise ValueError("cut short")
            h.update(block)
            out.write(block)
            left -= len(block)
        if h.hexdigest() != want:
            raise ValueError("damaged")
        return length, want

    def restore(self, name, path):
        """Copy kept file *name* to *path*, whole or not at all.  False when it
        is not kept, damaged or could not be written."""
        if name not in self.files:
            return False
        part = path + ".part"
        try:
            with open(part, "wb") as out:
                self.copy_to(name, out)
            os.replace(part, path)
            return True
        except (OSError, ValueError):
            _remove(part)
            return False

    def close(self):
        with self._lock:
            for f in self._open:
                f.close()
            self._open = []
        self._local = threading.local()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _read_index(path):
    """The index of the pack at *path*; raises when it is not a whole pack."""
    size = os.path.getsize(path)
    with open(path, "rb") as f:
        f.seek(size - _FOOTER.size if size > _FOOTER.size else 0)
        magic, at, length, sha = _FOOTER.unpack(f.read(_FOOTER.size))
        if magic != _MAGIC or at + length + _FOOTER.size != size:
            raise ValueError("no footer")
        f.seek(at)
        raw = f.read(length)
    if hashlib.sha256(raw).digest() != sha:
        raise ValueError("index damaged")
    index = json.loads(raw.decode("utf-8"))
    if index["v"] != _VERSION:
        raise ValueError("another version")
    return {str(n): (int(o), int(ln), str(s))
            for n, (o, ln, s) in index["files"].items()}


def has(key):
    return enabled() and os.path.isfile(_path(key, _PACK))


def open_pack(key):
    """The pack kept under *key*, or None.  One that is not whole is deleted."""
    if not has(key):
        return None
    path = _path(key, _PACK)
    try:
        files = _read_index(path)
    except OSError:
        return None
    except (ValueError, KeyError, TypeError, AttributeError, struct.error):
        _remove(path)
        return None
    _touch(path)
    return Pack(path, files)


# --------------------------------------------------------------------------
# writing
# --------------------------------------------------------------------------
class Writer:
    """Keeps files under *key*: :meth:`add` each as it is made, then
    :meth:`commit`.  What the pack of that key already held and was not added
    again is carried over.  *need*: about how many bytes will be added; when
    the drive has no room for them, or they are more than kept sounds may take,
    nothing is kept.  Safe to call from several threads; never raises."""

    def __init__(self, key, need=0):
        self.key, self.need = key, need
        self.files = {}
        self._f = self._tmp = None
        self._dead = not enabled()
        self._lock = threading.Lock()

    def _start(self):
        os.makedirs(root(), exist_ok=True)
        if (self.need > limit_bytes()
                or shutil.disk_usage(root()).free < self.need + KEEP_FREE):
            raise OSError("no room to keep these")
        tmp = _path(self.key, ".tmp%d" % os.getpid())
        with _lock:
            if tmp in _writing:
                raise OSError("another extract is keeping these")
            _writing.add(tmp)
        self._tmp = tmp
        self._f = open(tmp, "wb")

    def add(self, name, path):
        """Keep the file at *path* as *name*.  True when it was."""
        return self._add(name, lambda: open(path, "rb"))

    def add_bytes(self, name, data):
        """Keep *data*, a whole file's bytes, as *name*.  True when it was."""
        return self._add(name, lambda: io.BytesIO(data))

    def _add(self, name, source):
        with self._lock:
            if self._dead:
                return False
            try:
                if self._f is None:
                    self._start()
                offset, h, n = self._f.tell(), hashlib.sha256(), 0
                with source() as src:
                    for block in iter(lambda: src.read(_CHUNK), b""):
                        h.update(block)
                        self._f.write(block)
                        n += len(block)
                self.files[name] = (offset, n, h.hexdigest())
                return True
            except (OSError, ValueError):
                self._drop()
                return False

    def commit(self):
        """The pack replaces the one before it.  True when it did; False when
        nothing was added or it could not be kept."""
        with self._lock:
            if self._dead or self._f is None:
                self._drop()
                return False
            try:
                self._carry()
                at = self._f.tell()
                raw = json.dumps({"v": _VERSION, "files": self.files}).encode("utf-8")
                self._f.write(raw)
                self._f.write(_FOOTER.pack(_MAGIC, at, len(raw),
                                           hashlib.sha256(raw).digest()))
                self._f.close()
                os.replace(self._tmp, _path(self.key, _PACK))
                return True
            except (OSError, ValueError):
                return False
            finally:
                self._drop()

    def _carry(self):
        old = open_pack(self.key)
        if old is None:
            return
        with old:
            for name in old.names():
                if name in self.files:
                    continue
                offset = self._f.tell()
                try:
                    n, sha = old.copy_to(name, self._f)
                except ValueError:                      # damaged: left behind
                    self._f.seek(offset)
                    self._f.truncate()
                    continue
                self.files[name] = (offset, n, sha)

    def _drop(self):
        self._dead = True
        if self._f is not None:
            try:
                self._f.close()
            except OSError:
                pass
            self._f = None
        if self._tmp:
            _remove(self._tmp)                          # (gone after a commit)
            with _lock:
                _writing.discard(self._tmp)
            self._tmp = None

    def abort(self):
        """Keep nothing (a cancelled extract)."""
        with self._lock:
            self._drop()


# --------------------------------------------------------------------------
# which keys a whole card file led to
# --------------------------------------------------------------------------
def save_card(sha, size, tag, keys):
    """The card file of *sha256* and *size* bytes led to the packs *keys*.
    *tag*: what else the keys are a function of (:func:`load_card`)."""
    if not enabled() or not _KEY_RE.match(sha or ""):
        return
    path = _path(sha, _CARD)
    tmp = "%s.tmp%d" % (path, os.getpid())
    try:
        os.makedirs(root(), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"size": size, "tag": tag, "keys": list(keys)}, f)
        os.replace(tmp, path)
    except OSError:
        _remove(tmp)


def _read_card(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if (isinstance(d["size"], int) and isinstance(d["tag"], str)
                and all(_KEY_RE.match(k) for k in d["keys"])):
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def load_card(sha, tag):
    """The keys saved for the card file of *sha*, or None: none saved, saved
    under another *tag*, or a pack of theirs is no longer kept."""
    if not enabled() or not _KEY_RE.match(sha or ""):
        return None
    path = _path(sha, _CARD)
    d = _read_card(path)
    if d is None or d["tag"] != tag or not all(has(k) for k in d["keys"]):
        return None
    _touch(path)
    return d["keys"]


def knows_card_size(size):
    """Whether keys are saved for a card file of *size* bytes: only then is it
    worth reading a whole card for its sha256."""
    if not enabled():
        return False
    return any((_read_card(p) or {}).get("size") == size for p in _entries(_CARD))


# --------------------------------------------------------------------------
# the size of it
# --------------------------------------------------------------------------
def _entries(ext):
    try:
        return [os.path.join(root(), n) for n in os.listdir(root())
                if n.endswith(ext)]
    except OSError:
        return []


def used_bytes():
    n = 0
    for path in _entries(""):
        try:
            n += os.path.getsize(path)
        except OSError:
            pass
    return n


def _limit_file():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "kept_sounds.json")


def limit_bytes():
    """What kept sounds may take: a quarter of the card cache's limit, as last
    told to :func:`note_limit`."""
    try:
        with open(_limit_file(), encoding="utf-8") as f:
            gb = json.load(f)["cache_limit_gb"]
        if gb > 0:
            return int(gb * (1 << 30) / SHARE)
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return DEFAULT_LIMIT


def note_limit(gb):
    """The card cache's limit is *gb* GB (0: none).  Remembered, and kept
    sounds trimmed to their share when that changed it."""
    before = limit_bytes()
    try:
        path = _limit_file()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"cache_limit_gb": gb}, f)
    except OSError:
        return
    if limit_bytes() < before:
        trim()


def trim(limit=None):
    """Delete the least recently used packs until *limit* bytes
    (:func:`limit_bytes`) hold them all.  Returns the bytes freed."""
    limit = limit_bytes() if limit is None else limit
    rows = []
    for path in _entries(_PACK):
        try:
            st = os.stat(path)
        except OSError:
            continue
        rows.append((st.st_mtime_ns, path, st.st_size))
    total, freed = sum(r[2] for r in rows), 0
    for _t, path, size in sorted(rows):
        if total - freed <= limit:
            break
        if _remove(path):
            freed += size
    return freed
