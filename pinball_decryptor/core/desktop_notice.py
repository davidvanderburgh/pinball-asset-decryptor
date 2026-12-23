"""A notice from the operating system: "Build finished", seen with the app behind other windows (PAD-2291).

:func:`send` returns at once and never raises.  Windows gets a toast, which stays in the notification list until it is
cleared; macOS uses ``osascript`` and Linux ``notify-send`` where there is one.  Text only ever travels as an argument
or as escaped XML, never as part of a script.  ``PAD_NO_NOTICES=1`` (tests, capture runs) keeps it quiet.
"""

import logging
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from xml.sax.saxutils import escape

log = logging.getLogger(__name__)

NAME = "Pinball Asset Decryptor"
#: webui/winbrand.py's APP: the taskbar button and the notices are one app to Windows
APP_ID = "PinballAssetDecryptor.App"
ICON = Path(__file__).resolve().parents[1] / "icon.png"

_MAC_SCRIPT = ("on run argv", "display notification (item 2 of argv) with title (item 1 of argv)", "end run")


def command(platform, title, text):
    """The program that shows the notice on macOS or Linux, or None."""
    if platform == "darwin":
        lines = [a for line in _MAC_SCRIPT for a in ("-e", line)]
        return ["osascript"] + lines + ["--", title, text]
    if platform.startswith("linux") and shutil.which("notify-send"):
        return ["notify-send", "--app-name=" + NAME, "--icon=" + str(ICON), "--", title, escape(text)]
    return None


def toast_xml(title, text):
    def clean(s):
        return escape("".join(c for c in str(s) if c >= " " or c == "\n"))
    return ('<toast><visual><binding template="ToastGeneric"><text>%s</text><text>%s</text></binding></visual></toast>'
            % (clean(title), clean(text)))


def send(title, text):
    """Show the notice.  Returns the thread doing it, or None when notices are off."""
    if os.environ.get("PAD_NO_NOTICES"):
        return None
    t = threading.Thread(target=_send, args=(str(title), str(text)), name="desktop-notice", daemon=True)
    t.start()
    return t


def blocked(platform=None):
    """True when the user has Windows notifications off, for everything or for this app: the notice is made, and
    Windows shows nothing.  False where there is no telling."""
    if (platform or sys.platform) != "win32":
        return False
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion"
    for key, name in ((base + r"\PushNotifications", "ToastEnabled"),
                      (base + r"\Notifications\Settings" + "\\" + APP_ID, "Enabled")):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                if winreg.QueryValueEx(k, name)[0] == 0:
                    return True
        except OSError:
            pass
    return False


def open_settings():
    """Windows' own page for them."""
    os.startfile("ms-settings:notifications")           # noqa: S606 - a fixed address


def _send(title, text):
    try:
        if sys.platform == "win32":
            _toast(title, text)
            return
        cmd = command(sys.platform, title, text)
        if cmd:
            subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=20)
    except Exception:                                   # noqa: BLE001
        log.warning("the desktop notice could not be shown", exc_info=True)


def _register():
    """Windows shows a toast only for an app it has a name for."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\AppUserModelId" + "\\" + APP_ID) as key:
        winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, NAME)
        winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(ICON))


def _toast(title, text):
    """Windows.UI.Notifications through its COM vtables, since the app ships no WinRT package."""
    import ctypes
    import uuid
    from ctypes import wintypes
    _register()
    combase = ctypes.WinDLL("combase")
    ptr, hres = ctypes.c_void_p, ctypes.HRESULT         # an HRESULT that says "failed" raises OSError
    for name, args in (("RoInitialize", [ctypes.c_int]),
                       ("WindowsCreateString", [wintypes.LPCWSTR, ctypes.c_uint32, ctypes.POINTER(ptr)]),
                       ("RoGetActivationFactory", [ptr, ptr, ctypes.POINTER(ptr)]),
                       ("RoActivateInstance", [ptr, ctypes.POINTER(ptr)])):
        fn = getattr(combase, name)
        fn.argtypes, fn.restype = args, hres
    combase.WindowsDeleteString.argtypes = [ptr]
    strings, objects = [], []

    def hstring(s):
        out = ptr()
        combase.WindowsCreateString(s, len(s.encode("utf-16-le")) // 2, ctypes.byref(out))
        strings.append(out)
        return out

    def iid(s):
        return ctypes.create_string_buffer(uuid.UUID(s).bytes_le, 16)

    def call(obj, slot, types, *args):
        table = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ptr))).contents
        return ctypes.WINFUNCTYPE(hres, ptr, *types)(table[slot])(obj, *args)

    def made(fill):
        out = ptr()
        fill(ctypes.byref(out))
        objects.append(out)
        return out

    out_t = ctypes.POINTER(ptr)

    def factory(cls, interface):
        return made(lambda o: combase.RoGetActivationFactory(hstring(cls), iid(interface), o))

    def query(obj, interface):
        return made(lambda o: call(obj, 0, [ptr, out_t], ctypes.cast(iid(interface), ptr), o))

    combase.RoInitialize(1)                             # this thread is new, so the first to choose
    try:
        doc = made(lambda o: combase.RoActivateInstance(hstring("Windows.Data.Xml.Dom.XmlDocument"), o))
        call(query(doc, "6CD0E74E-EE65-4489-9EBF-CA43E87BA637"), 6, [ptr],      # IXmlDocumentIO.LoadXml
             hstring(toast_xml(title, text)))
        xml = query(doc, "F7F3A506-1E87-42D6-BCFB-B8C809FA5494")                # IXmlDocument
        toasts = factory("Windows.UI.Notifications.ToastNotification", "04124B20-82C6-4229-B109-FD9ED4662B53")
        toast = made(lambda o: call(toasts, 6, [ptr, out_t], xml, o))           # CreateToastNotification
        manager = factory("Windows.UI.Notifications.ToastNotificationManager",
                          "50AC103F-D235-4598-BBEF-98FE4D1A3AD4")
        notifier = made(lambda o: call(manager, 7, [ptr, out_t], hstring(APP_ID), o))   # CreateToastNotifierWithId
        call(notifier, 6, [ptr], toast)                                         # Show
    finally:
        for obj in reversed(objects):
            if obj:
                call(obj, 2, [])
        for s in strings:
            combase.WindowsDeleteString(s)
        combase.RoUninitialize()
