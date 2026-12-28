"""A stuck WSL told apart from a broken Linux, and the cure for each (PAD-1966).

David's Extract said WSL2 was missing and sent him to a "Fix setup" button the
JJP Emulate tab does not have.  PAD-Runtime was fine: three orphaned ``sync``
processes had wedged WSL's VM, so every new distro start failed with
``Wsl/Service/CreateInstance/HCS_E_CONNECTION_TIMEOUT`` while the distro that
was already up still answered.  Restarting WSL cures that; reinstalling the
runtime (what the message offered) would not have, and costs a big download.

So a failed start is read here first:

* **stuck** - WSL itself does not start a Linux in time: Windows says
  HCS_E_CONNECTION_TIMEOUT, or wsl.exe gives no answer at all.  The cure is a
  WSL restart.
  Or Windows found no room in memory for WSL (ERROR_NO_SYSTEM_RESOURCES,
  PAD-2594): the restart then also gives WSL fewer processor cores, since the
  same start asks for the same memory again (core/wslconfig.py).
* **broken** - wsl.exe answered with some other error: the Linux itself does
  not start.  Restart WSL first; if it still does not start, reinstall it.

The cure lives behind Install Missing, the button above the tabs on every
manufacturer, so every message that names it names a button that is there.

A run that hits a dead WSL does not have to end there (PAD-2594): the
executors call :func:`rescue`, which asks the user, restarts WSL and lets the
same run carry on.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from . import wslconfig

#: what Windows says when the VM never answered the distro start
STUCK_MARKS = ("HCS_E_CONNECTION_TIMEOUT",)

#: ...and when it found no memory in one piece for the VM
NO_ROOM_MARKS = ("ERROR_NO_SYSTEM_RESOURCES", "0x800705aa")

#: what the app's own executors say when wsl.exe gave no answer in time
_TIMED_OUT = re.compile(r"\btimed out after (\d+)", re.I)

#: how long a start check waits for ``echo ok``: a cold VM boots in seconds
START_TIMEOUT = 30

#: ...and after a restart, when the VM boots from cold
AFTER_RESTART_TIMEOUT = 60

#: where every message sends the user
INSTALL_MISSING = "Click 'Install Missing' above the tabs"

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

#: a file, set when a message sent the user to Install Missing over a Linux
#: that did not start.  The prerequisite list can be all green (its passes
#: are remembered) while an Extract just failed, and Install Missing must
#: still check WSL then - even from another process, or after an app restart.
_MARK = os.path.join(tempfile.gettempdir(), "pad-wsl-start-failed")

#: ...for this long: an old failure says nothing about WSL now
_MARK_AGE = 6 * 3600


def remember_failure(failed=True):
    try:
        if failed:
            with open(_MARK, "w", encoding="utf-8") as f:
                f.write("1")
        elif os.path.exists(_MARK):
            os.remove(_MARK)
    except OSError:
        pass


def failed_recently() -> bool:
    try:
        return time.time() - os.path.getmtime(_MARK) < _MARK_AGE
    except OSError:
        return False


def _clean(err) -> str:
    """wsl.exe's own messages are UTF-16 unless WSL_UTF8 is set, which a
    UTF-8 read turns into letters with NULs between them."""
    return str(err or "").replace("\x00", "")


def stuck_reason(err) -> str:
    """Why *err* reads as a stuck WSL ("" when it does not): the Windows
    code, or how long wsl.exe gave no answer for."""
    text = _clean(err)
    for mark in STUCK_MARKS + NO_ROOM_MARKS:
        if mark.lower() in text.lower():
            return mark
    m = _TIMED_OUT.search(text)
    if m:
        return "no answer in %s s" % m.group(1)
    return ""


def is_stuck(err) -> bool:
    return bool(stuck_reason(err))


def no_room(err) -> bool:
    """Windows found no memory in one piece for WSL's VM."""
    return stuck_reason(err) in NO_ROOM_MARKS


def short_reason(err) -> str:
    """Why a Linux did not start, for the brackets after "did not start"."""
    if no_room(err):
        return ("Windows found no room in memory for WSL: %s"
                % stuck_reason(err))
    if is_stuck(err):
        return "WSL is stuck: %s" % stuck_reason(err)
    return first_line(err)


def first_line(err) -> str:
    """The line of *err* worth quoting: the Windows code when there is one,
    else its first non-empty line."""
    text = _clean(err)
    for line in text.splitlines():
        if "Error code:" in line:
            return line.split("Error code:", 1)[1].strip()
    for line in text.splitlines():
        if line.strip():
            return line.strip()
    return ""


def stuck_text(distro=None, err="") -> str:
    """The sentence for a Linux that did not start because WSL is stuck."""
    if no_room(err):
        why = stuck_reason(err)
        if _fewer_failed or not wslconfig.can_lower():
            return ("Windows could not find enough memory in one piece to "
                    "start WSL (%s). Nothing needs reinstalling. Restart "
                    "Windows (Restart, not Shut down)." % why)
        return ("Windows could not find enough memory in one piece to start "
                "WSL (%s). Nothing needs reinstalling. %s to start WSL with "
                "fewer processor cores, which needs less. If that does not "
                "help, restart Windows (Restart, not Shut down)."
                % (why, INSTALL_MISSING))
    name = distro or "WSL's Linux"
    ours = " (the Linux this app installed)" if distro else ""
    return ("WSL itself is stuck, so %s%s could not start (%s). %s does not "
            "need reinstalling. %s to restart WSL."
            % (name, ours, stuck_reason(err) or "no answer", name,
               INSTALL_MISSING))


def broken_text(distro, err="") -> str:
    """The sentence for a Linux that answered with an error: the app's own
    (*distro*), or this PC's default one (None), which the app never offers
    to reinstall."""
    why = first_line(err)
    if not distro:
        return ("this PC's own Linux in WSL did not start%s. %s to restart "
                "WSL. If that does not help, restart Windows (Restart, not "
                "Shut down)."
                % (" (%s)" % why if why else "", INSTALL_MISSING))
    return ("%s, the Linux this app installed, did not start%s. %s: it "
            "restarts WSL, and offers to reinstall %s if that does not help."
            % (distro, " (%s)" % why if why else "", INSTALL_MISSING, distro))


def _run_start(distro, timeout):
    """``echo ok`` in *distro* (the default distro when None), as root."""
    argv = ["wsl.exe"] + (["-d", distro] if distro else []) + [
        "-u", "root", "--", "echo", "ok"]
    return subprocess.run(
        argv, stdin=subprocess.DEVNULL, capture_output=True,
        encoding="utf-8", errors="replace", timeout=timeout,
        env=dict(os.environ, WSL_UTF8="1"), creationflags=_NO_WINDOW)


def probe(distro=None, timeout=START_TIMEOUT):
    """``(state, detail)``: ``ok``, ``stuck`` or ``broken``.  Starts the
    distro when it is down, so it is for a worker thread, and only when a
    WSL row is already red."""
    try:
        out = _run_start(distro, timeout)
    except subprocess.TimeoutExpired:
        return "stuck", "Timed out after %d s" % timeout
    except OSError as e:
        return "broken", str(e)
    if out.returncode == 0:
        return "ok", ""
    err = _clean((out.stderr or "") + (out.stdout or "")).strip()
    return ("stuck" if is_stuck(err) else "broken"), err


#: Windows' own words for "there is no Linux to start"
_NO_LINUX_MARKS = ("WSL_E_DEFAULT_DISTRO_NOT_FOUND", "WSL_E_DISTRO_NOT_FOUND")


def restart_can_help(err="") -> bool:
    """False when no restart can cure it: no wsl.exe, no Linux registered,
    or the Windows features under WSL switched off."""
    from . import prereqs, wsl_up
    text = _clean(err)
    if any(mark in text for mark in _NO_LINUX_MARKS):
        return False
    if shutil.which("wsl.exe") is None or wsl_up.registered_distros() == {}:
        return False
    return not prereqs.vm_platform_reason()


#: the app's side of :func:`rescue`: ``ask(kind, distro, detail) -> bool``,
#: ``active() -> bool`` (a run is on) and ``say(line)`` (its log)
_asker = None
_rescue_lock = threading.Lock()
_given_up = False

#: why the run on now goes on without WSL ("" = it does not)
failed_in_run = ""

#: fewer processor cores did not get WSL started: only Windows can now
_fewer_failed = False

#: how many times WSL was restarted from here.  What an executor remembers
#: about the inside of the Linux (mounted network shares) is gone after one.
restarts = 0


def set_asker(ask, active=lambda: True, say=lambda line: None):
    global _asker
    _asker = (ask, active, say) if ask is not None else None


def new_run():
    """A run starts: a No in the last one does not count for it."""
    global _given_up, failed_in_run
    _given_up, failed_in_run = False, ""


def restart_and_check(distro, say=lambda text: None, who="Install Missing",
                      why=""):
    """Restart WSL and start *distro* again: ``(state, detail, restarted)``,
    the first two as :func:`probe` gives them.  *why*: what the start failed
    with.  When Windows had no room for WSL, the user's Yes was to fewer
    processor cores too, and WSL gets those."""
    if no_room(why):
        done = _restart_with_fewer(distro, say, who)
        if done is not None:
            return done
    return _restart_once(distro, say, who)


def _restart_with_fewer(distro, say, who):
    """Restart WSL with fewer and fewer cores until Windows has room for it.
    The count that worked stays, or the next start fails again; when none
    does, .wslconfig is put back as it was.  None when there is nothing to
    lower, or the file cannot be changed."""
    global _fewer_failed
    where, done = wslconfig.path(), None
    try:
        before = wslconfig.read()
        for count in wslconfig.fewer(before):
            wslconfig.write(wslconfig.with_processors(before, count))
            say("%s: processor cores for WSL set to %d in %s."
                % (who, count, where))
            done = _restart_once(distro, say, who)
            if not no_room(done[1]):
                _fewer_failed = False
                return done
            if not done[2]:
                break                   # WSL did not restart: no use in more
        if done is not None:
            _fewer_failed = True
            wslconfig.write(before)
            say("%s: fewer cores did not help, so %s is back as it was."
                % (who, where))
    except (OSError, ValueError) as e:
        say("%s: %s could not be changed (%s)." % (who, where, e))
    return done


def _restart_once(distro, say, who):
    global _fewer_failed
    from . import prereqs, runtime
    restarted = restart_wsl(say=say, who=who)
    runtime.invalidate()
    prereqs._wsl_silent = None
    prereqs._wsl_boot_wait_failed = False
    state, detail = probe(distro, timeout=AFTER_RESTART_TIMEOUT)
    if state == "ok":
        remember_failure(False)
        _fewer_failed = False
    return state, detail, restarted


def _give_up(detail):
    """This run goes on without WSL: not asked again, and its end says why
    (many card steps only say which tool failed)."""
    global _given_up, failed_in_run
    from .executor import wsl_unavailable_text
    _given_up = True
    failed_in_run = wsl_unavailable_text(detail)


def rescue(err="") -> bool:
    """A run's Linux did not start: try to get it going again, asking the
    user before WSL is restarted (that stops everything in it).  True when
    it starts now, so the run can carry on (PAD-2594).

    Asked once a run.  Without an app, outside a run, or on the UI thread
    (which would wait for its own answer) nothing is tried."""
    from . import runtime
    if _asker is None or runtime.ui_thread_check():
        return False
    ask, active, say = _asker
    if not active() or not restart_can_help(err):
        return False
    with _rescue_lock:
        if _given_up:
            return False
        distro = runtime.wsl_distro()
        # a slow cold boot, or a fault that passed: nothing to ask
        kind, detail = probe(distro)
        if kind == "ok":
            return True
        if not restart_can_help(detail):
            return False
        while True:
            first = detail
            why = (stuck_reason(detail) if kind == "stuck" else "") \
                or first_line(detail)
            if not ask(kind, distro, why):
                _give_up(detail)
                return False
            say("Restarting WSL...")
            kind, detail, _done = restart_and_check(
                distro, say=say, who="WSL", why=detail)
            if kind == "ok":
                say("WSL restarted. Carrying on.")
                return True
            # that Yes was to a restart, not to fewer cores: ask for those
            if not (no_room(detail) and not no_room(first)
                    and wslconfig.can_lower()):
                break
        _give_up(detail)
        say("WSL still does not start (%s). Restart Windows (Restart, not "
            "Shut down), then try again." % (first_line(detail) or "no answer"))
        return False


#: Windows' codes for a Linux that never got as far as running the command
_NEVER_STARTED = re.compile(r"\bWsl/(?:Service/)?Create(?:Instance|Vm)\b")


def rescue_start(err="") -> bool:
    """:func:`rescue`, for any command's failure: True only when *err* says
    the Linux never started (so the command did not run) and it does now.
    Another failure, a timeout too, may have done half its work and is never
    run twice."""
    return bool(_NEVER_STARTED.search(_clean(err))) and rescue(err)


def _restart_service_elevated(run):
    """Restart WSL's service as administrator (Windows asks first, unless
    the account elevates without asking)."""
    inner = "Restart-Service -Name WSLService -Force"
    cmd = ("$p = Start-Process powershell -Verb RunAs -WindowStyle Hidden "
           "-Wait -PassThru -ArgumentList '-NoProfile -Command %s'; "
           "exit $p.ExitCode" % inner)
    return run(["powershell", "-NoProfile", "-Command", cmd], 90)


def restart_wsl(say=lambda text: None, who="Install Missing"):
    """Shut WSL down however it will go (startup_watch's ladder: shutdown,
    forced shutdown, ending its service), then, if none of those worked,
    restart its service as administrator.  True once one of them worked.
    WSL starts again by itself on the next command.  *who* starts each log
    line."""
    global restarts
    from . import startup_watch
    restarts += 1
    if startup_watch.restart_wsl(say=say, who=who):
        return True
    say("%s: restarting WSL's service as administrator." % who)
    try:
        out = _restart_service_elevated(startup_watch._run)
    except (OSError, subprocess.SubprocessError) as e:
        say("%s: that did not run (%s)." % (who, e))
        return False
    if out.returncode == 0:
        say("%s: WSL's service restarted." % who)
        return True
    say("%s: WSL's service did not restart. Restarting Windows "
        "clears it (use Restart, not Shut down)." % who)
    return False
