"""How far a job is, on the app's taskbar button (PAD-2291).

Windows fills the button (ITaskbarList3), green while it runs and red after a failure until the window is looked at.
macOS writes "42%" on the Dock icon.  Linux desktops share no such thing, so nothing happens there.  Calls return at
once: a thread of its own talks to the system, and only when the whole percent or the state changed.
"""

import logging
import sys
import threading

log = logging.getLogger(__name__)

NONE, BUSY, NORMAL, ERROR = 0, 1, 2, 4                  # TBPFLAG


class Taskbar:
    def __init__(self, hwnd, platform=None):
        """*hwnd*: a function giving the window's handle, or None while there is no window."""
        self._hwnd = hwnd
        self._platform = platform or sys.platform
        self._want = (NONE, 0)
        self._changed = threading.Condition()
        self._thread = None

    # what the app calls -----------------------------------------------------
    def progress(self, pct):
        """*pct* 0-100, or None for "working, no telling how far"."""
        self._set((BUSY, 0) if pct is None else (NORMAL, max(0, min(100, int(pct)))))

    def failed(self):
        self._set((ERROR, 100))

    def clear(self):
        self._set((NONE, 0))

    def in_front(self):
        """Is the app's window the one in use?  None where only the page knows."""
        if self._platform != "win32":
            return None
        try:
            hwnd = self._hwnd()
            return bool(hwnd) and _in_front(hwnd)
        except Exception:                               # noqa: BLE001
            return None

    def flash(self):
        """Blink the button, then leave it lit until the window is looked at (Windows)."""
        if self._platform != "win32":
            return
        try:
            hwnd = self._hwnd()
            if hwnd and not _in_front(hwnd):
                _flash(hwnd)
        except Exception:                               # noqa: BLE001
            log.debug("taskbar button", exc_info=True)

    # the thread -------------------------------------------------------------
    def _set(self, want):
        with self._changed:
            if want == self._want:
                return
            self._want = want
            if self._platform == "darwin":
                self._dock(want)
                return
            if self._platform != "win32":
                return
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="taskbar", daemon=True)
                self._thread.start()
            self._changed.notify()

    def _run(self):
        try:
            show = _windows_button()
        except Exception:                               # noqa: BLE001
            log.warning("no progress on the taskbar button", exc_info=True)
            return
        shown = (NONE, 0)
        while True:
            with self._changed:
                # red goes once the window is looked at, so look every half second while it is there
                self._changed.wait_for(lambda: self._want != shown, 0.5 if shown[0] == ERROR else None)
                want = self._want
            hwnd = self._hwnd()
            if not hwnd:
                shown = want
                continue
            if want[0] == ERROR and _in_front(hwnd):
                with self._changed:
                    if self._want == want:
                        self._want = want = (NONE, 0)
            if want != shown:
                try:
                    show(hwnd, *want)
                except Exception:                       # noqa: BLE001
                    log.debug("taskbar button", exc_info=True)
                shown = want

    @staticmethod
    def _dock(want):
        text = "%d%%" % want[1] if want[0] == NORMAL else {ERROR: "!", BUSY: "…"}.get(want[0], "")
        try:
            from AppKit import NSApp
            from PyObjCTools import AppHelper
            AppHelper.callAfter(lambda: NSApp().dockTile().setBadgeLabel_(text or None))
        except Exception:                               # noqa: BLE001
            log.debug("no Dock badge", exc_info=True)


def _flash(hwnd):
    import ctypes
    from ctypes import wintypes

    class FlashInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.UINT), ("hwnd", wintypes.HWND), ("flags", wintypes.DWORD),
                    ("count", wintypes.UINT), ("timeout", wintypes.DWORD)]
    info = FlashInfo(ctypes.sizeof(FlashInfo), hwnd, 0x2 | 0xC, 5, 0)      # TRAY | TIMERNOFG
    ctypes.windll.user32.FlashWindowEx(ctypes.byref(info))


def _in_front(hwnd):
    import ctypes
    get = ctypes.windll.user32.GetForegroundWindow
    get.restype = ctypes.c_void_p
    return get() == hwnd


def _windows_button():
    """A function ``show(hwnd, state, pct)``, for the thread that made it."""
    import ctypes

    from .winbrand import _guid
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0x2)
    obj = ctypes.c_void_p()
    hr = ole32.CoCreateInstance(ctypes.byref(_guid("56FDF344-FD6D-11D0-958A-006097C9A090")), None, 0x1,
                                ctypes.byref(_guid("EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF")), ctypes.byref(obj))
    if hr != 0 or not obj:
        raise OSError("ITaskbarList3: 0x%08X" % (hr & 0xFFFFFFFF))
    table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    ptr, proto = ctypes.c_void_p, ctypes.WINFUNCTYPE
    proto(ctypes.c_long, ptr)(table[3])(obj)            # HrInit
    set_value = proto(ctypes.c_long, ptr, ptr, ctypes.c_uint64, ctypes.c_uint64)(table[9])
    set_state = proto(ctypes.c_long, ptr, ptr, ctypes.c_int)(table[10])

    def show(hwnd, state, pct):
        if state in (NORMAL, ERROR):
            set_value(obj, hwnd, pct, 100)
        set_state(obj, hwnd, state)
    return show
