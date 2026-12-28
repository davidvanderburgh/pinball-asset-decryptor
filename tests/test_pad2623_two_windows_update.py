"""PAD-2623: Restart to update with a second PAD window open.

The updater waited only for the window that asked.  The other one kept
files of the bundled Python in use, PowerShell's Move-Item moved the python
folder file by file until it met one, and nothing put the rest back: the app
then started without python312.dll.  Now the other window is asked about
first, and the helper's moves are all or nothing."""

import os
import subprocess
import sys
import time

import pytest

from pinball_decryptor.core import update_slots as us
from tests.test_pad1024_background_update import (   # noqa: F401
    _installer, _ready, _swap_logs_done, _tree, _until, slots, staged)
from tests.webui_harness import web_app

APP = r"C:\Program Files\Pinball Asset Decryptor"
PYW = APP.lower() + r"\python\pythonw.exe"
OTHER = "Pinball Asset Decryptor v1.0.0 — My game"


# ------------------------------------------------------------ the windows
def test_only_other_windows_of_this_install_count():
    procs = [(1, "pythonw.exe", PYW, 0), (2, "pythonw.exe", PYW, 0),
             (3, "pythonw.exe", r"c:\python314\pythonw.exe", 0),
             (4, "explorer.exe", r"c:\windows\explorer.exe", 0),
             (5, "pythonw.exe", PYW, 0), (6, "pythonw.exe", PYW, 0)]
    windows = [(1, "Pinball Asset Decryptor v1"), (2, OTHER),
               (3, "Pinball Asset Decryptor v1 (source)"),
               (4, "Pinball Asset Decryptor"),
               (5, "Compact card image"), (6, "Dune - virtual playfield")]
    assert us.other_windows(APP, windows, procs, me=1) == [
        OTHER, "Compact card image"]
    # a sibling folder is another install
    assert us.other_windows(APP + " 2", windows, procs, me=1) == []
    assert us.other_windows(None, windows, procs, me=1) == []


def test_restart_asks_for_the_other_window_then_goes_on(tmp_path, slots,
                                                        monkeypatch):
    open_ = [[OTHER], []]
    monkeypatch.setattr(us, "other_windows",
                        lambda app: open_.pop(0) if open_ else [])
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: _ready(w))
        w.answers.append("retry")
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: slots["closed"])
        asked = [s for s in w.asked if OTHER in str(s)]
        assert len(asked) == 1
        assert len(slots["swaps"]) == 1


def test_cancel_changes_nothing_and_the_update_stays_ready(tmp_path, slots,
                                                           monkeypatch):
    monkeypatch.setattr(us, "other_windows", lambda app: [OTHER])
    with web_app(tmp_path, mfr="stern") as w:
        w.run(w.app._offer_update, "9.9.9", "u", _installer())
        assert _until(w, lambda: _ready(w))
        w.answers.append("cancel")
        w.call("ui.banner_action", "update", "install")
        assert _until(w, lambda: any(
            "another PAD window is open" in e["text"]
            for e in w.window.log_history()))
        assert slots["swaps"] == [] and slots["launched"] == []
        assert not slots["closed"]
        assert _ready(w)


def test_the_setup_program_waits_for_the_other_window_too(tmp_path, slots,
                                                          monkeypatch):
    """It would close that window with whatever is unsaved in it."""
    from pinball_decryptor import app as app_mod
    monkeypatch.setattr(us, "other_windows", lambda app: [OTHER])
    with web_app(tmp_path, mfr="stern") as w:
        w.answers.append("cancel")
        w.run(w.app._launch_downloaded_installer, app_mod._NO_DIALOG,
              "setup.exe", "9.9.9")
        assert slots["launched"] == [] and not slots["closed"]


# ------------------------------------------------------------ the helper
def _files(root):
    return {os.path.relpath(os.path.join(d, f), root)
            for d, _, fs in os.walk(root) for f in fs}


def _fill_python(app):
    for n in ("aaa.dll", "python312.dll", "zzz.pyd"):
        (app / "python" / n).write_text(n, encoding="utf-8")


@pytest.mark.skipif(os.name != "nt", reason="the swap helper is PowerShell")
@pytest.mark.parametrize("held", ["", ".next"])
def test_a_file_in_use_leaves_both_versions_whole(tmp_path, held):
    """The real helper, a file inside python\\ held open: in the version in
    place, and in the new one (when the old has already moved out)."""
    app = tmp_path / "Pinball Asset Decryptor"
    nxt = tmp_path / "Pinball Asset Decryptor.next"
    _tree(app, "1.0.0")
    _tree(nxt, "9.9.9")
    _fill_python(app)
    _fill_python(nxt)
    (nxt / us.MARKER).write_text('{"version": "9.9.9"}', encoding="utf-8")
    before = _files(app), _files(nxt)
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    log, note = tmp_path / "swap.log", tmp_path / "failed.txt"
    # the install folder's own handle sends the helper one level down
    sitter = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(120)"], cwd=str(app))
    try:
        time.sleep(1)
        with open(str(app) + held + r"\python\python312.dll", "rb"):
            ok, _ = us.start_swap(str(app), "9.9.9", "", pid=gone.pid,
                                  launch=False, register=False,
                                  log_path=str(log), failed_note=str(note))
            assert ok
            text = _swap_logs_done([log], timeout=90)[0]
    finally:
        sitter.kill()
        sitter.wait()
    assert "swap not done" in text and "stopped" not in text, text
    assert (_files(app), _files(nxt)) == before
    assert not (tmp_path / "Pinball Asset Decryptor.old").exists()


def test_the_helper_never_asks_a_question():
    """Remove-Item on a folder with something in it asks, and a question ends
    a -NonInteractive script: every folder delete is -Recurse or a plain
    delete of an empty one."""
    text = us.swap_script(APP, "9.9.9", "", 7, "l")
    for line in text.splitlines():
        if "Remove-Item" in line and "$old" in line \
                and not line.lstrip().startswith("#"):
            assert "-LiteralPath $old -Recurse" in line, line
    assert "Move-Item -LiteralPath" not in text
