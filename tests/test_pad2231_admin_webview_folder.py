"""PAD-2231: an elevated run (Restart as administrator) keeps the window
engine's data in a folder of its own.  WebView2 will not share one data
folder between an elevated and a non-elevated engine, and the elevated copy
starts while the normal one still has the folder open, so sharing it ended
PAD with "Microsoft Edge can't read and write to its data directory"."""

import os
import sys

from pinball_decryptor.core import admin, config
from pinball_decryptor.webui import host


def _folder(monkeypatch, platform, elevated):
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(admin, "is_admin", lambda: elevated)
    return host._storage_path()


def test_normal_run_keeps_the_old_folder(monkeypatch):
    base = os.path.dirname(config.SETTINGS_FILE)
    assert _folder(monkeypatch, "win32", False) == os.path.join(base, "webview")


def test_elevated_run_gets_a_folder_of_its_own(monkeypatch):
    base = os.path.dirname(config.SETTINGS_FILE)
    got = _folder(monkeypatch, "win32", True)
    assert got == os.path.join(base, "webview-admin")
    assert got != _folder(monkeypatch, "win32", False)


def test_other_systems_keep_one_folder(monkeypatch):
    # root on Linux/macOS runs Qt/WebKit, which has no such rule
    base = os.path.dirname(config.SETTINGS_FILE)
    assert _folder(monkeypatch, "linux", True) == os.path.join(base, "webview")
