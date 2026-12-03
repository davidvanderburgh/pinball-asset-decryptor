"""PAD-1878: the main window tells Windows what a taskbar pin of it is
(PAD's name, icon and launch command), not the pythonw.exe that owns it."""

import sys
import types

import pytest

from pinball_decryptor.webui import winbrand


def test_installed_layout_relaunches_through_the_launcher(tmp_path):
    (tmp_path / "launcher.vbs").write_text("' launcher")
    command, icon = winbrand.relaunch(tmp_path)
    assert 'wscript.exe" ' in command.lower()
    assert command.endswith('"%s"' % (tmp_path / "launcher.vbs"))
    assert icon == str(tmp_path / "pinball_decryptor" / "icon.ico")


def test_source_checkout_relaunches_its_pyw(tmp_path):
    command, _icon = winbrand.relaunch(tmp_path)
    assert command.endswith('"%s"' % (tmp_path / "Pinball Asset Decryptor.pyw"))
    assert "wscript" not in command.lower()


def test_the_real_app_folder_has_the_icon_a_pin_shows():
    _command, icon = winbrand.relaunch()
    assert icon.endswith("icon.ico")
    import os
    assert os.path.isfile(icon)


@pytest.mark.skipif(sys.platform == "win32", reason="the other platforms")
def test_elsewhere_it_does_nothing():
    assert winbrand.brand_main(object()) is False
    assert winbrand.unbrand_main(object()) is False
    assert winbrand.name_process() is False


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_a_real_window_takes_and_drops_the_pin_properties():
    import tkinter
    try:
        root = tkinter.Tk()
    except tkinter.TclError:
        pytest.skip("no Tk here")
    try:
        root.withdraw()
        root.update()
        hwnd = int(root.wm_frame(), 16)
        handle = types.SimpleNamespace(ToInt64=lambda: hwnd)
        win = types.SimpleNamespace(native=types.SimpleNamespace(Handle=handle))
        assert winbrand.brand_main(win) is True
        assert winbrand.unbrand_main(win) is True
    finally:
        root.destroy()


def test_installed_and_each_checkout_get_a_taskbar_group_of_their_own(
        tmp_path):
    # Windows reuses the first pin of a group for every later pin of it, so
    # a shared group would start whichever copy was pinned first
    inst = tmp_path / "inst"
    inst.mkdir()
    (inst / "launcher.vbs").write_text("' launcher")
    a, b = tmp_path / "a", tmp_path / "b"
    assert winbrand.app_id(inst) == winbrand.APP
    ids = {winbrand.app_id(a), winbrand.app_id(b), winbrand.APP}
    assert len(ids) == 3
    assert winbrand.app_id(a) == winbrand.app_id(str(a))
    for i in ids:
        assert len(i) <= 128 and " " not in i


def test_the_checkout_chooser_is_told_its_taskbar_group(monkeypatch):
    from pinball_decryptor import worktree_picker as wp
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw.get("env") or {})
        return types.SimpleNamespace(returncode=0, stdout=b'{"choice": null}',
                                     stderr=b"")
    monkeypatch.setattr(wp, "_chooser_python", lambda root: sys.executable)
    monkeypatch.setattr(wp, "chooser_rows", lambda root, others: [])
    monkeypatch.setattr(wp.subprocess, "run", fake_run)
    assert wp._ask("C:/somewhere", []) is None
    assert seen[winbrand.ENV_APP_ID] == winbrand.app_id("C:/somewhere")
