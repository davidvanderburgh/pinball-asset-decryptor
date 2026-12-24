#!/usr/bin/env python3
"""mkapmulti.py - several versions of one American Pinball game in one update (PAD-2374).

An American Pinball update, <title>-gamecode_<version>.pkg, is a zip in an AES envelope; the machine's own updater
unpacks it over /game/<title> and restarts.  A multi-boot update is the first game's own .pkg with

    pad/boot/                the menu: dpselect, padselect.sh, apsw.py, font.ttf, images.conf, media/
    pad/boot/files/<v>/      the files of version <v> that differ from the first game's
    pad/boot/removed/<v>.txt the files the first game has and <v> has not
    <launcher>               its own, with a few lines at the top that start the menu

At start-up the launcher asks the menu.  The first game goes on starting as it always has, in the same process;
another version runs from its own folder, laid over /game/<title> for that process alone, with its own copy of
/game/local_config (settings, scores).  A menu that fails in any way ends on the first game, and the maker's next
update replaces the lot.

    mkapmulti.py plan    --primary lov-gamecode_25.08.27.pkg --extra lov-gamecode_26.08.22.pkg
    mkapmulti.py build   --primary A.pkg --extra B.pkg --selector-dir DIR --out lov-gamecode_multi.pkg
    mkapmulti.py verify | inspect | inject  --pkg lov-gamecode_multi.pkg
"""
import ast
import collections
import ctypes
import ctypes.util
import os
import re
import struct
import sys
import time
import zipfile
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
for _p in (os.path.join(REPO_ROOT, "tools", "spike2_emu"), REPO_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import diffmulti                                                    # noqa: E402
from diffmulti import DiffMulti, Entry, Package, PROGRESS, Refused, safe_rel, say   # noqa: E402

BOOT = "pad/boot"
CHUNK = 1 << 20

#: the updates' own name for a title -> what the game is called, the file only that game has, its switch list, and the
#: launchers the machine may start (the ones that take the menu's lines)
Title = collections.namedtuple("Title", "name marker yaml launchers")
TITLES = collections.OrderedDict([
    ("lov", Title("Legends of Valhalla", ("legend_main.pyc", "legend_main.py"), ("config/machine.yaml",),
                  ("launcher.py",))),
    ("hotwheels", Title("Hot Wheels", ("hotWheels/launcher.py",), ("hotWheels/config/hotWheels.yaml",),
                        ("hotWheels/launcher.py", "launcher.py"))),
    ("okto", Title("Oktoberfest", ("oktoberfest/oktoberfest.py",), ("oktoberfest/config/oktoberfest.yaml",),
                   ("oktoberfest/oktoberfest.py",))),
    ("tank", Title("Galactic Tank Force", ("tank/launcher.py",), ("tank/config/tank.yaml", "config/tank.yaml"),
                   ("launcher.py", "tank/launcher.py"))),
    ("bbq", Title("Barry-O's BBQ", ("bbq/launcher.py",), ("bbq/config/bbq.yaml",),
                  ("launcher.py", "bbq/launcher.py"))),
    ("houdini", Title("Houdini", ("houdini_main.pyc", "houdini_main.py"), ("config/houdini.yaml",),
                      ("houdini.py",))),
])
#: the buttons the menu reads: its name -> the switch's name in every title's list
BUTTONS = (("L", "flipperLwL"), ("R", "flipperLwR"), ("S", "startButton"))

MARK = "# PAD multi-boot (PAD-2374)"
#: the lines at the top of the launcher (Python 2 and 3 alike).  PAD_BOOT names the version that is running, so a
#: launcher that starts another one, or itself again, asks once.
HOOK = MARK + """: the boot menu in pad/boot picks the version that runs
if __name__ == '__main__':
    try:
        import os as _pad_os, sys as _pad_sys
        if not _pad_os.environ.get('PAD_BOOT'):
            _pad_d = _pad_os.path.dirname(_pad_os.path.abspath(__file__))
            for _pad_r in (_pad_d, _pad_os.path.dirname(_pad_d)):
                _pad_b = _pad_os.path.join(_pad_r, 'pad', 'boot')
                if not _pad_os.path.isfile(_pad_os.path.join(_pad_b, 'padselect.sh')):
                    continue
                _pad_os.environ['PAD_BOOT'] = 'stock'
                _pad_os.environ['PAD_BOOT_PY'] = _pad_sys.executable or 'python'
                _pad_os.system("/bin/bash '%s/padselect.sh' menu" % _pad_b)
                _pad_s = _pad_os.path.join(_pad_b, 'start')
                if _pad_os.path.isfile(_pad_s):
                    with open(_pad_s) as _pad_f:
                        _pad_v = _pad_f.read().strip()
                    _pad_os.remove(_pad_s)
                    try:
                        with open('/proc/self/cmdline') as _pad_f:
                            _pad_c = _pad_f.read().split('\\0')[:-1]
                    except Exception:
                        _pad_c = []
                    _pad_c = _pad_c or [_pad_sys.executable] + _pad_sys.argv
                    if _pad_v:
                        _pad_os.execvp('unshare', ['unshare', '-m', '--propagation', 'slave', '/bin/bash',
                                                   _pad_b + '/padselect.sh', 'run', _pad_v, _pad_os.getcwd()] + _pad_c)
                break
    except Exception:
        pass
"""
_HEAD = re.compile(r"\A(?:#![^\n]*\n)?(?:[ \t]*#[^\n]*coding[:=][^\n]*\n)?")
_FUTURE = re.compile(r"^from __future__ import (?:\([^)]*\)|[^\n]*)\n", re.M)
_MAIN = re.compile(r"^if __name__ == ['\"]__main__['\"]:", re.M)

CONF_HEADER = [
    "# images.conf - an American Pinball boot menu (dpselect, started by the game's launcher); by mkapmulti.py",
    "# image=<version>|<title>|<subtitle>[|<art>|<anim>|<music>[|<confirm>]]   index = order (0-based);",
    "# <version> = stock (this update's own game) or a folder of files/;",
    "# default = highlight when there is no last choice; timeout = seconds before it boots by itself"]


def hook(script):
    """The launcher *script* (bytes) with the menu's lines at its top; itself when it has them already"""
    text = script.decode("latin-1")             # byte for byte, whatever the file's encoding
    if MARK in text:
        return script
    crlf = "\r\n" in text
    text = text.replace("\r\n", "\n")
    at = _HEAD.match(text).end()
    for m in _FUTURE.finditer(text):
        at = max(at, m.end())                   # nothing may come before a __future__ import
    out = text[:at] + HOOK + "\n" + text[at:]
    return (out.replace("\n", "\r\n") if crlf else out).encode("latin-1")


# ---------------------------------------------------------------- the .pkg envelope: 8 bytes size, 16 IV, AES-256-CBC
def _key():
    import importlib
    return importlib.import_module("pinball_decryptor.plugins.ap.games").AP_AES_KEY


class _Evp:
    """AES-256-CBC by the system's libcrypto, for a Python with no Crypto package (a WSL distro's own)"""
    _lib = None

    def __init__(self, key, iv, enc):
        L = _Evp._lib
        if L is None:
            name = ctypes.util.find_library("crypto") or "libcrypto.so.3"
            try:
                L = ctypes.CDLL(name)
            except OSError:
                raise Refused("no AES here: neither the Crypto Python package nor OpenSSL's libcrypto")
            L.EVP_CIPHER_CTX_new.restype = L.EVP_aes_256_cbc.restype = ctypes.c_void_p
            L.EVP_CipherInit_ex.argtypes = [ctypes.c_void_p] * 3 + [ctypes.c_char_p] * 2 + [ctypes.c_int]
            L.EVP_CIPHER_CTX_set_padding.argtypes = [ctypes.c_void_p, ctypes.c_int]
            L.EVP_CipherUpdate.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_int),
                                           ctypes.c_char_p, ctypes.c_int]
            L.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
            _Evp._lib = L
        self.ctx = L.EVP_CIPHER_CTX_new()
        if L.EVP_CipherInit_ex(self.ctx, L.EVP_aes_256_cbc(), None, key, iv, enc) != 1:
            raise Refused("OpenSSL refused the cipher")
        L.EVP_CIPHER_CTX_set_padding(self.ctx, 0)

    def update(self, data):
        out, n = ctypes.create_string_buffer(len(data) + 32), ctypes.c_int(0)
        if self._lib.EVP_CipherUpdate(self.ctx, out, ctypes.byref(n), data, len(data)) != 1:
            raise Refused("OpenSSL's cipher failed")
        return out.raw[:n.value]

    def __del__(self):
        if getattr(self, "ctx", None):
            self._lib.EVP_CIPHER_CTX_free(self.ctx)


def cbc(key, iv, enc):
    """A function taking whole blocks, in order"""
    try:
        from Crypto.Cipher import AES
    except ImportError:
        return _Evp(key, iv, enc).update
    c = AES.new(key, AES.MODE_CBC, iv)
    return c.encrypt if enc else c.decrypt


class PkgReader:
    """The zip inside a .pkg as a seekable file, decrypted a megabyte at a time where it is read"""

    def __init__(self, path):
        self.f = open(path, "rb")
        head = self.f.read(24)
        self.size = struct.unpack("<Q", head[:8])[0] if len(head) == 24 else 0
        if not 0 < self.size <= os.path.getsize(path) - 24:
            self.f.close()
            raise Refused("%s is not an American Pinball update (or it is cut short)" % os.path.basename(path))
        self.iv, self.pos, self.win, self.key = head[8:], 0, (-1, b""), _key()

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, off, whence=0):
        self.pos = max(0, off + (self.pos if whence == 1 else self.size if whence == 2 else 0))
        return self.pos

    def _window(self, start):
        if self.win[0] != start:
            self.f.seek(24 + max(0, start - 16))
            prev = self.f.read(16) if start else self.iv
            self.f.seek(24 + start)
            data = self.f.read(CHUNK)
            self.win = (start, cbc(self.key, prev, 0)(data[:len(data) & ~15]))
        return self.win[1]

    def read(self, n=-1):
        end = self.size if n is None or n < 0 else min(self.size, self.pos + n)
        out = []
        while self.pos < end:
            start = self.pos - self.pos % CHUNK
            piece = self._window(start)[self.pos - start:end - start]
            if not piece:
                break
            out.append(piece)
            self.pos += len(piece)
        return b"".join(out)

    def close(self):
        self.f.close()

    @property
    def closed(self):
        return self.f.closed


class PkgWriter:
    """Zip bytes written in order into a .pkg; the size goes into its header when it is closed"""

    def __init__(self, path):
        iv = os.urandom(16)
        self.f = open(path, "wb")
        self.f.write(b"\0" * 8 + iv)
        self.enc, self.buf, self.n = cbc(_key(), iv, 1), b"", 0

    def write(self, data):
        self.n += len(data)
        self.buf += data
        if len(self.buf) >= CHUNK:
            k = len(self.buf) & ~15
            self.f.write(self.enc(self.buf[:k]))
            self.buf = self.buf[k:]
        return len(data)

    def tell(self):
        return self.n

    def seekable(self):
        return False

    def flush(self):
        pass

    def close(self):
        if self.buf:
            self.f.write(self.enc(self.buf + b"\0" * (-len(self.buf) % 16)))
            self.buf = b""
        self.f.seek(0)
        self.f.write(struct.pack("<Q", self.n))
        self.f.close()


class _Info(zipfile.ZipInfo):
    """A member whose name goes out in the bytes it came in with (a maker's zip may say nothing of its encoding)"""
    raw_name = None

    def _encodeFilenameFlags(self):
        return self.raw_name, self.flag_bits


def _raw_name(info):
    return info.orig_filename.encode("utf-8" if info.flag_bits & 0x800 else "cp437")


def _no_zip64(extra):
    """The extra fields without the zip64 one: it is written again when it is needed"""
    out, i = b"", 0
    while i + 4 <= len(extra):
        tag, n = struct.unpack_from("<HH", extra, i)
        if tag != 1:
            out += extra[i:i + 4 + n]
        i += 4 + n
    return out


class ZipOut:
    """A zip made of other zips' members, moved over still compressed, and a few new ones"""

    def __init__(self, path):
        self.w = PkgWriter(path)
        self.infos = []

    def _start(self, name_bytes, flags, src=None):
        zi = _Info(name_bytes.decode("latin-1"), src.date_time if src else time.localtime()[:6])
        zi.raw_name, zi.flag_bits, zi.header_offset = name_bytes, flags, self.w.tell()
        self.infos.append(zi)
        return zi

    def copy(self, zf, info, name=None):
        flags = info.flag_bits & 0x800
        raw = _raw_name(info) if name is None else name.encode("utf-8" if flags else "cp437")
        zi = self._start(raw, flags, info)
        for k in ("compress_type", "CRC", "compress_size", "file_size", "external_attr", "internal_attr",
                  "create_system", "create_version", "extract_version"):
            setattr(zi, k, getattr(info, k))
        zi.extra = b"" if len(info.extra) < 4 else _no_zip64(info.extra)
        self.w.write(zi.FileHeader(None))
        f = zf.fp
        f.seek(info.header_offset)
        head = f.read(30)
        if head[:4] != b"PK\3\4":
            raise Refused("%s: damaged at %s" % (zf.pad_name, info.filename))
        f.seek(info.header_offset + 30 + sum(struct.unpack("<HH", head[26:30])))
        left = info.compress_size
        while left:
            data = f.read(min(CHUNK, left))
            if not data:
                raise Refused("%s is cut short at %s" % (zf.pad_name, info.filename))
            self.w.write(data)
            left -= len(data)
            PROGRESS.add(len(data))

    def add(self, name, data, mode):
        """*data*: bytes, or a file's path"""
        if not isinstance(data, bytes):
            with open(data, "rb") as f:
                data = f.read()
        zi = self._start(name.encode("ascii"), 0)
        c = zlib.compressobj(6, zlib.DEFLATED, -15)
        body = c.compress(data) + c.flush()
        zi.compress_type, zi.create_system = zipfile.ZIP_DEFLATED, 3
        zi.CRC, zi.file_size, zi.compress_size = zlib.crc32(data), len(data), len(body)
        zi.external_attr = (0o100000 | mode) << 16
        self.w.write(zi.FileHeader(None))
        self.w.write(body)

    def close(self):
        """The central directory, by zipfile itself"""
        z = zipfile.ZipFile(self.w, "w")
        z.filelist, z.start_dir, z._didModify = self.infos, self.w.tell(), True
        z.close()
        self.w.close()


def open_zip(path):
    try:
        z = zipfile.ZipFile(PkgReader(path))
    except zipfile.BadZipFile:
        raise Refused("%s does not open as an American Pinball update (another maker's, or damaged)"
                      % os.path.basename(path))
    z.pad_name = os.path.basename(path)
    return z


# ---------------------------------------------------------------- the maker's driver
class ApPackage(Package):
    zf = None

    def read(self, rel):
        return self.zf.read(self.files[rel].ref)


def version_of(name):
    m = re.search(r"gamecode[_-]*(.*?)\.pkg$", name, re.I)
    return m.group(1).strip() if m else ""


def yaml_switch(text, name):
    """The number ("SD0") of switch *name* in a P-ROC machine.yaml"""
    m = re.search(r"^([ \t]+)%s[ \t]*:[^\n]*\n((?:\1[ \t]+[^\n]*\n|[ \t]*\n)*)" % re.escape(name), text, re.M)
    m = m and re.search(r"^[ \t]*number[ \t]*:[ \t]*['\"]?([A-Za-z]*[0-9/]+)", m.group(2), re.M)
    return m.group(1) if m else None


class ApMulti(DiffMulti):
    key, tool, maker, ext = "ap", "mkapmulti", "American Pinball", ".pkg"
    ensure = "tools/ap_emu/ensureapselect.sh"
    selector_files = collections.OrderedDict([("dpselect", (0o755, True)), ("padselect.sh", (0o755, True)),
                                              ("apsw.py", (0o644, True)), ("font.ttf", (0o644, True))])
    conf_header = CONF_HEADER
    doc = __doc__

    def open(self, path):
        base = os.path.basename(path)
        if not os.path.isfile(path):
            raise Refused("%s is not a file" % path)
        zf = open_zip(path)
        files = {}
        for i in zf.infolist():                 # the last of two members with one name is the one unpacked
            if not i.is_dir():
                if i.flag_bits & 1:
                    raise Refused("%s holds a member with a password (%s)" % (base, i.filename))
                files[safe_rel(i.filename, base)] = Entry(i.file_size, i.CRC, i)
        if any(r.startswith(BOOT + "/") for r in files):
            raise Refused("%s is a multi-boot already: pick the single updates it was made of" % base)
        title = next((k for k, t in TITLES.items() if any(m in files for m in t.marker)), None)
        if title is None:
            raise Refused("%s holds no whole American Pinball game: a multi-boot is made of full updates (%s), not of "
                          "the maker's part-only ones" % (base, ", ".join(t.name for t in TITLES.values())))
        t = TITLES[title]
        ver = version_of(base)
        if not ver and "config/version.txt" in files:
            ver = zf.read(files["config/version.txt"].ref).decode("latin-1").strip().split("\n")[0][:30]
        pkg = ApPackage(path, title, t.name, ver, files)
        pkg.zf = zf
        if not self.launchers(pkg) or not any(y in files for y in t.yaml):
            raise Refused("%s is only a part of %s (its launcher or its switch list is not in it): pick the full "
                          "update" % (base, t.name))
        return pkg

    @staticmethod
    def launchers(pkg):
        return [r for r in TITLES[pkg.title].launchers
                if r in pkg.files and _MAIN.search(pkg.read(r).decode("latin-1").replace("\r\n", "\n"))]

    @staticmethod
    def python_of(pkg):
        """(2 or 3, the byte code's own number when the game comes without its source)"""
        for r in sorted(pkg.files, key=lambda r: (r.count("/"), r)):
            if r.endswith(".pyc") and "__pycache__" not in r and r[:-1] not in pkg.files:
                magic = struct.unpack("<H", pkg.read(r)[:2])[0]
                return (2 if magic > 50000 else 3), magic
        try:
            ast.parse(pkg.read(TITLES[pkg.title].marker[0]))
            return 3, None
        except (SyntaxError, ValueError):
            return 2, None

    def check(self, pkgs):
        first = self.python_of(pkgs[0])
        want = set(self.launchers(pkgs[0]))
        for i, p in enumerate(pkgs[1:], 1):
            got = self.python_of(p)
            if got[0] != first[0] or (got[1] and first[1] and got[1] != first[1]):
                raise Refused("image %d (%s) was made for another Python than %s: the machine has the first game's "
                              "only, so the two cannot share it" % (i, p.base, pkgs[0].base))
            lost = sorted(want - set(self.launchers(p)))
            if lost:
                raise Refused("image %d (%s) starts another way than %s (it has no %s)"
                              % (i, p.base, pkgs[0].base, ", ".join(lost)))
            system = [r for r in diffmulti.diff(pkgs[0], p).changed if "os_files/" in r or r.startswith("os_files")]
            if system:
                say("note: image %d (%s) comes with other system files (%d) than the first game; the machine installs "
                    "the first game's" % (i, p.base, len(system)))

    def own(self, rel):
        return rel.startswith(("padssh/", BOOT + "/"))

    def always(self, pkgs):
        return tuple(self.launchers(pkgs[0]))   # the first game's have the menu's lines in them

    def packed(self, pkg, d):
        return sum(pkg.files[r].ref.compress_size for r in d.changed)

    def menu_files(self, pkgs, slugs):
        y = next(y for y in TITLES[pkgs[0].title].yaml if y in pkgs[0].files)
        text = pkgs[0].read(y).decode("latin-1").replace("\r\n", "\n")
        lines = ["# launch.conf - what padselect.sh starts the button reader with; by mkapmulti.py",
                 "title=%s" % pkgs[0].title]
        for role, name in BUTTONS:
            n = yaml_switch(text, name)
            if n is None:
                raise Refused("%s names no %s switch in %s: the menu would have no buttons" % (pkgs[0].base, name, y))
            lines.append("%s=%s" % (role, n))
        return {"launch.conf": ("\n".join(lines) + "\n").encode("ascii")}

    def check_name(self, out, first):
        base = os.path.basename(out)
        if not re.match(r"%s-gamecode[A-Za-z0-9._-]*\.pkg$" % re.escape(first.title), base):
            raise Refused("name the update %s-gamecode_<something>.pkg, with no spaces: the machine's updater looks for "
                          "that name (this one is %s)" % (first.title, base))

    def install_words(self, out):
        return ("put %s on a USB stick as the only update there and run the machine's own code update"
                % os.path.basename(out))

    def write(self, out, pkgs, slugs, diffs, menu):
        first = pkgs[0]
        hooked = set(self.launchers(first))
        PROGRESS.start(sum(e.ref.compress_size for r, e in first.files.items() if r not in hooked)
                       + sum(self.packed(p, d) for p, d in zip(pkgs[1:], diffs)), "copying %s" % first.base)
        z = ZipOut(out)
        try:
            for rel, e in first.files.items():
                if rel in hooked:
                    z.add(rel, hook(first.read(rel)), 0o755)
                else:
                    z.copy(first.zf, e.ref)
            for p, s, d in zip(pkgs[1:], slugs, diffs):
                PROGRESS.step("copying the files of %s that differ" % p.base)
                for rel in d.changed:
                    z.copy(p.zf, p.files[rel].ref, "%s/files/%s/%s" % (BOOT, s, rel))
            for rel, (data, mode) in menu.items():
                z.add("%s/%s" % (BOOT, rel), data, mode)
        except BaseException:
            z.w.f.close()
            raise
        z.close()

    # ------------------------------------------------------------ read back
    def _split(self, path):
        zf = open_zip(path)
        files, menu, builds = collections.OrderedDict(), {}, collections.OrderedDict()
        for i in zf.infolist():
            rel = safe_rel(i.filename, zf.pad_name)
            if rel.startswith(BOOT + "/files/"):
                s = rel.split("/")[3]
                builds[s] = builds.get(s, 0) + 1
            elif rel.startswith(BOOT + "/") and not i.is_dir():
                menu[rel[len(BOOT) + 1:]] = i
                continue
            files[rel] = i
        if "images.conf" not in menu:
            raise Refused("%s is not a multi-boot update (no %s/images.conf in it)" % (zf.pad_name, BOOT))
        return zf, files, menu, builds

    def read_menu(self, path):
        zf, files, menu, builds = self._split(path)
        title = next((k for k, t in TITLES.items() if any(m in files for m in t.marker)), None)
        starts = [r for r in (TITLES[title].launchers if title else ()) if r in files]
        facts = {"title": title, "hook": bool(starts) and all(
            MARK.encode() in zf.read(files[r]) for r in starts if _MAIN.search(zf.read(files[r]).decode("latin-1")
                                                                              .replace("\r\n", "\n")))}
        return facts, {n: zf.read(i) for n, i in menu.items()}, builds

    def rewrite(self, path, part, menu):
        zf, files, _menu, _builds = self._split(path)
        PROGRESS.start(sum(i.compress_size for i in files.values()), "copying the games")
        z = ZipOut(part)
        try:
            for i in files.values():
                z.copy(zf, i)
            for rel, (data, mode) in menu.items():
                z.add("%s/%s" % (BOOT, rel), data, mode)
        except BaseException:
            z.w.f.close()
            raise
        finally:
            zf.fp.close()
        z.close()

    def verify_files(self, path, bad):
        zf = open_zip(path)
        PROGRESS.start(sum(i.file_size for i in zf.infolist()), "reading every file back")
        for i in zf.infolist():
            try:
                with zf.open(i) as f:
                    while True:
                        data = f.read(CHUNK)
                        if not data:
                            break
                        PROGRESS.add(len(data))
            except (zipfile.BadZipFile, zlib.error, EOFError) as e:
                bad.append("%s: %s" % (i.filename, e))


def main(argv=None):
    return ApMulti().main(argv)


if __name__ == "__main__":
    sys.exit(main())
