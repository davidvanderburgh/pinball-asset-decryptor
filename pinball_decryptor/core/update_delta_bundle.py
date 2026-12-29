"""Delta updates on macOS and Linux: make the new version from the copy
already here and download only the pieces that changed (PAD-2652).

Windows installs loose files, so its update fetches the files that changed
(core/update_delta.py, PAD-1519).  A Mac or Linux copy is a PyInstaller
bundle: every Python module sits inside ONE executable of about 35 MB, and
any release changes it.  A Linux copy is one file altogether, the AppImage.
So here a file is cut into PIECES, at places chosen by the bytes themselves
(installer/make_delta_bundle.py): an edit changes the pieces it touches and
the ones after it keep their identity although they moved.

Each release publishes a FILE LIST naming the pieces.  Two lists make an
update: the new version's, and the one this very version was released with,
which says where every piece sits in the files already here - so nothing has
to be cut or searched on the user's computer.

Linux (:func:`build_appimage`)
    The list describes the AppImage.  Pieces the running AppImage has are
    copied out of it; the rest are byte ranges of the new AppImage itself,
    the same download a browser would get.  The result must have the
    SHA-256 GitHub publishes for the AppImage.

macOS (:func:`build_app`)
    The list describes the ``.app``: files, symlinks and modes.  A file that
    did not change is copied; one that did is put together from pieces here
    and pieces out of the releases' PACKS, and must have its listed SHA-256.
    The app is signed ad hoc: the signature lives inside the files
    themselves, so the same bytes are the same valid signature, and a file
    the app writes is never quarantined - it opens as the disk image's copy
    does.

ANY FAILURE IS THE WHOLE DOWNLOAD'S TURN: :class:`DeltaUnavailable`, and the
caller downloads the disk image or the AppImage as before.
"""

import array
import base64
import binascii
import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import threading
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor

from . import net
from .config import GITHUB_REPO
from .update_delta import (_ASSET_RE, _SHA_RE, _TAG_RE, _UA, COPY_THREADS,
                           FETCH_TRIES, MANIFEST_SUFFIX, MAX_MANIFEST_BYTES,
                           PACK_SUFFIX, TIMEOUT, DeltaUnavailable,
                           _read_exact, _take_local, fetch_list_bytes,
                           pack_url, plan_spans)

#: 1 is the Windows list (whole files)
FORMAT = 2
APPIMAGE, APP = "appimage", "app"
#: bytes of a piece's SHA-256 that name it.  Enough to tell pieces apart;
#: what is trusted is the whole file's SHA-256.
ID_BYTES = 8
FETCH_THREADS = 8
#: pieces closer together than this are fetched in one request
GAP = 32 * 1024
#: most bytes of one request (held in memory)
MAX_SPAN = 8 * 1024 * 1024
#: more than this share of the whole download to fetch: download it whole
MAX_SHARE = 0.6
_CHUNK = 1 << 20


# ----------------------------------------------------------------------
# the file list
# ----------------------------------------------------------------------

def pack_numbers(values, code="I"):
    """32-bit numbers (``I`` unsigned, ``i`` signed) as base64 text,
    little-endian."""
    a = array.array(code, values)
    if sys.byteorder != "little":
        a.byteswap()
    return base64.b64encode(a.tobytes()).decode("ascii")


def _numbers(text, code="I"):
    a = array.array(code)
    a.frombytes(base64.b64decode(text, validate=True))
    if sys.byteorder != "little":
        a.byteswap()
    return a.tolist()


def _ids(text):
    raw = base64.b64decode(text, validate=True)
    if len(raw) % ID_BYTES:
        raise ValueError("piece names cut short")
    return [raw[i:i + ID_BYTES] for i in range(0, len(raw), ID_BYTES)]


def piece_id(data):
    return hashlib.sha256(data).digest()[:ID_BYTES]


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _safe_path(path):
    """True for a plain relative path that stays inside the folder it is
    joined to."""
    return (isinstance(path, str) and 0 < len(path) <= 900
            and "\\" not in path
            and not any(ord(c) < 32 for c in path)
            and all(p not in ("", ".", "..") for p in path.split("/")))


def _link_inside(path, target):
    """True when a symlink at *path* pointing to *target* stays inside the
    app."""
    if (not isinstance(target, str) or not target or target.startswith("/")
            or "\\" in target or any(ord(c) < 32 for c in target)):
        return False
    at = path.split("/")[:-1]
    for part in target.split("/"):
        if part == "..":
            if not at:
                return False
            at.pop()
        elif part not in ("", "."):
            at.append(part)
    return bool(at)


def parse_list(raw, version, kind):
    """The file list in *raw*, checked: for *version*, of *kind*
    (:data:`APPIMAGE` or :data:`APP`), well-formed.  Raises
    DeltaUnavailable."""
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            text = gz.read(8 * MAX_MANIFEST_BYTES + 1)
        if len(text) > 8 * MAX_MANIFEST_BYTES:
            raise ValueError("too big")
        data = json.loads(text.decode("utf-8"))
    except (OSError, ValueError, EOFError, zlib.error) as e:
        raise DeltaUnavailable("the file list is unreadable (%s)" % e)
    if (not isinstance(data, dict) or data.get("format") != FORMAT
            or data.get("kind") != kind):
        raise DeltaUnavailable("the file list is in a format this version "
                               "does not know")
    if data.get("version") != version:
        raise DeltaUnavailable("the file list is for v%s, not v%s"
                               % (data.get("version"), version))
    try:
        data["ids"] = _ids(data["ids"])
        data["lens"] = _numbers(data["lens"])
        if len(data["ids"]) != len(data["lens"]) or 0 in data["lens"]:
            raise ValueError("pieces")
        if kind == APPIMAGE:
            _check_appimage(data)
        else:
            _check_app(data)
    except (KeyError, TypeError, ValueError, binascii.Error) as e:
        raise DeltaUnavailable("the file list has a bad entry (%s)" % e)
    return data


def _check_appimage(data):
    if (not _is_int(data["size"]) or not _SHA_RE.match(data["sha256"])
            or sum(data["lens"]) != data["size"]):
        raise ValueError("size")


def _check_app(data):
    n = len(data["ids"])
    data["clens"] = _numbers(data["clens"])
    data["pack"] = _numbers(data["pack"])
    steps = _numbers(data["offs"], "i")
    if not len(data["clens"]) == len(data["pack"]) == len(steps) == n:
        raise ValueError("pieces")
    for p in data["packs"]:
        if (not _TAG_RE.match(p["tag"]) or not _ASSET_RE.match(p["name"])
                or not p["name"].endswith(PACK_SUFFIX)):
            raise ValueError("a pack that is not a release download")
    # offsets are stored as the step from the end of the piece before
    offs, end = [], 0
    for step, clen, length, pi in zip(steps, data["clens"], data["lens"],
                                      data["pack"]):
        off = end + step
        if off < 0 or not 0 < clen <= length or pi >= len(data["packs"]):
            raise ValueError("a piece")
        offs.append(off)
        end = off + clen
    data["offs"] = offs
    seen, at = {}, 0
    if not data["files"]:
        raise ValueError("no files")
    for row in data["files"]:
        path, size, sha, mode, count = row
        if (not _safe_path(path) or not _is_int(size) or not _is_int(count)
                or not _is_int(mode) or not 0 <= mode <= 0o777 or count < 0
                or not _SHA_RE.match(sha) or at + count > n
                or sum(data["lens"][at:at + count]) != size):
            raise ValueError("a file")
        row.append(at)                      # where its pieces start
        at += count
        _once(seen, path, "file")
    if at != n:
        raise ValueError("pieces of no file")
    for path, target in data["links"]:
        if not _safe_path(path) or not _link_inside(path, target):
            raise ValueError("a link")
        _once(seen, path, "link")
    for path, mode in data["dirs"]:
        if (not _safe_path(path) or not _is_int(mode)
                or not 0o700 <= mode <= 0o777):
            raise ValueError("a folder")
        _once(seen, path, "dir")
    # nothing may be written THROUGH a link (or into a file)
    for path in seen:
        parts = path.split("/")
        for i in range(1, len(parts)):
            if seen.get("/".join(parts[:i]), "dir") != "dir":
                raise ValueError("a path through a link")


def _once(seen, path, what):
    # lower-cased: a Mac's disk does not tell "A" from "a"
    low = path.lower()
    if low in seen:
        raise ValueError("%s twice" % path)
    seen[low] = what


def own_list_asset(asset_name, new_version, version, repo=GITHUB_REPO):
    """The file list *version* (the one running) was released with, named
    after *asset_name* of *new_version*.  No SHA-256: nothing rests on it,
    since what is built is checked against the new version's list."""
    base = os.path.splitext(asset_name)[0]
    if "_v%s_" % new_version not in base:
        raise DeltaUnavailable("the download is not named after its version")
    name = (base.replace("_v%s_" % new_version, "_v%s_" % version)
            + MANIFEST_SUFFIX)
    return {"name": name, "sha256": None,
            "url": "https://github.com/%s/releases/download/v%s/%s"
                   % (repo, version, name)}


def fetch_lists(installer, new_version, version, kind, opener=None,
                repo=GITHUB_REPO):
    """``(new list, own list or None, bytes downloaded)`` for updating
    *version* to *new_version* with *installer* (the updater's asset
    dict)."""
    asset = installer.get("delta")
    if not asset or not asset.get("sha256"):
        raise DeltaUnavailable("the release has no file list")
    own = own_list_asset(installer["name"], new_version, version, repo)

    def _own():
        try:
            raw = fetch_list_bytes(own, opener)
            return parse_list(raw, version, kind), len(raw)
        except DeltaUnavailable:
            return None, 0
    with ThreadPoolExecutor(1) as ex:
        old = ex.submit(_own)
        raw = fetch_list_bytes(asset, opener)
        new = parse_list(raw, new_version, kind)
        old, size = old.result()
        return new, old, len(raw) + size


# ----------------------------------------------------------------------
# downloading ranges
# ----------------------------------------------------------------------

class _Ranges:
    """Fetches byte ranges, several at a time.  GitHub answers a release
    download with a redirect that is slower than the range itself, so where
    it led is remembered and the next range goes there directly."""

    def __init__(self, opener, cancel_cb, progress_cb, total):
        self.opener = opener or net.urlopen
        self.cancel_cb = cancel_cb
        self.progress_cb = progress_cb
        self.total = total
        self.got = 0
        self.lock = threading.Lock()
        self.led_to = {}
        self.stop = False

    def _stopped(self):
        return self.stop or bool(self.cancel_cb and self.cancel_cb())

    def _count(self, n):
        with self.lock:
            self.got += n
            if self.progress_cb:
                self.progress_cb(self.got, self.total)

    def _once(self, url, start, length, count):
        direct = self.led_to.get(url)
        req = urllib.request.Request(direct or url, headers={
            "User-Agent": _UA,
            "Range": "bytes=%d-%d" % (start, start + length - 1)})
        data = bytearray()
        with self.opener(req, timeout=TIMEOUT) as resp:
            status = getattr(resp, "status", None)
            if status != 206:
                raise DeltaUnavailable("the download server ignored the "
                                       "range request (HTTP %s)" % status)
            where = resp.geturl() if hasattr(resp, "geturl") else None
            if where and where.startswith("https://"):
                self.led_to[url] = where
            _read_exact(resp, length, self._stopped, data.extend, count)
        return bytes(data)

    def _job(self, job, handle):
        url, start, length, what = job
        last = None
        for _ in range(FETCH_TRIES):
            if self._stopped():
                raise InterruptedError("download canceled")
            mine = [0]

            def _mine(n):
                mine[0] += n
                self._count(n)
            try:
                handle(what, start, self._once(url, start, length, _mine))
                return
            except (InterruptedError, DeltaUnavailable):
                raise
            except Exception as e:                          # noqa: BLE001
                last = e
                self.led_to.pop(url, None)      # it may have expired
                self._count(-mine[0])           # fetched again
        raise DeltaUnavailable("a changed part could not be downloaded "
                               "(%s: %s)" % (type(last).__name__, last))

    def run(self, jobs, handle):
        """Fetch *jobs* (``(url, start, length, what)``) and give each to
        ``handle(what, start, data)``.  The first failure stops the rest."""
        first = []

        def _one(job):
            if self.stop:
                return
            try:
                self._job(job, handle)
            except BaseException as e:                      # noqa: BLE001
                with self.lock:
                    self.stop = True
                    first.append(e)
        if not jobs:
            return
        if self.progress_cb:
            self.progress_cb(0, self.total)
        with ThreadPoolExecutor(FETCH_THREADS) as ex:
            list(ex.map(_one, jobs))
        if first:
            raise first[0]


def _too_much(need, whole):
    if whole and need > whole * MAX_SHARE:
        raise DeltaUnavailable("%.0f MB of it changed, too much to be worth "
                               "it" % (need / 1e6))


# ----------------------------------------------------------------------
# Linux: the AppImage
# ----------------------------------------------------------------------

def plan_appimage(new, old):
    """How the new AppImage comes together: ``[[offset, length, source]]``
    in order, *source* being the offset in the old one or None for bytes to
    download."""
    have, at = {}, 0
    for pid, length in zip(old["ids"], old["lens"]):
        have.setdefault((pid, length), at)
        at += length
    plan, at = [], 0
    for pid, length in zip(new["ids"], new["lens"]):
        src = have.get((pid, length))
        last = plan[-1] if plan else None
        if last and (src is None if last[2] is None
                     else src == last[2] + last[1]):
            last[1] += length
        else:
            plan.append([at, length, src])
        at += length
    return plan


def build_appimage(new, old, current, url, dest, *, sha256, opener=None,
                   cancel_cb=None, progress_cb=None):
    """Write the AppImage *new* describes to *dest*, from *current* (the
    AppImage *old* describes) and byte ranges of *url*.  *sha256* is what
    GitHub publishes for it, and what comes out must have it.  *dest* gets
    its name only then; nothing is left behind otherwise.

    ``progress_cb(done, total)`` counts downloaded bytes.  Returns
    ``{"fetched_bytes", "requests"}``."""
    if not sha256 or new["sha256"] != sha256:
        raise DeltaUnavailable("the file list is for another download")
    if old is None:
        raise DeltaUnavailable("the running version has no file list")
    try:
        if os.path.getsize(current) != old["size"]:
            raise DeltaUnavailable("the running AppImage is not the one that "
                                   "was released")
    except OSError as e:
        raise DeltaUnavailable("the running AppImage cannot be read (%s)" % e)
    plan = plan_appimage(new, old)
    jobs = []
    for span in plan_spans([(o, n) for o, n, src in plan if src is None],
                           GAP, MAX_SPAN):
        start, end = span[0][0], span[-1][0] + span[-1][1]
        for at in range(start, end, MAX_SPAN):
            jobs.append((url, at, min(MAX_SPAN, end - at), None))
    need = sum(j[2] for j in jobs)
    _too_much(need, new["size"])
    part = str(dest) + ".part"
    try:
        with open(part, "wb") as f:
            f.truncate(new["size"])

        def _write(_what, start, data):
            with open(part, "r+b") as f:
                f.seek(start)
                f.write(data)
        _Ranges(opener, cancel_cb, progress_cb, need).run(jobs, _write)
        digest = hashlib.sha256()
        with open(part, "r+b") as out, open(current, "rb") as src:
            for off, length, where in plan:
                out.seek(off)
                if where is not None:
                    src.seek(where)
                while length:
                    if cancel_cb and cancel_cb():
                        raise InterruptedError("download canceled")
                    chunk = (out if where is None else src).read(
                        min(_CHUNK, length))
                    if not chunk:
                        raise DeltaUnavailable("the running AppImage ended "
                                               "early")
                    digest.update(chunk)
                    if where is not None:
                        out.write(chunk)
                    length -= len(chunk)
        if digest.hexdigest() != sha256:
            raise DeltaUnavailable("the result is not the released file")
        os.replace(part, dest)
    except BaseException:
        try:
            os.unlink(part)
        except OSError:
            pass
        raise
    return {"fetched_bytes": need, "requests": len(jobs)}


# ----------------------------------------------------------------------
# macOS: the .app
# ----------------------------------------------------------------------

def _at(root, path):
    return os.path.join(root, *path.split("/"))


class _Spool:
    """The downloaded pieces, unpacked, in one scratch file."""

    def __init__(self, path):
        self.path = path
        self.where = {}             # piece id -> (offset, length)
        self.size = 0

    def add(self, pid, length):
        self.where[pid] = (self.size, length)
        self.size += length


def build_app(new, old, bundle, staged, *, whole_size=0, repo=GITHUB_REPO,
              opener=None, cancel_cb=None, progress_cb=None):
    """Make *staged* the ``.app`` that *new* describes, from *bundle* (the
    running one, which *old* describes; None when its list is not to be had,
    and changed files then come down whole).  *staged* is replaced, and gone
    again after any failure.

    ``progress_cb(done, total)`` counts downloaded bytes.  Returns
    ``{"fetched_bytes", "requests", "changed": [paths]}``."""
    shutil.rmtree(staged, ignore_errors=True)
    spool = _Spool(str(staged) + ".pieces")
    try:
        os.makedirs(staged)
        return _build_app(new, old, bundle, staged, spool, whole_size, repo,
                          opener, cancel_cb, progress_cb)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    finally:
        try:
            os.unlink(spool.path)
        except OSError:
            pass


def _build_app(new, old, bundle, staged, spool, whole_size, repo, opener,
               cancel_cb, progress_cb):
    def _check():
        if cancel_cb and cancel_cb():
            raise InterruptedError("download canceled")

    for path in sorted({os.path.dirname(r[0]) for r in new["files"]}
                       | {os.path.dirname(r[0]) for r in new["links"]}
                       | {r[0] for r in new["dirs"]}):
        if path:
            os.makedirs(_at(staged, path), exist_ok=True)

    # files that did not change
    def _copy(row):
        _check()
        path, size, sha, mode = row[:4]
        dst = _at(staged, path)
        if not _take_local(_at(bundle, path), dst, size, sha):
            return row
        os.chmod(dst, mode)
        return None
    with ThreadPoolExecutor(COPY_THREADS) as ex:
        changed = [r for r in ex.map(_copy, new["files"]) if r]

    # which pieces of the others are here: where the running version's own
    # list says, if the bytes really are that piece
    listed = {}
    if old:
        for path, _size, _sha, _mode, count, first in old["files"]:
            off = 0
            for i in range(first, first + count):
                listed.setdefault(old["ids"][i], (path, off, old["lens"][i]))
                off += old["lens"][i]
    local, fetch = {}, {}
    wanted = {}
    for row in changed:
        for i in range(row[5], row[5] + row[4]):
            wanted.setdefault(new["ids"][i], i)
    by_file = {}
    for pid, i in wanted.items():
        spot = listed.get(pid)
        if spot and spot[2] == new["lens"][i]:
            by_file.setdefault(spot[0], []).append((spot[1], spot[2], pid))
        else:
            fetch[pid] = i
    for path, spots in by_file.items():
        _check()
        try:
            with open(_at(bundle, path), "rb") as f:
                for off, length, pid in sorted(spots):
                    f.seek(off)
                    if piece_id(f.read(length)) == pid:
                        local[pid] = (path, off, length)
        except OSError:
            pass
        for _off, _length, pid in spots:
            if pid not in local:
                fetch[pid] = wanted[pid]

    by_pack = {}
    for pid, i in fetch.items():
        spool.add(pid, new["lens"][i])
        by_pack.setdefault(new["pack"][i], []).append(
            (new["offs"][i], new["clens"][i], new["lens"][i], pid))
    jobs = []
    for pi, blobs in sorted(by_pack.items()):
        for span in plan_spans(blobs, GAP, MAX_SPAN):
            jobs.append((pack_url(new["packs"][pi], repo), span[0][0],
                         span[-1][0] + span[-1][1] - span[0][0], span))
    need = sum(j[2] for j in jobs)
    _too_much(need, whole_size)

    def _unpack(span, start, data):
        with open(spool.path, "r+b") as f:
            for off, clen, length, pid in span:
                raw = data[off - start:off - start + clen]
                if clen != length:          # packed; same length = as it is
                    raw = zlib.decompressobj().decompress(raw, length + 1)
                if len(raw) != length or piece_id(raw) != pid:
                    raise ValueError("a part failed its integrity check")
                f.seek(spool.where[pid][0])
                f.write(raw)
    with open(spool.path, "wb") as f:
        f.truncate(spool.size)
    _Ranges(opener, cancel_cb, progress_cb, need).run(jobs, _unpack)

    def _assemble(row):
        path, _size, sha, mode, count, first = row
        dst = _at(staged, path)
        digest = hashlib.sha256()
        files = {}
        try:
            with open(dst, "wb") as out:
                for i in range(first, first + count):
                    _check()
                    pid = new["ids"][i]
                    if pid in local:
                        src, off, length = local[pid]
                        src = _at(bundle, src)
                    else:
                        src, (off, length) = spool.path, spool.where[pid]
                    if src not in files:
                        files[src] = open(src, "rb")
                    files[src].seek(off)
                    data = files[src].read(length)
                    digest.update(data)
                    out.write(data)
        finally:
            for f in files.values():
                f.close()
        if digest.hexdigest() != sha:
            raise DeltaUnavailable("%s failed its integrity check" % path)
        os.chmod(dst, mode)
    with ThreadPoolExecutor(COPY_THREADS) as ex:
        list(ex.map(_assemble, changed))

    for path, target in new["links"]:
        os.symlink(target, _at(staged, path))
    for path, mode in new["dirs"]:
        os.chmod(_at(staged, path), mode)
    return {"fetched_bytes": need, "requests": len(jobs),
            "changed": sorted(r[0] for r in changed)}
