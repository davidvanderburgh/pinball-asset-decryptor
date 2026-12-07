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
* **broken** - wsl.exe answered with some other error: the Linux itself does
  not start.  Restart WSL first; if it still does not start, reinstall it.

The cure lives behind Install Missing, the button above the tabs on every
manufacturer, so every message that names it names a button that is there.
"""

import os
import re
import subprocess
import sys
import tempfile
import time

#: what Windows says when the VM never answered the distro start
STUCK_MARKS = ("HCS_E_CONNECTION_TIMEOUT",)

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
    for mark in STUCK_MARKS:
        if mark in text:
            return mark
    m = _TIMED_OUT.search(text)
    if m:
        return "no answer in %s s" % m.group(1)
    return ""


def is_stuck(err) -> bool:
    return bool(stuck_reason(err))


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
    name = distro or "WSL's Linux"
    ours = " (the Linux this app installed)" if distro else ""
    return ("WSL itself is stuck, so %s%s could not start (%s). %s does not "
            "need reinstalling. %s to restart WSL."
            % (name, ours, stuck_reason(err) or "no answer", name,
               INSTALL_MISSING))


def broken_text(distro, err="") -> str:
    """The sentence for the app's own Linux that answered with an error."""
    why = first_line(err)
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


def _restart_service_elevated(run):
    """Restart WSL's service as administrator (Windows asks first, unless
    the account elevates without asking)."""
    inner = "Restart-Service -Name WSLService -Force"
    cmd = ("$p = Start-Process powershell -Verb RunAs -WindowStyle Hidden "
           "-Wait -PassThru -ArgumentList '-NoProfile -Command %s'; "
           "exit $p.ExitCode" % inner)
    return run(["powershell", "-NoProfile", "-Command", cmd], 90)


def restart_wsl(say=lambda text: None):
    """Shut WSL down however it will go (startup_watch's ladder: shutdown,
    forced shutdown, ending its service), then, if none of those worked,
    restart its service as administrator.  True once one of them worked.
    WSL starts again by itself on the next command."""
    from . import startup_watch
    if startup_watch.restart_wsl(say=say, who="Install Missing"):
        return True
    say("Install Missing: restarting WSL's service as administrator.")
    try:
        out = _restart_service_elevated(startup_watch._run)
    except (OSError, subprocess.SubprocessError) as e:
        say("Install Missing: that did not run (%s)." % e)
        return False
    if out.returncode == 0:
        say("Install Missing: WSL's service restarted.")
        return True
    say("Install Missing: WSL's service did not restart. Restarting Windows "
        "clears it (use Restart, not Shut down).")
    return False
