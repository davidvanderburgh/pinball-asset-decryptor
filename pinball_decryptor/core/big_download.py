"""Fetch one very big file (a card image is 2 to 12 GB) so that a dropped
line, a cancel or the app closing costs nothing that already came in
(PAD-2443).

The bytes go to ``<name>.part`` with a small ``<name>.part.json`` beside it
that says which file they are (its size and its SHA-1, or the server's own
change marks where it gives no SHA-1).  A later press picks up from the last
byte as long as the server still offers that same file; a different one
starts over.  The file gets its real name only when it is whole
and its SHA-1 matches.

Nothing here knows whose file it is: *allow(url)* is the maker's own rule for
which addresses may be read, and it is asked again about where a redirect
ended up.  :mod:`.updater` keeps its own, smaller loop: an installer is never
resumed over a restart.
"""

import hashlib
import http.client
import io
import json
import os
import shutil
import time
import urllib.error
import urllib.request
import zipfile

from . import net

PART = ".part"
NOTE = ".part.json"
CHUNK = 1024 * 1024
TIMEOUT = 60
#: Drops in a row that bring nothing before giving up; a drop that brought
#: some bytes starts the count again.
TRIES = 5
#: Seconds before the 2nd, 3rd... try.
WAITS = (1, 3, 8, 15)
#: Room left over on the drive after the download.
SPARE = 500 * 1000 * 1000
#: The biggest file a FAT32 drive holds.
FAT32_MAX = (1 << 32) - 1


class Cancelled(Exception):
    """The user stopped it.  What came in is kept."""


class NotAllowed(ValueError):
    """The address is not one the maker's files live at."""


class WrongFile(ValueError):
    """What came in is not what the server said it would be."""


class NoRoom(OSError):
    """The drive is too full (or cannot hold a file this big)."""


def _request(url, allow, method="GET", first=None, last=None, opener=None,
             same=""):
    if allow is not None and not allow(url):
        raise NotAllowed("PAD does not download from %s" % url)
    # Pinball-Asset-Decryptor/x.y, nothing about the user
    from .. import __version__
    headers = {"User-Agent": "Pinball-Asset-Decryptor/%s" % __version__,
               "Accept-Encoding": "identity"}
    if first is not None:
        headers["Range"] = "bytes=%d-%s" % (first, "" if last is None
                                            else last)
        if same:                # a file that changed comes from its start
            headers["If-Range"] = same
    resp = (opener or net.urlopen)(
        urllib.request.Request(url, headers=headers, method=method),
        timeout=TIMEOUT)
    end = getattr(resp, "url", None) or url
    if allow is not None and not allow(end):
        resp.close()
        raise NotAllowed("PAD does not download from %s" % end)
    return resp


def _sha1_of(headers):
    """The SHA-1 a Backblaze answer carries, or ``""``."""
    for name in ("x-bz-info-large_file_sha1", "x-bz-content-sha1"):
        v = (headers.get(name) or "").strip().lower()
        v = v[len("unverified:"):] if v.startswith("unverified:") else v
        if len(v) == 40 and all(c in "0123456789abcdef" for c in v):
            return v
    return ""


def ask(url, *, allow=None, opener=None):
    """``{"size", "sha1", "etag", "modified"}`` of the file at *url*, without
    fetching it.  All but *size* are ``""`` when the server does not say."""
    with _request(url, allow, "HEAD", opener=opener) as r:
        size = int(r.headers.get("Content-Length") or 0)
        if (r.headers.get("Content-Type") or "").lower().startswith(
                "text/html"):
            raise WrongFile("the server answers with a web page, not the "
                            "file")
        if size <= 0:
            raise WrongFile("the server does not say how big the file is")
        etag = (r.headers.get("ETag") or "").strip()
        return {"size": size, "sha1": _sha1_of(r.headers),
                "etag": "" if etag.startswith("W/") else etag,
                "modified": (r.headers.get("Last-Modified") or "").strip()}


def _same(note, facts):
    """True when *note* (a part's) is about the file *facts* describe.  A
    server that gives nothing to tell two files of one size apart is never
    trusted to go on with a part."""
    if note.get("size") != facts["size"]:
        return False
    for mark in ("sha1", "etag", "modified"):
        if facts.get(mark) or note.get(mark):
            return facts.get(mark) == note.get(mark)
    return False


class _Remote(io.RawIOBase):
    """A file on the server, read in ranges: enough for ZipFile to read the
    directory at the end of a zip without fetching the zip."""

    def __init__(self, url, size, allow, opener):
        super().__init__()
        self._a = (url, allow, opener)
        self._size, self._pos = size, 0

    def readable(self):
        return True

    def seekable(self):
        return True

    def tell(self):
        return self._pos

    def seek(self, off, whence=0):
        self._pos = max(0, off + (0, self._pos, self._size)[whence])
        return self._pos

    def read(self, n=-1):
        left = self._size - self._pos
        n = left if n is None or n < 0 else min(n, left)
        if n <= 0:
            return b""
        if n > 16 * CHUNK:
            raise WrongFile("the zip's directory is not at its end")
        url, allow, opener = self._a
        with _request(url, allow, first=self._pos, last=self._pos + n - 1,
                      opener=opener) as r:
            if getattr(r, "status", 206) != 206:
                raise WrongFile("the server cannot send part of a file")
            b = r.read(n)
        self._pos += len(b)
        return b


def zip_contents(url, size, *, allow=None, opener=None):
    """``[(name, unpacked size)]`` of the zip at *url*, reading only its
    end."""
    with zipfile.ZipFile(_Remote(url, size, allow, opener)) as z:
        return [(i.filename, i.file_size) for i in z.infolist()
                if not i.is_dir()]


def _note_of(path):
    try:
        with open(path + NOTE, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def held(path, facts):
    """Bytes of *path* already in from an earlier try at the same file."""
    if not _same(_note_of(path), facts):
        return 0
    try:
        n = os.path.getsize(path + PART)
    except OSError:
        return 0
    return n if n <= facts["size"] else 0


def drop(path):
    """Forget a part download."""
    for p in (path + PART, path + NOTE):
        try:
            os.remove(p)
        except OSError:
            pass


def _filesystem(folder):
    from .sparse_card import volume_facts
    try:
        return str((volume_facts(folder) or {}).get("fs") or "").lower()
    except Exception:                                     # noqa: BLE001
        return ""


def need_room(folder, need, biggest=0):
    """Raise :class:`NoRoom` unless *folder*'s drive has *need* bytes free
    and can hold one file of *biggest* bytes."""
    if biggest > FAT32_MAX and _filesystem(folder) in ("fat32", "fat",
                                                       "vfat", "msdos"):
        raise NoRoom("%s is a FAT32 drive, which cannot hold a file over "
                     "4 GB. Pick a folder on another drive." % folder)
    free = shutil.disk_usage(folder).free
    if free < need + SPARE:
        raise NoRoom("%s has %.1f GB free, and this needs %.1f GB. Free some "
                     "space or pick a folder on another drive."
                     % (folder, free / 1e9, (need + SPARE) / 1e9))


def fetch(url, path, facts, *, progress=None, cancel=None, allow=None,
          opener=None, sleep=time.sleep):
    """Bring *url* to *path*; returns *path*.  *facts* is :func:`ask`'s
    answer.  ``progress(done, total)`` runs as bytes come in and *cancel()*
    truthy stops it (:class:`Cancelled`).  The part stays on a cancel or a
    dead line, and goes when it proves to be the wrong bytes."""
    total = facts["size"]
    part = path + PART
    done = held(path, facts)
    if not done:
        drop(path)
        with open(path + NOTE, "w", encoding="utf-8") as f:
            json.dump({k: facts.get(k) or "" for k in (
                "size", "sha1", "etag", "modified")}, f)
    same = facts.get("etag") or facts.get("modified") or ""
    digest = hashlib.sha1()
    with open(part, "r+b" if done else "wb") as out:
        left = done
        while left:                     # what is already in counts too
            if cancel and cancel():
                raise Cancelled()
            b = out.read(min(CHUNK, left))
            if not b:
                raise WrongFile("the part download cannot be read back")
            digest.update(b)
            left -= len(b)
        dry = 0
        while done < total:
            got = 0
            try:
                with _request(url, allow, first=done or None,
                              opener=opener, same=same) as r:
                    if done and getattr(r, "status", None) != 206:
                        out.seek(0)     # it sent the file from the start
                        out.truncate()
                        digest, done = hashlib.sha1(), 0
                    while True:
                        if cancel and cancel():
                            raise Cancelled()
                        b = r.read(CHUNK)
                        if not b:
                            break
                        if done + len(b) > total:
                            raise WrongFile("the file is bigger than the "
                                            "server said")
                        out.write(b)
                        digest.update(b)
                        done += len(b)
                        got += len(b)
                        if progress:
                            progress(done, total)
                why = None
            except urllib.error.HTTPError as e:
                if e.code < 500 and e.code not in (408, 429):
                    raise
                why = e
            except http.client.HTTPException as e:
                why = e
            except OSError as e:
                if e.errno == 28 or getattr(e, "winerror", 0) == 112:
                    raise NoRoom("%s is full. What came in is kept."
                                 % os.path.dirname(path)) from e
                why = e
            if done >= total:
                break
            dry = 0 if got else dry + 1
            if dry >= TRIES:
                raise OSError("the connection keeps dropping (%.1f of %.1f GB "
                              "in). What came in is kept: press Get again to "
                              "carry on." % (done / 1e9, total / 1e9)) from why
            wait = WAITS[min(dry, len(WAITS) - 1)]
            while wait > 0:
                if cancel and cancel():
                    raise Cancelled()
                sleep(min(wait, 0.5))
                wait -= 0.5
    if facts["sha1"] and digest.hexdigest() != facts["sha1"]:
        drop(path)
        raise WrongFile("the download came in damaged (its checksum is "
                        "wrong), so it was thrown away. Try again.")
    os.replace(part, path)
    try:
        os.remove(path + NOTE)
    except OSError:
        pass
    return path
