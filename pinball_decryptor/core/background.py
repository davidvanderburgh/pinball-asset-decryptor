"""Work the app does while the user does something else (PAD-2278): every
program it starts runs below normal priority, and all of it can be stopped at
once from another thread.

The converters (ffmpeg through :mod:`.audio`, :mod:`.video`, :mod:`.audio_eq`,
:mod:`.audio_balance`) start their programs with plain ``subprocess`` calls,
most of them blocking, and the source of three of them is part of every staged
sound's recipe: editing one would convert every project again after an update.
So this works from outside them: ``subprocess.Popen`` is wrapped once, and the
wrapper does something only for a launch made by a thread inside a
:class:`Scope`.
"""

import functools
import os
import subprocess
import sys
import threading

_local = threading.local()
_install_lock = threading.Lock()


class Scope:
    """``with scope:`` marks the calling thread's work as background work.

    :meth:`cancel` (any thread) kills what the scope has running and refuses
    every later launch, so a converter in the middle of its steps gives up
    within moments.  :attr:`failed` is true once a program in it was killed
    or ended with an error: a converter may carry on past that with a lesser
    result, which is no result to keep for later."""

    def __init__(self):
        self._lock = threading.Lock()
        self._procs = []
        self._cancelled = False
        self._prev = None

    def __enter__(self):
        _install()
        self._prev = getattr(_local, "scope", None)
        _local.scope = self
        return self

    def __exit__(self, *_exc):
        _local.scope = self._prev
        return False

    @property
    def cancelled(self):
        return self._cancelled

    @property
    def failed(self):
        with self._lock:
            return self._cancelled or any(
                p.returncode and not _only_reads(p.args)
                for p in self._procs)

    def cancel(self):
        with self._lock:
            self._cancelled = True
            procs = list(self._procs)
        for p in procs:
            _kill(p)

    def _add(self, proc):
        with self._lock:
            self._procs.append(proc)
            late = self._cancelled
        if late:                        # cancelled while it was starting
            _kill(proc)


def _only_reads(args):
    """``ffmpeg -i <file>`` with no output: how a file's length is read where
    there is no ffprobe (the Mac and Linux apps).  It always ends with an
    error, "At least one output file must be specified"."""
    return isinstance(args, (list, tuple)) and list(args[-2:-1]) == ["-i"]


def _kill(proc):
    # Not poll(): the converter's own thread is waiting on it, and reaping it
    # here could take its exit code away from that wait.
    if proc.returncode is None:
        try:
            proc.kill()
        except OSError:
            pass


def _install():
    with _install_lock:
        inner = subprocess.Popen.__init__
        if getattr(inner, "_pad_background", False):
            return

        @functools.wraps(inner)             # desktop.guard_child_env reads the signature
        def __init__(self, *a, **kw):
            scope = getattr(_local, "scope", None)
            if scope is None:
                return inner(self, *a, **kw)
            if scope.cancelled:
                raise OSError("stopped")
            if sys.platform == "win32":
                kw["creationflags"] = ((kw.get("creationflags") or 0)
                                       | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
            inner(self, *a, **kw)
            if sys.platform != "win32":
                try:
                    os.setpriority(os.PRIO_PROCESS, self.pid, 10)
                except (OSError, AttributeError):
                    pass
            scope._add(self)

        __init__._pad_background = True
        # desktop.guard_child_env's own mark, kept for its "already on?" check
        orig = getattr(inner, "_pad_orig", None)
        if orig is not None:
            __init__._pad_orig = orig
        subprocess.Popen.__init__ = __init__
