"""What webui/phone_host.py asks of the app's Network tab, for the pages without the app (PAD-2776)."""

import logging
import threading
from types import SimpleNamespace

from . import helper
from ..webui import power_host

log = logging.getLogger(__name__)


class Power(power_host.PowerHost):
    """The smart plugs, for the phones. The schedule stays the app's own: here nothing is switched by itself."""

    def __init__(self, net, store=None):
        self._net = net
        shell = SimpleNamespace(app=None, window=net.window, ctx=net.ctx, set=lambda **kw: None, _mach_open=False)
        super().__init__(shell, store)
        self.store.awake = False                            # only in memory: nothing here saves it
        self._publish()

    def _known(self):
        return True

    def _schedule(self, key):
        pass

    def _save(self):
        pass

    def _ask_machine(self, address):
        return self._net.hands.playing(address)

    def close(self):
        self._closed = True


class TrayNet:
    """The stand-in. ``tray`` tells phone_host.py that no maker will ever be open here."""

    tray, mfr = True, None

    def __init__(self, loop, hands=None):
        self.hands = hands or helper.Hands()
        self.phone = None                                   # set by pages.py
        self._shown, self._pressing = {}, False
        self.ctx = SimpleNamespace(loop=loop, store=self, bus=SimpleNamespace(publish=lambda *a, **kw: None))
        self.window = SimpleNamespace(service=self._service, append_log=lambda text, kind="info": self.log(text, kind))
        self._power = None
        try:
            self._power = Power(self)
        except Exception:                                   # noqa: BLE001 - the pages go on without the plugs
            log.exception("the smart plugs")

    def _service(self, name):
        return {"network": self, "shellx": SimpleNamespace(power=self._power)}.get(name)

    def known(self, phone):
        """*phone* serves from here now."""
        self.phone = phone
        if self._power is not None:
            rows = (phone._kept_snap or {}).get("rows") or {}
            self._power._rows = {k: tuple(v) for k, v in rows.items()}

    def close(self):
        self.hands.close()
        if self._power is not None:
            self._power.close()

    # ---- the tab's state, and the window's store in one: the pages ask the store only for the language
    def get(self, name, more=None):
        if name == "shell":
            kept = getattr(self.phone, "_kept_snap", None) or {}
            return kept.get("lang") or "en"
        return self._shown.get(name)

    def set(self, **values):
        self._shown.update(values)

    def refresh_subs(self):
        pass

    def shown(self):
        return False

    def pages_kept(self):
        return True

    def log(self, text, kind="info"):
        log.log({"error": logging.ERROR, "warning": logging.WARNING}.get(kind, logging.INFO), "%s", text)

    def toast(self, text, kind="info"):
        self.log(text, kind)

    # ---- the machine itself: the helper's work
    def _press_begin(self, name):
        address = self.phone.snapshot()["address"]
        if self._pressing or not address:
            return None
        self._pressing = True
        return (address,)

    def _press_run(self, name, address, sure=False):
        return self.hands.press(address, name, sure)

    def _press_done(self, ok=False):
        self._pressing = False

    def _live_for(self, user):
        live = dict(cond=threading.Condition(), seq=0, jpeg=None, done=False, stop=False, address=self.phone.snapshot()["address"], why="")
        self.hands.watch(live)
        return live

    def _live_drop(self, live, user):
        live["stop"] = True
        self.hands.unwatch(live)
