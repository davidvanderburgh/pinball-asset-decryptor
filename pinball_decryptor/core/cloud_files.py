"""Files a Mac's Docker container is not allowed to touch (PAD-2320).

The container reaches the Mac's folders through a file server.  macOS can
answer that server "Resource deadlock would occur" (EDEADLK) for a file whose
content is not on the disk, only in a cloud drive, while an ordinary Mac
program that opens the same file simply gets it downloaded.  So:

* :func:`ensure_local` has the Mac fetch a file before a container reads it;
* :class:`Spill` takes what the container could not write into the project and
  moves it there from the Mac's side;
* :func:`read_bytes` reads a file that macOS says is not ready yet (PAD-2672).
"""

import errno
import os
import shutil
import stat
import sys
import time

#: ``st_flags`` bit of a file whose content is not on the disk
SF_DATALESS = 0x40000000

#: What a tool in the container says for EDEADLK (musl: "would occur",
#: glibc: "avoided").
REFUSED_TEXT = "Resource deadlock"

_CHUNK = 1024 * 1024

#: What reading a file gives while its content is still on its way from a cloud
#: drive or a network share, and how long to wait before each next try.
_NOT_YET = {errno.ETIMEDOUT, errno.EDEADLK, errno.EAGAIN}
_WAITS = (2, 4, 8, 15, 30)


class CloudFileError(Exception):
    """Plain text for the user."""


def cannot_save_text(folder, why=""):
    """The one error for a project folder that takes no files."""
    return (
        f"Files could not be saved in the project folder:\n{folder}\n"
        "This can happen when the folder is kept in iCloud or another cloud "
        "drive. Pick a project folder that is not synced and extract again."
        + (f"\n({why})" if why else ""))


def _dataless(st):
    return bool(getattr(st, "st_flags", 0) & SF_DATALESS)


def ensure_local(path, log=None, cancelled=None):
    """Have macOS download *path* if only its cloud copy is left.

    Reading it is what makes macOS fetch it, so it is read until its content
    is on the disk.  Does nothing for a file that is there already.  Raises
    :class:`CloudFileError` when it cannot be fetched."""
    # parity: only macOS marks a file this way and only its Docker is refused
    if sys.platform != "darwin":
        return
    try:
        if not _dataless(os.stat(path)):
            return
    except OSError:
        return              # the caller reports a missing file its own way
    name = os.path.basename(path)
    if log:
        log(f"Downloading {name} from your cloud drive...", "info")
    try:
        with open(path, "rb") as f:
            while f.read(_CHUNK) and _dataless(os.fstat(f.fileno())):
                if cancelled and cancelled():
                    return
    except OSError as e:
        raise CloudFileError(
            f"{name} is in your cloud drive and could not be downloaded. "
            f"Download it in Finder, then try again.\n({e})") from e


def _read(path):
    with open(path, "rb") as f:
        return f.read()


def _pause(seconds, cancelled):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not (cancelled and cancelled()):
        time.sleep(0.2)


def read_bytes(path, log=None, cancelled=None):
    """The content of *path*, waiting about a minute for one that is not ready.

    Raises :class:`CloudFileError` naming the file when it can't be read, and
    soon after *cancelled()* goes true."""
    name = os.path.basename(path)
    for wait in _WAITS + (None,):
        try:
            return _read(path)
        except OSError as e:
            if e.errno not in _NOT_YET:
                raise CloudFileError(
                    f"{name} could not be read.\n({e})") from e
            if wait is None or (cancelled and cancelled()):
                raise CloudFileError(
                    f"{name} could not be read. The computer kept answering "
                    f"that the file is not ready.\n{path}\n"
                    "This can happen when the project folder is kept in "
                    "iCloud, another cloud drive or on a network. Download "
                    "the project folder in full, or move it to a folder that "
                    f"is not synced, then try again.\n({e})") from e
            if log and wait == _WAITS[0]:
                log(f"Waiting for {name}: the computer can't read it yet...",
                    "info")
            _pause(wait, cancelled)


def remove_file(path):
    """Delete *path* from the host; nothing if it is not there."""
    try:
        os.remove(path)
    except OSError:
        pass


def _move(src, dst):
    """Put *src* where *dst* is, whatever is there, across disks too."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    try:
        os.replace(src, dst)
        return
    except OSError:
        pass
    if os.path.lexists(dst):
        os.remove(dst)
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    else:
        shutil.copyfile(src, dst)
    os.remove(src)


class Spill:
    """A folder in the container's /tmp for files the project folder refused.

    *host_dir* and *exec_dir* are the same folder as the host and the
    container see it.  Files keep their path inside the project (*dest*)."""

    def __init__(self, executor, name, dest):
        self.host_dir = os.path.join(executor.host_tmp_dir(), name)
        self.exec_dir = "/tmp/" + name
        self.dest = dest
        self.moved = 0

    def clean(self):
        shutil.rmtree(self.host_dir, ignore_errors=True)

    def collect(self, rel):
        """Move one file into the project.  False if it did not spill."""
        src = os.path.join(self.host_dir, *rel.split("/"))
        if not os.path.lexists(src):
            return False
        try:
            _move(src, os.path.join(self.dest, *rel.split("/")))
        except OSError as e:
            raise CloudFileError(cannot_save_text(self.dest, e)) from e
        self.moved += 1
        return True

    def collect_all(self):
        """Move everything, once nothing writes here any more."""
        for root, dirs, files in os.walk(self.host_dir):
            rel_root = os.path.relpath(root, self.host_dir)
            rel_root = "" if rel_root == "." else rel_root.replace(os.sep, "/")
            for d in dirs:
                full = os.path.join(root, d)
                if os.path.islink(full):
                    files.append(d)
                    continue
                try:
                    # a folder copied off the game can be read-only
                    os.chmod(full, stat.S_IMODE(os.stat(full).st_mode) | 0o700)
                    os.makedirs(os.path.join(self.dest, rel_root, d),
                                exist_ok=True)
                except OSError as e:
                    raise CloudFileError(
                        cannot_save_text(self.dest, e)) from e
            for name in files:
                self.collect(f"{rel_root}/{name}" if rel_root else name)
