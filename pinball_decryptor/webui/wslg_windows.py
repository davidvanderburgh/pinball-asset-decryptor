"""Is an emulator's window really on the Windows desktop?  (PAD-2646)

A game's window is a Linux one that WSLg carries over to Windows.  That last leg can be missing while everything on the
Linux side is well: the game runs, its window is open there, and the desktop stays empty.  No rig script can see that,
so the app looks at the desktop itself.  It looks for the WINDOW: an ``msrdc.exe`` process being there says little,
since one can be up and show nothing (measured on PAD-2646).

Starting the distro again gives it a new WSLg and with it a new way to the desktop.  :func:`busy` is what must say no
first: a restart ends everything that runs in there."""

import os
import re
import subprocess
import sys
import time
import uuid

from pinball_decryptor.webui import rig as _rig
from ..core import rigslot

#: how long a window may take to come up after its game is ready
WAIT_S = 8.0
#: in the environment of a start's processes, so that :func:`busy` knows them
RUN_MARK = "PAD_RUN_ID"

ANY = re.compile("")          # a Linux window, whatever it is called: a game that names its own

NOT_SHOWN = ("The game is running, but Windows is not showing its window. The link that brings Linux windows to the "
             "Windows desktop is not working right now.")
CONFIRM = ("Restart WSL so that Windows shows the game's window again?\n\nIt closes EVERYTHING running in WSL (other "
           "terminals too) and takes about 15 seconds. Your files and settings are untouched. Press Start afterwards.")


def new_mark():
    return uuid.uuid4().hex


def title_re(*names):
    """A window with one of *names*, with the distro WSLg writes behind it or without."""
    return re.compile(r"^(?:%s)(?: \(.*\))?$" % "|".join(map(re.escape, names)))


def desktop_windows():
    """``[(hwnd, title, exe, visible)]`` for every top-level window (Windows)."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    exe_of = {}

    def exe(pid):
        if pid not in exe_of:
            name = ""
            h = kernel32.OpenProcess(0x1000, False, pid)   # QUERY_LIMITED_INFORMATION
            if h:
                buf = ctypes.create_unicode_buffer(1024)
                size = wintypes.DWORD(1024)
                if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    name = os.path.basename(buf.value)
                kernel32.CloseHandle(h)
            exe_of[pid] = name
        return exe_of[pid]

    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _lparam):
        n = user32.GetWindowTextLengthW(hwnd)
        if n > 0:
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append((int(hwnd), buf.value, exe(pid.value),
                          bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(each, 0)
    return found


def _on_screen(hwnd):
    """Can this visible window be seen: minimized counts (it is on the taskbar), and so does another virtual desktop."""
    import ctypes
    from ctypes import wintypes
    user32, h = ctypes.WinDLL("user32"), wintypes.HWND(hwnd)
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.IsIconic.argtypes = [wintypes.HWND]
    cloaked = wintypes.DWORD(0)
    try:
        ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(h, 14, ctypes.byref(cloaked), 4)     # DWMWA_CLOAKED
    except OSError:
        pass
    if cloaked.value & ~2:                                  # 2: the shell did it, for another virtual desktop
        return False
    return bool(user32.IsIconic(h) or user32.MonitorFromWindow(h, 0))


def can_look():
    """Does a run put a window on this desktop, so that a missing one means something?  Not in a test or a capture, nor
    for a hidden run."""
    return (sys.platform == "win32" and os.environ.get("PAD_UI_NO_RIG", "") in ("", "0")  # parity: WSLg is Windows only
            and not rigslot.hidden())


def shown(title, windows=None, on_screen=None):
    """Is a Linux window whose title matches *title* on the desktop?  None: not a question here (not Windows), or
    Windows would not say."""
    if windows is None and sys.platform != "win32":  # parity: only WSLg puts a second desktop between game and screen
        return None
    try:
        for h, text, exe, visible in (desktop_windows() if windows is None else windows):
            if (visible and (exe or "").lower() == "msrdc.exe" and title.match(text or "")
                    and (on_screen or _on_screen)(h)):
                return True
        return False
    except Exception:                                      # noqa: BLE001
        return None


def wait_shown(title, secs=WAIT_S, stop=None):
    """:func:`shown`, given *secs* to become true.  *stop*: ends the wait early (a Cancel), with None."""
    end = time.monotonic() + secs
    while True:
        if stop is not None and stop():
            return None
        got = shown(title)
        if got is not False or time.monotonic() >= end:
            return got
        time.sleep(0.25)


# Run by python3 in the distro.  Looks four times over 1.5 s, since work done in many short commands leaves gaps, and
# prints the first thing found that is neither the system's own, nor this start's (its mark), nor an app's status poll.
_LOOK = r'''
import os, sys, time
mark = sys.argv[1].encode()
SYSTEM = ("init", "plan9", "agetty", "login", "(sd-pam)", "dbus-daemon", "rsyslogd", "cron")
def read(p, f):
    try:
        with open("/proc/%s/%s" % (p, f), "rb") as fh: return fh.read()
    except OSError: return b""
def look():
    ps = {}
    for p in filter(str.isdigit, os.listdir("/proc")):
        st = read(p, "stat").decode("utf-8", "replace")
        if st: ps[p] = (st[st.index("(") + 1:st.rindex(")")], st[st.rindex(")") + 2:].split()[1], read(p, "cmdline"))
    mine = str(os.getpid())
    def skip(p):
        seen = set()
        while p in ps and p not in seen:
            if p == mine or b"/status.sh" in ps[p][2]: return True
            seen.add(p); p = ps[p][1]
        return False
    for p, (name, _parent, cmd) in ps.items():
        if not cmd or name in SYSTEM or name.startswith(("systemd", "init(", "SessionLeader", "Relay(")): continue
        if cmd.split(b"\0")[0] == b"/init": continue
        if mark and mark in read(p, "environ").split(b"\0"): continue
        if not skip(p): return name
    with open("/proc/mounts") as fh:
        for line in fh:
            dev, where, kind, opts = line.split()[:4]
            if (dev.startswith("/dev/loop") or kind.startswith("fuse")) and "rw" in opts.split(","): return where
    return ""
for n in range(4):
    got = look()
    if got:
        print("busy " + got); break
    if n < 3: time.sleep(0.5)
else:
    print("free")
'''


def _ask(cmd, text, timeout):
    """What *cmd* prints, given *text*.  Never later than *timeout*: ``subprocess.run`` goes on waiting after it, for a
    pipe that something wsl.exe started may still hold."""
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                         creationflags=_rig.CREATE_FLAGS)
    try:
        return p.communicate(text, timeout=timeout)[0]
    except subprocess.TimeoutExpired:
        p.kill()
        raise


def busy(distro, mark="", board=None, ask=_ask):
    """What runs in *distro* besides the start marked *mark*: "" when nothing does.  Not being sure counts as busy."""
    for row in (rigslot.board() if board is None else board):
        there = [str((row.get("run") or {}).get("distro") or ""), str(row.get("distro") or "")]
        if (not row.get("mine") and row.get("state") in ("running", "active")
                and (distro in there or not any(there))):
            return "rig %s" % row.get("slot")
    try:
        text = ask(["wsl.exe", "-d", distro, "-u", "root", "-e", "python3", "-",
                    "%s=%s" % (RUN_MARK, mark) if mark else ""], _LOOK.encode(), 30).decode("utf-8", "replace").strip()
    except Exception:                                      # noqa: BLE001
        return "?"
    return "" if text == "free" else text[5:] or "?"


def restart_distro(distro, run=subprocess.run):
    """End *distro* and its WSLg: the next command starts both afresh.  Other distros go on."""
    try:
        return run(["wsl.exe", "--terminate", distro], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
                   creationflags=_rig.CREATE_FLAGS).returncode == 0
    except Exception:                                      # noqa: BLE001
        return False


def shutdown_wsl(log, prefix, why, done):
    """``wsl --shutdown``, said in the log: *why* before it, *done* after a good one.  True when it worked."""
    try:
        log(prefix + why)
        out = subprocess.run(["wsl.exe", "--shutdown"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120,
                             creationflags=_rig.CREATE_FLAGS)
        if out.returncode == 0:
            log(prefix + done)
            return True
        log("%swsl --shutdown returned %d. %s" % (prefix, out.returncode, _text(out.stdout)))
    except Exception as exc:                               # noqa: BLE001
        log("%scould not restart WSL: %s" % (prefix, exc))
    return False


def _text(raw):
    """wsl.exe's own words are UTF-16."""
    raw = raw or b""
    return raw.decode("utf-16-le" if b"\0" in raw else "utf-8", "replace").strip()
