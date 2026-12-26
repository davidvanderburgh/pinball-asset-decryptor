"""Copy a built update onto a USB stick, under the name and in the folder the
machine looks for it, and check the copy (PAD-2365).

The maker's plugin says what its machine wants (``Manufacturer.usb_update`` ->
:class:`UsbUpdate`); everything else is here, for every maker alike:

* :func:`check` looks at the stick before anything is written,
* :func:`copy` writes, reads the copy back from the stick itself and compares.

It only ever adds the update (or replaces the file of the same name).  It
never formats a stick and never deletes a file it did not write.
"""

import hashlib
import mmap
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass

FAT_MAX = 2 ** 32 - 1           # the biggest file FAT32 can hold
CHUNK = 1 << 20
#: what the copy is called until it has been checked: no machine looks for it
CHANGED = "The build changed while it was being copied. Copy it again."
PART = ".pad-part"


class Refused(Exception):
    """The copy can't be made or did not come out right; the words are for the user."""


class Canceled(Exception):
    pass


@dataclass(frozen=True)
class UsbUpdate:
    source: str = ""            # the built file on this computer
    name: str = ""              # what the machine wants it called
    folder: str = ""            # the folder on the stick, "" = not in any folder
    #: the folder inside the built zip whose files go into *folder*, unpacked,
    #: ending in "/"; None = the built file is copied as it is
    unpack: object = None
    #: a pattern for the names the machine takes as an update (whole name)
    takes: str = ""
    #: a name of the maker's own, shown when *name* does not fit *takes*
    like: str = ""
    #: the machine stops with an error when it finds two updates on the stick
    alone: bool = False
    #: the player picks the file by its name at the machine (Stern SAM); the
    #: other machines look for the name themselves
    picked: bool = False
    #: what to do at the machine, one sentence each
    steps: tuple = ()
    #: the machine is known to read these sticks only; others get a warning
    fs: tuple = ("FAT32",)
    #: a reason this update can't go on a stick, "" when it can
    why: str = ""

    @property
    def place(self):
        """The file or folder as it shows on the stick."""
        if self.unpack is not None:
            return self.folder + "/"
        return (self.folder + "/" if self.folder else "") + self.name


def offered(mfr):
    """True when *mfr*'s machines update from a file on a USB stick."""
    return bool(mfr.updates_from_usb)


def pick_name(pattern, *paths):
    """The first of *paths* whose file name fits *pattern*, as a name: the
    build keeps the original's name unless the user typed another one, and a
    machine only looks at names it knows.  "" when none fits."""
    for p in paths:
        name = os.path.basename(p or "")
        if name and re.fullmatch(pattern, name, re.I):
            return name
    return ""


def size_words(n):
    if n >= 1e9:
        return "%.1f GB" % (n / 1e9)
    return "%d MB" % max(1, round(n / 1e6))


# ------------------------------------------------------------ what gets written
@dataclass(frozen=True)
class _Item:
    rel: str                    # path on the stick, "/" separated
    size: int
    member: str = ""            # the zip member, "" = the built file itself


def _items(plan):
    if plan.unpack is None:
        return [_Item(plan.place, os.path.getsize(plan.source))]
    out = []
    with zipfile.ZipFile(plan.source) as z:
        for info in z.infolist():
            if info.is_dir() or not info.filename.startswith(plan.unpack):
                continue
            rel = info.filename[len(plan.unpack):]
            if not rel or "\\" in rel or ":" in rel or any(p in ("", ".", "..") for p in rel.split("/")):
                raise Refused("The built update has a file with a name that can't go on a stick: %s" % info.filename)
            out.append(_Item(plan.folder + "/" + rel, info.file_size, info.filename))
    if not out:
        raise Refused("The built update has nothing in it to copy.")
    return out


def _on(stick, rel):
    return os.path.join(stick.path, *rel.split("/"))


def _same_file(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def others_on(plan, stick, items=None):
    """The other updates on the stick the machine could take instead, by name."""
    try:
        if plan.unpack is not None:
            top = _on(stick, plan.folder)
            ours = {i.rel.lower() for i in (items if items is not None else _items(plan))}
            out = []
            for folder, _dirs, files in os.walk(top):
                for f in files:
                    rel = os.path.relpath(os.path.join(folder, f), stick.path).replace(os.sep, "/")
                    if rel.lower() not in ours and not rel.lower().endswith(PART):
                        out.append(rel)
            return sorted(out)
        if not plan.takes:
            return []
        return sorted(n for n in os.listdir(_on(stick, plan.folder) if plan.folder else stick.path)
                      if n.lower() not in (plan.name.lower(), plan.name.lower() + PART) and re.fullmatch(plan.takes, n, re.I))
    except OSError:
        return []


def check(plan, stick):
    """What stands in the way of the copy, before a byte is written:
    ``[(kind, words)]``, kind "err" (can't copy) or "warn" (can)."""
    if plan.why:
        return [("err", plan.why)]
    if not os.path.isfile(plan.source):
        return [("err", "The built update isn't there any more. Build it again.")]
    try:
        items = _items(plan)
        free = shutil.disk_usage(stick.path).free
    except Refused as e:
        return [("err", str(e))]
    except zipfile.BadZipFile:
        return [("err", "The built update can't be opened. Build it again.")]
    except OSError:
        return [("err", "This stick can't be read. Unplug it, plug it in again and pick it once more.")]
    out = []
    if plan.unpack is None and _same_file(plan.source, _on(stick, plan.place)):
        return [("err", "The build is already on this stick, with the right name.")]
    total, biggest = sum(i.size for i in items), max(i.size for i in items)
    if stick.fat and biggest > FAT_MAX:
        out.append(("err", "The update is %s. A FAT32 stick can't hold a file over 4 GB." % size_words(biggest)))
    left = sum(_size(_on(stick, i.rel) + PART) for i in items)      # an earlier try's own leftovers go first
    there = [i for i in items if os.path.exists(_on(stick, i.rel))]
    if total > free + left:
        words = "The update needs %s and the stick has %s free." % (size_words(total), size_words(free))
        if there:
            words += " Delete the old %s from the stick first." % plan.place
        out.append(("err", words))
    elif there:
        out.append(("warn", "%s is on the stick already. The copy replaces it." % plan.place))
    if stick.fs and not stick.fat and stick.fs.upper() not in {f.upper() for f in plan.fs}:
        out.append(("warn", "This stick is %s. The machine may only read FAT32 sticks." % stick.fs))
    if plan.takes and plan.unpack is None and not re.fullmatch(plan.takes, plan.name, re.I):
        out.append(("warn", "The machine may not find a file with this name. Its own updates have names like %s."
                    % plan.like))
    others = others_on(plan, stick, items)
    if others:
        names = ", ".join(others[:3]) + (" and %d more" % (len(others) - 3) if len(others) > 3 else "")
        if plan.alone:
            out.append(("err", "Also on the stick: %s. The machine won't update when it finds more than one update, "
                               "so move the old one off the stick first." % names))
        else:
            out.append(("warn", "Also on the stick: %s. The machine may take that instead, so move it off the stick "
                                "first." % names))
    return out


def _size(path):
    try:
        return os.path.getsize(path)
    except OSError:
        return 0


# ------------------------------------------------------------ reading back from the stick
def _read_windows(path):
    """The file's bytes past Windows' file cache, so they come from the stick."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateFileW.restype = wintypes.HANDLE
    k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                wintypes.DWORD, wintypes.HANDLE]
    k32.ReadFile.argtypes = [wintypes.HANDLE, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                             wintypes.LPVOID]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    # GENERIC_READ, share read, OPEN_EXISTING, NO_BUFFERING | SEQUENTIAL_SCAN
    h = k32.CreateFileW(path, 0x80000000, 1, None, 3, 0x20000000 | 0x08000000, None)
    if h is None or h == wintypes.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    page = mmap.mmap(-1, CHUNK)                 # unbuffered reads want an aligned buffer
    view = (ctypes.c_char * CHUNK).from_buffer(page)
    try:
        got = wintypes.DWORD(0)
        while True:
            if not k32.ReadFile(h, view, CHUNK, ctypes.byref(got), None):
                raise ctypes.WinError(ctypes.get_last_error())
            if not got.value:
                return
            yield page[:got.value]
    finally:
        k32.CloseHandle(h)
        del view
        page.close()


def _read_unix(path):
    with open(path, "rb", buffering=0) as f:
        if sys.platform == "darwin":
            import fcntl
            fcntl.fcntl(f.fileno(), 48, 1)      # F_NOCACHE
        elif hasattr(os, "posix_fadvise"):
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        while True:
            data = f.read(CHUNK)
            if not data:
                return
            yield data


def read_back(path):
    return _read_windows(path) if sys.platform == "win32" else _read_unix(path)


# ------------------------------------------------------------ the copy
def _flush(path):
    """What was written to *path* is on the stick when this returns."""
    with open(path, "r+b") as f:
        os.fsync(f.fileno())
    if sys.platform != "win32":
        fd = os.open(os.path.dirname(path), os.O_RDONLY)
        try:
            os.fsync(fd)
        except OSError:
            pass                                # not every stick's format can
        finally:
            os.close(fd)


def copy(plan, stick, progress=None, canceled=None):
    """Put the update on *stick* and check it.  ``progress(step, fraction)``,
    step "copy" then "check"; ``canceled()`` true stops it.

    Returns the paths written.  Raises :class:`Refused` (words for the user)
    or :class:`Canceled`; a copy that fails its check, runs out of room or is
    canceled leaves the files on the stick as they were.
    """
    for kind, words in check(plan, stick):
        if kind == "err":
            raise Refused(words)
    progress = progress or (lambda step, fraction: None)
    canceled = canceled or (lambda: False)
    items = _items(plan)
    total = sum(i.size for i in items) or 1
    before = os.stat(plan.source)
    parts, made = [], []
    archive = None
    try:
        archive = zipfile.ZipFile(plan.source) if plan.unpack is not None else None
        done, sums = 0, []
        for item in items:
            to = _on(stick, item.rel) + PART
            os.makedirs(os.path.dirname(to), exist_ok=True)
            digest = hashlib.sha256()
            with (archive.open(item.member) if archive else open(plan.source, "rb")) as src:
                parts.append(to)
                with open(to, "wb") as dst:
                    while True:
                        if canceled():
                            raise Canceled()
                        data = src.read(CHUNK)
                        if not data:
                            break
                        if done + len(data) > total:    # it is still growing
                            raise Refused(CHANGED)
                        dst.write(data)
                        digest.update(data)
                        done += len(data)
                        # the system holds writes back: send them on now and
                        # then, so the bar shows the stick and not the memory
                        if done % (32 * CHUNK) < CHUNK:
                            dst.flush()
                            os.fsync(dst.fileno())
                        progress("copy", min(1.0, done / total))
                    dst.flush()
                    os.fsync(dst.fileno())
            sums.append(digest.digest())
        after = os.stat(plan.source)
        if (after.st_size, after.st_mtime_ns) != (before.st_size, before.st_mtime_ns):
            raise Refused(CHANGED)
        done = 0
        for part, want in zip(parts, sums):
            digest = hashlib.sha256()
            for data in read_back(part):
                if canceled():
                    raise Canceled()
                digest.update(data)
                done += len(data)
                progress("check", min(1.0, done / total))
            if digest.digest() != want:
                raise Refused("The copy on the stick is not the same as the build, so it was taken off again. "
                              "The stick may be worn out. Try another one.")
        for item, part in zip(items, list(parts)):
            to = _on(stick, item.rel)
            os.replace(part, to)
            parts.remove(part)
            made.append(to)
            _flush(to)
        return made
    except zipfile.BadZipFile:
        raise Refused("The built update can't be opened. Build it again.")
    except OSError as e:
        raise Refused("The stick could not be written: %s. Check that it is still plugged in and not "
                      "write-protected." % (e.strerror or e))
    finally:
        if archive is not None:
            archive.close()
        for part in parts:
            try:
                os.remove(part)
            except OSError:
                pass
