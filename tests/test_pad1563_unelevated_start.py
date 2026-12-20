"""PAD-1563 (GitHub issue #46): PAD starts WITHOUT Administrator on Windows.

launcher.vbs used to elevate every launch (one UAC prompt each time) because
a Direct-SSD read or write runs wsl --mount.  Now the launch is plain, the
jobs that need Administrator ask for it themselves, and the Direct-SSD panels
offer Restart as administrator: the session is saved, an elevated copy is
started with ``--direct-ssd <tab>`` and reopens on that tab with From SSD
picked, and this copy closes.  The in-app update goes through the setup exe's
own UAC prompt rather than the in-place copy beside Program Files.

PAD-2232: the Restart as administrator those panels offered is gone (WebView2
never runs elevated); a Direct-SSD run asks Windows for its card work alone.
"""
import os
import sys
import types

import pytest

from tests.webui_harness import web_app

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


# -- Direct-SSD without Administrator (PAD-2232) -----------------------------
# The panels once offered Restart as administrator.  WebView2 never runs elevated, so that restart stopped
# with "Microsoft Edge can't read and write to its data directory"; now the run asks Windows itself.

def test_host_takes_the_tab_to_reopen_on():
    # an old shortcut or a pinned elevated start with --direct-ssd still parses
    src = open(os.path.join(ROOT, "pinball_decryptor", "webui", "host.py"),
               encoding="utf-8").read()
    assert 'parser.add_argument("--direct-ssd", choices=("extract", "write")' in src
    assert "ctx.direct_ssd = args.direct_ssd" in src


@pytest.mark.parametrize("tab", ["extract", "write"])
def test_there_is_no_restart_any_more(tmp_path, tab):
    from pinball_decryptor.core import admin
    assert not hasattr(admin, "relaunch_as_admin")
    with web_app(tmp_path, mfr="jjp") as w:
        assert not hasattr(w.app, "restart_as_admin")
        with pytest.raises(Exception):
            w.call("%s.restart_as_admin" % tab)


@pytest.mark.parametrize("tab", ["extract", "write"])
def test_the_elevated_copy_reopens_on_the_tab_with_from_ssd(tmp_path, tab):
    with web_app(tmp_path, mfr="jjp") as w:
        assert getattr(w.window, "%s_input_source_var" % tab).get() != "ssd"
        w.run(w.app._resume_direct_ssd, tab)
        w.drain()
        assert w.state("shell")["tab"] == tab
        assert getattr(w.window, "%s_input_source_var" % tab).get() == "ssd"


def test_the_note_says_windows_asks_when_the_run_starts(tmp_path):
    from pinball_decryptor.webui import extract_helpers as H
    from pinball_decryptor.webui.tabs.write import WriteTab
    for text in (H.admin_body_text(None), WriteTab._admin_note_text(None)):
        assert "Windows asks for permission when the" in text
        assert "Restart" not in text and "right-click" not in text
    js = os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "tabs")
    for name in ("extract.js", "write.js"):
        src = open(os.path.join(js, name), encoding="utf-8").read()
        assert "restart_as_admin" not in src and "Restart as administrator" not in src


# -- the in-app update ------------------------------------------------------

def test_an_unelevated_run_leaves_the_update_to_the_setup_exe(tmp_path, monkeypatch):
    """The copy beside the install and the swap write Program Files: an
    unelevated run skips them, and Install update runs the setup exe, which
    asks for Administrator itself (one UAC prompt)."""
    from pinball_decryptor.core import admin, update_slots
    with web_app(tmp_path, mfr="jjp") as w:
        monkeypatch.setattr(update_slots, "installed_app_dir", lambda *a, **k: r"C:\PAD")
        inst = {"kind": "windows-installer"}
        monkeypatch.setattr(admin, "is_admin", lambda: False)
        assert w.app._staging_for(inst) is None
        monkeypatch.setattr(admin, "is_admin", lambda: True)
        assert w.app._staging_for(inst) == "windows"


def test_a_project_inside_the_install_folder_is_named_once(tmp_path, monkeypatch):
    """A project made in Program Files while every launch was elevated
    (PAD-1081) cannot be saved by an unelevated PAD: it says so on open."""
    from pinball_decryptor.core import admin, update_slots
    app_dir = tmp_path / "Pinball Asset Decryptor"
    inside = app_dir / "My Sonic"
    inside.mkdir(parents=True)
    with web_app(tmp_path, mfr="jjp") as w:
        monkeypatch.setattr(update_slots, "installed_app_dir", lambda *a, **k: str(app_dir))
        monkeypatch.setattr(admin, "is_admin", lambda: False)
        warn = w.app._warn_project_needs_admin
        assert w.run(warn, str(inside), "win32") is True
        assert any("install folder" in str(a.get("title", "")) for a in w.asked), w.asked
        assert w.run(warn, str(inside), "win32") is False          # once a session
        assert w.run(warn, str(tmp_path / "elsewhere"), "win32") is False
        assert w.run(warn, str(app_dir.parent / "Pinball Asset Decryptor 2" / "x"), "win32") is False
        assert w.run(warn, str(inside), "linux") is False
        monkeypatch.setattr(admin, "is_admin", lambda: True)
        assert w.run(warn, str(app_dir / "Other"), "win32") is False
