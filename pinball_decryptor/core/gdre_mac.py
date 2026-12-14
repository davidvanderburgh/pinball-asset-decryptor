"""GDRE Tools on a Mac (PAD-2090).

Windows and Linux run GDRE Tools in PAD-Runtime / under /opt/gdre_tools
(installer/install_gdre.sh).  The Mac app runs it natively: GDRE's own macOS
build of the same pinned release (a universal app: Intel and Apple Silicon),
fetched the first time something needs it into the folder the BoF plugin has
always looked in, and checked against the release's sha256 before it is used.

Nothing here runs on import; :func:`ensure` does the fetch.
"""
import hashlib
import os
import shutil
import stat
import subprocess
import tempfile
import zipfile

#: the release install_gdre.sh pins for PAD-Runtime
VERSION = "v2.6.4"
URL = ("https://github.com/GDRETools/gdsdecomp/releases/download/%s/"
       "GDRE_tools-%s-macos.zip" % (VERSION, VERSION))
SHA256 = "a76051666f1a54333fb86de856ed12232077c73711662cd838044f7c3c4c51eb"
SIZE_MB = 71
APP = "Godot RE Tools.app"
_MARK = "pad_version.txt"


class GdreMacError(Exception):
    """GDRE Tools couldn't be put on this Mac (the message says why)."""


def home():
    return os.path.expanduser("~/.local/share/gdre_tools")


def binary(where=None):
    """The GDRE Tools program inside the app."""
    return os.path.join(where or home(), APP, "Contents", "MacOS", "Godot RE Tools")


def installed(where=None):
    """True when this release's GDRE Tools is in place."""
    where = where or home()
    try:
        with open(os.path.join(where, _MARK)) as f:
            mark = f.read().strip()
    except OSError:
        mark = ""
    return mark == VERSION and os.access(binary(where), os.X_OK)


def _download(url, dest):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "pad-gdre-fetch"})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)


def _unzip(zpath, dest):
    """Unpack *zpath* into *dest* with the zip's own file modes (zipfile
    leaves out the executable bit an app bundle needs) and its symlinks."""
    with zipfile.ZipFile(zpath) as z:
        for info in z.infolist():
            name = info.filename
            if name.startswith("/") or ".." in name.split("/"):
                raise GdreMacError("the GDRE Tools download holds an unsafe "
                                   "path (%s)" % name)
            mode = info.external_attr >> 16
            target = os.path.join(dest, *name.split("/"))
            if info.is_dir():
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if stat.S_ISLNK(mode):
                link = z.read(info).decode("utf-8")
                to = os.path.normpath(os.path.join(os.path.dirname(target), link))
                if os.path.isabs(link) or not to.startswith(
                        os.path.abspath(dest) + os.sep):
                    raise GdreMacError("the GDRE Tools download holds an "
                                       "unsafe link (%s)" % name)
                os.symlink(link, target)
                continue
            with z.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)
            if mode & 0o777:
                os.chmod(target, mode & 0o777)


def ensure(log=None, where=None, download=None):
    """The path of GDRE Tools' program on this Mac, fetching the pinned
    release first when it isn't there.  Raises :class:`GdreMacError`."""
    where = where or home()
    if installed(where):
        return binary(where)
    download = download or _download
    if log:
        log("Getting GDRE Tools %s for this Mac (%d MB, once)..."
            % (VERSION, SIZE_MB), "info")
    os.makedirs(where, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="gdre_", dir=where)
    try:
        zpath = os.path.join(tmp, "gdre.zip")
        try:
            download(URL, zpath)
        except Exception as e:                            # noqa: BLE001
            raise GdreMacError("GDRE Tools couldn't be downloaded (%s)"
                               % str(e).splitlines()[0] if str(e) else
                               "GDRE Tools couldn't be downloaded") from None
        h = hashlib.sha256()
        with open(zpath, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        if h.hexdigest() != SHA256:
            raise GdreMacError("the GDRE Tools download isn't the expected "
                               "file (checksum differs), so it wasn't used")
        unpacked = os.path.join(tmp, "app")
        _unzip(zpath, unpacked)
        if not os.path.isfile(binary(unpacked)):
            raise GdreMacError("the GDRE Tools download has no %s" % APP)
        old = os.path.join(where, APP)
        if os.path.lexists(old):
            shutil.rmtree(old, ignore_errors=True)
        os.replace(os.path.join(unpacked, APP), old)
        # a download Python makes carries no quarantine flag, but a copy
        # someone fetched with a browser does: Gatekeeper would stop it
        try:
            subprocess.run(["xattr", "-dr", "com.apple.quarantine", old],
                           capture_output=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            pass
        with open(os.path.join(where, _MARK), "w") as f:
            f.write(VERSION + "\n")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if log:
        log("GDRE Tools %s is ready on this Mac." % VERSION, "info")
    return binary(where)


def prefix(path=None):
    """The shell words that run GDRE Tools headless on a Mac (no X server
    needed there)."""
    import shlex
    return "GODOT_SILENCE_ROOT_WARNING=1 %s --headless " % shlex.quote(
        path or binary())
