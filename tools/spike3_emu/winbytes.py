#!/usr/bin/env python3
"""PAD-2458: pieces of a file on a Windows drive, read, written and hashed by Windows itself.

From WSL a file under /mnt/c goes through one file server (9p) that every job on the PC shares: 30 to
450 MB/s for the same work, however many threads ask. A Windows program reads the same file at gigabytes a
second, and a pipe to it carries more than the file server does. So this file is both ends of that pipe: run
by a Windows Python (``winbytes.py``, no arguments) it serves one file over stdin / stdout; :class:`WinFile`
is the WSL side, a few such programs with the file open.

Everything here may fail on some PC (no Windows Python, interop switched off, a program killed): then
:func:`open_file` gives None or a call raises :class:`Gone`, and the caller goes through /mnt as before.
Only the standard library, and nothing newer than Python 3.8: the Windows Python can be any.

The pipe: a request is ``<op><offset><length>`` (:data:`HEAD`), then the data for a write. The answer is
``<ok><length>`` (:data:`ANSWER`) and that many bytes: the data, a digest, nothing, or the error's words.
"""
import hashlib
import os
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading

HEAD, ANSWER = struct.Struct("<cQQ"), struct.Struct("<cQ")
#: programs with the file open, so requests under way at once
HELPERS = 4
#: seconds a Windows Python gets to start and open the file
START = 20
#: names the Windows Python to use, or "off" for none
ENV = "PAD_WINDOWS_PYTHON"


class Gone(Exception):
    """The Windows side is not there (any more)."""


# ------------------------------------------------------------------------------------ the Windows side
def _take(f, n):
    """*n* bytes of pipe *f*, or None when it ends first."""
    buf = bytearray(n)
    view, got = memoryview(buf), 0
    while got < n:
        k = f.readinto(view[got:])
        if not k:
            return None
        got += k
    return buf


def _put(f, data):
    view = memoryview(data)
    while view:
        view = view[f.write(view):]


def _read(f, off, n):
    f.seek(off)
    buf = bytearray(n)
    view, got = memoryview(buf), 0
    while got < n:
        k = f.readinto(view[got:])
        if not k:
            break
        got += k
    return view[:got]


def serve(stdin, stdout):
    """Answer requests for one file until the pipe closes. The first one, ``o``, names it: *offset* 1 to
    write it (it exists already), *length* that of its UTF-8 path, which follows."""
    f = None
    try:
        while True:
            head = _take(stdin, HEAD.size)
            if head is None:
                return
            op, off, n = HEAD.unpack(head)
            data = _take(stdin, n) if op in (b"o", b"w") else b""
            if data is None:                     # cut short: not a whole piece, so none of it is written
                return
            ok, out = b"+", b""
            try:
                if op == b"o":
                    f = open(data.decode("utf-8"), "r+b" if off else "rb", buffering=0)
                elif op == b"r":
                    out = _read(f, off, n)
                elif op == b"h":
                    got = _read(f, off, n)
                    out = hashlib.sha256(got).digest() if len(got) == n else b""
                elif op == b"w":
                    f.seek(off)
                    _put(f, data)
                elif op == b"s":
                    os.fsync(f.fileno())
                else:
                    raise ValueError("unknown request %r" % op)
            except Exception as e:               # noqa: BLE001 - told to the other side
                ok, out = b"-", str(e).encode("utf-8", "replace")
            _put(stdout, ANSWER.pack(ok, len(out)))
            _put(stdout, out)
    finally:
        if f is not None:
            f.close()


# ---------------------------------------------------------------------------------------- the WSL side
def windows_path(path):
    """``/mnt/c/x`` as Windows names it, else None."""
    m = re.match(r"^/mnt/([a-zA-Z])(/.*)$", os.path.abspath(path))
    return m and m.group(1).upper() + ":" + m.group(2).replace("/", "\\")


def pythons():
    """Windows Pythons to try, best first: the one named by :data:`ENV`, PAD's own beside its tools, the
    PC's. Not the Microsoft Store's stand-in, which opens the Store."""
    asked = os.environ.get(ENV)
    if asked:
        return [] if asked == "off" else [asked]
    app = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    found = [os.path.join(app, "python", "python.exe"), shutil.which("python.exe"),
             shutil.which("py.exe"), "/mnt/c/Windows/py.exe"]
    return [p for p in dict.fromkeys(found) if p and "WindowsApps" not in p and os.path.isfile(p)]


def _widen(pipe):
    """A pipe that holds 1 MB rather than 64 KB: half as fast again, where the system allows it."""
    try:
        import fcntl
        fcntl.fcntl(pipe.fileno(), getattr(fcntl, "F_SETPIPE_SZ", 1031), 1 << 20)
    except (ImportError, OSError):
        pass


class _Helper:
    """One program with the file open."""

    def __init__(self, python, script, path, write):
        try:
            self.proc = subprocess.Popen([python, "-I", script], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         stderr=subprocess.DEVNULL, bufsize=0,
                                         cwd=os.path.dirname(os.path.abspath(__file__)))
        except OSError as e:
            raise Gone(str(e))
        for f in (self.proc.stdin, self.proc.stdout):
            _widen(f)
        late = threading.Timer(START, self.proc.kill)
        late.start()
        try:
            name = path.encode("utf-8")
            self.ask(b"o", int(write), len(name), name)
        except BaseException:
            self.close()
            raise
        finally:
            late.cancel()

    def ask(self, op, off, n, data=b""):
        try:
            _put(self.proc.stdin, HEAD.pack(op, off, n))
            _put(self.proc.stdin, data)
            head = _take(self.proc.stdout, ANSWER.size)
            ok, size = ANSWER.unpack(head) if head else (b"", 0)
            if ok not in (b"+", b"-") or size > max(n, 1 << 16):
                raise Gone("the Windows program ended")
            out = _take(self.proc.stdout, size)
        except (OSError, ValueError) as e:
            raise Gone(str(e))
        if out is None:
            raise Gone("the Windows program ended")
        if ok == b"-":
            raise OSError(out.decode("utf-8", "replace"))
        return out

    def close(self):
        """Ends once it has closed the file, so what it wrote is all there and dated."""
        for f in (self.proc.stdin, self.proc.stdout):
            try:
                f.close()
            except OSError:
                pass
        try:
            self.proc.wait(START)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class WinFile:
    """One file, open in :data:`HELPERS` Windows programs. Any thread may call; a call raises
    :class:`Gone` when its program has died, OSError for what Windows said about the file."""

    def __init__(self, python, script, path, write=False, helpers=None):
        self.all, self.free = [], queue.Queue()
        try:
            for _ in range(helpers or HELPERS):
                self.all.append(_Helper(python, script, path, write))
        except BaseException:
            self.close()
            raise
        for h in self.all:
            self.free.put(h)

    def _ask(self, *a):
        h = self.free.get()
        try:
            return h.ask(*a)
        finally:
            self.free.put(h)

    def read(self, off, n):
        return self._ask(b"r", off, n)

    def write(self, off, data):
        self._ask(b"w", off, len(data), data)
        return len(data)

    def sha256(self, off, n):
        """The hex digest of *n* bytes at *off*, hashed over there; None when the file ends before them."""
        return self._ask(b"h", off, n).hex() or None

    def sync(self):
        self._ask(b"s", 0, 0)

    def close(self):
        for h in self.all:
            h.close()

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


def open_file(path, write=False, helpers=None):
    """:class:`WinFile` of *path* (``/mnt/<drive>/...``) in *helpers* programs, or None: not on a Windows drive,
    or no Windows Python here can open it."""
    win, script = windows_path(path), windows_path(__file__)
    if not win or not script:
        return None
    for python in pythons():
        try:
            return WinFile(python, script, win, write, helpers)
        except (Gone, OSError):
            continue
    return None


if __name__ == "__main__":
    if sys.platform == "win32":
        import msvcrt
        for _fd in (0, 1):
            msvcrt.setmode(_fd, os.O_BINARY)
    serve(open(0, "rb", buffering=0, closefd=False), open(1, "wb", buffering=0, closefd=False))
