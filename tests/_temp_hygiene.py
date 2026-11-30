"""Test runs leave nothing big behind (PAD-1707).

``%TEMP%\\pytest-of-<user>`` held 55-71 GB of kept runs on 2026-11-29 with
``tmp_path_retention_policy = failed`` already set (PAD-1453), because that
policy only works for a run where EVERY test passed:

* pytest removes a run's whole tree at the end only when the run is green;
  one red test and every worker's tree stays, session fixtures, the
  ``systemp`` folder of what the code under test wrote to TEMP, the lot.
* xdist hands each worker its basetemp as a *given* one, which pytest never
  removes at all.
* a run that is killed (a timeout, a closed session) keeps its ``.lock``
  naming a dead process, and pytest leaves a locked run alone for THREE
  DAYS; with several sessions at once that was 16-22 GB a run.

So, on top of pytest's own rules:

* :func:`trim` - at the end of every session (each worker and the
  controller), everything under its basetemp goes except the ``tmp_path``
  of a test that failed, which is what the "failed" policy promises.
* :func:`sweep_dead_runs` - when a run starts, earlier runs whose lock
  names a process that is gone are removed (a live run's lock is left
  alone, so parallel sessions do not delete each other's work)."""
import os
import re
import shutil
import sys

FAILED_KEY = "_pad_failed_tmp"


def is_worker(config):
    return hasattr(config, "workerinput")


def _factory(config):
    return getattr(config, "_tmp_path_factory", None)


def run_root(tmp_path_factory, config):
    """The run's own folder (``pytest-N``), which every worker sits inside."""
    base = tmp_path_factory.getbasetemp()
    return base.parent if is_worker(config) else base


def _rm(path):
    try:
        from _pytest.pathlib import rm_rf      # read-only files on Windows too
        rm_rf(path)
    except Exception:                          # noqa: BLE001 - best effort
        shutil.rmtree(path, ignore_errors=True)


def note_failed(item, report):
    """Remember the tmp_path of a test that failed in any phase."""
    if not report.failed:
        return
    funcargs = getattr(item, "funcargs", None) or {}
    keep = getattr(item.config, FAILED_KEY, None)
    if keep is None:
        keep = set()
        setattr(item.config, FAILED_KEY, keep)
    for name in ("tmp_path", "tmpdir"):
        p = funcargs.get(name)
        if p is not None:
            keep.add(os.path.normcase(os.path.abspath(str(p))))


def trim(config):
    """Remove everything in this session's basetemp but failed tests' tmp_paths
    (and, in the controller, the workers' own folders: each trims its own)."""
    factory = _factory(config)
    base = getattr(factory, "_basetemp", None) if factory else None
    if base is None or not base.is_dir():
        return
    if getattr(factory, "_retention_policy", "failed") == "all":
        return                                 # asked to keep everything
    keep = getattr(config, FAILED_KEY, set())
    for child in base.iterdir():
        if child.name.startswith("popen-") or child.name == ".lock":
            continue
        c = os.path.normcase(os.path.abspath(str(child)))
        if c in keep:
            continue
        if child.is_dir() and not child.is_symlink():
            _rm(child)
        else:
            try:
                child.unlink()
            except OSError:
                pass


def pid_alive(pid):
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        h = k32.OpenProcess(0x1000, False, pid)       # QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5       # access denied: it exists
        try:
            code = ctypes.c_ulong()
            if not k32.GetExitCodeProcess(ctypes.c_void_p(h), ctypes.byref(code)):
                return True
            return code.value == 259                  # STILL_ACTIVE
        finally:
            k32.CloseHandle(ctypes.c_void_p(h))
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError):
        # OverflowError: past pid_t (a 32-bit int on Linux), so no process
        return False
    except OSError:
        return True
    return True


def sweep_dead_runs(config):
    """Remove earlier ``pytest-N`` runs whose lock names a dead process."""
    factory = _factory(config)
    if factory is None or is_worker(config) or getattr(factory, "_given_basetemp", None):
        return []
    base = factory.getbasetemp()
    gone = []
    for d in base.parent.iterdir():
        if d == base or not re.fullmatch(r"pytest-\d+", d.name) or not d.is_dir():
            continue
        lock = d / ".lock"
        try:
            pid = int(lock.read_text().strip() or 0)
        except (OSError, ValueError):
            continue          # no lock: pytest's own keep rule handles it
        if pid == os.getpid() or pid_alive(pid):
            continue
        _rm(d)
        gone.append(d.name)
    return gone
