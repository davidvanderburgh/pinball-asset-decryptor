"""Start the Windows prerequisite installer elevated, and notice when it
never actually starts.

Install Missing used to run a plain PowerShell whose only job was to run
``Start-Process powershell -Verb RunAs`` - two PowerShell start-ups before
the installer printed a line, and nothing the app could see afterwards.  On
hotel Wi-Fi a user got an elevated window that stayed blank for many minutes
and the app said nothing (PAD-327): PowerShell stalled before running line 1
of the script, which shows its menu before it touches the network.

So the elevated PowerShell is started straight from here (one start-up, not
two), the script is handed a marker path it writes as its very first act,
and :func:`watch_started` reports a window that is still running but has not
started the script after a grace period.  A window the user closes, or a
script that started, is never reported.
"""

import os
import tempfile
import time

#: Seconds an elevated PowerShell may take to start the script before the
#: app says so.  A cold PowerShell 5.1 on a slow PC takes 5-15 s; the clock
#: only starts once UAC was answered (ShellExecuteEx returns after that).
STARTED_GRACE_S = 45


def installer_args(script, marker, wsl_only=False):
    """The powershell.exe arguments that run ``script`` and hand it the
    started-marker path (empty = the script writes none).  ``wsl_only``
    runs its -WslOnly mode: WSL2 switched on, no distro, no menu."""
    args = ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
    if marker:
        args += ["-StartedMarker", marker]
    if wsl_only:
        args += ["-WslOnly"]
    return args


# ---------------------------------------------------------------------------
# WHICH INSTALL, on Windows (PAD-1103)
# ---------------------------------------------------------------------------
# Install Missing used to have one answer: the full prerequisite installer, a
# console that asks which manufacturers, installs WSL2 AND an Ubuntu of one
# exact release, then apt-installs the tools into it.  Every step of that is a
# place a newcomer gets stuck - a Pinside helper set PAD up on several PCs and
# installed WSL2 and Ubuntu-24.04 by hand from a command line on every one -
# and none of it is needed any more where the app can bring its own Linux
# (core/runtime.py), which is built with every one of those tools in it.
#
# So the button now does the ONE step this PC is missing:
#
#   ROUTE_WSL      WSL itself is off.  Switch it on and nothing else (the
#                  script's -WslOnly), then one restart.  Also when WSL is
#                  there and something Windows runs it on is off: the Virtual
#                  Machine Platform or the hypervisor.
#   ROUTE_RUNTIME  WSL is on and the app's own Linux is not here (or is out of
#                  date).  Install it, in the app, with a progress bar.
#   ROUTE_SCRIPT   Everything else, exactly as before: only Windows-side tools
#                  missing, the app's Linux already installed, WSL not
#                  answering, a restart still due, or a build with no image.
#   ROUTE_RESTART  WSL is set up but the Linux the app uses did not start:
#                  WSL itself is stuck (HCS_E_CONNECTION_TIMEOUT, no answer),
#                  or the app's own Linux will not start.  Restart WSL, and
#                  only if the app's Linux still will not start, offer to
#                  reinstall it (PAD-1966).  Chosen before pick_route, from a
#                  start check (core.wsl_rescue.probe).

ROUTE_WSL = "wsl"
ROUTE_RUNTIME = "runtime"
ROUTE_SCRIPT = "script"
ROUTE_RESTART = "restart"


def pick_route(wsl_rows_missing, wsl_ok, runtime_state, restart_pending=False,
               vm_off=False, hypervisor_off=False):
    """Which install Install Missing starts on Windows.

    *wsl_rows_missing*: did any missing prerequisite probe inside WSL.
    *wsl_ok*: ``wsl --status`` - True on, False off, None did not answer.
    *runtime_state*: :func:`core.runtime.status`'s state.
    *restart_pending*: WSL was installed in this boot and waits on a restart.
    *vm_off*: Windows' Virtual Machine Platform is off (no vmcompute
    service).  ``wsl --status`` still answers 0 then, so WSL read as on and
    PAD-1564 was handed a 414 MB runtime that could not import: switching
    the feature on is the step, the same -WslOnly one.
    *hypervisor_off*: Windows runs without its hypervisor (PAD-2316).  The
    same step again, and whatever Linux is installed: none of them starts.

    Only ``absent`` and ``stale`` runtimes are installable: ``ready`` has its
    tools already (a red row there is the app's fault, said elsewhere),
    ``foreign`` is somebody else's distro, ``unknown`` is a WSL that did not
    answer, and the rest mean this build has no image to install.
    """
    if wsl_rows_missing and hypervisor_off and not restart_pending:
        return ROUTE_WSL
    if not wsl_rows_missing or runtime_state not in ("absent", "stale"):
        return ROUTE_SCRIPT
    if vm_off:
        wsl_ok = False
    if wsl_ok is True:
        return ROUTE_RUNTIME
    if wsl_ok is False and not restart_pending:
        return ROUTE_WSL
    return ROUTE_SCRIPT


def _need_it(rows):
    """", and debugfs and pigz run on it"; nothing when the one missing row
    is WSL2 itself, as on Stern."""
    if [r.upper() for r in rows] == ["WSL2"]:
        return ""
    return ", and %s %s on it" % (_names(rows),
                                  "runs" if len(rows) == 1 else "run")


def wsl_setup_text(rows, vm_off=False, hypervisor_off=False, tried=False,
                   has_linux=False):
    """The question before ROUTE_WSL; *rows* names what is waiting on it.
    *vm_off*: WSL is installed but the Virtual Machine Platform is off
    (PAD-1564), so "not set up" would read as wrong to someone who can see
    WSL in his Start menu.
    *hypervisor_off*: Windows' hypervisor is off (PAD-2316); *tried*: this
    step already switched it on and Windows has restarted since.
    *has_linux*: the app's own Linux is installed and only cannot start."""
    if hypervisor_off and tried:
        return ("Windows' hypervisor, which WSL2 runs on, still did not "
                "start after the restart%s.\n\n"
                "Check why now? Windows asks for administrator permission, "
                "and a window shows the reason Windows recorded and what to "
                "check." % _need_it(rows))
    if hypervisor_off:
        what = ("WSL2 is installed on this PC, but Windows' hypervisor, "
                "which WSL2 runs on, is switched off")
        step = ("Switch it on now? Windows asks for administrator "
                "permission and then needs one restart. Virtualization is "
                "already on in the BIOS. Older versions of other virtual "
                "machine apps can run slower with it on.")
    elif vm_off:
        what = ("WSL is installed on this PC, but Windows' Virtual Machine "
                "Platform feature, which WSL2 runs on, is switched off")
        step = ("Switch it on now? Windows asks for administrator "
                "permission, switches the feature on in a window of its own "
                "(a few minutes) and then needs one restart.")
    else:
        what = "WSL2 is not set up on this PC"
        step = ("Set it up now? Windows asks for administrator permission, "
                "installs WSL2 in a window of its own (a few minutes) and "
                "then usually needs one restart.")
    after = ("After the restart, the app's own Linux starts again. Nothing "
             "has to be installed again." if has_linux else
             "After the restart, click Install Missing again: it installs "
             "the app's own Linux, with every tool already in it. You do not "
             "need to install Ubuntu or anything else yourself.")
    return "%s%s.\n\n%s\n\n%s" % (what, _need_it(rows), step, after)


def runtime_text(rows, size_mb, stale=False):
    """The question before ROUTE_RUNTIME (Yes / No / Cancel)."""
    what = ("The app's own Linux on this PC is from an older version, so "
            if stale else
            "WSL2 is set up, but ")
    return ("%s%s %s missing.\n\n"
            "Install the app's own Linux now? It is a one-time download of "
            "about %d MB, built with every tool the app uses, so nothing has "
            "to be installed into Ubuntu or any other distro. Your own WSL "
            "distros are not changed.\n\n"
            "Yes: install it (recommended).\n"
            "No: install the missing tools into this PC's own WSL distro "
            "with the full prerequisite installer instead."
            % (what, _names(rows), "is" if len(rows) == 1 else "are",
               size_mb))


def run_restart_text(stuck, distro=None, why="", extract=False):
    """The question in the middle of a run whose Linux did not start
    (PAD-2594): :func:`restart_text`'s, and what each answer does to it."""
    question = restart_text([], stuck, distro, why, offer_reinstall=False)
    if extract:
        return ("This Extract needs WSL, the Linux part of Windows.\n\n%s\n\n"
                "Yes: WSL restarts and this Extract carries on. It takes "
                "about a minute.\n"
                "No: the Extract cannot finish." % question)
    return ("This Write needs WSL, the Linux part of Windows.\n\n%s\n\n"
            "Yes: WSL restarts and this Write carries on. It takes about a "
            "minute.\n"
            "No: the Write goes on without WSL. It may stop, or leave some "
            "of your files off the card." % question)


def restart_text(rows, stuck, distro=None, why="", offer_reinstall=True):
    """The question before ROUTE_RESTART.  *stuck*: WSL itself did not
    start the Linux in time; else that Linux answered with an error.  When
    *why* says Windows had no memory for WSL, Yes also means fewer cores.
    *distro*: the Linux the app uses (None = this PC's default)."""
    name = distro or "WSL's Linux"
    # rows: the red rows in the list; none when only an Extract failed
    waits = ("%s %s missing only because it did not start." % (
        _names(rows), "shows as" if len(rows) == 1 else "show as")
        if rows else "")
    from . import wsl_rescue, wslconfig
    if wsl_rescue.no_room(why):
        what = ("Windows could not find enough memory in one piece to start "
                "WSL (%s). %sNothing needs reinstalling."
                % (why, waits + " " if waits else ""))
        after = ""
        cores = wslconfig.first_step()
        if cores:
            return ("%s\n\nRestart WSL with fewer processor cores now? It "
                    "needs less memory then. The app sets it to %d, or fewer "
                    "if that is not enough, in WSL's settings file (%s). This "
                    "applies to everything you run in WSL.\n\n"
                    "Everything running in WSL stops, including the emulators "
                    "and any Linux windows of your own. Nothing is deleted. "
                    "Windows may ask for administrator permission."
                    % (what, cores, wslconfig.path()))
    elif stuck:
        what = ("WSL is stuck: %s did not start (%s). %s" % (
            name, why or "no answer", waits + " " if waits else "")
            + "%s does not need reinstalling." % name)
        after = ""
    else:
        said = " (%s)" % why if why else ""
        if distro:
            what = "%s, the Linux this app installed, did not start%s." % (
                name, said)
        else:
            what = "This PC's own Linux in WSL did not start%s." % said
        what += " " + waits if waits else ""
        # only the app's own Linux is the app's to reinstall
        after = (" If %s still does not start after that, the app offers to "
                 "reinstall it." % name) if distro and offer_reinstall else ""
    return ("%s\n\nRestart WSL now? Everything running in WSL stops, "
            "including the emulators and any Linux windows of your own. "
            "Nothing is deleted. Windows may ask for administrator "
            "permission.%s" % (what, after))


def _names(rows):
    rows = [str(r) for r in rows] or ["the Linux-side tools"]
    if len(rows) <= 3:
        return ", ".join(rows)
    return "%s and %d more" % (", ".join(rows[:3]), len(rows) - 3)


def new_marker_path():
    """A fresh, not-yet-existing marker path in the user's temp folder."""
    fd, path = tempfile.mkstemp(prefix="pad_prereqs_started_", suffix=".txt")
    os.close(fd)
    os.remove(path)
    return path


class ElevatedConsole:
    """A visible elevated ``powershell.exe`` started with ShellExecuteEx
    ``runas``, keeping the process handle so :meth:`running` can tell a
    window the user closed from one that is still sitting there.

    ``declined`` is True when the UAC prompt was answered No; ``error``
    holds the WinError of any other failure (0 = started)."""

    def __init__(self, args, cwd=None, verb="runas"):
        import ctypes
        from ctypes import wintypes
        from .elevated_flash import _winq

        class SHELLEXECUTEINFOW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("fMask", wintypes.ULONG),
                ("hwnd", wintypes.HWND),
                ("lpVerb", wintypes.LPCWSTR),
                ("lpFile", wintypes.LPCWSTR),
                ("lpParameters", wintypes.LPCWSTR),
                ("lpDirectory", wintypes.LPCWSTR),
                ("nShow", ctypes.c_int),
                ("hInstApp", wintypes.HINSTANCE),
                ("lpIDList", wintypes.LPVOID),
                ("lpClass", wintypes.LPCWSTR),
                ("hkeyClass", wintypes.HKEY),
                ("dwHotKey", wintypes.DWORD),
                ("hIconOrMonitor", wintypes.HANDLE),
                ("hProcess", wintypes.HANDLE),
            ]

        _SEE_MASK_NOCLOSEPROCESS = 0x00000040
        _SW_SHOWNORMAL = 1
        _ERROR_CANCELLED = 1223

        self._ctypes = ctypes
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        info = SHELLEXECUTEINFOW()
        info.cbSize = ctypes.sizeof(info)
        info.fMask = _SEE_MASK_NOCLOSEPROCESS
        info.lpVerb = verb
        info.lpFile = "powershell.exe"
        info.lpParameters = " ".join(_winq(a) for a in args)
        info.lpDirectory = cwd
        info.nShow = _SW_SHOWNORMAL
        shell32 = ctypes.WinDLL("shell32", use_last_error=True)
        shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
        shell32.ShellExecuteExW.restype = wintypes.BOOL
        if shell32.ShellExecuteExW(ctypes.byref(info)):
            self._handle = info.hProcess
            self.error = 0
        else:
            self._handle = None
            self.error = ctypes.get_last_error() or -1
        self.declined = self.error == _ERROR_CANCELLED

    def running(self):
        if not self._handle:
            return False
        code = self._ctypes.c_ulong(0)
        self._kernel32.GetExitCodeProcess(self._handle,
                                          self._ctypes.byref(code))
        return code.value == 259    # STILL_ACTIVE

    def close(self):
        if self._handle:
            try:
                self._kernel32.CloseHandle(self._handle)
            except Exception:
                pass
            self._handle = None


def watch_started(marker, running, grace_s=STARTED_GRACE_S, poll_s=1.0,
                  clock=time.monotonic, sleep=time.sleep):
    """Wait up to ``grace_s`` for the installer to write ``marker``.

    Returns True when the window is still open after the grace period and
    the script never started - the one case worth telling the user about.
    False when the marker appeared or the window went away (closed, or the
    script ran and exited)."""
    deadline = clock() + grace_s
    while True:
        if os.path.exists(marker):
            return False
        if not running():
            return False
        if clock() >= deadline:
            return True
        sleep(poll_s)


def remove_marker(marker):
    try:
        os.remove(marker)
    except OSError:
        pass


NOT_STARTED_TEXT = (
    "The prerequisite installer has not started yet.\n\n"
    "If its PowerShell window is still blank, PowerShell itself is stuck "
    "before the installer's first line. That happens on some hotel and "
    "public Wi-Fi networks. Close the window and try again on another "
    "connection.\n\n"
    "If the window shows the installer's menu, ignore this.")
