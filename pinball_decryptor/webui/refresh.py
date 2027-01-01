"""The window's Refresh button, for when PAD stops answering (PAD-2819).

The page frees what it holds and asks :func:`check`, here, whether the app's own thread (the loop, which runs every click)
still answers.  It does: the page loads itself again, which is all that was needed.  It does not: the log gets what that
thread is in the middle of, so that a Report a problem carries it, and the page offers :func:`restart`.

Everything here runs on the server's threads and never waits on the loop without a limit: a stuck loop is the case it is for.
"""

import logging
import os
import sys
import threading
import time
import traceback

from ..core import session_log

log = logging.getLogger(__name__)

#: how long the loop gets to answer before the page is told it is stuck
ANSWER_S = 2.5
#: how long a restart lets the app close itself, and when the process is ended outright: with a loop that answers (closing
#: saves the project and takes the emulators down), and with one that does not
CLOSE_S, END_S = 60, 75
STUCK_CLOSE_S, STUCK_END_S = 3, 15
#: lines of the stuck thread's stack the log gets
STACK_LINES = 14

_PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def answers(ctx, seconds=ANSWER_S):
    """True when the loop runs a job within *seconds*."""
    try:
        ctx.loop.call(lambda: None, timeout=seconds)
        return True
    except Exception:                                   # noqa: BLE001 - late, or stopped
        return False


def check(ctx, first=True):
    """``{"loop": it answers, "running": a job is under way}``.  *first*: a press of Refresh, not the page asking again."""
    ok = answers(ctx)
    if first:
        session_log.append("Refresh: the window is loading again." if ok else
                           "Refresh: PAD has not answered for %g s." % ANSWER_S, "info" if ok else "warning")
        if not ok:
            for line in stuck_on(ctx):
                session_log.append(line, "warning")
    try:
        running = bool((ctx.store.snapshot().get("shell") or {}).get("running"))
    except Exception:                                   # noqa: BLE001
        running = False
    return {"ok": True, "loop": ok, "running": running}


def stuck_on(ctx):
    """What the loop is in the middle of, as log lines: the calls waiting for it, and where its thread stands.  File names
    only, no folders and no arguments: this goes out with a problem report."""
    out = []
    waiting = ctx.registry.waiting()
    if waiting:
        out.append("Refresh: waiting: " + ", ".join("%s (%d s)" % w for w in waiting[:12]))
    # not faulthandler, which can crash the process it looks at
    frame = sys._current_frames().get(ctx.loop.ident)
    if frame is not None:
        for f in traceback.extract_stack(frame)[-STACK_LINES:]:
            name = (os.path.relpath(f.filename, _PKG).replace("\\", "/") if f.filename.startswith(_PKG)
                    else os.path.basename(f.filename))
            out.append("  at %s:%s %s" % (name, f.lineno, f.name))
    return out


# ---------------------------------------------------------------- restart
def command():
    """What starts this copy of PAD again, or None for a source checkout (devreload.relaunch does that one)."""
    from ..core import elevated_flash, updater
    from . import winbrand
    if sys.platform == "win32":
        app_dir = winbrand.installed_dir()
        return winbrand.relaunch_argv(app_dir) if app_dir else None
    if not getattr(sys, "frozen", False):
        return None
    if sys.platform == "darwin":
        bundle = updater.macos_app_bundle()
        # -n: a new one, though this one may still be on its way out
        return ["open", "-n", bundle] if bundle else [sys.executable]
    return [elevated_flash._appimage_path() or sys.executable]


class Restart:
    """One restart of the app: closed, then started again once, whichever of host.main and the backstop gets there first."""

    def __init__(self, ctx, stuck, start=None, end=os._exit):
        self.ctx = ctx
        self.close_s = STUCK_CLOSE_S if stuck else CLOSE_S
        self.end_s = STUCK_END_S if stuck else END_S
        self.stuck = stuck
        self._start = start or start_again
        self._end = end
        self._lock = threading.Lock()
        self._started = False

    def go(self):
        threading.Thread(target=self._backstop, name="restart-end", daemon=True).start()
        threading.Thread(target=self._close, name="restart-close", daemon=True).start()

    def _close(self):
        if self.stuck:
            # closing saves the session on the loop, which will not get to it: this is the one chance, and best effort
            t = threading.Thread(target=self._save, name="restart-save", daemon=True)
            t.start()
            t.join(STUCK_CLOSE_S)
        self.ctx.host.quit()

    def _save(self):
        try:
            self.ctx.app._save_session_state()
        except Exception:                               # noqa: BLE001
            log.warning("the session was not saved before the restart", exc_info=True)

    def _backstop(self):
        time.sleep(self.end_s)
        log.warning("the app had not closed after %d s; ending it", self.end_s)
        self.start_once()
        self._end(0)

    def start_once(self):
        with self._lock:
            if self._started:
                return
            self._started = True
        try:
            self._start()
        except Exception:                               # noqa: BLE001
            log.exception("PAD could not be started again")


def start_again():
    from . import devreload
    from ..core import desktop
    argv = command()
    if argv is None:
        devreload.relaunch()
        return
    ok, err = desktop.run_detached(argv)
    if not ok:
        log.error("PAD could not be started again: %s", err)


_one = threading.Lock()


def restart(ctx):
    """Close PAD and start it again, whether or not the loop answers.  True when it is under way."""
    if ctx.host is None or ctx.app is None:
        return False
    with _one:
        if ctx.restart is not None:
            return True
        stuck = not answers(ctx, 1.0)
        session_log.append("Refresh: restarting PAD%s." % (", which does not answer" if stuck else ""), "warning")
        session_log.flush(1.0)
        ctx.restart = Restart(ctx, stuck)
    ctx.restart.go()
    return True
