"""PAD-2007: "Couldn't delete an old version of PAD (...Pinball Asset
Decryptor.old): still in use" on the first start after an update.

The elevated Restart to update helper starts the new version BEFORE it
deletes ``<app>.old``, and the new version's startup cleanup ran at the same
time, without Administrator, in Program Files.  The cleanup now leaves .old
to the helper while the helper's swap lock is held, says nothing when an app
without Administrator is refused (the next update's elevated swap deletes a
leftover .old first), and names the real reason when it does report."""

import os
import shutil
import sys

import pytest

from pinball_decryptor.core import update_slots as us


def _old(tmp_path):
    app = tmp_path / "PAD"
    app.mkdir()
    old = tmp_path / "PAD.old"
    (old / "pinball_decryptor").mkdir(parents=True)
    (old / "pinball_decryptor" / "__init__.py").write_text(
        '__version__ = "0.9.0"\n', encoding="utf-8")
    return str(app), str(old)


def _rmtree_refusing(err):
    def fake(path, onerror=None, onexc=None, **_kw):
        if onexc:
            onexc(os.unlink, path, err)
        else:
            onerror(os.unlink, path, (type(err), err, None))
    return fake


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows named lock")
def test_old_left_to_the_swap_while_its_lock_is_held(tmp_path):
    import ctypes
    app, old = _old(tmp_path)
    assert not us.swap_running(app)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False,
                         "Global\\PinballAssetDecryptorUpdateSwap-"
                         + us._app_tag(app))
    assert h, ctypes.get_last_error()
    try:
        assert us.swap_running(app)
        assert us.clear_leftovers(app, "1.0.0") == ([], [])
        assert os.path.isdir(old)
    finally:
        k32.CloseHandle(ctypes.c_void_p(h))
    assert not us.swap_running(app)
    deleted, failed = us.clear_leftovers(app, "1.0.0")
    assert deleted == [old] and not failed


def test_refused_without_administrator_says_nothing(tmp_path, monkeypatch):
    app, old = _old(tmp_path)
    monkeypatch.setattr(us, "_elevated", lambda: False)
    err = PermissionError(13, "Access is denied")
    err.winerror = 5
    monkeypatch.setattr(shutil, "rmtree", _rmtree_refusing(err))
    assert us.clear_leftovers(app, "1.0.0") == ([], [])


def test_refused_with_administrator_says_why(tmp_path, monkeypatch):
    app, old = _old(tmp_path)
    monkeypatch.setattr(us, "_elevated", lambda: True)
    err = PermissionError(13, "Access is denied")
    err.winerror = 5
    monkeypatch.setattr(shutil, "rmtree", _rmtree_refusing(err))
    assert us.clear_leftovers(app, "1.0.0") == (
        [], [(old, "Windows refused (access denied)")])


def test_in_use_says_a_program_holds_it(tmp_path, monkeypatch):
    app, old = _old(tmp_path)
    monkeypatch.setattr(us, "_elevated", lambda: False)
    err = PermissionError(13, "in use")
    err.winerror = 32
    monkeypatch.setattr(shutil, "rmtree", _rmtree_refusing(err))
    assert us.clear_leftovers(app, "1.0.0") == (
        [], [(old, "still in use by a running program")])


def test_your_files_refused_without_administrator_says_nothing(
        tmp_path, monkeypatch):
    app, old = _old(tmp_path)
    (tmp_path / "PAD.old" / "my project").mkdir()
    monkeypatch.setattr(us, "_elevated", lambda: False)
    err = PermissionError(13, "Access is denied")
    err.winerror = 5

    def refuse(*_a, **_kw):
        raise err
    monkeypatch.setattr(shutil, "move", refuse)
    assert us.clear_leftovers(app, "1.0.0") == ([], [])
    assert os.path.isdir(old)
    # with Administrator it is a real failure, and says so
    monkeypatch.setattr(us, "_elevated", lambda: True)
    _, failed = us.clear_leftovers(app, "1.0.0")
    assert failed and failed[0][1].startswith("kept: ")
