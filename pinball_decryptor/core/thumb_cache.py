"""Small pictures for the picture lists (PAD-2282).

A list cell is about 36 pixels wide; the picture behind it can be a whole 1920x1080 frame.  :func:`get` hands back a
small PNG of a picture file, made once and kept on disk.

One entry per picture and box size, named after the picture's path.  The entry starts with the size and modified time
of the file it was made from, so a replaced picture's entry is made again over the old one: never stale, never piling
up.  No UI in here; ``webui/server.py`` serves it as ``/thumb``.
"""

import hashlib
import io
import os
import struct
import tempfile
import threading
import time

VERSION = 1
MAX_BYTES = 200 * 1024 * 1024
MAX_AGE = 30 * 86400
TOUCH_AFTER = 86400                 # a used entry's date is moved on at most once a day

_HEAD = struct.Struct("<8sQq")      # magic, the picture's size, its modified time (ns)
_MAGIC = b"PADTHM%02d" % VERSION
_PNG = b"\x89PNG\r\n\x1a\n"
_IEND = b"IEND\xaeB`\x82"
_decoding = threading.BoundedSemaphore(4)
_trim_lock = threading.Lock()
_trimmed = False


def cache_dir():
    base = os.environ.get("PAD_THUMB_CACHE")
    if base:
        return base
    root = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(root, "pinball_decryptor", "thumbs")


def stamp(st):
    """A short text that changes when the file does (*st*: its ``os.stat`` or ``DirEntry.stat``)."""
    return "%x-%x" % (st.st_size, st.st_mtime_ns)


def entry_path(path, w, h):
    key = "%d|%s|%d|%d" % (VERSION, os.path.normcase(os.path.abspath(path)), w, h)
    name = hashlib.sha1(key.encode("utf-8", "surrogatepass")).hexdigest()
    return os.path.join(cache_dir(), name[:2], name + ".thumb")


def get(path, w, h):
    """The picture file *path* as PNG bytes no larger than *w* x *h*, or None: show the file itself (it is that small
    already, it moves, or it can't be read as a picture)."""
    try:
        st = os.stat(path)          # before the decode: a file replaced meanwhile makes this entry out of date
    except OSError:
        return None
    head = _HEAD.pack(_MAGIC, st.st_size, st.st_mtime_ns)
    entry = entry_path(path, w, h)
    data = _read(entry, head)
    if data is None:
        with _decoding:
            data = _read(entry, head)       # another request made it while this one waited
            if data is None:
                data = _make(path, w, h)
                if data is not None:
                    _write(entry, head + data)
        trim_once()
    return data


def _read(entry, head, start=_PNG, end=_IEND):
    try:
        with open(entry, "rb") as f:
            raw = f.read()
            used = os.fstat(f.fileno()).st_mtime
    except OSError:
        return None
    data = raw[len(head):]
    if raw[:len(head)] != head or not data.startswith(start) or not data.endswith(end):
        return None
    if time.time() - used > TOUCH_AFTER:
        try:
            os.utime(entry)
        except OSError:
            pass
    return data


def _write(entry, raw):
    """Never fails the picture: a full disk or a reader holding the entry only means it is made again next time."""
    tmp = None
    try:
        folder = os.path.dirname(entry)
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".tmp", dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp, entry)
    except OSError:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _make(path, w, h):
    try:
        from PIL import Image, ImageOps
        from .image import open_picture
        with open_picture(path) as im:
            if getattr(im, "is_animated", False) or (im.width <= w and im.height <= h):
                return None
            icc = im.info.get("icc_profile")
            if im.format == "JPEG":
                im.draft(None, (w * 2, h * 2))      # decode at a fraction of the size
            im = ImageOps.exif_transpose(im)
            if im.mode.startswith("I") or im.mode == "F":
                im = _deep_to_8bit(im)
            if im.mode in ("LA", "La", "PA", "RGBa") or "transparency" in im.info:
                im = im.convert("RGBA")
            elif im.mode not in ("L", "RGB", "RGBA"):
                if im.mode == "CMYK":
                    icc = None                      # it describes inks, not the RGB made here
                im = im.convert("RGB")
            im.thumbnail((w, h), Image.LANCZOS)
            out = io.BytesIO()
            im.save(out, "PNG", **({"icc_profile": icc} if icc else {}))
            return out.getvalue()
    except Exception:                               # noqa: BLE001 - not a picture Pillow reads: the browser may
        return None


def _deep_to_8bit(im):
    """16-bit grey, which a plain convert clips to white."""
    if im.mode == "F":
        return im.convert("L")
    return im.convert("I").point(lambda v: v * (1 / 257.0)).convert("L")


# ---- keeping it small --------------------------------------------------------------------------------------------
def trim_once():
    """Tidy the folder in the background, once per run of the app."""
    global _trimmed
    with _trim_lock:
        if _trimmed:
            return
        _trimmed = True
    threading.Thread(target=trim, daemon=True, name="thumb-trim").start()


def trim(max_bytes=None, max_age=MAX_AGE, folder=None, ext=".thumb"):
    """Drop the entries unused for *max_age* seconds, then the longest unused until they fit in *max_bytes*.
    *folder*, *ext*: another cache kept the same way (``clip_strip``)."""
    max_bytes = MAX_BYTES if max_bytes is None else max_bytes
    now, kept = time.time(), []
    for sub, _dirs, names in os.walk(folder or cache_dir()):
        for name in names:
            if not name.endswith((ext, ".tmp")):
                continue
            p = os.path.join(sub, name)
            try:
                st = os.stat(p)
            except OSError:
                continue
            # a .tmp an hour old was left by a run that was killed
            if now - st.st_mtime > (max_age if name.endswith(ext) else 3600):
                _drop(p)
            else:
                kept.append((st.st_mtime, st.st_size, p))
    total = sum(k[1] for k in kept)
    for _used, size, p in sorted(kept):
        if total <= max_bytes:
            break
        _drop(p)
        total -= size


def _drop(p):
    try:
        os.unlink(p)
    except OSError:
        pass
