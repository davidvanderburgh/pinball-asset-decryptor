"""The service log of a machine of My machines (PAD-2716): what was done to it, how long each job lasts and what is due
(:mod:`..core.service_log`).

Mixed into the ``shellx`` service beside :class:`.shellx_machines.MachinesMixin`; the page half is
``static/js/machine_service.js``.  A machine's key is the smart plug's: a row's id, ``net:<address>`` or ``own:<id>``.

``shellx.service_due``::  ``{key: {"chip": words for its row, "jobs": [what is due, in words]}}``

``shellx.service``::

    {"id": key, "name": str, "busy": "" | "open" | "read", "note": str, "kind": "" | "err", "today": "2026-12-31",
     "auto": bool (the count is the machine's own), "plays": str, "when": when that count is from, "reset": what the
     machine's own counter says when that differs, "can_read": bool, "why": why there is no automatic count,
     "jobs", "log": core.service_log.page()}
"""
import datetime
import logging
import threading
import time

from . import compat
from .rpc import rpc

log = logging.getLogger(__name__)

TWO = "PAD found several machines of this game and can't tell which one this is. Set up remote access from More on its row."


class ServiceMixin:
    """Needs MachinesMixin's ``_mach_last``, ``_mach_settings``, ``_net`` and ``power``, and ``self.ctx``, ``self.window``."""

    def _service_init(self):
        self._srv_token = self._srv_doing = 0
        self._srv_looking = self._srv_again = False
        self.set(service=None, service_due={})

    # -- which machine ------------------------------------------------------------------------------------------
    def _service_machines(self):
        """``{key: {"name", "address", "game", "mfr", "report"}}`` of everything on My machines.  UI loop."""
        rows, _on, network = self._mach_last
        out = {r["id"]: {"name": r.get("name") or r.get("title") or "", "address": r.get("address") or "",
                         "game": r.get("game") or "", "mfr": r.get("mfr") or "", "report": bool(r.get("report"))}
               for r in rows}
        for n in network:
            out["net:" + n["address"]] = {"name": n.get("name") or n.get("title") or "", "address": n["address"],
                                          "game": n.get("game") or "", "mfr": "", "report": True}
        for key, one in self.power.store.machines.items():
            if key not in out:
                out[key] = {"name": one.get("name") or "", "address": "", "game": "", "mfr": "", "report": False}
        return out

    @staticmethod
    def _service_net(m):
        """``(network machine, why there is none)`` of one of :meth:`_service_machines`: the one at its address, else the
        only one that runs its game."""
        from ..core import machine_backups
        if not m["report"]:
            return None, ""
        if m["address"]:
            at = [n for n in machine_backups.known() if n["address"] == m["address"]]
            if at:
                return at[0], ""
        same = machine_backups.for_game(m["game"]) if m["game"] else []
        return (same[0], "") if len(same) == 1 else (None, TWO if same else "")

    @staticmethod
    def _service_count(m, net, day=None):
        """The machine's own count of its plays, or None.  *day*: also what it was at the end of that day."""
        from ..core import machine_audits, machine_backups, machine_care
        if net is None:
            return None
        mfr = m["mfr"]
        if not mfr:                                     # found on the network: its backups say whose it is
            kept = machine_backups.kept(net["id"])
            mfr = machine_care._maker_of(machine_care.read_backup(kept[0]["path"])[0]) if kept else "stern"
        end = None
        if day is not None:
            end = time.mktime((day + datetime.timedelta(days=1)).timetuple())
        return machine_audits.plays(mfr, net["id"], end)

    # -- what is due, on every row ------------------------------------------------------------------------------
    def _service_look(self):
        """Work out again what is due on every machine, off the loop, and tell the owner's phone what is new."""
        if self._srv_looking:
            self._srv_again = True                      # its rows are older than what just changed
            return
        if not self._mach_loaded:
            return
        self._srv_looking = True
        machines = self._service_machines()
        alerts = getattr(getattr(self._net(), "phone", None), "alerts", None)

        def work():
            due = {}
            try:
                due = self._service_find(machines, alerts)
            except Exception:                           # noqa: BLE001 - looked at again at the next pass
                log.exception("service log: what is due")
            self.ctx.loop.post(self._service_looked, due)
        threading.Thread(target=work, name="pad-service-log", daemon=True).start()

    def _service_find(self, machines, alerts):
        from ..core import pad_ssh_key, service_log
        service_log.follow({m["address"]: k for k, m in machines.items() if m["address"] and not k.startswith("net:")},
                           {m["address"]: list(m.get("host_key") or ()) for m in pad_ssh_key.machines()})
        out, kept = {}, set(service_log.keys())
        for key in [k for k in machines if k in kept]:
            try:
                got = self._service_count(machines[key], self._service_net(machines[key])[0])
                data = service_log.read(key, got)
            except Exception:                           # noqa: BLE001 - one machine doesn't hide the others
                log.exception("service log of %s", key)
                continue
            jobs = service_log.due(data)
            if not jobs:
                continue
            out[key] = {"chip": service_log.chip(jobs), "jobs": [service_log.NAMES[j] for j in jobs]}
            news = [j for j in jobs if not data["jobs"][j]["told"]]
            if news and alerts is not None and alerts.service(machines[key]["name"] or "Your machine",
                                                              [service_log.NAMES[j] for j in news]):
                service_log.told(key, news)
        return out

    def _service_looked(self, due):
        self._srv_looking = False
        self.set(service_due=due)
        s = self.get("service")
        if s and not s["busy"] and not self._srv_doing:  # a change under way shows itself, with what it has to say
            self._service_build()                       # a backup may have read a new count
        if self._srv_again:
            self._srv_again = False
            self._service_look()

    # -- the window ---------------------------------------------------------------------------------------------
    @rpc
    def machines_service(self, key):
        """Open the service log of a machine."""
        m = self._service_machines().get(key)
        if m is None:
            return False
        self.set(service={"id": key, "name": m["name"] or "the machine", "busy": "open", "note": "", "kind": "", "auto": False,
                          "plays": "", "when": "", "reset": "", "can_read": False, "why": "", "jobs": [], "log": [],
                          "today": datetime.date.today().isoformat()})
        self._service_build()
        return True

    @rpc
    def machines_service_close(self):
        self._srv_token += 1
        self.set(service=None)
        return True

    def _service_build(self, do=None, **said):
        """Show the machine's log, after *do(key, machine, network machine)* when given, off the loop."""
        s = self.get("service")
        m = self._service_machines().get(s["id"]) if s else None
        if m is None:
            return
        self._srv_token += 1
        token, key = self._srv_token, s["id"]
        self._srv_doing += do is not None

        def work():
            from ..core import service_log
            got = {}
            try:
                net, why = self._service_net(m)
                if do is not None:
                    try:
                        do(key, m, net)
                    except (ValueError, OSError, service_log.Unreadable) as e:
                        got = {"note": str(e), "kind": "err"}
                count = self._service_count(m, net)
                data = service_log.read(key, count)
                got = {**self._service_view(data, count), "can_read": net is not None, "why": why, **got}
            except Exception as e:                      # noqa: BLE001 - said in the window
                log.exception("service log")
                got = {"note": str(e) if isinstance(e, service_log.Unreadable) else "Couldn't open the service log: %s" % e,
                       "kind": "err"}
            self.ctx.loop.post(self._service_show, key, token, {**said, **got}, do is not None)
        threading.Thread(target=work, name="pad-service-log-page", daemon=True).start()

    @staticmethod
    def _service_view(data, count):
        from ..core import service_log
        jobs, lines = service_log.page(data)
        now = data["count"]
        if now is None and count:                       # nothing logged yet: its count is known all the same
            now = {"total": count["raw"], "raw": count["raw"], "src": "auto:", "at": count["until"]}
        out = {"jobs": jobs, "log": lines, "auto": False, "plays": "", "when": "", "reset": ""}
        if now:
            out.update(auto=now["src"] != "typed", plays=format(now["total"], ","),
                       when=time.strftime("%Y-%m-%d %H:%M", time.localtime(now["at"])),
                       reset=format(now["raw"], ",") if now["raw"] != now["total"] else "")
        return out

    def _service_show(self, key, token, got, changed):
        self._srv_doing -= changed
        s = self.get("service")
        if s and token == self._srv_token:
            self.set(service={**s, "busy": "", "today": datetime.date.today().isoformat(), **got})
        elif s and s["id"] == key and changed and got.get("note"):
            self.set(service={**s, "note": got["note"], "kind": got["kind"]})      # the next change is under way already
        if changed:
            self._service_look()                        # the row's reminder

    def _service_do(self, do):
        s = self.get("service")
        if not s or s["busy"]:
            return False
        self.set(service={**s, "note": "", "kind": ""})
        self._service_build(do)
        return True

    @rpc
    def machines_service_done(self, job, day=None, note="", plays=None):
        """The owner did *job* on *day*.  *plays*: what the machine showed then, for one whose count is typed."""
        from ..core import service_log

        def do(key, m, net):
            service_log.done(key, job, day, note, plays, self._service_count(m, net, service_log.day_of(day)))
        return self._service_do(do)

    @rpc
    def machines_service_every(self, job, plays, months):
        """How many plays or months *job* lasts; both empty: no reminder."""
        from ..core import service_log
        return self._service_do(lambda key, m, net: service_log.set_every(key, job, plays, months,
                                                                          got=self._service_count(m, net)))

    @rpc
    def machines_service_plays(self, plays):
        """The number of plays the owner read off the machine."""
        from ..core import service_log

        def do(key, m, net):
            service_log.read(key, self._service_count(m, net))
            service_log.typed(key, plays)
        return self._service_do(do)

    @rpc
    def machines_service_undo(self, entry):
        """Take a line out of the log."""
        from ..core import service_log
        s = self.get("service") or {}
        line = next((e for e in s.get("log") or () if e["id"] == entry), None)
        if line is None or not compat.messagebox.askyesno(
                "Service log", "Take \"%s\" on %s out of the log?" % (line["name"], line["day"])):
            return False
        return self._service_do(lambda key, _m, _net: service_log.remove(key, entry))

    @rpc
    def machines_service_read(self):
        """Read the machine's count now: a settings backup, which only reads (the game goes on)."""
        from ..core import machine_backups
        s = self.get("service")
        m = self._service_machines().get(s["id"]) if s and not s["busy"] else None
        if m is None:
            return False
        keep = machine_backups.keep_of(self._mach_settings() or {})
        self.set(service={**s, "busy": "read", "note": "", "kind": ""})

        def work():
            note = ""
            try:
                net, _why = self._service_net(m)
                if net is None:
                    raise OSError("PAD has no remote access to it.")
                machine = machine_backups._connect(net["address"])
                try:
                    machine_backups.take(machine, net["id"], keep, force=True, why="by hand", address=net["address"])
                finally:
                    machine.close()
            except Exception as e:                      # noqa: BLE001 - said, never raised into the page
                note = "Couldn't read %s: %s" % (s["name"], e)
            self.ctx.loop.post(self._service_was_read, s["id"], note)
        threading.Thread(target=work, name="pad-service-log-read", daemon=True).start()
        return True

    def _service_was_read(self, key, note):
        s = self.get("service")
        if s and s["id"] == key:
            self._service_build(note=note, kind="err" if note else "")
        self._machines_refresh()                        # the backup it took is on the row too, and what is due

    # -- a machine that is taken off My machines ----------------------------------------------------------------
    def machine_goes(self, key):
        """What else goes with the machine, for the question before it is taken off."""
        from ..core import service_log
        out = (" Its smart plug and schedule are forgotten too." if self.power.has(key) else "") + \
            (" Its service log is deleted too." if service_log.has(key) else "")
        return "\n\n" + out.strip() if out else ""

    def service_drop(self, key):
        from ..core import service_log
        try:
            service_log.drop(key)
        except OSError as e:
            self.window.append_log("The service log could not be deleted: %s" % e, "error")
        self._service_look()
