"""GDRE Tools for the app's Linux runner, fetched when it isn't there (PAD-2090).

The BoF prerequisites install GDRE Tools to /opt/gdre_tools
(installer/install_gdre.sh), and PAD-Runtime carries it, but a user who
only set up a Spike 3 game may have neither.  The Godot project Extract and
Write then fetch the same pinned release here, checked against its sha256
before it is used:

* in WSL (the runner is root there) it goes to /opt/gdre_tools, where the
  BoF plugin looks too;
* on Linux itself it goes to the user's own folder, no root needed.

Nothing here runs on import.
"""
import hashlib
import os
import shlex
import shutil
import tempfile

from . import gdre_mac

#: the release install_gdre.sh pins (keep the two together)
VERSION = gdre_mac.VERSION
URL = ("https://github.com/GDRETools/gdsdecomp/releases/download/%s/"
       "GDRE_tools-%s-linux.zip" % (VERSION, VERSION))
SHA256 = "eda8cb09e64a060728fa371aa80ae148d3c5584a7de2f553699936daa84e7b4e"
SIZE_MB = 35
SYSTEM_DIR = "/opt/gdre_tools"
PROGRAM = "gdre_tools.x86_64"
#: In front of a GDRE command in WSL (PAD-2325).  GDRE asks for the desktop
#: folder over and over by running xdg-user-dir, which PAD-Runtime has not
#: got; WSL adds the Windows PATH to its own, so each look for it went through
#: every folder of that over the slow bridge to Windows, and a project of
#: Pokemon's took 109 s where 45 s will do.
WSL_PATH = "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin "
_FILES = (PROGRAM, "gdre_tools.pck", "libGodotMonoDecompNativeAOT.so")
_MARK = "pad_version.txt"


class GdreLinuxError(Exception):
    """GDRE Tools couldn't be put in place (the message says why)."""


def home():
    """The user's own copy on Linux."""
    return os.path.expanduser("~/.local/share/gdre_tools")


def installed(where):
    try:
        with open(os.path.join(where, _MARK)) as f:
            mark = f.read().strip()
    except OSError:
        mark = ""
    return mark == VERSION and os.access(os.path.join(where, PROGRAM), os.X_OK)


def fetch(dest, log=None, download=None):
    """Download the pinned Linux release, check it and unpack its files
    into *dest* (made fresh, program executable).  Raises
    :class:`GdreLinuxError`."""
    download = download or gdre_mac._download
    if log:
        log("Getting GDRE Tools %s (%d MB, once)..." % (VERSION, SIZE_MB), "info")
    parent = os.path.dirname(os.path.abspath(dest))
    os.makedirs(parent, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="gdre_", dir=parent)
    try:
        zpath = os.path.join(tmp, "gdre.zip")
        try:
            download(URL, zpath)
        except Exception as e:                            # noqa: BLE001
            why = str(e).splitlines()[0] if str(e) else ""
            raise GdreLinuxError("GDRE Tools couldn't be downloaded"
                                 + (" (%s)" % why if why else "")) from None
        h = hashlib.sha256()
        with open(zpath, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != SHA256:
            raise GdreLinuxError("the GDRE Tools download isn't the expected "
                                 "file (checksum differs), so it wasn't used")
        unpacked = os.path.join(tmp, "out")
        try:
            gdre_mac._unzip(zpath, unpacked)
        except gdre_mac.GdreMacError as e:
            raise GdreLinuxError(str(e)) from None
        if not os.path.isfile(os.path.join(unpacked, PROGRAM)):
            raise GdreLinuxError("the GDRE Tools download has no %s" % PROGRAM)
        if os.path.lexists(dest):
            shutil.rmtree(dest, ignore_errors=True)
        os.makedirs(dest)
        for name in _FILES:
            src = os.path.join(unpacked, name)
            if os.path.isfile(src):
                shutil.copyfile(src, os.path.join(dest, name))
        os.chmod(os.path.join(dest, PROGRAM), 0o755)
        with open(os.path.join(dest, _MARK), "w") as f:
            f.write(VERSION + "\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if log:
        log("GDRE Tools %s is ready." % VERSION, "info")
    return dest


def install_into_runner(executor, staged):
    """Copy the files of *staged* (a host folder :func:`fetch` filled) into
    /opt/gdre_tools in the runner's Linux (WSL: root there).  The command
    names each file: wsl.exe runs it through a shell first, which would
    empty a ``$variable`` before bash sees it."""
    src = executor.to_exec_path(os.path.abspath(staged))
    names = [n for n in _FILES + (_MARK,)
             if os.path.isfile(os.path.join(staged, n))]
    new = SYSTEM_DIR + ".new"
    cmd = ("set -e; rm -rf {n}; mkdir -p {n}; cp -f {files} {n}/; "
           "chmod 755 {n}/{p}; rm -rf {d}; mv {n} {d}; "
           "test -x {d}/{p} && echo ok"
           ).format(d=shlex.quote(SYSTEM_DIR), n=shlex.quote(new), p=PROGRAM,
                    files=" ".join(shlex.quote(src + "/" + x) for x in names))
    out = executor.run(cmd, timeout=600) or ""
    if "ok" not in out:
        raise GdreLinuxError("GDRE Tools couldn't be copied into %s" % SYSTEM_DIR)
