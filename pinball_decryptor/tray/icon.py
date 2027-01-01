"""The icon of PAD in the tray, and the program around it (PAD-2776): :func:`main`."""

import json
import logging
import logging.handlers
import os
import sys
import threading
import time

from . import TITLE, launch
from .pages import Pages
from ..core import config, pages_handover
from ..webui import i18n
from ..webui.loop import UiLoop

log = logging.getLogger(__name__)

PICTURE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "icon.png")
STATUS = {
    "app": "PAD is open and has the pages",
    "on": "The pages are on",
    "none": "No page is turned on",
    "port": "Another program uses the pages' port",
    "wait": "Starting…",
}
OPEN, QUIT = "Open PAD", "Quit"
IS_OFF = "The phone page, the TV pages, the alerts and the trophies are off until you open PAD."
PAD_HAS = "PAD is open and keeps the pages on. They stop when you close it."
#: a notice goes with its icon, so the icon stays long enough to read it (seconds)
TO_READ = 6.0


class PystrayFace:
    """Windows' notification area and the Mac's menu bar."""

    def __init__(self, program):
        import pystray
        from PIL import Image
        self.program, self._menu = program, pystray.Menu
        item = pystray.MenuItem
        picture = Image.open(PICTURE).convert("RGBA").resize((64, 64), Image.LANCZOS)
        self.icon = pystray.Icon("pad-pages", picture, TITLE, pystray.Menu(
            item(lambda _i: program.line(), None, enabled=False),
            pystray.Menu.SEPARATOR,
            item(lambda _i: program.tr(OPEN), lambda *_: program.open(), default=True),
            item(lambda _i: program.tr(QUIT), lambda *_: program.quit())))

    def _do(self, fn):
        if sys.platform == "darwin":                        # parity: only the Mac wants it on the main thread
            from PyObjCTools import AppHelper
            AppHelper.callAfter(fn)
        else:
            fn()

    def run(self, ready):
        if sys.platform == "darwin":                        # parity: only the Mac has a Dock to stay out of
            self._as_menu_bar_app()

        def setup(icon):
            icon.visible = True
            ready()
        self.icon.run(setup)

    def _as_menu_bar_app(self):
        """No place in the Dock. And this program is PAD to the Mac: a click on PAD lands here and has to open PAD."""
        import AppKit
        program = self.program

        class PadPagesDelegate(AppKit.NSObject):
            def applicationShouldHandleReopen_hasVisibleWindows_(self, _app, _visible):
                program.open()
                return False

        app = AppKit.NSApplication.sharedApplication()
        app.setActivationPolicy_(AppKit.NSApplicationActivationPolicyAccessory)
        self._delegate = PadPagesDelegate.alloc().init()
        app.setDelegate_(self._delegate)

    def refresh(self):
        self._do(self.icon.update_menu)

    def say(self, text):
        self._do(lambda: self.icon.notify(text, TITLE))

    def end(self):
        self._do(self.icon.stop)


class QtFace:
    """A Linux desktop's tray."""

    def __init__(self, program):
        from PySide6 import QtCore, QtGui, QtWidgets
        self.program, self.tray = program, None
        self.app = QtWidgets.QApplication([TITLE])
        self.app.setApplicationName(TITLE)
        self.app.setQuitOnLastWindowClosed(False)
        self._there, self._picture = QtWidgets.QSystemTrayIcon.isSystemTrayAvailable, QtGui.QIcon(PICTURE)
        self._tray_class, self._menu_class = QtWidgets.QSystemTrayIcon, QtWidgets.QMenu

        class Post(QtCore.QObject):
            do = QtCore.Signal(object)
        self._post = Post()
        self._post.do.connect(lambda fn: fn(), QtCore.Qt.ConnectionType.QueuedConnection)
        self._timer = QtCore.QTimer()
        self._timer.timeout.connect(self._show)

    def _show(self):
        """The tray of some desktops comes after the programs that start with it."""
        if self.tray is not None or not self._there():
            return False
        self._timer.stop()
        self.menu = self._menu_class()
        self.line = self.menu.addAction(self.program.line())
        self.line.setEnabled(False)
        self.menu.addSeparator()
        self.menu.addAction(self.program.tr(OPEN)).triggered.connect(lambda *_: self.program.open())
        self.menu.addAction(self.program.tr(QUIT)).triggered.connect(lambda *_: self.program.quit())
        self.tray = self._tray_class(self._picture)
        self.tray.setToolTip(TITLE)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda why: self.program.open() if why == self._tray_class.ActivationReason.Trigger else None)
        self.tray.show()
        self.program.icon_there(True)
        return True

    def run(self, ready):
        ready()
        if not self._show():
            self.program.icon_there(False)
            self._timer.start(5000)
        self.app.exec()

    def refresh(self):
        def do():
            if self.tray is not None:
                self.line.setText(self.program.line())
        self._post.do.emit(do)

    def say(self, text):
        self._post.do.emit(lambda: self.tray is not None and self.tray.showMessage(TITLE, text, self._picture, int(TO_READ * 1000)))

    def end(self):
        self._post.do.emit(self.app.quit)


class NoFace:
    """No icon can be shown here: the pages are served all the same, and PAD says so."""

    def __init__(self, program):
        self.program, self._end = program, threading.Event()

    def run(self, ready):
        ready()
        self.program.icon_there(False)
        self._end.wait()

    def refresh(self):
        pass

    def say(self, text):
        log.info("%s", text)

    def end(self):
        self._end.set()


def face(program):
    if sys.platform.startswith("linux"):                    # parity: dispatch, each desktop has its own tray
        if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
            return NoFace(program)                          # Qt ends the whole program without a screen
        kinds = (QtFace,)
    else:
        kinds = (PystrayFace,)
    for kind in kinds:
        try:
            return kind(program)
        except Exception:                                   # noqa: BLE001 - the pages matter more than their icon
            log.exception("the icon")
    return NoFace(program)


def _language():
    try:
        with open(config.SETTINGS_FILE, encoding="utf-8") as f:
            return json.load(f).get("ui_language") or "en"
    except (OSError, ValueError, AttributeError):
        return "en"


class Program:
    def __init__(self, app_open=False, make_face=None):
        self.tr = i18n.translator(_language())
        self.pages, self._over = None, False
        self.face = (make_face or face)(self)
        self.loop = UiLoop("pad-tray")
        self.app_open = app_open

    def run(self):
        """Blocks until the end."""
        self.loop.start()
        self.face.run(self._ready)
        if self.pages is not None:
            self.loop.call(self.pages.stop, timeout=10)
        self.loop.stop()

    def _ready(self):
        self.pages = Pages(self.loop, self._changed, self._end, app_open=self.app_open)
        if sys.platform == "win32":                         # parity: only Windows hides an icon by its program's path
            threading.Thread(target=self._keep_shown, daemon=True, name="pad-tray-icon").start()

    def _keep_shown(self):
        try:
            from ..core import icon_shown
            icon_shown.keep_icon_shown(TITLE, path=os.path.join(pages_handover.folder(), "tray_icon.json"), stop=threading.Event())
        except Exception:                                   # noqa: BLE001
            log.exception("keeping the icon shown")

    def _changed(self):
        self.face.refresh()

    def line(self):
        return self.tr(STATUS[self.pages.status()] if self.pages is not None else STATUS["wait"])

    def icon_there(self, there):
        if self.pages is not None:
            self.pages.icon(there)

    def open(self):
        """The icon was clicked."""
        def do():
            try:
                if not self.pages.show():
                    launch.open_pad()
            except OSError as e:
                log.error("PAD did not open: %s", e)
        threading.Thread(target=do, daemon=True, name="pad-tray-open").start()

    def quit(self):
        """Quit in the menu: the pages stop now, and a notice says so."""
        if self._over:
            return
        self._over = True

        def do():
            pad_open = self.pages.status() == "app"
            try:
                self.loop.call(self.pages.stop, True, timeout=10)
            finally:
                self.face.say(self.tr(PAD_HAS if pad_open else IS_OFF))
                time.sleep(TO_READ)
                self.face.end()
        threading.Thread(target=do, daemon=True, name="pad-tray-quit").start()

    def _end(self):
        """PAD wants this program to end: its tick is off, or an update is on its way."""
        if not self._over:
            self._over = True
            self.face.end()


def _write_log():
    handler = logging.handlers.RotatingFileHandler(os.path.join(pages_handover.folder(), "tray.log"), maxBytes=512 << 10,
                                                   backupCount=1, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.getLogger().addHandler(handler)
    logging.getLogger().setLevel(logging.INFO)


def _quit_it():
    """``quit``: the uninstaller ends the one that runs."""
    from .. import __version__
    link = pages_handover.connect(__version__, lambda *_: {}, lambda _link: None)
    if link is not None:
        link.tell(do="quit")
        end = time.monotonic() + 8
        while pages_handover.running() and time.monotonic() < end:
            time.sleep(0.1)
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["quit"]:
        return _quit_it()
    end = time.monotonic() + 1.5                            # PAD looks by taking the lock for a moment itself
    while True:
        held = pages_handover.lock()
        if held is not None:
            break
        if time.monotonic() > end:
            return 0                                        # PAD is in the tray already
        time.sleep(0.1)
    try:
        _write_log()
    except OSError:
        pass
    try:
        Program(app_open="--app-open" in argv).run()
    except Exception:
        log.exception("PAD in the tray")
        raise
    finally:
        held.close()
    return 0
