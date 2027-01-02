"""``PAD Key Server.exe``: the bundled pythonw.exe under the key server's own
name and icon (PAD-1949).

Windows names a notification-area icon after the program that owns it: the
FileDescription in its version block.  The key server ran on the bundled
pythonw.exe, whose description is "Python", so Settings > Taskbar > Other
system tray icons listed it as "Python" with nothing to tell it from any
other Python program, and turning it on there was guesswork.  Task Manager
said "Python" too.

So the Windows build (installer/build.ps1) makes a copy of pythonw.exe in
the bundled Python's folder with a version block saying "PAD Key Server"
and the key icon, and the key server starts on it (core.start_command).
The copy sits beside python3XX.dll and the ._pth, so it is the same
interpreter with the same paths; only its name and icon differ.

Everything here is Windows' own resource API (BeginUpdateResource and
friends) through ctypes: the build machine's Python needs nothing extra.
"""

import ctypes
import os
import shutil
import struct
import sys

#: the file the key server runs as, beside pythonw.exe
EXE_NAME = "PAD Key Server.exe"
#: what Windows shows for it (tray settings, Task Manager, a taskbar pin)
DESCRIPTION = "PAD Key Server"
PRODUCT = "Pinball Asset Decryptor"
COMPANY = "Pinball Asset Decryptor"

HERE = os.path.dirname(os.path.abspath(__file__))
KEY_ICON = os.path.join(HERE, "key.ico")

PAD_ICON = os.path.join(os.path.dirname(HERE), "icon.ico")
#: PAD in the tray (tray/__init__.py TITLE; this file runs alone in a build)
PAGES = "PAD Pages"

_RT_ICON = 3
_RT_GROUP_ICON = 14
_RT_VERSION = 16
_LANG = 0x0409            # en-US
_CODEPAGE = 1200          # Unicode


def exe_path(python_dir):
    return os.path.join(python_dir, EXE_NAME)


def beside(executable=None):
    """``PAD Key Server.exe`` in the folder of ``executable`` (this
    interpreter by default) when it is there, else None."""
    exe = executable or sys.executable
    p = exe_path(os.path.dirname(os.path.abspath(exe)))
    return p if os.path.isfile(p) else None


# -- the version block ------------------------------------------------------

def _pad4(b):
    return b + b"\0" * (-len(b) % 4)


def _node(key, value=b"", wtype=1, children=(), value_len=None):
    """One VS_VERSIONINFO-style node: wLength, wValueLength, wType, the key,
    padding, the value, padding, the children (each 32-bit aligned)."""
    head = _pad4(struct.pack("<HHH", 0, 0, 0)
                 + (key + "\0").encode("utf-16-le"))
    body = head + value
    for child in children:
        body = _pad4(body) + child
    if value_len is None:
        value_len = len(value) // 2 if wtype == 1 else len(value)
    return struct.pack("<HHH", len(body), value_len, wtype) + body[6:]


def _string(key, text):
    return _node(key, (text + "\0").encode("utf-16-le"), wtype=1)


def version_block(fixed, strings):
    """A whole RT_VERSION resource: ``fixed`` is the 52-byte
    VS_FIXEDFILEINFO, ``strings`` the StringFileInfo entries."""
    table = _node("%04x%04x" % (_LANG, _CODEPAGE), children=[
        _string(k, v) for k, v in strings.items()])
    sfi = _node("StringFileInfo", children=[table])
    var = _node("Translation", struct.pack("<HH", _LANG, _CODEPAGE), wtype=0)
    vfi = _node("VarFileInfo", children=[var])
    return _node("VS_VERSION_INFO", fixed, wtype=0, children=[sfi, vfi])


def _version_info(path):
    """``(fixed, file_version)`` of ``path``: its 52-byte VS_FIXEDFILEINFO
    and FileVersion text, so the copy keeps Python's own version."""
    ver = ctypes.WinDLL("version")
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        raise OSError("no version block in %s" % path)
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        raise ctypes.WinError()
    ptr, n = ctypes.c_void_p(), ctypes.c_uint()
    if not ver.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(n)):
        raise OSError("no fixed version info in %s" % path)
    fixed = ctypes.string_at(ptr, 52)
    text = ""
    if ver.VerQueryValueW(buf, r"\VarFileInfo\Translation",
                          ctypes.byref(ptr), ctypes.byref(n)) and n.value >= 4:
        lang, cp = struct.unpack("<HH", ctypes.string_at(ptr, 4))
        key = r"\StringFileInfo\%04x%04x\FileVersion" % (lang, cp)
        if ver.VerQueryValueW(buf, key, ctypes.byref(ptr), ctypes.byref(n)):
            text = ctypes.wstring_at(ptr).strip()
    if not text:
        ms, ls = struct.unpack_from("<II", fixed, 8)
        text = "%d.%d" % (ms >> 16, ms & 0xFFFF)
    return fixed, text


# -- the icon ---------------------------------------------------------------

def icon_resources(ico_bytes):
    """``(group, [image bytes])`` for an .ico file: the RT_GROUP_ICON
    directory (images numbered from 1) and the RT_ICON images."""
    _, kind, count = struct.unpack_from("<HHH", ico_bytes, 0)
    if kind != 1 or not count:
        raise ValueError("not an icon file")
    group = struct.pack("<HHH", 0, 1, count)
    images = []
    for i in range(count):
        w, h, colors, res, planes, bits, size, offset = struct.unpack_from(
            "<BBBBHHII", ico_bytes, 6 + 16 * i)
        group += struct.pack("<BBBBHHIH", w, h, colors, res, planes, bits,
                             size, i + 1)
        images.append(ico_bytes[offset:offset + size])
    return group, images


# -- reading and writing resources ------------------------------------------

def _k32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    vp, wp, b = ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_bool
    k.LoadLibraryExW.restype = vp
    k.LoadLibraryExW.argtypes = [wp, vp, ctypes.c_uint]
    k.FreeLibrary.argtypes = [vp]
    k.FindResourceExW.restype = vp
    k.FindResourceExW.argtypes = [vp, vp, vp, ctypes.c_ushort]
    k.LoadResource.restype = vp
    k.LoadResource.argtypes = [vp, vp]
    k.LockResource.restype = vp
    k.LockResource.argtypes = [vp]
    k.SizeofResource.restype = ctypes.c_uint
    k.SizeofResource.argtypes = [vp, vp]
    k.BeginUpdateResourceW.restype = vp
    k.BeginUpdateResourceW.argtypes = [wp, b]
    k.UpdateResourceW.restype = b
    k.UpdateResourceW.argtypes = [vp, vp, vp, ctypes.c_ushort, vp,
                                  ctypes.c_uint]
    k.EndUpdateResourceW.restype = b
    k.EndUpdateResourceW.argtypes = [vp, b]
    return k


def _resources(k, path):
    """Every resource in ``path``: ``[(type, name, lang, bytes)]``; type and
    name are ints or strings as the file has them."""
    enum_types = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                    ctypes.c_void_p, ctypes.c_void_p)
    enum_names = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                    ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_void_p)
    enum_langs = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p,
                                    ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_ushort, ctypes.c_void_p)
    k.EnumResourceTypesW.argtypes = [ctypes.c_void_p, enum_types,
                                     ctypes.c_void_p]
    k.EnumResourceNamesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                     enum_names, ctypes.c_void_p]
    k.EnumResourceLanguagesW.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                         ctypes.c_void_p, enum_langs,
                                         ctypes.c_void_p]

    def ident(p):          # MAKEINTRESOURCE ints stay ints, names are copied
        p = p or 0
        return p if p < 0x10000 else ctypes.wstring_at(p)

    def arg(x):
        return x if isinstance(x, int) else ctypes.cast(
            ctypes.c_wchar_p(x), ctypes.c_void_p).value

    h = k.LoadLibraryExW(path, None, 0x2 | 0x20)   # as data / image resource
    if not h:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        types, out = [], []
        k.EnumResourceTypesW(h, enum_types(
            lambda m, t, p: types.append(ident(t)) or True), None)
        for t in types:
            names = []
            k.EnumResourceNamesW(h, arg(t), enum_names(
                lambda m, tt, n, p: names.append(ident(n)) or True), None)
            for n in names:
                langs = []
                k.EnumResourceLanguagesW(h, arg(t), arg(n), enum_langs(
                    lambda m, tt, nn, lang, p: langs.append(lang) or True),
                    None)
                for lang in langs:
                    r = k.FindResourceExW(h, arg(t), arg(n), lang)
                    data = ctypes.string_at(
                        k.LockResource(k.LoadResource(h, r)),
                        k.SizeofResource(h, r))
                    out.append((t, n, lang, data))
        return out
    finally:
        k.FreeLibrary(h)


def make(python_dir, icon=KEY_ICON, name=DESCRIPTION):
    """Write ``<name>.exe`` into ``python_dir`` from the pythonw.exe
    there; returns its path.  Raises on any failure (a build step)."""
    if sys.platform != "win32":
        raise OSError("%s.exe is made on Windows only" % name)
    src = os.path.join(python_dir, "pythonw.exe")
    dst = os.path.join(python_dir, name + ".exe")
    tmp = dst + ".tmp"
    k = _k32()
    keep = [r for r in _resources(k, src)
            if r[0] not in (_RT_ICON, _RT_GROUP_ICON, _RT_VERSION)]
    fixed, pyver = _version_info(src)
    with open(icon, "rb") as f:
        group, images = icon_resources(f.read())
    block = version_block(fixed, {
        "CompanyName": COMPANY,
        "FileDescription": name,
        "FileVersion": pyver,
        "InternalName": name,
        "OriginalFilename": name + ".exe",
        "ProductName": PRODUCT,
        "ProductVersion": pyver,
    })
    shutil.copyfile(src, tmp)
    try:
        h = k.BeginUpdateResourceW(tmp, True)       # start from no resources
        if not h:
            raise ctypes.WinError(ctypes.get_last_error())
        bufs = []                      # kept alive until EndUpdateResource

        def put(rtype, name, lang, data):
            buf = ctypes.create_string_buffer(data, len(data))
            bufs.append(buf)
            if isinstance(rtype, str):
                rtype = ctypes.cast(ctypes.c_wchar_p(rtype), ctypes.c_void_p)
                bufs.append(rtype)
                rtype = rtype.value
            if isinstance(name, str):
                name = ctypes.cast(ctypes.c_wchar_p(name), ctypes.c_void_p)
                bufs.append(name)
                name = name.value
            if not k.UpdateResourceW(h, rtype, name, lang,
                                     ctypes.addressof(buf), len(data)):
                err = ctypes.get_last_error()
                k.EndUpdateResourceW(h, True)
                raise ctypes.WinError(err)

        for rtype, name, lang, data in keep:        # the manifest, and so on
            put(rtype, name, lang, data)
        for i, image in enumerate(images, 1):
            put(_RT_ICON, i, _LANG, image)
        put(_RT_GROUP_ICON, 1, _LANG, group)
        put(_RT_VERSION, 1, _LANG, block)
        if not k.EndUpdateResourceW(h, False):
            raise ctypes.WinError(ctypes.get_last_error())
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return dst


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print("usage: python -m pinball_decryptor.keyserver.winexe "
              "<bundled python folder>")
        return 2
    print(make(argv[0]))
    # PAD-2776: PAD in the tray, by PAD's own icon
    print(make(argv[0], PAD_ICON, PAGES))
    return 0


if __name__ == "__main__":
    sys.exit(main())
