"""PAD's side of PAD in the tray (PAD-2776): the tick that keeps the phone page, the TV pages, the alerts and the rest on
while the window is closed, taking them over when PAD opens, and giving them back when it closes.

The Network tab owns one of these. :meth:`PagesTray.take` runs before the tab has its pages, :meth:`PagesTray.close`
instead of their own close. In between a worker looks after the line to the tray (core/pages_handover.py)."""

import json
import logging
import os
import threading
import time

from .. import __version__
from ..core import pages_handover
from ..core.atomic_file import write_json_atomic
from ..tray import launch

log = logging.getLogger(__name__)

#: how long the tray may take to let go or to go on (seconds). It is a tenth of a second unless a phone is mid-answer.
WAIT = 9.0
#: how often the line is looked at, and how soon after a start the tray is started again
EVERY, AGAIN = 5.0, 30.0

NO_ICON = ("This desktop shows no tray icons. The pages still stay on when PAD is closed. To stop them, open PAD and turn this "
           "off.")
QUIT = "You quit PAD Pages. It starts again the next time you open PAD."
NO_START = "PAD Pages could not start: %s"


def settings_path():
    return os.path.join(pages_handover.folder(), "tray_settings.json")


def _load():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return json.load(f).get("on") is True
    except (OSError, ValueError, AttributeError):
        return False


class PagesTray:
    def __init__(self, net, start=launch.start):
        self.net, self._start_tray = net, start
        self.on = _load()
        self.link, self.holds = None, False                 # holds: the pages are this window's, not another PAD's
        self._quit_by_user, self._icon, self._why = False, True, ""
        self._started = float("-inf")
        self._over, self._wake, self._worker = threading.Event(), threading.Event(), None
        self._one = threading.Lock()                        # a look at the line at a time

    # ---- PAD opens
    def take(self):
        """What the tray served until now, ``(state, listening socket)``, or None. Before the tab reads any file of
        the pages: the tray has saved them by the time this returns."""
        try:
            return self._take()
        except Exception:                                   # noqa: BLE001 - PAD opens whatever the tray does
            log.exception("taking the pages from PAD in the tray")
            return None

    def _take(self):
        link = pages_handover.connect(__version__, self._heard, self._gone)
        if link is None:
            return None
        self.link = link
        try:
            answer, listener = link.ask("take", timeout=WAIT)
        except pages_handover.LinkError as e:
            log.warning("PAD in the tray did not answer: %s", e)
            link.close()
            return None
        self.holds = not answer.get("held") and not answer.get("error")
        return (answer.get("state") or {}, listener) if listener is not None else None

    def began(self, given):
        """The tab has its pages."""
        link = self.link
        if link is not None:
            if given is not None:
                self._tell("got")
            if not self.on or link.version != __version__:
                self._tell("quit")                          # another version's: the worker starts this one's
        self._look_after()
        self.publish()

    # ---- while PAD is open
    def _look_after(self):
        if self.on and self._worker is None and not self._over.is_set():
            self._worker = threading.Thread(target=self._work, daemon=True, name="pad-pages-tray")
            self._worker.start()

    def _work(self):
        while not self._over.is_set():
            try:
                with self._one:
                    self.look()
            except Exception:                               # noqa: BLE001 - the next look may do
                log.exception("PAD in the tray")
            self._wake.wait(EVERY)
            self._wake.clear()

    def look(self):
        """One look at the line, on the worker."""
        if not self.on or self._quit_by_user or self._over.is_set() or (self.link is not None and not self.link.over):
            return
        if pages_handover.running():
            given = self._take()
            if self._over.is_set() or self.link is None or self.link.over:
                if given is not None:
                    given[1].close()                        # never said "got": the tray goes on with its own
                return
            self.net.ctx.loop.post(self._taken, given, time.monotonic())
        elif time.monotonic() - self._started > AGAIN:
            self._started = time.monotonic()
            try:
                self._start_tray(app_open=True)
                self._why = ""
            except OSError as e:
                self._why = NO_START % e
            self._wake.set()
            self._over.wait(0.7)                            # it needs about that long to be there
            self.net.ctx.loop.post(self.publish)

    def _taken(self, given, when):
        """The tray was found with PAD open already."""
        if given is not None and (self._over.is_set() or time.monotonic() - when > WAIT):
            given[1].close()                                # too late: the tray went on by itself
            self.link.close()
            return
        if given is not None:
            self.net.serve(given)
        elif self.holds:
            self.net.phone._start()                         # the tray let go of the port
        self.began(given)

    def _tell(self, do, **doc):
        try:
            self.link.tell(do=do, **doc)
        except (pages_handover.LinkError, AttributeError):
            pass

    # ---- on the line's own thread
    def _heard(self, link, doc, listener):
        do = doc.get("do")
        if do == "show":
            self.net.ctx.host.bring_to_front()
        elif do == "bye":
            self._quit_by_user = True
            self.net.ctx.loop.post(self.publish)
        elif do == "icon":
            self._icon = bool(doc.get("ok"))
            self.net.ctx.loop.post(self.publish)
        return {}

    def _gone(self, link):
        if self.link is link:
            self._wake.set()
            try:
                self.net.ctx.loop.post(self.publish)
            except RuntimeError:                            # PAD is closing
                pass

    # ---- the tick
    def set_on(self, on):
        self.on, self._quit_by_user, self._why = bool(on), False, ""
        try:
            os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
            write_json_atomic(settings_path(), {"on": self.on})
        except OSError as e:
            self.net.log("The setting could not be saved: %s" % e, "error")
        if self.on:
            self.net.phone.remember()
            self._started = float("-inf")
            self._look_after()
            self._wake.set()
        else:
            self._tell("quit")
        self.publish()

    def publish(self):
        note = self._why or (QUIT if self._quit_by_user else "" if self._icon else NO_ICON)
        self.net.set(tray=dict(on=self.on, note=note if self.on else "", bad=bool(self._why)))

    # ---- PAD closes
    def close(self, updating=False):
        """On the loop, as the last thing the pages see of this window."""
        if self._over.is_set():
            return                                          # an update closes twice
        self._over.set()
        self._wake.set()
        phone, link = self.net.phone, self.link
        linked = link is not None and not link.over
        if updating:
            # its program is about to be replaced. PAD starts it again once the new version opens.
            phone.close()
            if linked:
                self._tell("quit")
                end = time.monotonic() + 5
                while pages_handover.running() and time.monotonic() < end:
                    time.sleep(0.05)
            return
        if not self.on or self._quit_by_user:
            phone.close()
            if linked:
                link.close()
            return
        if linked and not self.holds:
            phone.close()                                   # another window of PAD has the pages
            link.close()
            return
        phone.remember()
        given = False
        if linked:
            state, listener = phone.release()
            try:
                answer, _none = link.ask("give", listener, timeout=WAIT, state=state)
                given = not answer.get("error")
            except pages_handover.LinkError as e:
                log.warning("PAD in the tray did not take the pages: %s", e)
            finally:
                if listener is not None:
                    listener.close()
                link.close()
        else:
            phone.close()
        if not given and not pages_handover.running():
            try:
                self._start_tray()
            except OSError as e:
                log.warning("PAD in the tray did not start: %s", e)
