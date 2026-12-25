"""Read a .7z with what the computer already has (PAD-2446): 7-Zip, else the
system's own ``tar`` where that is libarchive's (Windows 10 and later, macOS,
``bsdtar`` on Linux).

Only archives that hold one file are unpacked here, and its bytes come over a
pipe into a file PAD names, so no name in an archive ever becomes a path.
"""

import os
import re
import shutil
import subprocess
import sys

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
CHUNK = 1024 * 1024


class NoTool(OSError):
    """Nothing on this computer opens the archive."""


def find_7z():
    """Return a 7-Zip executable path, or None."""
    for name in ("7z", "7zz", "7za"):
        path = shutil.which(name)
        if path:
            return path
    if sys.platform == "win32":
        for cand in (r"C:\Program Files\7-Zip\7z.exe",
                     r"C:\Program Files (x86)\7-Zip\7z.exe"):
            if os.path.isfile(cand):
                return cand
    return None


def find_tar():
    """Return a libarchive ``tar`` (GNU tar opens no .7z), or None."""
    if sys.platform == "win32":
        cand = os.path.join(os.environ.get("SystemRoot") or r"C:\Windows",
                            "System32", "tar.exe")
    elif sys.platform == "darwin":
        cand = "/usr/bin/tar"
    else:
        cand = shutil.which("bsdtar") or ""
    return cand if os.path.isfile(cand) else None


def _listed_7z(text):
    out = []
    for block in re.split(r"\r?\n\r?\n", text):
        d = dict(line.split(" = ", 1) for line in block.splitlines()
                 if " = " in line)
        if "Path" not in d or d.get("Folder") == "+" or \
                d.get("Attributes", "").startswith("D"):
            continue
        out.append((d["Path"], int(d.get("Size") or 0)))
    return out


def _listed_tar(text):
    out = []
    for line in text.splitlines():
        # -rw-r--r--  0 0      0  7948206080 Nov 14  2016 name
        f = line.split(None, 8)
        if len(f) == 9 and f[0][:1] != "d":
            if f[0][:1] != "-" or not f[4].isdigit():
                raise ValueError("the archive holds more than plain files")
            out.append((f[8], int(f[4])))
    return out


def _tools():
    z, t = find_7z(), find_tar()
    if z:
        yield ([z, "l", "-slt", "-ba", "--"], [z, "e", "-so", "-bd", "--"],
               _listed_7z)
    if t:
        yield [t, "-tvf"], [t, "-xOf"], _listed_tar


def look(path):
    """``(name, size, command)`` of the one file in the archive at *path*;
    *command* writes it to its standard output.  :class:`NoTool` when nothing
    here opens it, ``ValueError`` when it does not hold exactly one file."""
    path = os.path.abspath(path)
    for listing, unpack, parse in _tools():
        r = subprocess.run(listing + [path], capture_output=True, text=True,
                           errors="replace", stdin=subprocess.DEVNULL,
                           creationflags=_NO_WINDOW)
        if r.returncode:
            continue
        files = parse(r.stdout)
        if len(files) != 1 or files[0][1] <= 0:
            raise ValueError("the archive does not hold one file")
        return files[0][0], files[0][1], unpack + [path]
    raise NoTool("nothing on this computer opens a .7z file")


def unpack(command, size, dst, *, progress=None, cancel=None):
    """Run :func:`look`'s *command* into *dst*.  True when it is whole, False
    when *cancel()* stopped it; a damaged archive raises ``ValueError``.  What a
    stop or an error leaves at *dst* is the caller's to remove."""
    done = 0
    with open(dst, "wb") as out:
        p = subprocess.Popen(command, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL,
                             stdin=subprocess.DEVNULL,
                             creationflags=_NO_WINDOW)
        try:
            while True:
                if cancel and cancel():
                    return False
                b = p.stdout.read(CHUNK)
                if not b:
                    break
                done += len(b)
                if done > size:
                    raise ValueError("the archive holds more than it says")
                out.write(b)
                if progress:
                    progress(done, size)
            code = p.wait()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdout.close()
    if code or done != size:
        raise ValueError("the archive could not be unpacked")
    return True
