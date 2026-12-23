"""Keep the computer awake while a job runs (PAD-2291; born in the JJP pipeline).

:class:`KeepAwake` is a context manager with ``acquire``/``release`` for callers whose job has no single block.  Holds
are counted, so two at once share one request and the computer may sleep again when the last one lets go.  The screen
may still switch off.  Never raises: without it the job runs as it always did, at the mercy of the sleep timer.

* **Windows**: ``SetThreadExecutionState``.  The request belongs to the thread that made it and ends with it, so one
  thread makes it and waits for the last release.
* **macOS**: ``caffeinate -w <our pid>``, which ends itself if the app dies.
* **Linux**: ``systemd-inhibit`` where there is one, around a ``tail --pid`` that ends itself if the app dies.
"""

import os
import shutil
import subprocess
import sys
import threading

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


def helper_command(platform, pid, reason):
    """The program that holds the computer awake on *platform*, or None."""
    if platform == "darwin":
        # -i idle, -m disk, -s system
        return ["caffeinate", "-ims", "-w", str(pid)]
    if platform.startswith("linux") and shutil.which("systemd-inhibit"):
        return ["systemd-inhibit", "--what=idle:sleep", "--who=Pinball Asset Decryptor", "--why=%s" % reason,
                "tail", "--pid=%d" % pid, "-f", "/dev/null"]
    return None


class _Request:
    """The one request to the system.  ``begin`` says whether it was granted."""

    def __init__(self):
        self._proc = None
        self._thread = None
        self._stop = None

    def begin(self, reason):
        if sys.platform == "win32":
            return self._begin_windows()
        cmd = helper_command(sys.platform, os.getpid(), reason)
        if cmd is None:
            return False
        self._proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL)
        return True

    def _begin_windows(self):
        import ctypes
        set_state = ctypes.windll.kernel32.SetThreadExecutionState
        set_state.argtypes, set_state.restype = [ctypes.c_uint32], ctypes.c_uint32
        ready, self._stop, granted = threading.Event(), threading.Event(), []

        def hold(stop=self._stop):
            granted.append(bool(set_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)))
            ready.set()
            stop.wait()
            set_state(ES_CONTINUOUS)

        self._thread = threading.Thread(target=hold, name="keep-awake", daemon=True)
        self._thread.start()
        ready.wait(5)
        return bool(granted and granted[0])

    def granted(self):
        """Still held?  systemd-inhibit starts and only then finds out it may not."""
        return self._stop is not None or (self._proc is not None and self._proc.poll() is None)

    def end(self):
        if self._stop is not None:
            self._stop.set()
            self._thread.join(5)
            self._stop = self._thread = None
        if self._proc is not None:
            proc, self._proc = self._proc, None
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:                           # noqa: BLE001
                try:
                    proc.kill()
                except Exception:                       # noqa: BLE001
                    pass


_lock = threading.Lock()
_holds = 0
_request = None
_granted = False


def held():
    """How many holds there are now."""
    return _holds


class KeepAwake:
    """``with KeepAwake("why"): ...`` or ``acquire()`` / ``release()``.  Each object holds once however often it is
    asked to."""

    def __init__(self, reason="Pinball Asset Decryptor is working"):
        self.reason = reason
        self._held = False

    def acquire(self):
        """True when the system agreed to stay awake."""
        global _holds, _request, _granted
        with _lock:
            if self._held:
                return _granted
            self._held = True
            _holds += 1
            if _holds == 1:
                _request = _Request()
                try:
                    _granted = _request.begin(self.reason)
                except Exception:                       # noqa: BLE001
                    _granted = False
            return _granted

    def release(self):
        global _holds, _request, _granted
        with _lock:
            if not self._held:
                return
            self._held = False
            _holds -= 1
            if _holds == 0:
                request, _request, _granted = _request, None, False
                try:
                    request.end()
                except Exception:                       # noqa: BLE001
                    pass

    def granted(self):
        """Is the computer being kept awake?  On Linux, ask a second after :meth:`acquire`."""
        with _lock:
            return bool(self._held and _granted and _request is not None and _request.granted())

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.release()
        return False                                    # never swallow exceptions
