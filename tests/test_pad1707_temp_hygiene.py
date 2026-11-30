"""PAD-1707: test runs stop leaving gigabytes in %TEMP%\\pytest-of-<user>.

A parallel run with one red test used to keep every worker's whole temp tree
(session fixtures, the code's own TEMP, every card it wrote); now only the
failed test's tmp_path is left.  And a run whose session was killed is
removed by the next run instead of sitting there three days under its lock."""
import configparser
import os
import subprocess
import sys
import types
from pathlib import Path

from tests import _temp_hygiene as H

ROOT = Path(__file__).resolve().parents[1]

_CONFTEST = '''
import os
import pytest
from tests import _temp_hygiene as H


@pytest.fixture(scope="session", autouse=True)
def _systemp(tmp_path_factory):
    d = tmp_path_factory.getbasetemp() / "systemp"
    d.mkdir(exist_ok=True)
    (d / "card.bin").write_bytes(b"x" * 4096)
    yield


def pytest_sessionstart(session):
    H.sweep_dead_runs(session.config)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    H.note_failed(item, outcome.get_result())


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    H.trim(session.config)
'''

_TESTS = '''
import pytest


@pytest.fixture(scope="session")
def big(tmp_path_factory):
    d = tmp_path_factory.mktemp("session_fixture")
    (d / "image.bin").write_bytes(b"x" * 4096)
    return d


@pytest.mark.parametrize("i", range(6))
def test_passes(tmp_path, big, i):
    (tmp_path / "out.raw").write_bytes(b"x" * 4096)


def test_fails(tmp_path, big):
    (tmp_path / "evidence.txt").write_text("look here")
    assert False
'''


def _files(d):
    return sorted(str(p.relative_to(d)).replace(os.sep, "/")
                  for p in d.rglob("*") if p.is_file())


def test_a_red_parallel_run_keeps_only_the_failed_tests_folder(tmp_path):
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "conftest.py").write_text(_CONFTEST)
    (proj / "test_x.py").write_text(_TESTS)
    (proj / "pytest.ini").write_text("[pytest]\ntmp_path_retention_policy = failed\n")
    base = tmp_path / "base"
    env = dict(os.environ, PYTHONPATH=str(ROOT))
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                        "-n", "2", "--basetemp", str(base), str(proj)],
                       cwd=str(proj), env=env, capture_output=True, text=True, timeout=300)
    assert "1 failed, 6 passed" in r.stdout, r.stdout + r.stderr
    left = _files(base)
    assert len(left) == 1 and left[0].endswith("/evidence.txt"), left
    assert "test_fails" in left[0]


def _factory(base, given=None):
    return types.SimpleNamespace(getbasetemp=lambda: base, _given_basetemp=given)


def test_the_next_run_removes_runs_of_sessions_that_are_gone(tmp_path):
    root = tmp_path / "pytest-of-me"
    ours, dead, live, unlocked = (root / n for n in
                                  ("pytest-9", "pytest-5", "pytest-6", "pytest-7"))
    for d in (ours, dead, live, unlocked):
        (d / "popen-gw0" / "systemp").mkdir(parents=True)
        (d / "popen-gw0" / "systemp" / "image.bin").write_bytes(b"x")
    # a pid that cannot be running: past any the system hands out
    (dead / ".lock").write_text("4000000000" if sys.platform != "win32" else "4294967292")
    (live / ".lock").write_text(str(os.getpid()))
    cfg = types.SimpleNamespace(_tmp_path_factory=_factory(ours))
    assert H.sweep_dead_runs(cfg) == ["pytest-5"]
    assert not dead.exists()
    assert live.exists() and unlocked.exists() and ours.exists()
    # a worker, or a run given its own --basetemp, sweeps nothing
    (dead / "x").mkdir(parents=True)
    (dead / ".lock").write_text("4294967292")
    worker = types.SimpleNamespace(_tmp_path_factory=_factory(ours), workerinput={})
    assert H.sweep_dead_runs(worker) == []
    given = types.SimpleNamespace(_tmp_path_factory=_factory(ours, given=ours))
    assert H.sweep_dead_runs(given) == []


def test_pid_alive():
    assert H.pid_alive(os.getpid())
    assert not H.pid_alive(0)
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not H.pid_alive(p.pid)


def test_the_suite_keeps_one_run_and_only_failed_tests():
    ini = configparser.ConfigParser()
    ini.read(ROOT / "pytest.ini")
    assert ini["pytest"]["tmp_path_retention_policy"] == "failed"
    assert ini["pytest"]["tmp_path_retention_count"] == "1"
