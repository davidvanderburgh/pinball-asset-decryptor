"""The operator's report of a machine of My machines (PAD-2603): games played, ball times, coins and the rest of its
audits, now and over time (:mod:`..core.machine_audits`).

Mixed into the ``shellx`` service beside :class:`.shellx_machines.MachinesMixin`; the page half is
``static/js/machine_report.js``.

``shellx.audits``::

    {"id": row id, "name": its name, "busy": "" | "open" | "read", "note": str, "kind": "" | "err" | "warn",
     "sources": [{"value", "label"}] (a row's machines and their games), "source": value, "span": key,
     "spans": [{"value", "label"}], "can_read": bool, "page": core.machine_audits.build() or None}
"""
import logging
import re
import threading

from .rpc import rpc

log = logging.getLogger(__name__)


class AuditsMixin:
    """Needs MachinesMixin's ``_mach``, ``_mach_settings``, ``_backup_target``, and ``self.ctx``, ``self.window``."""

    def _audits_init(self):
        self._aud_token = 0
        self._aud_card = ("", "")
        self.set(audits=None)

    def _audit_sources(self, mid):
        """``[(network machine, title)]`` that have readings, and every machine the row stands for."""
        from ..core import machine_audits, machine_backups
        m = self._mach(mid)
        nets = machine_backups.for_game(machine_backups.game_key(m)) if m is not None else []
        out = []
        for net in nets:
            machine_audits.seed(net["id"])
            out += [(net, t) for t in machine_audits.titles(net["id"])]
        return nets, out

    @rpc
    def machines_report(self, mid):
        """Open the report of a row's machine."""
        m = self._mach(mid)
        if m is None:
            return False
        from ..core import machine_audits
        self._aud_card = (m.get("manufacturer") or "", m.get("card") or "")
        self.set(audits={"id": mid, "name": m.get("name") or "the machine", "busy": "open", "note": "", "kind": "",
                         "sources": [], "source": "", "span": "week", "can_read": False, "page": None,
                         "spans": [{"value": k, "label": w} for k, _d, w in machine_audits.SPANS]})
        self._audits_build(learn=True)
        return True

    @rpc
    def machines_report_close(self):
        self._aud_token += 1
        self.set(audits=None)
        return True

    @rpc
    def machines_report_pick(self, source=None, span=None):
        """Another of the row's games or machines, or another period."""
        a = self.get("audits")
        if not a:
            return False
        self.set(audits={**a, "source": a["source"] if source is None else source,
                         "span": a["span"] if span is None else span})
        self._audits_build()
        return True

    def _audits_build(self, learn=False, **said):
        """Read the history off the loop and show it; *said*: fields of the state to change with it."""
        a = self.get("audits")
        if not a:
            return
        self._aud_token += 1
        token, mid, span, source, card = self._aud_token, a["id"], a["span"], a["source"], self._aud_card

        def work():
            from ..core import machine_audits
            got = {}
            try:
                if learn:
                    machine_audits.learn(*card)
                nets, have = self._audit_sources(mid)
                many = len({n["address"] for n, _t in have}) > 1
                keys = ["%s/%s" % (n["id"], t) for n, t in have]
                pick = source if source in keys else (keys[0] if keys else "")
                got = {"sources": [{"value": k, "label": machine_audits.label(card[0], t) + (" at " + n["address"] if many else "")}
                                   for k, (n, t) in zip(keys, have)],
                       "source": pick, "can_read": bool(nets), "page": None}
                if pick:
                    net, title = have[keys.index(pick)]
                    got["page"] = machine_audits.build(card[0], net["id"], title, span)
            except Exception as e:                      # noqa: BLE001 - said in the window
                log.exception("machine report")
                got = {"note": "Couldn't open the report: %s" % e, "kind": "err"}
            self.ctx.loop.post(self._audits_show, token, {**said, **got})
        threading.Thread(target=work, name="pad-machine-report", daemon=True).start()

    def _audits_show(self, token, got):
        a = self.get("audits")
        if a and token == self._aud_token:
            self.set(audits={**a, "busy": "", **got})

    def _audits_changed(self):
        """A backup was taken while the report is open: show what it read."""
        a = self.get("audits")
        if a and not a["busy"]:
            self._audits_build()

    @rpc
    def machines_report_read(self):
        """Read the machine now: a settings backup, which only reads (the game goes on)."""
        from ..core import machine_backups
        a = self.get("audits")
        if not a or a["busy"]:
            return False
        _m, net = self._backup_target(a["id"])
        chosen = a["source"].split("/")[0]
        net = next((n for n in machine_backups.known() if n["id"] == chosen), net)
        if net is None:
            return False
        keep = machine_backups.keep_of(self._mach_settings() or {})
        self.set(audits={**a, "busy": "read", "note": "", "kind": ""})

        def work():
            note, kind = "", ""
            try:
                machine = machine_backups._connect(net["address"])
                try:
                    machine_backups.take(machine, net["id"], keep, force=True, why="by hand", address=net["address"])
                finally:
                    machine.close()
            except Exception as e:                      # noqa: BLE001 - said, never raised into the page
                note, kind = "Couldn't read %s: %s" % (a["name"], e), "err"
            self.ctx.loop.post(self._audits_read, a["id"], note, kind)
        threading.Thread(target=work, name="pad-machine-report-read", daemon=True).start()
        return True

    def _audits_read(self, mid, note, kind):
        self._machines_refresh()                        # the backup it took is on the row too
        a = self.get("audits")
        if a and a["id"] == mid:
            self._audits_build(learn=True, note=note, kind=kind)

    @rpc
    def machines_report_save(self):
        """Save the report on screen as a CSV file."""
        from ..core import machine_audits
        a = self.get("audits")
        page = a and a.get("page")
        if not page:
            return False
        path = self.window.ask_save("machine_report", "Save the report",
                                    initialfile="%s-report-%s.csv" % (re.sub(r"[^\w.-]+", "_", page["game"]), page["read"][:10]),
                                    filetypes=[("CSV file", "*.csv"), ("All files", "*.*")], defaultextension=".csv")
        if not path:
            return False
        try:
            with open(path, "w", encoding="utf-8-sig", newline="") as f:
                f.write(machine_audits.to_csv(page))
        except OSError as e:
            self.window.toast("Couldn't save the report: %s" % e, "error", ms=9000)
            return False
        self.window.append_log("Saved the report to %s" % path, "success")
        self.window.toast("Saved the report to %s" % path, "success", ms=6000)
        return True
