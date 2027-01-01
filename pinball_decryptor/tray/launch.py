"""Starting PAD in the tray from PAD, and PAD from the tray (PAD-2776)."""

import os
import subprocess
import sys

from . import FLAG

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def program(quiet=False):
    """What starts PAD, as a list: its flags go behind. *quiet*: for a helper, which has no icon to name."""
    if getattr(sys, "frozen", False):
        # an AppImage runs from a folder that is gone once it ends: the file itself is what starts it again
        return [(not quiet and os.environ.get("APPIMAGE")) or sys.executable]
    exe = sys.executable
    if sys.platform == "win32":                             # parity: dispatch, only Windows has a windowless Python of its own
        folder = os.path.dirname(exe)
        for name in ("pythonw.exe",) if quiet else ("PAD Pages.exe", "pythonw.exe"):
            if os.path.isfile(os.path.join(folder, name)):
                exe = os.path.join(folder, name)
                break
    pyw = os.path.join(_ROOT, "Pinball Asset Decryptor.pyw")
    return [exe, pyw] if os.path.isfile(pyw) else [exe, "-m", "pinball_decryptor"]


def spawn(cmd, popen=subprocess.Popen):
    """Start *cmd* as a program that lives on when this one ends."""
    kw = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
              cwd=os.path.expanduser("~"))
    if sys.platform == "win32":                             # parity: dispatch, each system detaches its own way
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kw["start_new_session"] = True
        # a program built with PyInstaller that starts itself again unpacks itself again too
        kw["env"] = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    return popen(cmd, **kw)


def start(app_open=False, popen=subprocess.Popen):
    """PAD in the tray. *app_open*: PAD's window is open and comes for the pages by itself."""
    return spawn(program() + [FLAG] + (["--app-open"] if app_open else []), popen)


def open_pad(popen=subprocess.Popen):
    """PAD's window, started from the tray."""
    if sys.platform == "win32":                             # parity: dispatch, each system opens an app its own way
        from ..webui import winbrand
        return spawn(winbrand.relaunch()[0], popen)
    if sys.platform == "darwin" and getattr(sys, "frozen", False) and ".app/" in sys.executable:
        # the tray runs from the same app: without -n macOS would only bring that one forward
        return spawn(["open", "-n", sys.executable.split(".app/")[0] + ".app"], popen)
    return spawn(program(), popen)


def let_to_front(pid):
    """Windows lets only the program the user just clicked bring a window forward: it passes that on to *pid*."""
    if sys.platform == "win32":                             # parity: only Windows holds windows back
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(int(pid))
