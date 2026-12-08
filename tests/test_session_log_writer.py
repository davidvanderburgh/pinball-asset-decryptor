"""PLAN-progress-bar.md PR 4 (DragonRR, 2026-12-08): the log files are written off the app's loop.

During a Write the project folder's drive is busy taking the card image; one open-and-append of the project's log
there stood the app's loop still for 3 to 27 s, and the footer, the page and the agent link waited with it.  With
the writer started (the app starts it), a line is handed on and the caller goes on at once."""
import threading
import time

from pinball_decryptor.core import session_log as SL


def _setup(tmp_path, monkeypatch):
    monkeypatch.setattr(SL, "LOG_DIR_OVERRIDE", str(tmp_path / "logs"))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setattr(SL, "_project_dir", None)
    SL.start_writer()
    SL.set_project(str(project), version="9.9", label="p")
    return project


def test_a_line_does_not_wait_for_a_slow_drive(tmp_path, monkeypatch):
    project = _setup(tmp_path, monkeypatch)
    gate = threading.Event()
    real = SL._append_project_raw

    def slow(line, folder=None):                     # the drive is busy: the project log's write waits
        gate.wait(10)
        real(line, folder)
    monkeypatch.setattr(SL, "_append_project_raw", slow)
    t0 = time.monotonic()
    SL.append("one")
    with SL.batched():
        SL.append("two")
        SL.append("three")
    assert time.monotonic() - t0 < 1.0
    gate.set()
    assert SL.flush()
    text = (project / "logs" / "project.log").read_text(encoding="utf-8")
    assert text.index("one") < text.index("two") < text.index("three")
    assert "three" in open(SL.log_path(), encoding="utf-8").read()


def test_a_line_goes_to_the_project_open_when_it_was_logged(tmp_path, monkeypatch):
    first = _setup(tmp_path, monkeypatch)
    gate = threading.Event()
    real = SL._append_raw
    monkeypatch.setattr(SL, "_append_raw", lambda line: (gate.wait(10), real(line)))
    SL.append("for the first project")
    second = tmp_path / "second"
    second.mkdir()
    SL.set_project(str(second), version="9.9", label="q")
    gate.set()
    assert SL.flush()
    assert "for the first project" in (first / "logs" / "project.log").read_text(encoding="utf-8")
    assert "for the first project" not in (second / "logs" / "project.log").read_text(encoding="utf-8")


def test_without_the_writer_each_line_is_written_at_once(tmp_path, monkeypatch):
    SL.stop_writer()
    monkeypatch.setattr(SL, "LOG_DIR_OVERRIDE", str(tmp_path / "logs"))
    SL.append("now")
    assert "now" in open(SL.log_path(), encoding="utf-8").read()


def test_the_app_starts_the_writer_and_the_readers_flush_first():
    import inspect
    from pinball_decryptor import app
    from pinball_decryptor.core import problem_report
    from pinball_decryptor.webui.tabs import shell_extras
    assert "session_log.start_writer()" in inspect.getsource(app)
    assert "session_log.flush()" in inspect.getsource(problem_report.log_tail)
    src = inspect.getsource(shell_extras)
    assert src.count("session_log.flush()") >= 2
    assert "flush()" in inspect.getsource(SL.previous_tail)
