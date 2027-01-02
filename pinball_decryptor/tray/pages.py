"""The pages while PAD's window is closed, and giving them to PAD and taking them back (PAD-2776).

:class:`Pages` has no icon and no window of its own, so a test can run it as it is. Everything but :meth:`Pages.show` and
the link's callbacks runs on its own loop."""

import logging
import socket
import sys

from .. import __version__
from ..core import pages_handover
from .net import TrayNet
from .launch import let_to_front

log = logging.getLogger(__name__)

#: how long PAD, which started this, gets to take the pages before they start here
APP_COMES = 20000
#: the port is looked at again this often (ms), for as long as another program has it
AGAIN = 2000


def listen(port, bind="0.0.0.0"):
    """A listening socket for the pages, or None while another program has the port."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform == "win32":                         # parity: dispatch, as PhoneServer.server_bind
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((bind, port))
        s.listen(32)
        return s
    except OSError:
        s.close()
        return None


class Pages:
    """*changed()* is called, on any thread, when :meth:`status` says something else; *quit_asked()* when PAD wants this
    program to end."""

    def __init__(self, loop, changed=lambda: None, quit_asked=lambda: None, app_open=False, version=__version__):
        from ..core import phone_page
        from ..webui import phone_host
        phone_page.PhoneServer.poll = 0.1                   # PAD's start waits for the loop to let go
        self._make, self.loop = phone_host.PhoneHost, loop
        self._changed, self._quit_asked = changed, quit_asked
        self.phone = self.net = self.holder = None          # holder: the window of PAD that serves the pages
        self._links, self._going, self._over, self._blocked = [], None, False, False
        self.icon_ok = True
        self._line = pages_handover.Listener(version, self._heard, self._left)
        loop.after(APP_COMES if app_open else 0, self._start)

    # ---- what the icon says
    def status(self):
        """``app``: PAD serves them. ``on``, ``none`` (no page is turned on), ``port`` (another program is in the way),
        ``wait``: about to start."""
        if self.holder is not None:
            return "app"
        phone = self.phone
        if phone is not None:
            return "on" if phone.server is not None else "none"
        return "port" if self._blocked else "wait"

    def show(self):
        """PAD's window comes forward. False when PAD is closed."""
        for link in reversed(list(self._links)):
            try:
                let_to_front(link.pid)
                link.tell(do="show")
                return True
            except pages_handover.LinkError:
                pass
        return False

    def icon(self, there):
        """Whether the desktop shows the icon: PAD says beside the tick when it does not."""
        if self.icon_ok != there:
            self.icon_ok = there
            for link in list(self._links):
                self._tell(link, do="icon", ok=there)

    @staticmethod
    def _tell(link, **doc):
        try:
            link.tell(**doc)
        except pages_handover.LinkError:
            pass

    # ---- serving here
    def _start(self):
        if self.holder is None and self.phone is None and self._going is None:
            self._own()

    def _own(self, given=None):
        if self._over or self.phone is not None:
            return
        phone_class = self._make
        if given is None:
            # the socket first: while another program serves the pages, their files are not read
            listener = listen(phone_class.port, phone_class.bind)
            self._blocked = listener is None
            if listener is None:
                self._changed()
                self.loop.after(AGAIN, self._start)
                return
            given = {}, listener
        self._blocked = False
        self.net = TrayNet(self.loop)
        try:
            self.phone = phone_class(self.net, given)
        except BaseException:
            self.net.close()
            given[1].close()
            raise
        self.net.known(self.phone)
        self._changed()

    def _let_go(self):
        """``(state, socket)`` of what was served here, or ({}, None)."""
        phone, net, self.phone, self.net = self.phone, self.net, None, None
        if phone is None:
            return {}, None
        try:
            return phone.release()
        finally:
            net.close()

    # ---- the line to PAD (on the link's thread)
    def _heard(self, link, doc, listener):
        do = doc.get("do")
        if do == "take":
            return self.loop.call(self._take, link, timeout=10)
        if do == "got":
            self.loop.post(self._got, link)
        elif do == "give":
            return self.loop.call(self._give, link, doc.get("state") or {}, listener, timeout=10)
        elif do == "quit":
            self._quit_asked()
            return {}
        return None

    def _take(self, link):
        """PAD's window *link* wants to serve the pages."""
        if link.over:
            return {}
        if link not in self._links:
            self._links.append(link)
        if not self.icon_ok:
            self._tell(link, do="icon", ok=False)
        if self.holder not in (None, link) or self._going is not None or self._over:
            return {"held": True}
        self.holder = link
        state, listener = self._let_go()
        self._blocked = False
        self._changed()
        if listener is None:
            return {}
        # kept until PAD says it has it: should PAD end right now, the pages go on here
        self._going = link, state, listener
        self.loop.after(12000, self._not_got, self._going)
        return {"state": state}, listener

    def _got(self, link):
        if self._going is not None and self._going[0] is link:
            self._going[2].close()
            self._going = None

    def _not_got(self, going):
        if self._going is going:
            self._back()

    def _back(self):
        (_link, state, listener), self._going, self.holder = self._going, None, None
        if self._over:
            listener.close()
        else:
            self._own((state, listener))

    def _give(self, link, state, listener):
        """PAD closes: the pages go on here."""
        if self.holder is not link or self._over:
            if listener is not None:
                listener.close()
            return {"held": True}
        self._got(link)
        self.holder = None
        self._own((state, listener) if listener is not None else None)
        return {}

    def _left(self, link):
        self.loop.post(self._gone, link)

    def _gone(self, link):
        if link in self._links:
            self._links.remove(link)
        if self.holder is not link:
            return
        if self._going is not None:
            self._back()
            return
        # PAD ended without a word: what is in the files is all there is
        self.holder = None
        self._changed()
        self._start()

    # ---- the end
    def stop(self, said=False):
        """No pages from here on. *said*: the owner picked Quit, and PAD's windows are told."""
        self._over = True
        if said:
            for link in list(self._links):
                self._tell(link, do="bye")
        _state, listener = self._let_go()
        if listener is not None:
            listener.close()
        self._line.close()
        for link in list(self._links):
            link.close()
        self._changed()
