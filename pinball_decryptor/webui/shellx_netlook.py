"""My machines: the rest of the home network and a machine's SD card (Simon, 2026-12-13).

Simon (after David pointed out that My machines already lists the machines remote access finds): "use the existing
top tab ... add in the extra functionality we have rather than reinvent ... slide out panels like we do in scenes
... the boot screen replaces the details panel ... naming a machine yourself should mark it as Confirmed".

Mixed into the ``shellx`` service beside :class:`.shellx_machines.MachinesMixin`.  It adds:

* ``shellx.netlook``: the pinball machines PAD can't read (stock code: recognised by the name they announce or their
  network card's maker, :mod:`..core.net_look`), the router, and every other device.  A machine recognised once is
  remembered by its network card, so one that misses a look stays listed; the owner's name for it makes it
  Confirmed; one the owner says is no machine stays off the list.
* ``shellx.msurvey``: the SD card of a machine that lets this computer in - its boot menu, each item's space, the
  partitions (:mod:`..core.machine_survey`, read only; :mod:`.machine_card_view` puts it in words).
"""

import logging
import threading
import time

from . import compat
from .rpc import rpc

log = logging.getLogger(__name__)

#: settings.json keys: the owner's names for machines PAD can't read, the machines recognised before, and the
#: devices the owner said are not machines - all keyed by network card (``aa:bb:..``)
NAMES_KEY = "netmach_names"
SEEN_KEY = "netmach_seen"
HIDDEN_KEY = "netmach_hidden"

STOCK_NOTE = "Stock code: PAD can't read its card over the network."


def _rank(rec):
    """A reading of a machine that says more than another: its own name beats a guess from its maker."""
    return (0 if rec.get("kind", "").endswith("?") or rec.get("label", "").startswith("Possibly") else 1,
            1 if rec.get("name") else 0)


def stock_rows(devs, seen, names, hidden, known=(), now=None):
    """The machines PAD can't read, for the page, and the updated *seen* record.

    *devs*: :func:`core.net_look.look`'s devices; *known*: addresses of the machines that let this computer in (on
    the page already).  -> ``(stock rows, other devices, seen)``."""
    from ..core import net_look
    now = now or time.strftime("%Y-%m-%d %H:%M")
    seen = {k: dict(v) for k, v in (seen or {}).items()}
    here, stock, other = set(), [], []
    for d in devs:
        if d["address"] in known:
            continue
        mac = d.get("mac") or ""
        if d["kind"] in ("other", "padcard") or not mac:
            if d["kind"] == "padcard":
                stock.append(dict(d, mac=mac))
            else:
                other.append(d)
            continue
        if mac in (hidden or {}):
            other.append(dict(d, label=net_look.describe_other(d)))
            continue
        here.add(mac)
        rec = dict(address=d["address"], kind=d["kind"], label=d["label"], why=d.get("why", ""),
                   maker=d.get("maker", ""), name=d.get("name", ""), seen=now)
        old = seen.get(mac)
        if old and _rank(old) > _rank(rec):
            rec.update(kind=old["kind"], label=old["label"], why=old["why"], name=old.get("name", ""))
        seen[mac] = rec
        stock.append(dict(rec, mac=mac))
    for mac, rec in seen.items():
        if mac in here or mac in (hidden or {}) or rec.get("address") in known:
            continue
        stock.append(dict(rec, mac=mac, missing=True))
    rows = []
    for d in stock:
        mac = d.get("mac") or ""
        own = (names or {}).get(mac, "") if mac else ""
        sure = d["kind"] not in ("stern3?",) and not d["label"].startswith("Possibly")
        rows.append(dict(
            address=d["address"], mac=mac, title=own or d["label"], label=d["label"], kind=d["kind"],
            confirmed=bool(own), sure=sure or bool(own), why=d.get("why", ""),
            maker=net_look.short_maker(d.get("maker")), name=d.get("name") or "",
            missing=bool(d.get("missing")), last=d.get("seen", ""),
            note=("Its card has remote access, but not for this computer." if d["kind"] == "padcard" else STOCK_NOTE)))
    rows.sort(key=lambda r: tuple(int(x) for x in r["address"].split(".")))
    others = [dict(address=d["address"], label=d.get("label") or net_look.describe_other(d),
                   maker=net_look.short_maker(d.get("maker")), name=d.get("name") or "") for d in other]
    return rows, others, seen


class NetLookMixin:
    """Needs ``self.app``, ``self.ctx``, ``self.set`` and MachinesMixin's ``_mach_settings`` / ``_mach_save``."""

    def _netlook_init(self):
        self._nl_looking = False
        self._nl_looked = ""
        self._nl_devs = []
        self._nl_router = None
        self._nl_known = set()
        self._survey = {}               # address -> the view of its card (machine_card_view.view)
        self._surveying = ""
        self._survey_note = {}

    # -- the settings this keeps ------------------------------------------------------------------------------
    def _nl_pref(self, key):
        s = self._mach_settings() or {}
        got = s.get(key)
        return dict(got) if isinstance(got, dict) else {}

    def _nl_put(self, key, value):
        s = self._mach_settings()
        if s is None:
            return
        s[key] = value
        self._mach_save()

    # -- the look over the network ----------------------------------------------------------------------------
    def _netlook_run(self):
        """Look over the home network (about 12 s, off the loop): the machines PAD can't read and the router."""
        if self._nl_looking:
            return False
        self._nl_looking = True
        self._netlook_set()
        loop = self.ctx.loop

        def work():
            from ..core import machine_scan, net_look, pad_ssh_key
            known = {m["address"] for m in pad_ssh_key.machines()}
            try:
                said = {a["address"] for a in machine_scan.announced()}
            except Exception:                           # noqa: BLE001
                said = set()
            try:
                devs, router = net_look.look(pad_addresses=said | known)
            except Exception:                           # noqa: BLE001 - the page says nothing new, never raises
                log.exception("look over the network")
                devs, router = [], None
            loop.post(self._netlook_done, devs, router, known)
        threading.Thread(target=work, name="pad-machines-netlook", daemon=True).start()
        return True

    def _netlook_done(self, devs, router, known):
        self._nl_looking = False
        self._nl_looked = time.strftime("%H:%M")
        self._nl_devs = devs
        self._nl_known = set(known)
        if router is not None:
            self._nl_router = router
        _rows, _others, seen = stock_rows(devs, self._nl_pref(SEEN_KEY), self._nl_pref(NAMES_KEY),
                                          self._nl_pref(HIDDEN_KEY), known)
        self._nl_put(SEEN_KEY, seen)
        self._netlook_set()

    def _netlook_set(self):
        rows, others, _seen = stock_rows(self._nl_devs, self._nl_pref(SEEN_KEY), self._nl_pref(NAMES_KEY),
                                         self._nl_pref(HIDDEN_KEY), self._nl_known)
        self.set(netlook={"looking": self._nl_looking, "looked": self._nl_looked, "stock": rows,
                          "devices": others, "router": self._nl_router,
                          "count": len(self._nl_devs) + (1 if self._nl_router else 0)})

    @rpc
    def machines_look(self):
        """Look over the network again for the machines PAD can't read, the router and every other device."""
        return self._netlook_run()

    @rpc
    def machines_name_stock(self, mac, name=None):
        """The owner's name for a machine PAD can't read: named, it is Confirmed ("" takes the name off)."""
        if not mac:
            return False
        names = self._nl_pref(NAMES_KEY)
        if name is None:
            row = next((r for r in (self.get("netlook") or {}).get("stock", []) if r.get("mac") == mac), {})
            name = compat.simpledialog.askstring(
                "Name this machine", "A name for the machine at %s (yours to choose). Naming it confirms it is a "
                "pinball machine." % (row.get("address") or "this address"), initialvalue=names.get(mac, ""))
            if name is None:
                return False
        name = (name or "").strip()[:60]
        if name:
            names[mac] = name
        else:
            names.pop(mac, None)
        self._nl_put(NAMES_KEY, names)
        self._netlook_set()
        return True

    @rpc
    def machines_not_a_machine(self, mac, on=True):
        """The owner says the device with network card *mac* is not a pinball machine: it stays off the list
        (*on* False puts it back)."""
        if not mac:
            return False
        hidden = self._nl_pref(HIDDEN_KEY)
        if on:
            hidden[mac] = time.strftime("%Y-%m-%d")
            names = self._nl_pref(NAMES_KEY)
            if names.pop(mac, None) is not None:
                self._nl_put(NAMES_KEY, names)
        else:
            hidden.pop(mac, None)
        self._nl_put(HIDDEN_KEY, hidden)
        self._netlook_set()
        return True

    # -- a machine's SD card (the slide-out's Boot screen) ---------------------------------------------------
    def _survey_set(self):
        self.set(msurvey={"views": dict(self._survey), "reading": self._surveying,
                          "notes": dict(self._survey_note)})

    @rpc
    def machines_read_card(self, address):
        """Read the SD card of the machine at *address* (a few seconds, off the loop; nothing on it changes)."""
        address = (address or "").strip()
        if not address or self._surveying:
            return False
        self._surveying = address
        self._survey_note.pop(address, None)
        self._survey_set()
        loop = self.ctx.loop

        def work():
            from ..core import machine_survey, pad_ssh_key, remote_send
            from .machine_card_view import _art_dir, view
            shown, note = None, ""
            try:
                m = remote_send.connect(address)
                try:
                    facts = machine_survey.survey(m, art_dir=_art_dir(address))
                finally:
                    m.close()
                shown = view(facts, address)
                pad_ssh_key.set_build(address, facts.get("build"))      # PAD-2443: what it runs, kept
            except remote_send.Unreachable as e:
                note = "%s Is it switched on and finished starting up?" % e
            except Exception as e:                      # noqa: BLE001 - said on the page, never raised
                note = "Couldn't read the machine's card: %s" % (str(e) or e.__class__.__name__)
            loop.post(self._card_read, address, shown, note)
        threading.Thread(target=work, name="pad-machines-card", daemon=True).start()
        return True

    def _card_read(self, address, shown, note):
        self._surveying = ""
        if shown is not None:
            self._survey[address] = shown
            if hasattr(self, "_mach_remember_waiting"):
                self._mach_remember_waiting(address, shown)     # PAD-2215: still offered after a restart
        if note:
            self._survey_note[address] = note
        self._survey_set()
        if shown is not None and getattr(self, "_mach_last", None) and hasattr(self, "_machines_set"):
            self._machines_set()    # PAD-2208: an update waiting on the machine offers Update to on its row
