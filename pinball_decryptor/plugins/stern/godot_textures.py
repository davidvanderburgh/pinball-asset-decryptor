"""The Godot game's changed pictures, encoded for a Write or an emulator set
(PAD-2166).

A Spike 3 Godot game's picture goes back as a lossless WebP texture with
every mip level (:func:`.godot_pck.encode_texture`), close to half a second
each at the card's settings.  A heavily edited project has a thousand of them,
and every set an emulator Start builds (any edit moves the project's
fingerprint, a sound too) used to encode them all again, one after another.
So here:

* each picture is a :class:`Job`, encoded only once the Write knows which
  source wins an entry changed in two places (``images/godot`` and the Godot
  project), so a picture edited in both is encoded once;
* each texture is kept in the project's ``.write_cache/godot_textures`` under
  its entry, with the key of what it was made from (the picture's MD5, the
  original texture's MD5, the settings, :data:`.godot_pck.ENCODE_REV`): an
  unchanged picture is read back, not encoded, and the cache holds one file per
  texture, never more;
* the rest are encoded on a pool of threads (Pillow's WebP and resize let go of
  the GIL: 7.6x on 16 cores), reporting how far it is.
"""

import hashlib
import os
import threading

from . import godot_pck as G

CACHE_DIR = os.path.join(".write_cache", "godot_textures")
_MAGIC = b"PADGT1\n"


class Job:
    """One texture to make from the picture file *path*.

    *name* names the texture for the cache (card path and entry).  *orig*:
    ``() -> bytes`` of the texture it replaces, or ``None`` for a texture the
    game never had (:func:`.godot_pck.new_texture`); *orig_md5* the pack
    directory's MD5 of it, so a cached texture is found without reading the
    card.  *src_md5* the picture's MD5 when the caller has it."""

    __slots__ = ("path", "name", "orig", "orig_md5", "src_md5", "data",
                 "resized", "reused")

    def __init__(self, path, name, orig=None, orig_md5=None, src_md5=None):
        self.path = path
        self.name = name
        self.orig = orig
        self.orig_md5 = orig_md5
        self.src_md5 = src_md5
        self.data = None
        self.resized = False    # the picture was not the size of the one it replaces
        self.reused = False     # read back from the cache


def _md5_file(path):
    h = hashlib.md5()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _cache_file(cache_dir, job, fast):
    n = hashlib.sha1(("%s|%s" % (job.name, "fast" if fast else "card"))
                     .encode("utf-8")).hexdigest()
    return os.path.join(cache_dir, n[:2], n + ".ctex")


def _cache_get(path, key):
    try:
        with open(path, "rb") as f:
            head = f.read(len(_MAGIC) + len(key) + 1)
            if head != _MAGIC + key + b"\n":
                return None
            flag = f.read(1)
            data = f.read()
    except OSError:
        return None
    if flag not in (b"0", b"1") or not data:
        return None
    return data, flag == b"1"


def _cache_put(path, key, data, resized):
    tmp = "%s.%d.%d.tmp" % (path, os.getpid(), threading.get_ident())
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(_MAGIC + key + b"\n" + (b"1" if resized else b"0") + data)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


#: PAD-2166: the Godot project's scripts, scenes and fonts as GDRE Tools made
#: them (one GDRE run each), kept the same way
CONVERT_DIR = os.path.join(".write_cache", "godot_convert")
#: bump when what those conversions make changes
CONVERT_REV = 1


def cached(cache_dir, name, key, make):
    """``make()`` (bytes), or what it made last time for *name* when *key*
    (str) is the one it was made under; kept in *cache_dir* (``None``: no
    cache).  One file per *name*, so the cache never outgrows the project."""
    if not cache_dir:
        return make()
    key = ("%d|%s" % (CONVERT_REV, key)).encode("utf-8")
    n = hashlib.sha1(name.encode("utf-8")).hexdigest()
    where = os.path.join(cache_dir, n[:2], n + ".bin")
    hit = _cache_get(where, key)
    if hit is not None:
        return hit[0]
    data = make()
    _cache_put(where, key, data, False)
    return data


def md5_of(path):
    """The MD5 (hex) of file *path*."""
    return _md5_file(path)


def _workers():
    return max(1, min(12, (os.cpu_count() or 2) - 1))


def encode(jobs, fast=False, cache_dir=None, progress=None, cancel=None,
           workers=None):
    """Fill each of *jobs*' ``data`` (and ``resized`` / ``reused``).  *fast*:
    the emulator's quicker lossless settings (:func:`.godot_pck._levels`).
    *cache_dir*: where the textures are kept between runs (``None``: none
    kept).  *progress* ``(done, total)``.  Returns ``False`` when *cancel*
    stopped it, else ``True``; raises what encoding a picture raises
    (:class:`.godot_pck.PckError`, Pillow's errors)."""
    from concurrent.futures import ThreadPoolExecutor
    from PIL import Image
    cancel = cancel or (lambda: False)
    jobs = list(jobs)
    total = len(jobs)
    if not total:
        return True
    read_lock = threading.Lock()      # the card reader seeks: one read at a time
    count_lock = threading.Lock()
    done = [0]
    settings = "%d|%s" % (G.ENCODE_REV, "fast" if fast else "card")

    def orig_bytes(job):
        with read_lock:
            return job.orig()

    def key_of(job):
        if job.orig is None:
            oid = "new"
        elif job.orig_md5 and any(job.orig_md5):
            oid = bytes(job.orig_md5).hex()
        else:
            oid = hashlib.md5(orig_bytes(job)).hexdigest()
        src = job.src_md5 or _md5_file(job.path)
        return ("%s|%s|%s" % (settings, src, oid)).encode("ascii")

    def one(job):
        if cancel():
            return
        key = where = None
        if cache_dir:
            key = key_of(job)
            where = _cache_file(cache_dir, job, fast)
            hit = _cache_get(where, key)
            if hit is not None:
                job.data, job.resized = hit
                job.reused = True
        if job.data is None:
            with Image.open(job.path) as im:
                im.load()
                if job.orig is None:
                    job.data = G.new_texture(im, fast)
                else:
                    orig = orig_bytes(job)
                    job.resized = im.size != G.Texture(orig).picture_size()
                    job.data = G.encode_texture(im, orig, fast)
            if where:
                _cache_put(where, key, job.data, job.resized)
        with count_lock:
            done[0] += 1
            n = done[0]
        if progress:
            progress(n, total)

    n = workers or _workers()
    if n == 1 or total == 1:
        for job in jobs:
            one(job)
    else:
        with ThreadPoolExecutor(max_workers=min(n, total),
                                thread_name_prefix="godot-tex") as ex:
            futs = [ex.submit(one, job) for job in jobs]
            try:
                for f in futs:
                    f.result()
            except BaseException:
                for f in futs:
                    f.cancel()
                raise
    return not cancel() and all(j.data is not None for j in jobs)
