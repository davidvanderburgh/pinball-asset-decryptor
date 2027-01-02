"""A window of the app's own with a taskbar button and icon of its own.

Spike 1's display and switch panel are pywebview windows IN THE APP'S
PROCESS (``emulate_jjp_spike1view.ViewWindows``), and that costs them twice:
pywebview gives every window of a process the one icon it was started with,
and Windows files every window of a process under one taskbar button unless a
window names a group of its own.  So they sat under the PAD button wearing
the PAD icon.  :func:`brand` fixes both for one window: the icon from the
rig's ``icons/`` (``installer/make_rig_icons.py``) and a per-window
AppUserModelID, the documented way to split a window into its own button.

The group names are shared with the playfield process (``pfweb.py`` names
itself :data:`PLAYFIELD`), so a switch panel and a playfield group together.

The app's main window gets the same treatment from :func:`brand_main`, plus
the relaunch properties a taskbar pin is made from (PAD-1878: without them
Windows pinned pythonw.exe, Python's icon and all).

Windows only: everywhere else :func:`brand` does nothing and says so.
Nothing here raises; a window that cannot be branded keeps what it had.
"""

import ctypes
import logging
import os
import pathlib
import sys
import uuid
import zlib

log = logging.getLogger(__name__)

#: where the icons are: the Spike 2 rig's folder, the one every packaging
#: carries (make_rig_icons.py says why)
ICONS = str(pathlib.Path(__file__).resolve().parents[2]
            / "tools" / "spike2_emu" / "icons")

#: taskbar groups.  PLAYFIELD is pfweb.py's process-wide id too.
PLAYFIELD = "PinballAssetDecryptor.Playfield"
GAME_SCREEN = "PinballAssetDecryptor.GameScreen"


def icon_path(name):
    """``icons/<name>.ico``, or None when it is not there."""
    p = os.path.join(ICONS, name + ".ico")
    return p if os.path.isfile(p) else None


class _GUID(ctypes.Structure):
    _fields_ = [("d1", ctypes.c_uint32), ("d2", ctypes.c_uint16),
                ("d3", ctypes.c_uint16), ("d4", ctypes.c_ubyte * 8)]


def _guid(text):
    return _GUID.from_buffer_copy(uuid.UUID(text).bytes_le)


class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", _GUID), ("pid", ctypes.c_uint32)]


class _PROPVARIANT(ctypes.Structure):
    # 24 bytes on x64: vt, three reserved words, then the value union
    _fields_ = [("vt", ctypes.c_uint16), ("r1", ctypes.c_uint16),
                ("r2", ctypes.c_uint16), ("r3", ctypes.c_uint16),
                ("pwsz", ctypes.c_wchar_p), ("pad", ctypes.c_void_p)]


_IID_IPropertyStore = "886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"
_AUMID_FMTID = "9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"
_PKEY_AppUserModel_ID = (_AUMID_FMTID, 5)
_PKEY_RelaunchCommand = (_AUMID_FMTID, 2)
_PKEY_RelaunchIconResource = (_AUMID_FMTID, 3)
_PKEY_RelaunchDisplayNameResource = (_AUMID_FMTID, 4)
_VT_EMPTY = 0
_VT_LPWSTR = 31


def _set_window_props(hwnd, props):
    """Write ``props`` (``[(pkey, text or None)]``, None = remove) into
    window ``hwnd``'s property store in one commit.  True on success.

    SHGetPropertyStoreForWindow + IPropertyStore::SetValue/Commit, called
    through the COM vtable (slots 6 and 7; 2 is Release) because there is no
    pywin32 here and none may be asked for."""
    if sys.platform != "win32" or not hwnd:
        return False
    ole32 = ctypes.windll.ole32
    ole32.CoInitializeEx(None, 0x2)       # STA; S_FALSE / RPC_E_CHANGED_MODE
    store = ctypes.c_void_p()                          # are both fine here
    iid = _guid(_IID_IPropertyStore)
    hr = ctypes.windll.shell32.SHGetPropertyStoreForWindow(
        ctypes.c_void_p(hwnd), ctypes.byref(iid), ctypes.byref(store))
    if hr != 0 or not store:
        return False
    vtbl = ctypes.cast(store, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    vtbl = vtbl.contents
    proto = ctypes.WINFUNCTYPE
    set_value = proto(ctypes.c_long, ctypes.c_void_p,
                      ctypes.POINTER(_PROPERTYKEY),
                      ctypes.POINTER(_PROPVARIANT))(vtbl[6])
    commit = proto(ctypes.c_long, ctypes.c_void_p)(vtbl[7])
    release = proto(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])
    try:
        hr = 0
        for pkey, text in props:
            key = _PROPERTYKEY(_guid(pkey[0]), pkey[1])
            value = _PROPVARIANT()
            if text is None:
                value.vt = _VT_EMPTY
            else:
                value.vt = _VT_LPWSTR
                value.pwsz = text
            hr = set_value(store, ctypes.byref(key), ctypes.byref(value))
            if hr != 0:
                break
        if hr == 0:
            hr = commit(store)
        return hr == 0
    finally:
        release(store)


def set_app_id(hwnd, app_id):
    """Put window ``hwnd`` in taskbar group ``app_id``.  True on success."""
    return _set_window_props(hwnd, [(_PKEY_AppUserModel_ID, app_id)])


#: the installed app's taskbar group: its main window, and the process (so
#: the windows that do not name a group of their own stay on its button)
APP = "PinballAssetDecryptor.App"
APP_NAME = "Pinball Asset Decryptor"
#: the JJP key server's own group (PAD-1949): its window gets a button and a
#: pin of its own, not a place on PAD's
KEY_SERVER = "PinballAssetDecryptor.KeyServer"
#: an env var naming the group to the checkout chooser's process
ENV_APP_ID = "PAD_TASKBAR_ID"

#: the folder holding ``Pinball Asset Decryptor.pyw``: the install folder,
#: or the source checkout
_APP_DIR = pathlib.Path(__file__).resolve().parents[2]


def _pythonw():
    """The windowless interpreter this app runs on."""
    exe = pathlib.Path(sys.executable)
    if exe.name.lower() == "python.exe":
        w = exe.with_name("pythonw.exe")
        if w.is_file():
            return str(w)
    return str(exe)


def _installed(app_dir):
    # the installer puts installer/launcher.vbs at the top of {app}; a
    # source checkout has launch.vbs there instead
    return (app_dir / "launcher.vbs").is_file()


def app_id(app_dir=None, base=APP):
    """This copy's taskbar group.

    Windows keeps the first pin of a group as a shortcut of its own and
    reuses it for every later pin of that group, even after an unpin
    (PAD-1878).  So the installed app and each source checkout get a group
    of their own, and a pin always starts the copy it was pinned from."""
    app_dir = pathlib.Path(app_dir) if app_dir else _APP_DIR
    if _installed(app_dir):
        return base
    key = os.path.normcase(os.path.abspath(str(app_dir))).encode("utf-8")
    return "%s.Source.%08x" % (base, zlib.crc32(key))


def installed_dir():
    """The folder of an installed copy, or None for a source checkout."""
    return _APP_DIR if _installed(_APP_DIR) else None


def relaunch_argv(app_dir):
    """What the Start menu shortcut of the copy in *app_dir* runs."""
    return [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "wscript.exe"),
            str(app_dir / "launcher.vbs")]


def relaunch(app_dir=None):
    """``(command, icon)`` that start this app again with PAD's icon: what a
    taskbar pin of the main window runs and shows (PAD-1878).

    Installed, that is the Start menu shortcut's own command (wscript on
    ``launcher.vbs``); from a source checkout, this interpreter on the
    checkout's ``.pyw``."""
    app_dir = pathlib.Path(app_dir) if app_dir else _APP_DIR
    icon = str(app_dir / "pinball_decryptor" / "icon.ico")
    if _installed(app_dir):
        return '"%s" "%s"' % tuple(relaunch_argv(app_dir)), icon
    pyw = app_dir / "Pinball Asset Decryptor.pyw"
    return '"%s" "%s"' % (_pythonw(), pyw), icon


def name_process(group=None):
    """Name this process's taskbar group ``group`` (:func:`app_id` by
    default) before its first window, so its windows stop being filed under
    pythonw.exe."""
    if sys.platform != "win32":
        return False
    try:
        return ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            group or app_id()) == 0
    except Exception:                                   # noqa: BLE001
        return False


def brand_pin(win, group, command, name, icon=None):
    """Tell Windows what pinning window ``win`` to the taskbar pins: the
    name ``name``, the icon ``icon`` and the command that starts it, not the
    pythonw.exe that owns the window (PAD-1878).  True when it took."""
    if sys.platform != "win32":
        return False
    try:
        props = [(_PKEY_RelaunchCommand, command),
                 (_PKEY_RelaunchDisplayNameResource, name)]
        if icon and os.path.isfile(icon):
            props.append((_PKEY_RelaunchIconResource, icon))
        # the relaunch properties count only on a window with an ID
        props.append((_PKEY_AppUserModel_ID, group))
        return _set_window_props(_hwnd(win), props)
    except Exception:                                   # noqa: BLE001
        log.warning("could not tell Windows how to pin %s", name,
                    exc_info=True)
        return False


def brand_main(win):
    """:func:`brand_pin` for the app's main window: PAD's name, icon and
    start command."""
    if sys.platform != "win32":
        return False
    try:
        command, icon = relaunch()
    except Exception:                                   # noqa: BLE001
        return False
    return brand_pin(win, app_id(), command, APP_NAME, icon)


def unbrand_main(win):
    """Take :func:`brand_pin`'s properties off again, as Windows asks of a
    window that is closing.  Never raises."""
    if sys.platform != "win32":
        return False
    try:
        return _set_window_props(_hwnd(win), [
            (_PKEY_AppUserModel_ID, None), (_PKEY_RelaunchCommand, None),
            (_PKEY_RelaunchIconResource, None),
            (_PKEY_RelaunchDisplayNameResource, None)])
    except Exception:                                   # noqa: BLE001
        return False


def _hwnd(win):
    """The native window handle of a pywebview (WinForms) window, or 0."""
    try:
        return int(win.native.Handle.ToInt64())
    except Exception:                                   # noqa: BLE001
        return 0


def _set_icon(win, ico):
    """The form's own Icon, set on its GUI thread (a WinForms property: it
    survives the handle being recreated, which a bare WM_SETICON would not)."""
    form = win.native
    import clr  # noqa: F401  (pywebview's WinForms backend has loaded it)
    from System import Action
    from System.Drawing import Icon

    def _go():
        form.Icon = Icon(ico)
    if form.InvokeRequired:
        form.Invoke(Action(_go))
    else:
        _go()


def brand(win, icon_name, app_id):
    """Give pywebview window ``win`` the icon ``icons/<icon_name>.ico`` and
    taskbar group ``app_id``.  True when both took."""
    if sys.platform != "win32" or getattr(win, "native", None) is None:
        return False
    ok = True
    ico = icon_path(icon_name)
    try:
        if ico:
            _set_icon(win, ico)
        else:
            ok = False
    except Exception:                                   # noqa: BLE001
        log.warning("could not set the %s icon", icon_name, exc_info=True)
        ok = False
    try:
        if not set_app_id(_hwnd(win), app_id):
            ok = False
    except Exception:                                   # noqa: BLE001
        log.warning("could not give the window its own taskbar button",
                    exc_info=True)
        ok = False
    return ok
