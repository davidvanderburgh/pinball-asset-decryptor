"""PAD-1949: the JJP key server shows as "PAD Key Server", not "Python".

Windows named its tray icon (Settings > Taskbar > Other system tray icons)
and its Task Manager row after pythonw.exe, and its window shared PAD's
taskbar group, so it could not be pinned by itself.  The Windows build now
makes ``PAD Key Server.exe`` (pythonw.exe with its own name and icon), the
key server starts on it, and its window has a group and pin of its own."""

import os
import shutil
import struct
import sys
import types

import pytest

from pinball_decryptor.keyserver import core, tray, winexe
from pinball_decryptor.webui import winbrand


def _parse(block, at=0):
    """A VS_VERSIONINFO node back into (key, wtype, value, children)."""
    length, value_len, wtype = struct.unpack_from("<HHH", block, at)
    end = at + length
    pos = at + 6
    key_end = block.index(b"\0\0", pos)
    while (key_end - pos) % 2:
        key_end = block.index(b"\0\0", key_end + 1)
    key = block[pos:key_end].decode("utf-16-le")
    pos = key_end + 2
    pos += -(pos - at) % 4
    size = value_len * 2 if wtype == 1 else value_len
    value = block[pos:pos + size]
    pos += size
    children = []
    while True:
        pos += -(pos - at) % 4
        if pos >= end:
            break
        child = _parse(block, pos)
        children.append(child[:4])
        pos = child[4]
    return key, wtype, value, children, end


def test_the_version_block_says_pad_key_server():
    fixed = struct.pack("<13I", 0xFEEF04BD, 0x10000, *([0] * 11))
    block = winexe.version_block(fixed, {"FileDescription": "PAD Key Server",
                                         "ProductName": "Pinball Asset Decryptor"})
    key, wtype, value, children, end = _parse(block)
    assert (key, wtype, value) == ("VS_VERSION_INFO", 0, fixed)
    assert end == len(block)
    sfi, vfi = children
    assert sfi[0] == "StringFileInfo" and vfi[0] == "VarFileInfo"
    table = sfi[3][0]
    assert table[0] == "040904b0"
    strings = {k: v.decode("utf-16-le").rstrip("\0") for k, _t, v, _c in table[3]}
    assert strings["FileDescription"] == "PAD Key Server"
    assert vfi[3][0][0] == "Translation"
    assert struct.unpack("<HH", vfi[3][0][2]) == (0x0409, 1200)


def test_the_key_icon_becomes_icon_resources():
    with open(winexe.KEY_ICON, "rb") as f:
        group, images = winexe.icon_resources(f.read())
    _r, kind, count = struct.unpack_from("<HHH", group)
    assert kind == 1 and count == len(images) >= 4
    ids = [struct.unpack_from("<H", group, 6 + 14 * i + 12)[0]
           for i in range(count)]
    assert ids == list(range(1, count + 1))
    assert all(images)


def _python_dir(tmp_path, with_exe):
    d = tmp_path / "python"
    d.mkdir(parents=True)
    for name in ("python.exe", "pythonw.exe"):
        (d / name).write_bytes(b"MZ")
    if with_exe:
        (d / winexe.EXE_NAME).write_bytes(b"MZ")
    return d


def test_the_key_server_starts_as_pad_key_server(tmp_path, monkeypatch):
    d = _python_dir(tmp_path, with_exe=True)
    monkeypatch.setattr(sys, "executable", str(d / "python.exe"))
    cmd = core.start_command()
    assert cmd.startswith('"%s" ' % (d / winexe.EXE_NAME))
    assert cmd.endswith(" --key-server --hidden")
    assert core.start_command(hidden=False).endswith(" --key-server")


def test_without_the_exe_it_starts_on_pythonw(tmp_path, monkeypatch):
    d = _python_dir(tmp_path, with_exe=False)
    monkeypatch.setattr(sys, "executable", str(d / "python.exe"))
    assert core.start_command().startswith('"%s" ' % (d / "pythonw.exe"))


class _FakeReg:
    HKEY_CURRENT_USER = 1
    REG_SZ = 1

    def __init__(self, value):
        self.value = value

    def OpenKey(self, *a):
        if self.value is None:
            raise OSError("no value")
        return self

    CreateKey = OpenKey

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def QueryValueEx(self, k, name):
        return self.value, 1

    def SetValueEx(self, k, name, _r, _t, value):
        self.value = value


@pytest.mark.parametrize("stored, changed", [
    ('"C:\\PAD\\python\\pythonw.exe" "C:\\PAD\\x.pyw" --key-server --hidden', True),
    (None, False),
])
def test_an_older_sign_in_start_is_brought_up_to_date(monkeypatch, stored, changed):
    reg = _FakeReg(stored)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setitem(sys.modules, "winreg", reg)
    monkeypatch.setattr(core, "start_command", lambda hidden=True: "NEW --hidden")
    assert core.refresh_start_with_windows() is changed
    assert reg.value == ("NEW --hidden" if changed else None)
    # once up to date, it is left alone
    assert core.refresh_start_with_windows() is False


def test_the_key_server_has_a_taskbar_group_of_its_own(tmp_path):
    (tmp_path / "launcher.vbs").write_text("' launcher")
    assert winbrand.app_id(tmp_path, base=winbrand.KEY_SERVER) == winbrand.KEY_SERVER
    assert winbrand.app_id(tmp_path) == winbrand.APP
    src = winbrand.app_id(tmp_path / "checkout", base=winbrand.KEY_SERVER)
    assert src.startswith(winbrand.KEY_SERVER + ".Source.")


def test_the_window_is_grouped_and_pinned_as_pad_key_server(monkeypatch):
    calls = {}

    class Directory:
        on_view = on_show = on_quit = None

        def open(self):
            return True

        def refresh(self):
            pass

        def serve(self, stop):
            stop.wait(5)

        def close(self):
            pass

    class Event(list):
        def __iadd__(self, fn):
            self.append(fn)
            return self

    class Win:
        def __init__(self):
            self.events = types.SimpleNamespace(closing=Event(), shown=Event())

        def show(self):
            pass

        def restore(self):
            pass

    win = Win()
    fake_webview = types.SimpleNamespace(
        create_window=lambda *a, **k: win,
        start=lambda **k: [fn() for fn in win.events.shown])
    monkeypatch.setitem(sys.modules, "webview", fake_webview)
    monkeypatch.setattr(core, "Directory", Directory)
    monkeypatch.setattr(core, "refresh_start_with_windows", lambda: False)
    monkeypatch.setattr(tray, "_tray", lambda *a: None)
    monkeypatch.setattr(winbrand, "name_process",
                        lambda group=None: calls.setdefault("group", group))
    monkeypatch.setattr(winbrand, "brand_pin",
                        lambda *a, **k: calls.setdefault("pin", a))
    assert tray.main([]) == 0
    group = winbrand.app_id(base=winbrand.KEY_SERVER)
    assert calls["group"] == group != winbrand.app_id()
    w, pin_group, command, name, icon = calls["pin"]
    assert w is win and pin_group == group
    assert name == "PAD Key Server" and icon.endswith("key.ico")
    assert command == core.start_command(hidden=False)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_exe_windows_shows_says_pad_key_server(tmp_path):
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(pythonw):
        pytest.skip("no pythonw.exe beside this interpreter")
    d = tmp_path / "python"
    d.mkdir()
    shutil.copyfile(pythonw, d / "pythonw.exe")
    exe = winexe.make(str(d))
    assert os.path.basename(exe) == "PAD Key Server.exe"
    assert winexe.beside(str(d / "python.exe")) == exe
    import ctypes
    ver = ctypes.WinDLL("version")
    size = ver.GetFileVersionInfoSizeW(exe, None)
    buf = ctypes.create_string_buffer(size)
    assert ver.GetFileVersionInfoW(exe, 0, size, buf)
    ptr, n = ctypes.c_void_p(), ctypes.c_uint()
    assert ver.VerQueryValueW(buf, r"\StringFileInfo\040904b0\FileDescription",
                              ctypes.byref(ptr), ctypes.byref(n))
    assert ctypes.wstring_at(ptr) == "PAD Key Server"
    # the key icon, and pythonw.exe's manifest kept
    k = winexe._k32()
    kinds = {r[0] for r in winexe._resources(k, exe)}
    assert {3, 14, 16, 24} <= kinds
    with open(winexe.KEY_ICON, "rb") as f:
        _g, images = winexe.icon_resources(f.read())
    icons = sorted(r[3] for r in winexe._resources(k, exe) if r[0] == 3)
    assert icons == sorted(images)


def test_started_on_pythonw_it_starts_again_as_pad_key_server(tmp_path, monkeypatch):
    d = _python_dir(tmp_path, with_exe=True)
    started = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(d / "pythonw.exe"))
    monkeypatch.setattr(core, "refresh_start_with_windows", lambda: False)
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", lambda cmd, **k: started.append(cmd))
    monkeypatch.setattr(core, "Directory", lambda: pytest.fail("ran as pythonw"))
    assert tray.main(["--hidden"]) == 0
    assert started == [core.start_command(hidden=True)]
    assert started[0].startswith('"%s"' % (d / winexe.EXE_NAME))


def test_as_pad_key_server_it_runs_without_starting_again(tmp_path, monkeypatch):
    d = _python_dir(tmp_path, with_exe=True)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "executable", str(d / winexe.EXE_NAME))
    assert tray._as_pad_key_server(True) is False
    d2 = _python_dir(tmp_path / "plain", with_exe=False)
    monkeypatch.setattr(sys, "executable", str(d2 / "pythonw.exe"))
    assert tray._as_pad_key_server(True) is False
