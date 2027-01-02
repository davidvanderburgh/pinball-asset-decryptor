"""My machines on the picker's home (PAD-783): the owner's machines, the
card and project of each, and whether the manufacturer has newer code.

Mixed into the ``shellx`` service; the page half is ``MyMachines`` in
``static/js/shell.js``.  The records are :mod:`..core.machines` (settings),
the card's words come from its fingerprint (:mod:`..core.lineage`), and the
"1.17 is out" line from :mod:`..core.code_watch`, which reads the
manufacturer's public game-code page at most once a day while the owner has
a machine of that make and the check is on.  Nothing is ever downloaded:
the row links to the page.

``shellx.machines``::

    {"rows": [...], "watch": bool, "watch_text": str, "checking": bool,
     "open": bool (PAD-1585: its own page, from the top bar), "network": [...] (machines remote access found
     that no row runs), "newer_count": int,
     "remote": address whose Remote panel is open ("" none; PAD-1632), "buttons": [[key, label], ...]}

PAD-1632 (David: "I should be able to see the remote access controls here easily (to see the screen, data, etc.
like on the remote access screen) without having to make or load a project"): a machine's row opens a Remote panel
- its screen, its status, its logs, its settings and a restart - right on the page.  The panel is the Network
tab's own service (``network.*``, tabs/network.py) pointed at that machine; nothing is done twice.
"""

import datetime
import logging
import os
import threading
import time

from . import compat
from .power_host import PowerHost
from .rules_host import RulesHost
from .rpc import rpc
from .shellx_common import human_size, off_loop, reveal_in_file_manager

log = logging.getLogger(__name__)

#: How often the loop looks whether a daily check is due (ms).
WATCH_TICK_MS = 3600 * 1000
#: The first look, after the app has settled (ms).
WATCH_FIRST_MS = 20 * 1000
#: PAD-1588: how often the machines on the network are looked at for a settings backup (ms), and the first look
BACKUP_TICK_MS = 30 * 60 * 1000
BACKUP_FIRST_MS = 90 * 1000

ADD_TITLE = "Pick the card image or update file your machine runs"


def card_types():
    """The picker's file types: every manufacturer's that lists machines
    (PAD-787), then all of them, then any file."""
    from ..core import machines
    types = [t for k in machines.kinds().values() for t in k["types"]]
    every = " ".join(sorted({p for _l, pats in types for p in pats.split()}))
    return ([("Machine files", every)] if every else []) + types + \
        [("All files", "*.*")]


def not_a_card():
    """The message for a file no manufacturer's printer can read."""
    from ..core import machines
    # PAD-2128: nine makers' "what"s made one sentence too long to read;
    # name the makers instead
    makers = sorted({k["maker"] for k in machines.kinds().values()},
                    key=lambda m: (m != "Stern", m.lower()))
    if len(makers) > 1:
        makers = ", ".join(makers[:-1]) + " and " + makers[-1]
    else:
        makers = "".join(makers) or "Stern"
    return ("This file isn't one PAD can read the game and build of.\n\n"
            "Pick the file your machine runs: its SD card image, install ISO "
            "or update file. PAD reads files from %s." % makers)


class MachinesMixin:
    """Needs ``self.app``, ``self.window``, ``self.ctx``, ``self.set``,
    ``self.get`` and ``self.open_link``."""

    def _machines_init(self):
        self._mach_token = 0
        self._mach_looking, self._mach_unread = False, set()    # PAD-2483: cards being read for their games
        self._mach_checking = False
        self._mach_open = False
        self._mach_last = ([], False, [])
        self._mach_online = {}          # PAD-1585: address -> True (answers now) / False; absent = not checked yet
        self._mach_probing = False
        self._mach_finding = False      # PAD-1627: the page's own look over the network
        self._mach_find = {"pct": 0, "note": "", "kind": ""}
        self._mach_found_once = False
        self._mach_remote = None        # PAD-1632: the address whose Remote panel is open; None = never chosen
        # Simon (2026-12-13): the Remote panel is a slide-out showing "details" or the "boot" screen of the card
        self._mach_remote_view = "boot"          # Simon (2026-12-13): "default to boot screen ... more relevant to a modder"
        self._mach_looked_once = False
        self._mach_loaded = False       # PAD-2475: the rows were read once: one that comes later was added or found
        self._mach_builds_read = set()  # PAD-2443: addresses whose running build was read since they came on
        self._mach_reading = False
        self._mach_check_after = False
        self._mach_sends = 0
        self._maker_get_init()
        if hasattr(self, "_netlook_init"):
            self._netlook_init()
        self.set(machines={"rows": [], "loaded": False, "watch": False, "watch_text": "",
                           "checking": False, "open": False, "network": [], "newer_count": 0,
                           "online": {}, "finding": False, "find_pct": 0, "find_note": "",
                           "find_kind": "", "remote": "", "buttons": []})
        self.ctx.loop.after(0, self._machines_refresh)
        self.ctx.loop.after(WATCH_FIRST_MS, self._machines_tick)
        self._backing_up = False
        self._mach_restoring = 0        # PAD-2601: a restore under way: the machine's power stays on
        self.power = PowerHost(self)
        self.rules = RulesHost(self)    # PAD-2777
        self.ctx.loop.after(BACKUP_FIRST_MS, self._backup_tick)

    # -- state ---------------------------------------------------------------
    def _mach_settings(self):
        return getattr(self.app, "_settings", None)

    def _mach_save(self):
        try:
            self.app._save_settings()
        except Exception:                               # noqa: BLE001
            log.exception("save settings (machines)")

    def _machines_refresh(self):
        """Rebuild the rows off the loop (each row reads its projects'
        lineage files, which can sit on a slow or missing drive)."""
        from ..core import machines, project_registry
        settings = self._mach_settings()
        if settings is None:
            return
        rows = machines.entries(settings)
        folders = [e["folder"] for e in project_registry.entries(settings)]
        on = machines.watch_on(settings)
        self._mach_token += 1
        token = self._mach_token

        def work():
            try:
                built = [self._machine_row(m, folders) for m in rows]
            except Exception:                           # noqa: BLE001
                log.exception("My machines rows")
                built = []
            network = _network_machines()
            self.ctx.loop.post(self._machines_publish, token, built, on, network)

        threading.Thread(target=work, name="pad-machines", daemon=True).start()

    def _machines_publish(self, token, rows, on, network=()):
        if token != self._mach_token:
            return
        if on:
            self._tell_newer(rows)
        rows, unlinked = link_network(rows, network)
        rows = machine_runs(rows, network)
        # PAD-1627: which of a row's machines says where it is (the row offers to turn that on for one that
        # doesn't)
        says = {n["address"]: n["announces"] for n in network}
        for r in rows:
            r["announces"] = says.get(r.get("address"))
        self._mach_last = (rows, on, unlinked)
        self._mach_loaded = True
        self.power.follow(rows, unlinked)
        self.rules.follow(rows, unlinked)
        self._service_look()
        self._machines_set()
        if self._mach_open:
            self._machines_probe()
            self._machines_look()

    def _machines_look(self):
        """PAD-2483: read the games on the rows' cards that nobody has read yet, one file at a time, while the page
        is open; each row takes its names and pictures as they come."""
        from . import card_preview, multi_games
        if self._mach_looking or card_preview.rig_off():
            return
        want = [(r["mfr"], r["card"]) for r in self._mach_last[0]
                if r["card"] and not r["card_missing"] and not r["games"] and r["card"] not in self._mach_unread]
        if not want:
            return
        self._mach_looking = True

        def work():
            try:
                for mfr, card in want:
                    if not self._mach_open:
                        break
                    got = {}
                    platform = multi_games.platform_of(mfr, card)
                    if platform not in ("", "stern"):   # parity: dispatch, a Spike 2 card was read with its row
                        try:
                            got = multi_games.look(card, platform)
                        except Exception as e:          # noqa: BLE001 - the row keeps its plain icon
                            log.info("no games read from %s: %s", card, e)
                    self.ctx.loop.post(self._machines_looked, mfr, card, bool(got))
            finally:
                self.ctx.loop.post(self._machines_look_done)

        threading.Thread(target=work, name="pad-machine-games", daemon=True).start()

    def _machines_looked(self, mfr, card, many):
        self._mach_unread.add(card)     # asked: not again until the page opens again
        if not many:
            return
        games, art = _card_games(mfr, card)
        multi = _file_multi(mfr, card)
        rows = [dict(r, games=games, art=art, multi=multi or r["multi"]) if r["card"] == card else r
                for r in self._mach_last[0]]
        self._mach_last = (rows,) + tuple(self._mach_last[1:])
        self._machines_set()
        if multi and mfr != "stern":    # parity: Stern's version is its first image's, known without reading the games
            self._machines_refresh()    # PAD-2500: its version, and what is newer, come from the games just read

    def _machines_look_done(self):
        self._mach_looking = False
        if self._mach_open:
            self._machines_look()       # a machine added meanwhile

    def _mach_remember_waiting(self, address, shown):
        """PAD-2215: a card read of the machine at *address* keeps the update it holds (or that it holds none) on
        every row linked to it, so the row's Update to is still there after a restart."""
        from ..core import machines
        settings = self._mach_settings()
        if settings is None or not address:
            return
        keep = waiting_of(shown)
        last = getattr(self, "_mach_last", None)
        # rows with the address stored, and rows linked to the machine by its game (link_network)
        ids = {m["id"] for m in machines.entries(settings) if (m.get("address") or "") == address}
        ids |= {r["id"] for r in (last[0] if last else []) if r.get("address") == address}
        changed = False
        for mid in ids:
            changed = machines.set_waiting(settings, mid, keep) or changed
        if last:
            rows = [dict(r, waiting=keep) if r["id"] in ids else r for r in last[0]]
            self._mach_last = (rows,) + tuple(last[1:])
        if changed:
            self._mach_save()

    def _machines_set(self):
        from ..core import machine_backups, overnight, remote_buttons
        rows, on, unlinked = self._mach_last
        rows = machine_waiting(rows, getattr(self, "_survey", {}))
        settings = self._mach_settings() or {}
        self.set(machines={"rows": rows, "loaded": self._mach_loaded, "watch": on,
                           "watch_text": self._watch_text(rows, on, unlinked),
                           "checking": self._mach_checking,
                           "open": bool(self._mach_open), "network": unlinked,
                           "newer_count": sum(1 for r in rows + list(unlinked) if r.get("newer")),
                           "online": dict(self._mach_online),
                           "finding": bool(self._mach_finding), "find_pct": self._mach_find["pct"],
                           "find_note": self._mach_find["note"], "find_kind": self._mach_find["kind"],
                           # PAD-1632: the Remote panel open on the page, and the service buttons it offers
                           "remote": self._mach_remote if self._mach_remote in self._mach_addresses() else "",
                           "remote_view": self._mach_remote_view,
                           "buttons": remote_buttons.by_maker(),
                           # PAD-2553: the machines whose new code is built at night, and why one wasn't
                           "overnight": overnight.on(settings),
                           "overnight_offered": any(overnight.row_offered(r) for r in rows),
                           "overnight_text": self._overnight_text(rows, settings),
                           # PAD-1588: settings and score backups by themselves
                           "backup": {"auto": machine_backups.auto_on(settings),
                                      "keep": machine_backups.keep_of(settings),
                                      "busy": bool(getattr(self, "_backing_up", False)),
                                      "any": any(r.get("backup_machines") for r in rows)}})

    # -- the green light (PAD-1585): which machines answer on the network right now ------------------------
    def _mach_addresses(self):
        rows, _on, unlinked = self._mach_last
        return sorted({r["address"] for r in rows if r.get("address")} | {n["address"] for n in unlinked})

    def _machines_probe(self):
        """Ask every address the page shows whether its SSH server answers (the banner only, all at once, off
        the loop); the page shows a green light for those that do."""
        addresses = self._mach_addresses()
        if self._mach_probing:
            return
        self._mach_probing = True

        def work():
            from ..core import machine_scan
            got = {}
            # a screen capture (PAD_UI_CAPTURE) names its "online" machines: it has no machine to ask
            shot = (os.environ.get("PAD_SHOT_ONLINE") or "").split(",") \
                if os.environ.get("PAD_UI_CAPTURE") else None

            def one(a):
                if shot is not None:
                    got[a] = a in shot
                    return
                try:
                    got[a] = bool(machine_scan.online(a))
                except Exception:                       # noqa: BLE001
                    got[a] = False
            threads = [threading.Thread(target=one, args=(a,), daemon=True) for a in addresses]
            for t in threads:
                t.start()
            # PAD-1627: meanwhile the network is asked which PAD machines are on; one at an address (or with an
            # identity) this computer doesn't have it at is logged in to and remembered there, so the page
            # follows a machine the router moved within one check, with no sweep
            recs = []
            if shot is None and not self._mach_finding:
                try:
                    recs = machine_scan.news()
                except Exception:                       # noqa: BLE001
                    log.exception("machines that announce themselves")
            for t in threads:
                t.join(5)
            if any(r.get("lets_in") for r in recs):
                self.ctx.loop.post(self._machines_probed_news, recs)
            else:
                self.ctx.loop.post(self._machines_probed, got)

        threading.Thread(target=work, name="pad-machines-online", daemon=True).start()

    def _machines_probed_news(self, recs):
        self._mach_probing = False
        if not self._mach_finding:
            self._machines_found(recs, "")

    def _machines_probed(self, got):
        self._mach_probing = False
        self._mach_online = got
        self._machines_read_builds()
        # PAD-1632: the one machine that is on has its Remote panel open when the page comes up (until the owner
        # opens or closes one, which is then kept)
        if self._mach_open and self._mach_remote is None and not os.environ.get("PAD_UI_CAPTURE"):
            on = [a for a in self._mach_addresses() if got.get(a) is True]
            if len(on) == 1:
                self._remote_open(on[0])
        self._machines_set()
        # PAD-1627 (David: "I don't see my godzilla that is turned on right now"): a machine this computer knows
        # that doesn't answer at its address has most likely been given another by the router, so the network is
        # looked over for it, once per run by itself (Find my machines on the page does it whenever asked)
        if self._mach_open and not self._mach_found_once and not os.environ.get("PAD_UI_CAPTURE"):
            known = {n["address"] for n in _network_machines() if n["known"]}
            if any(got.get(a) is False for a in known):
                self._machines_find()

    # -- PAD-2443: the build each machine on the network runs, asked of the machine itself ------------------------
    def _machines_read_builds(self):
        """Log in once to each machine that is on and lets this computer in, and keep the build it says it runs.
        Asked again after a Send and after the machine was off."""
        self._mach_builds_read -= {a for a, on in self._mach_online.items() if on is False}
        sends = getattr(self.app, "_sends_ended", 0)
        if sends != self._mach_sends:
            self._mach_sends = sends
            self._mach_builds_read.clear()
        if self._mach_reading or os.environ.get("PAD_UI_CAPTURE") or getattr(self.app, "_send_active", False):
            return False
        from ..core import pad_ssh_key
        ask = [m["address"] for m in pad_ssh_key.machines()
               if self._mach_online.get(m["address"]) is True and m["address"] not in self._mach_builds_read
               and (m["host_key"] or m["game"])]
        if not ask:
            return False
        self._mach_reading = True
        self._mach_builds_read |= set(ask)

        def work():
            from ..core import machine_scan
            news = False
            for a in ask:
                try:
                    news = pad_ssh_key.set_build(a, machine_scan.probe(a)["build"]) or news
                except Exception:                       # noqa: BLE001 - asked again next time
                    log.exception("the build %s runs", a)
            self.ctx.loop.post(self._machines_builds_read, news)
        threading.Thread(target=work, name="pad-machines-builds", daemon=True).start()
        return True

    def _machines_builds_read(self, news):
        self._mach_reading = False
        after, self._mach_check_after = self._mach_check_after, False
        if self._machines_check(force=after):
            return                              # it shows the rows again itself
        if news:
            self._machines_refresh()

    # -- PAD-1627: Find my machines, from the page ------------------------------------------------------------
    def _machines_find(self):
        if self._mach_finding:
            return False
        self._mach_finding = True
        self._mach_found_once = True
        self._mach_find = {"pct": 0, "note": "Looking over your network for your machines…", "kind": ""}
        self._machines_set()
        loop = self.ctx.loop

        def progress(done, total):
            loop.post(self._machines_find_pct, int(done * 100 / total) if total else 0)

        def work():
            from ..core import machine_scan
            try:
                found, err = machine_scan.scan(progress=progress, careful=_find_careful), ""
            except Exception as e:                      # noqa: BLE001 - said on the page, never raised
                found, err = [], str(e) or e.__class__.__name__
            loop.post(self._machines_found, found, err)
        threading.Thread(target=work, name="pad-machines-find", daemon=True).start()
        return True

    def _machines_find_pct(self, pct):
        if self._mach_finding and pct != self._mach_find["pct"]:
            self._mach_find["pct"] = pct
            self._machines_set()

    def _machines_found(self, found, err):
        from ..core import machine_scan, machines
        before = {n["address"] for n in _network_machines()}
        try:
            ours, moved = machine_scan.remember(found)
        except Exception as e:                          # noqa: BLE001
            log.exception("remember found machines")
            ours, moved, err = [], {}, err or str(e)
        settings = self._mach_settings()
        if settings is not None and moved:
            # a row linked to the old address follows its machine to the new one
            for m in machines.entries(settings):
                if m.get("address") in moved:
                    machines.set_address(settings, m["id"], moved[m["address"]])
            self._mach_save()
        self._mach_finding = False
        self._mach_find = {"pct": 100, "kind": "err" if err else ("ok" if ours else ""),
                           "note": ("Couldn't look over the network: %s" % err) if err
                           else find_words(ours, moved, before, _network_machines())}
        # PAD-2475: a light keeps its last answer until the check after the refresh gives a new one, so the lights
        # that were on don't all go out and light again; what was known about an address a machine left is dropped
        self._mach_online = {a: on for a, on in self._mach_online.items() if a not in moved}
        self._machines_refresh()
        # Simon (2026-12-13): the sweep filled the neighbour table: the machines PAD can't read are looked for too
        if hasattr(self, "_netlook_run") and not os.environ.get("PAD_UI_CAPTURE"):
            self._netlook_run()

    @rpc
    def machines_find(self):
        """Find my machines: look over the home network for the machines that let this computer in, remember
        each (one at a new address is followed there) and light the ones that are on."""
        return self._machines_find()

    @rpc
    def machines_announce_on(self, address):
        """A machine whose card was set up before PAD-1627: put today's remote access start script on its card
        and start its announce, so it is found wherever the router puts it (core/network_apply
        .announce_to_machine).  The game goes on; the machine is not restarted."""
        from ..core import network_apply, remote_send
        found = next((n for n in _network_machines() if n["address"] == address), None)
        if found is None or getattr(self, "_mach_announcing", False):
            return False
        name = found["name"] or found["title"] or "the machine"
        if not compat.messagebox.askyesno(
                "Find this machine by itself",
                "Have %s (at %s) say where it is on your network?\n\nYour router gives the machine a new address "
                "whenever it likes. With this on, the machine tells PAD where it is each time it starts, so PAD "
                "finds it in a second without looking over the whole network.\n\nOne small file on the "
                "machine's card is replaced (PAD's own remote access start script). The game is not stopped and "
                "the machine is not restarted." % (name, address)):
            return False
        self._mach_announcing = True

        def work():
            try:
                machine = remote_send.connect(address)
                try:
                    res = network_apply.announce_to_machine(machine)
                finally:
                    machine.close()
                if res == "none":
                    text, kind = ("%s's system has no announce service, so nothing was changed: PAD keeps finding "
                                  "it by looking over the network." % name, "info")
                else:
                    text, kind = ("%s now says where it is: PAD finds it by itself, whatever address your router "
                                  "gives it." % name, "success")
            except Exception as e:                      # noqa: BLE001 - said, never raised into the page
                text, kind = "Couldn't turn that on for %s: %s" % (name, e), "error"
            self.ctx.loop.post(self._machines_announced, text, kind)
        threading.Thread(target=work, name="pad-machine-announce", daemon=True).start()
        return True

    def _machines_announced(self, text, kind):
        self._mach_announcing = False
        self.window.append_log(text, kind)
        self.window.toast(text, kind, ms=9000)
        self._machines_refresh()

    @rpc
    def machines_name_network(self, address, name=None):
        """The owner's name for a machine found on the network ("" puts the game's name back)."""
        from ..core import pad_ssh_key
        found = next((n for n in _network_machines() if n["address"] == address), None)
        if found is None:
            return False
        if name is None:
            name = compat.simpledialog.askstring(
                "Name this machine", "A name for the machine at %s (yours to choose):" % address,
                initialvalue=found["name"] or found["title"])
            if name is None:
                return False
        if name.strip() == found["title"]:
            name = ""
        pad_ssh_key.name_machine(address, name)
        self._machines_refresh()
        return True

    @rpc
    def machines_forget_network(self, address):
        """Take a machine found on the network off this computer's list (Find my machines finds it again when
        it is on and lets this computer in)."""
        from ..core import pad_ssh_key, remote_send
        if not any(n["address"] == address for n in _network_machines()):
            return False
        if not compat.messagebox.askyesno(
                "Forget machine", "Forget the machine at %s?\n\nNothing on the machine changes. Find my machines "
                "finds it again when it is on and lets this computer in.%s"
                % (address, self.machine_goes("net:" + address))):
            return False
        try:
            host, port = remote_send.parse_address(address)
            pad_ssh_key.forget_host(host, port)
        except Exception:                               # noqa: BLE001 - the list entry still goes
            pass
        pad_ssh_key.forget_machine(address)
        self.power.drop("net:" + address)
        self.service_drop("net:" + address)
        self._machines_refresh()
        return True

    # -- PAD-1632: the Remote panel of one machine, on the page -------------------------------------------------
    def _net(self):
        try:
            return self.window.service("network")
        except Exception:                               # noqa: BLE001 - no Network tab in this build
            return None

    def _remote_quiet(self):
        """Nothing keeps reading a machine nobody is looking at: the live view and the followed log stop."""
        net = self._net()
        if net is None:
            return
        try:
            net.stop_live()
            net.follow_log(False)
        except Exception:                               # noqa: BLE001
            log.exception("stop the remote panel's readers")

    def _remote_open(self, address, read=True):
        """Point the Network tab's service at *address* (it is also the machine Send to machine uses from now)
        and read its status once, when it is on."""
        from ..core import pad_ssh_key
        if not pad_ssh_key.select_machine(address):
            return False
        net = self._net()
        if net is not None:
            if net.get("address") != address:
                # another machine's screen, status and notes are not this one's
                self._remote_quiet()
                net.set(check="", check_kind="", care_status=[], care_note="", care_kind="", care_log="",
                        screen_path="", screen_note="", screen_kind="", buttons_note="", buttons_kind="",
                        buttons_need="")
            net._show_machine()
            if read and self._mach_online.get(address) is True and not os.environ.get("PAD_UI_CAPTURE"):
                net.machine_status()
        self._mach_remote = address
        return True

    @rpc
    def machines_remote(self, address, on=True, view=None):
        """Open (or close) the slide-out of the machine at *address*: one at a time.  Simon (2026-12-13): *view*
        "details" (the Remote panel: screen, status, logs...) or "boot" (its SD card: the boot screen, each item's
        space, the partitions - read the first time it is shown)."""
        address = (address or "").strip()
        if not on or not address:
            self._remote_quiet()
            self._mach_remote = ""
            self._machines_set()
            return True
        if view in ("details", "boot", "health"):     # Simon (2026-12-13): + Machine health
            self._mach_remote_view = view
        if address not in self._mach_addresses() or not self._remote_open(address):
            return False
        self._machines_set()
        if self._mach_remote_view == "boot" and hasattr(self, "machines_read_card") \
                and address not in getattr(self, "_survey", {}) and self._mach_online.get(address) is not False:
            self.machines_read_card(address)
        return True

    def _machines_online_tick(self):
        """While the page is open, the lights are checked again every :data:`ONLINE_EVERY_MS`."""
        if not self._mach_open:
            self._mach_online_ticking = False
            return
        self._machines_probe()
        self.ctx.loop.after(ONLINE_EVERY_MS, self._machines_online_tick)

    # -- the page (PAD-1585: its own place, from the top bar) ----------------------
    @rpc
    def machines_open(self):
        """My machines' own page; Getting started closes (one page over the app at a time)."""
        self._mach_open = True
        self._mach_unread.clear()
        if getattr(self, "_gs_open", False):
            self.getting_started_close()
        if getattr(self, "_games_open", False):
            self.games_close()
        self._machines_set()
        self._machines_refresh()
        # Simon (2026-12-13): the machines PAD can't read and the router, looked for once a session by itself
        # (Find my machines looks again); the ones seen before show straight away
        if hasattr(self, "_netlook_set"):
            self._netlook_set()
            self._survey_set()
            if not self._mach_looked_once and not os.environ.get("PAD_UI_CAPTURE"):
                self._mach_looked_once = True
                self._netlook_run()
        if not getattr(self, "_mach_online_ticking", False):
            self._mach_online_ticking = True
            self.ctx.loop.after(ONLINE_EVERY_MS, self._machines_online_tick)
        return True

    @rpc
    def machines_close(self):
        self._mach_open = False
        self._remote_quiet()
        self._machines_set()
        return True

    @rpc
    def machines_go_network(self, address=None, page="remote"):
        """The Network tab's Remote access page (set it up, Find my machine, Send an image) or another *page* of it
        (PAD-2273): the maker's of the row at *address*, with that machine the one it acts on (PAD-1632); Stern's
        with no address (the empty page)."""
        mfr, card = "stern", ""
        if address:
            from ..core import pad_ssh_key
            pad_ssh_key.select_machine(address)
            row = next((r for r in self._mach_last[0] if r.get("address") == address), None)
            mfr = (row or {}).get("mfr") or "stern"
            card = (row or {}).get("card") or ""
        if not self._enter(mfr, card):
            return False
        try:
            self.window.service("network").open_sub(page)
        except Exception:                               # noqa: BLE001
            return False
        return True

    @rpc
    def machines_go_health(self, address):
        """PAD-1791: the Network tab with the machine at *address* picked, and its Machine health page open."""
        if not address or not self.machines_go_network(address, "care"):
            return False
        svc = self.window.service("network")
        if svc is None or not hasattr(svc, "open_health"):
            return False
        self.ctx.loop.after(300, lambda: svc.open_health("machine"))
        return True

    @rpc
    def machines_go_check(self, address):
        """PAD-1793: the Network tab with the machine at *address* picked, and its Machine check run."""
        if not address or not self.machines_go_network(address, "care"):
            return False
        svc = self.window.service("network")
        if svc is None or not hasattr(svc, "open_check"):
            return False
        self.ctx.loop.after(300, lambda: svc.open_check("machine"))
        return True

    @rpc
    def machines_add_network(self, address):
        """A machine remote access found: the card image it runs is picked (My machines knows a machine by its
        card), and the machine is linked to *address*, so Update's Send to machine goes to it."""
        from ..core import machines
        found = next((n for n in _network_machines() if n["address"] == address), None)
        what = found["title"] if found and found.get("title") else "the machine"
        path = self._pick_card("Pick the card image %s at %s runs" % (what, address))
        if not path:
            return None
        # PAD-1627: a machine already named on the page keeps that name as its row's
        mid = self.machines_add(path, name=(found or {}).get("name") or None)
        if mid:
            machines.set_address(self.app._settings, mid, address)
            self._mach_save()
            self._machines_refresh()
        return mid

    def _tell_newer(self, rows):
        """Newer code for a machine is said once, wherever the owner is (the
        app opens into their last manufacturer, not the picker): a toast and
        a log line, then only the row's "is out" shows it."""
        from ..core import machines
        settings = self._mach_settings()
        if settings is None:
            return
        told = list(settings.get(machines.TOLD_KEY) or [])
        fresh = [r for r in rows if r["newer"]
                 and "%s:%s" % (r["id"], r["newer"]) not in told]
        if not fresh:
            return
        for r in fresh:
            text = ("%s has %s %s out; %s runs %s. My machines (top bar) "
                    "updates it, and links to %s."
                    % (r["maker"], r["title"], r["newer"], r["name"],
                       r["build"], r["page_words"]))
            self.window.append_log(text, "info")
            self.window.toast(text, "info", ms=12000)
            told.append("%s:%s" % (r["id"], r["newer"]))
        settings[machines.TOLD_KEY] = told[-200:]
        self._mach_save()

    def _machine_row(self, m, folders):
        from ..core import code_watch, machine_audits, machine_kinds, machines, maker_downloads
        from . import multi_games
        from .shellx_get import can_get
        info = self._release_info(m)
        mfr = m.get("manufacturer") or ""
        if info and mfr != "stern" and _file_multi(mfr, m.get("card") or ""):   # parity: Stern's is its first image's
            info = multi_games.release(mfr, m["card"], info)
        found = machines.projects_for(m, folders)
        # PAD-1632: no project joined by itself: the known projects of its game are offered to pick from
        same = [] if found else [f for f in machines.game_projects(m, folders) if os.path.isdir(f)]
        place = found[0][1] if found else None
        card = m.get("card") or ""
        row = {"id": m["id"], "name": m.get("name") or "",
               "mfr": mfr, "maker": machines.maker(mfr),
               "noun": machines.noun(mfr),
               "page_words": code_watch.page_words(mfr),
               "transfer": self._can_transfer(mfr),
               # parity: Stern's new code is a card image, with words of its own; the others' is their own file
               "shared_move": mfr != "stern",
               "title": (info or {}).get("title") or m.get("label") or "",
               "edition": (info or {}).get("edition") or "",
               "build": (info or {}).get("build") or "",
               "card": card, "card_name": os.path.basename(card),
               "card_missing": not os.path.isfile(card),
               "size": human_size(m["size"]) if m.get("size") else "",
               "lineage": machines.card_words(m, place),
               "project": found[0][0] if found else "",
               "project_name": os.path.basename(found[0][0]) if found else "",
               "project_missing": bool(found) and not os.path.isdir(found[0][0]),
               "more_projects": [f for f, _w, _l in found[1:]],
               # PAD-1632: how the project joined ("linked" by hand, "holds" the card file, else by fingerprint)
               "project_how": found[0][1][0] if found else "",
               "game_projects": [{"folder": f, "name": os.path.basename(f)} for f in same],
               "newer": "", "newer_url": "",
               # PAD-2446: PAD can download the maker's newer build itself
               "can_get": can_get(mfr, (info or {}).get("key") or ""),
               # PAD-2449: its updates mostly hold only what changed: Get, not a project moved onto one
               "patches": maker_downloads.patches(mfr),
               # PAD-2208: the card's build as numbers, to compare with an update the machine downloaded
               "version": list((info or {}).get("version") or []),
               # PAD-1585: the game it runs (to find it on the network) and the address remote access reaches it at
               "game": (info or {}).get("key") or "", "address": m.get("address") or "",
               # PAD-1585: Update on a multi-boot card updates every image of the game on it
               # parity: dispatch, a Spike 2 card is read here, another maker's file by what was kept of it
               "multi": os.path.isfile(card) and (_multi(card) if mfr == "stern" else _file_multi(mfr, card)),
               # PAD-2215: the update the machine was last seen holding (machine_waiting falls back to it)
               "waiting": m.get("waiting") or None,
               # PAD-2553: the update built overnight, waiting to be used
               "ready": self._ready_of(m)}
        # PAD-1632 (David: "I want this icon to be more informative ... if it's a multi-boot show it as such, or
        # if it's a single game, show its splash screen"): the games on the card, and a small picture of each
        # PAD-2603: its plays, ball times and coins over time
        # parity: a Spike 1 has no network, so nothing can read its counts
        row["report"] = (machine_audits.offered(mfr) and not _is_spike1(card)
                         and row["game"] not in getattr(machine_audits.maker(mfr), "NOT", ()))
        row["games"], row["art"] = _card_games(mfr, card) if not row["card_missing"] else ([], [])
        row.update(self._backup_fields(m))
        if info and code_watch.has_source(mfr):
            # PAD-2443: Stern numbers a title's Spike 3 builds apart from its Spike 2 ones
            # parity: Stern is the only maker with one title on two boards
            if mfr == "stern":
                from ..plugins.stern.machine_info import watch_key
                row["spike3"] = not row["card_missing"] and _is_spike3(card)
                # parity: dispatch, a Spike 1 card has its own era and no network updater
                row["spike1"] = not row["card_missing"] and _is_spike1(card)
                # parity: PAD has no fingerprints of Spike 1 releases, so it can't say what an unmatched one is
                if row["spike1"] and row["lineage"] == machines.card_words({}):
                    row["lineage"] = ""
                newest = code_watch.newest(mfr, watch_key(info["key"], row["spike3"]))
            else:
                newest = code_watch.newest(mfr, info["key"])
            # PAD-2128: like with like (a dated base image is no "1.21"), never for a build the card doesn't say
            if machine_kinds.newer(newest, info.get("version")):
                row["newer"] = machines.version_words(mfr, newest)
                row["newer_url"] = code_watch.page_url(mfr, info["key"])
        # PAD-2408: a Spike 3 multi-boot card is updated as a Spike 2 one (looked at only when there is newer
        # code: it opens the card's encrypted games partition)
        # parity: Spike 3 multi-boot games sit on an encrypted partition only Stern uses
        if row["newer"] and mfr == "stern" and not row["multi"] and not row["card_missing"]:
            row["multi"] = _multi_s3(card)
        # PAD-2578: a multi-boot Update can't swap a new version into: a project's build would take its place
        row["multi_fixed"] = bool(row["newer"] and not row["multi"] and not row["card_missing"]
                                  and multi_games.fixed(mfr, card))
        return row

    @staticmethod
    def _ready_of(m):
        """PAD-2553: what the page draws of machine *m*'s update built overnight; None when there is none, or its
        file is gone."""
        r = m.get("ready")
        if not isinstance(r, dict) or not r.get("words") or not os.path.isfile(r.get("build") or ""):
            return None
        return {"words": r["words"], "build": r["build"], "name": os.path.basename(r["build"]),
                "when": time.strftime("%Y-%m-%d %H:%M", time.localtime(r.get("when") or 0)),
                "left": len(r.get("left") or []), "multi": bool(r.get("multi"))}

    def _overnight_text(self, rows, settings):
        """The line under the option: what it does, and the machines it could not build for."""
        from ..core import overnight
        if not overnight.on(settings):
            return ""
        runner = getattr(self.app, "overnight", None)
        failed = overnight.note(rows, runner.state) if runner is not None else ""
        return " ".join(s for s in ("Leave PAD open at night. It builds between %d:00 and %d:00, once PAD has not been "
                                    "used for half an hour." % overnight.hours(settings), failed) if s)

    @staticmethod
    def _backup_fields(m):
        """PAD-1588: the machines on the network running this row's game that this computer can log in to, and
        their kept settings backups, newest first."""
        from ..core import machine_backups
        game = machine_backups.game_key(m)
        ms = machine_backups.for_game(game) if game else []
        kept = []
        for net in ms:
            for b in machine_backups.kept(net["id"]):
                kept.append({"path": b["path"], "taken": b["taken"][:16], "files": b["files"],
                             "why": b["why"], "address": net["address"], "stamp": b["stamp"]})
        kept.sort(key=lambda b: b["stamp"], reverse=True)
        return {"backup_machines": [n["address"] for n in ms], "backups": kept,
                "backup_last": kept[0]["taken"] if kept else ""}

    @staticmethod
    def _release_info(m):
        from ..core import machines
        try:
            return machines.release_info(m)
        except Exception:                               # noqa: BLE001
            log.exception("release info")
            return None

    def _can_transfer(self, mfr_key):
        """Whether the maker's Mod Pack tab carries mods onto new code."""
        mfr = next((x for x in getattr(self.window, "manufacturers", ())
                    if x.key == mfr_key), None)
        caps = getattr(mfr, "capabilities", None)
        return bool(getattr(caps, "mod_transfer", False))

    def _watch_text(self, rows, on, network=()):
        """One line under the list: when each maker's page was read, and
        any that couldn't be."""
        from ..core import code_watch
        mfrs = sorted({r["mfr"] for r in rows if code_watch.has_source(r["mfr"])}
                      | ({"stern"} if any(n.get("key") for n in network) else set()))
        if not mfrs:
            return ""
        pages = _and([code_watch.page_words(k) for k in mfrs])
        if self._mach_checking:
            return "Checking %s…" % pages
        states = {k: code_watch.state(k) for k in mfrs}
        each = "; once a day" if on else ""
        if not on and not any(st.get("checked") for st in states.values()):
            return ("Not checked yet. Check now reads %s once; tick the box "
                    "to have it done every day." % pages)
        if not any(st.get("checked") for st in states.values()):
            return "%s: checked once a day." % _cap(pages)
        good, bad = [], []
        for k in mfrs:
            st = states[k]
            if not st.get("checked"):
                continue
            if st.get("ok"):
                good.append((k, float(st["checked"])))
            else:
                bad.append("Couldn't read %s at %s (%s)%s." % (
                    code_watch.page_words(k), _stamp(st["checked"]),
                    st.get("error") or "no answer",
                    "; it is tried again later" if on else ""))
        out = []
        if good:
            out.append("%s checked at %s%s." % (
                _cap(_and([code_watch.page_words(k) for k, _t in good])),
                _stamp(max(t for _k, t in good)), each))
        return " ".join(out + bad)

    # -- the daily check -------------------------------------------------------
    def _machines_tick(self):
        try:
            self._machines_check(force=False)
        finally:
            self.ctx.loop.after(WATCH_TICK_MS, self._machines_tick)

    def _machines_check(self, force=False):
        """Read each due manufacturer's page off the loop.  Only makes the
        owner has a machine of.  With the daily check off, only when asked
        (*force*: Check now)."""
        from ..core import code_watch, machines
        settings = self._mach_settings()
        if settings is None or self._mach_checking:
            return False
        if not (force or machines.watch_on(settings)) or not code_watch.allowed():
            return False
        # PAD-2443: a Stern machine found on the network counts without a row
        net = {n["key"] for n in _network_machines() if n["key"]}
        owned = {"stern": set(net)} if net and code_watch.has_source("stern") else {}
        for m in machines.entries(settings):
            k = m.get("manufacturer")
            if not code_watch.has_source(k):
                continue
            rel = self._release_info(m)
            owned.setdefault(k, set())
            if rel:
                owned[k].add(rel["key"])
        mfrs = [k for k in sorted(owned)
                if force or code_watch.due(k, keys=owned[k])]
        if not mfrs:
            return False
        self._mach_checking = True
        self._machines_refresh()

        def work():
            try:
                for k in mfrs:
                    st = code_watch.check(k, keys=owned[k])
                    log.info("game-code check %s: %s", k,
                             "ok" if st.get("ok") else st.get("error"))
            except Exception:                           # noqa: BLE001
                log.exception("game-code check")
            finally:
                self.ctx.loop.post(self._machines_checked)

        threading.Thread(target=work, name="pad-codewatch", daemon=True).start()
        return True

    def _machines_checked(self):
        self._mach_checking = False
        # a machine added while this check ran (another maker, another
        # title) was turned away as busy: its page is read now
        if not self._machines_check(force=False):
            self._machines_refresh()

    # -- PAD-1588: settings and score backups -------------------------------------
    def _backup_tick(self):
        try:
            self._backup_pass()
            if not self._history_pass():
                self._trophies_look()
            self._cloud_pass()
            self._service_look()                        # PAD-2716: months pass with no machine on the network too
        finally:
            self.ctx.loop.after(BACKUP_TICK_MS, self._backup_tick)

    def _trophies_look(self):
        """PAD-2718: games copied by hand, or before the app was closed, earn trophies too."""
        phone = getattr(self._net(), "phone", None)
        if phone is not None:
            phone.trophies.look()

    # -- PAD-1790: the games each machine recorded by itself -----------------------
    def _history_pass(self):
        """Every machine of My machines that answers on the network: the games it recorded since the last look are
        copied to this computer, off the loop (only reads, the game goes on).  Never beside a Send."""
        from ..core import machine_backups, machine_history, machines
        settings = self._mach_settings()
        if settings is None or getattr(self, "_collecting", False) or not machine_history.auto_on(settings):
            return False
        if getattr(self.app, "_send_active", False):
            return False
        games = machine_backups.my_games(settings)
        # PAD-2490: another maker's machine is found by where it answers; only a Stern's card says its game key
        at = {e["address"] for e in machines.entries(settings) if e.get("address")}
        if not any(m["game"] in games or m["address"] in at for m in machine_backups.known()):
            return False
        cap = machine_history.cap_of(settings)
        self._collecting = True

        def say(text, level="info"):
            self.ctx.loop.post(self.window.append_log, text, level)

        network = self._net()
        phone = getattr(network, "phone", None)             # PAD-2552: a machine's problems go to the owner's phone
        then = phone.alerts.look_at if phone is not None else None

        def work():
            try:
                for m, res, err in machine_history.auto_pass(games, cap, log=say, addresses=at, then=then):
                    log.info("game history %s: %s", m["address"],
                             "%d new files" % len(res["new"]) if res else err)
            except Exception:                           # noqa: BLE001
                log.exception("game history pass")
            finally:
                self._collecting = False
                if phone is not None:                       # PAD-2718: what was played while the app was closed
                    phone.trophies.look()
        threading.Thread(target=work, name="pad-machine-history", daemon=True).start()
        return True

    # -- PAD-1794: the crash reports a machine sent by itself ------------------------
    def _cloud_pass(self):
        """Every machine that sends its own crash reports: what it sent since the last look is read from PAD's
        server, off the loop.  Needs no machine on the network: it is how a crash while the app was closed shows.
        Once a run, at the first tick after start: Game history reads again whenever it opens, so the server sees a
        few requests a day per machine, well inside Cloudflare's free plan."""
        from ..core import machine_cloud
        if getattr(self, "_cloud_checked", False) or getattr(self, "_cloud_fetching", False) \
                or not machine_cloud.url():
            return False
        self._cloud_checked = True
        self._cloud_fetching = True

        def work():
            try:
                got = machine_cloud.fetch_all()
                new = sum(got.values())
                if new:
                    self.ctx.loop.post(
                        self.window.append_log,
                        "Your machine sent %d new report%s to PAD's server. Machine care's game history lists them."
                        % (new, "" if new == 1 else "s"), "info")
            except Exception:                           # noqa: BLE001
                log.exception("machine cloud pass")
            finally:
                self._cloud_fetching = False
        threading.Thread(target=work, name="pad-machine-cloud", daemon=True).start()
        return True

    def _backup_pass(self):
        """Every machine of My machines that answers on the network and is due is backed up off the loop (only
        reads: the game goes on).  Never beside a Send, which takes its own first."""
        from ..core import machine_backups
        settings = self._mach_settings()
        if settings is None or self._backing_up or not machine_backups.auto_on(settings):
            return False
        if getattr(self.app, "_send_active", False):
            return False
        games = machine_backups.my_games(settings)
        if not games or not any(m["game"] in games for m in machine_backups.known()):
            return False
        keep = machine_backups.keep_of(settings)
        self._backing_up = True

        def say(text, level="info"):
            self.ctx.loop.post(self.window.append_log, text, level)

        def work():
            try:
                for m, res, err in machine_backups.auto_pass(games, keep, log=say):
                    log.info("settings backup %s: %s", m["address"], res["status"] if res else err)
            except Exception:                           # noqa: BLE001
                log.exception("settings backup pass")
            finally:
                self.ctx.loop.post(self._backup_passed)
        threading.Thread(target=work, name="pad-machine-backup", daemon=True).start()
        return True

    def _backup_passed(self):
        self._backing_up = False
        self._machines_refresh()
        self._audits_changed()

    @rpc
    def machines_set_backup(self, auto=None, keep=None):
        """The switch (backups by themselves, and before a Send or a whole-card write) and how many each keeps."""
        from ..core import machine_backups
        settings = self._mach_settings()
        if settings is None:
            return False
        if auto is not None:
            settings[machine_backups.AUTO_KEY] = bool(auto)
        if keep is not None:
            settings[machine_backups.KEEP_KEY] = machine_backups.keep_of({machine_backups.KEEP_KEY: keep})
            for net in machine_backups.known():
                machine_backups.prune(net["id"], machine_backups.keep_of(settings))
        self._mach_save()
        self._machines_refresh()
        if auto:
            self._backup_pass()
        return True

    def _backup_target(self, mid, path=""):
        """``(row's entry, network machine)`` for a row's backup call: the machine *path* was taken from, else the
        first that runs the row's game."""
        from ..core import machine_backups
        m = self._mach(mid)
        if m is None:
            return None, None
        ms = machine_backups.for_game(machine_backups.game_key(m))
        if path:
            where = os.path.normcase(os.path.dirname(os.path.abspath(path)))
            ms = [n for n in ms if os.path.normcase(os.path.abspath(machine_backups.folder(n["id"]))) == where]
        return m, (ms[0] if ms else None)

    @rpc
    def machines_backup_now(self, mid):
        """Back the row's machine up now, whatever the last one's age (none kept when nothing changed)."""
        from ..core import machine_backups
        m, net = self._backup_target(mid)
        if net is None:
            return False
        keep = machine_backups.keep_of(self._mach_settings() or {})
        name = m.get("name") or "the machine"

        def work():
            try:
                machine = machine_backups._connect(net["address"])
                try:
                    res = machine_backups.take(machine, net["id"], keep, force=True, why="by hand",
                                               address=net["address"])
                finally:
                    machine.close()
                if res["status"] == "taken":
                    text, kind = ("Backed up %s's settings, audits and high scores (%d files)."
                                  % (name, res["files"]), "success")
                else:
                    text, kind = ("%s's settings are the same as its backup of %s, so no new one is kept."
                                  % (name, res["last"]["taken"][:16]), "info")
            except Exception as e:                      # noqa: BLE001 - said, never raised into the page
                text, kind = "Couldn't back up %s: %s" % (name, e), "error"
            self.ctx.loop.post(self._backup_said, text, kind)
        threading.Thread(target=work, name="pad-machine-backup-now", daemon=True).start()
        return True

    def _backup_said(self, text, kind):
        self.window.append_log(text, kind)
        self.window.toast(text, kind, ms=9000)
        self._machines_refresh()
        self._audits_changed()

    @rpc
    def machines_restore(self, mid, path):
        """Put a kept backup back on the row's machine: the game is held while its settings are swapped, every file
        checked, then the game starts again (core/machine_care.restore_settings)."""
        from ..core import machine_backups, machine_care, remote_send
        m, net = self._backup_target(mid, path)
        if net is None or not os.path.isfile(path or ""):
            return False
        try:
            manifest, _raw = machine_care.read_backup(path)
        except machine_care.CareError as e:
            compat.messagebox.showerror("Restore settings", str(e))
            return False
        name = m.get("name") or "the machine"
        when = (manifest.get("taken") or "")[:16]
        if not compat.messagebox.askyesno(
                "Restore settings",
                "Put the backup of %s back on %s (at %s)?\n\nIts adjustments, audits and high scores become those "
                "of that backup. A game being played ends while they are put back, then the game starts again. The "
                "settings it has now are kept on the machine beside them." % (when, name, net["address"]),
                icon="warning"):
            return False

        def work():
            try:
                machine = remote_send.connect(net["address"])
                try:
                    res = machine_care.restore_settings(machine, path)
                    machine_backups.restored(machine, path)
                finally:
                    machine.close()
                text, kind = ("Put %s's settings, audits and high scores of %s back (%d files); its game started "
                              "again." % (name, when, res["files"]), "success")
            except Exception as e:                      # noqa: BLE001 - said, never raised into the page
                text, kind = "Couldn't restore %s's settings: %s" % (name, e), "error"
            self.ctx.loop.post(over)
            self.ctx.loop.post(self._backup_said, text, kind)

        def over():
            self._mach_restoring -= 1
        self._mach_restoring += 1
        threading.Thread(target=work, name="pad-machine-restore", daemon=True).start()
        return True

    # -- page calls ---------------------------------------------------------------
    def _mach(self, mid):
        from ..core import machines
        settings = self._mach_settings()
        return machines.get(settings, mid) if settings is not None else None

    def _measure_card(self, path):
        from ..core import lineage
        try:
            return off_loop(self.ctx, lineage.card_print, path, True)
        except Exception:                               # noqa: BLE001
            log.exception("card print %s", path)
            return None

    def _pick_card(self, title=ADD_TITLE):
        return compat.filedialog.askopenfilename(title=title,
                                                 filetypes=card_types())

    @rpc
    def machines_add(self, path=None, name=None):
        """Add a machine from its card image (a picker when no *path*).
        Returns its id, or ``None`` when nothing was added."""
        from ..core import machines
        path = path or self._pick_card()
        if not path:
            return None
        info = self._measure_card(path)
        if not info or not info.get("sidx"):
            compat.messagebox.showerror("Add machine", not_a_card())
            return None
        mfr = info.get("manufacturer") or "stern"
        if name is None:
            rel = self._release_info({"manufacturer": mfr,
                                      "sidx": info["sidx"]}) or {}
            guess = " ".join(x for x in (rel.get("title"),
                                         (rel.get("edition") or "").split(" /")[0])
                             if x) or info.get("label") or "My machine"
            name = compat.simpledialog.askstring(
                "Add machine", "A name for this machine (yours to choose):",
                initialvalue=guess)
            if name is None:
                return None
        entry = machines.add(self.app._settings, os.path.abspath(path), info,
                             name.strip(), mfr,
                             stamp=datetime.datetime.now().isoformat(
                                 timespec="seconds"))
        self._mach_save()
        self._machines_refresh()
        self._machines_check(force=False)
        return entry["id"]

    @rpc
    def machines_rebind(self, mid, path=None):
        """The machine runs another card now (new code, a new build)."""
        from ..core import machines
        m = self._mach(mid)
        if m is None:
            return False
        path = path or self._pick_card("Pick the %s %s runs now" % (
            machines.noun(m.get("manufacturer")), m.get("name")))
        if not path:
            return False
        info = self._measure_card(path)
        if not info or not info.get("sidx"):
            compat.messagebox.showerror("Change card", not_a_card())
            return False
        if (info.get("manufacturer") or "stern") != m.get("manufacturer"):
            compat.messagebox.showerror(
                "Change card", "%s is a %s machine: pick the %s it runs now."
                % (m.get("name") or "This machine",
                   machines.maker(m.get("manufacturer")),
                   machines.noun(m.get("manufacturer"))))
            return False
        machines.rebind(self.app._settings, mid, os.path.abspath(path), info)
        self._mach_save()
        self._machines_refresh()
        return True

    @rpc
    def machines_rename(self, mid, name=None):
        from ..core import machines
        m = self._mach(mid)
        if m is None:
            return False
        if name is None:
            name = compat.simpledialog.askstring(
                "Rename machine", "A name for this machine:",
                initialvalue=m.get("name") or "")
        if not name or not machines.rename(self.app._settings, mid, name):
            return False
        self._mach_save()
        self._machines_refresh()
        return True

    @rpc
    def machines_remove(self, mid):
        from ..core import machines
        m = self._mach(mid)
        if m is None:
            return False
        if not compat.messagebox.askyesno(
                "Remove machine",
                "Take %s off My machines?\n\nThe %s and any project stay "
                "where they are.%s" % (m.get("name") or "this machine",
                                       machines.noun(m.get("manufacturer")),
                                       self.machine_goes(mid))):
            return False
        machines.remove(self.app._settings, mid)
        self.power.drop(mid)
        self.service_drop(mid)
        self._mach_save()
        self._machines_refresh()
        return True

    @rpc
    def machines_set_watch(self, on):
        from ..core import machines
        settings = self._mach_settings()
        if settings is None:
            return False
        machines.set_watch(settings, bool(on))
        if not on:
            from ..core import overnight
            overnight.set_on(settings, False)           # PAD-2553: it builds what the check finds
        self._mach_save()
        self._machines_refresh()
        if on:
            self._machines_check(force=False)
        return True

    # -- PAD-2553: updates built overnight ------------------------------------------------------------------------
    @rpc
    def machines_set_overnight(self, on):
        """Build updates overnight.  It needs a folder for the downloads and the daily check for new code."""
        from ..core import machines, overnight
        from .shellx_get import DIR_KEY
        settings = self._mach_settings()
        if settings is None:
            return False
        if on and not os.path.isdir(settings.get(DIR_KEY) or ""):
            folder = compat.filedialog.askdirectory(
                title="Pick a folder for the downloads (a Stern one needs the room of a whole SD card)")
            if not folder or not os.path.isdir(folder):
                self._machines_set()
                return False
            settings[DIR_KEY] = os.path.normpath(folder)
        overnight.set_on(settings, bool(on))
        if on:
            machines.set_watch(settings, True)
        self._mach_save()
        self._machines_refresh()
        if on:
            self._machines_check(force=False)
        runner = getattr(self.app, "overnight", None)
        if runner is not None:
            runner.look()
        return True

    @rpc
    def used(self):
        """Somebody is at the window (the page says so, at most twice a minute)."""
        runner = getattr(self.app, "overnight", None)
        if runner is not None:
            runner.used()
        return True

    def _ready(self, mid):
        """Machine *mid*'s stored update, or None (said) when its file is gone."""
        ready = (self._mach(mid) or {}).get("ready")
        if not ready:
            return None
        if not os.path.isfile(ready.get("build") or ""):
            compat.messagebox.showerror("Update", "The file isn't there any more:\n    %s" % ready.get("build"))
            return None
        return ready

    @rpc
    def machines_ready_left(self, mid):
        """What the update built overnight left out."""
        ready = self._ready(mid)
        if ready is None or not ready.get("left"):
            return False
        left = [str(s) for s in ready["left"]]
        more = "\n  - and %d more" % (len(left) - 40) if len(left) > 40 else ""
        compat.messagebox.showinfo(
            "Left out of %s" % ready["words"],
            "These could not go into %s, so it is built without them:\n\n%s%s" % (
                ready["words"], "\n".join("  - " + s for s in left[:40]), more))
        return True

    @rpc
    def machines_show_ready(self, mid):
        ready = self._ready(mid)
        if ready is None:
            return False
        reveal_in_file_manager(ready["build"])
        return True

    @rpc
    def machines_forget_ready(self, mid):
        """Take the update built overnight off the row.  Its files stay, and it isn't built again."""
        from ..core import machines, overnight
        m = self._mach(mid)
        if m is None or not m.get("ready"):
            return False
        runner = getattr(self.app, "overnight", None)
        if runner is not None:
            overnight.dismiss(runner.state, mid, m["ready"].get("words") or "", m.get("name") or "")
            runner.save()
        machines.set_ready(self.app._settings, mid, None)
        self._mach_save()
        self._machines_refresh()
        return True

    @rpc
    def machines_use_ready(self, mid):
        """The machine gets the update built overnight: from here on this is what Update to does once it has built."""
        ready = self._ready(mid)
        r = self._row(mid)
        if ready is None or r is None:
            return False
        if self.window._is_running():
            compat.messagebox.showinfo("Update", "Finish or cancel the current operation first.")
            return False
        touch = getattr(self.app, "_registry_touch", None)
        places = [w for w in ready.get("workspaces") or [] if os.path.isdir(w)]
        for ws in places:
            if touch is not None:
                touch(ws)
        build = ready["build"]
        if ready.get("multi"):
            if not self._enter(r["mfr"], build):
                return False
            self.machines_rebind(mid, build)
            self.window.select_tab("multiboot")
            panel = getattr(self.window, "_multiboot_panel", None)
            if panel is not None:
                panel.load_card(build)
            if r.get("shared_move"):
                compat.messagebox.showinfo(
                    "Multi-boot updated",
                    "%s now has the updated copy of its multi-boot. The old file is still there. The new one is:\n    %s\n\n"
                    "Put it on the machine the way you installed the last one. Each game keeps its settings and high "
                    "scores.%s" % (r["name"] or "The machine", build,
                                   "\n\n" + ready["note"] if ready.get("note") else ""))
                return True
            compat.messagebox.showinfo(
                "Card updated",
                "%s now has the updated copy of its card. The old card's file is still there. The new one is:\n    %s\n\n"
                "Put it on the machine: Send to machine sends only what changed and keeps the machine's settings, "
                "audits and high scores; a card write keeps them with Keep the card's own settings."
                % (r["name"] or "The machine", build))
            return True
        if r["project"] and not r["project_missing"]:
            if self._open_machine_project(mid) is None:
                return False
        elif not self._enter(r["mfr"], r["card"]):
            return False
        self._update_built(mid, r, build, places[0] if places else "", ready.get("raw") or "")
        return True

    @rpc
    def machines_refresh(self):
        """The picker came up: a project extracted or built since joins its
        machine's row."""
        self._machines_refresh()
        return True

    @rpc
    def machines_check_now(self):
        """Look now, with the daily check on or off: the makers' pages, and which build each machine that is on
        runs."""
        self._mach_builds_read.clear()
        reading = self._machines_read_builds()
        if self._machines_check(force=True):
            return True
        self._mach_check_after = reading        # no build known yet: Stern's page is read once one is
        if not reading:
            self.window.toast("Nothing to check yet: no machine here has said which build it runs. Switch one on, or "
                              "add the card image it runs.", "info")
        return reading

    @rpc
    def machines_open_page(self, mid):
        """The manufacturer's game-code page, in the browser (*mid* a row's, or the address of a machine found on
        the network)."""
        from ..core import code_watch
        net = next((n for n in self._mach_last[2] if n["address"] == mid), None)
        if net and net.get("newer_url"):
            self.open_link(net["newer_url"])
            return True
        m = self._mach(mid)
        rel = self._release_info(m or {}) or {}
        url = code_watch.page_url((m or {}).get("manufacturer"), rel.get("key"))
        if url:
            self.open_link(url)
        return bool(url)

    @rpc
    def machines_show_card(self, mid):
        m = self._mach(mid)
        card = (m or {}).get("card") or ""
        if not os.path.isfile(card):
            return False
        reveal_in_file_manager(card)
        return True

    # -- the working view, for one machine --------------------------------------
    def _row(self, mid):
        for r in (self.get("machines") or {}).get("rows") or []:
            if r["id"] == mid:
                return r
        return None

    def _enter(self, mfr_key, card=""):
        """Switch to the machine's manufacturer as a click on its picker card
        does, in the era of the machine's *card* (Spike 3 or Spike 1 for such
        a card, else Spike 2).  False when it is not loaded or a run is on."""
        if getattr(self, "_mach_open", False):          # PAD-1585: the working view, not the page over it
            self._mach_open = False
            self._machines_set()
        self._remote_quiet()                            # PAD-1632: the page's live view ends with the page
        if self.window._is_running():
            return False
        mfr = next((m for m in self.window.manufacturers
                    if m.key == mfr_key), None)
        if mfr is None:
            return False
        if getattr(self.app, "_current_mfr", None) is not mfr:
            self.window.pick_manufacturer(mfr_key)
        else:
            self.window.show_mfr_view()
        # PAD-2122: a Spike 3 machine's Update, Write, Extract and Transfer ran the Spike 2 pipelines (its card
        # "not a recognized Stern Spike card image"): the era is the card's own
        # parity: dispatch, only Stern cards have eras, each with its own pipeline
        era = "spike2" if mfr_key != "stern" else "spike3" if _is_spike3(card) \
            else "spike1" if _is_spike1(card) else "spike2"
        if mfr_key == "stern" and getattr(mfr, "current_era", "spike2") != era:
            self.window.set_era(era)
        return True

    def _open_machine_project(self, mid):
        r = self._row(mid)
        if not r or not r["project"] or r["project_missing"]:
            return None
        if not self._enter(r["mfr"], r["card"]):
            return None
        self._open_folder(r["project"])
        return r

    def _open_folder(self, folder):
        from ..core import project_file
        if project_file.has_anchor(folder):
            self.app._open_project_folder_checked(folder)
        else:
            self.window.extract_output_var.set(folder)

    # -- PAD-1632: the owner says which project is a machine's ---------------------------------------------------
    @rpc
    def machines_link_project(self, mid, folder=None, open_it=False):
        """This machine's project is *folder* (a folder picker when none): the row names it from now on, whatever
        card it was extracted from.  *open_it* also opens it in the working view."""
        from ..core import machines
        m = self._mach(mid)
        if m is None:
            return False
        if folder is None:
            folder = compat.filedialog.askdirectory(
                title="Pick the project folder of %s" % (m.get("name") or "this machine"))
        if not folder:
            return False
        if not os.path.isdir(folder):
            compat.messagebox.showerror("Choose project", "That folder isn't there:\n    %s" % folder)
            return False
        folder = os.path.abspath(folder)
        machines.set_project(self.app._settings, mid, folder)
        touch = getattr(self.app, "_registry_touch", None)
        if touch is not None:
            try:
                touch(folder)
            except Exception:                           # noqa: BLE001 - the link itself is stored
                log.exception("registry touch %s", folder)
        self._mach_save()
        self._machines_refresh()
        if open_it and self._enter(m.get("manufacturer") or "stern", m.get("card") or ""):
            self._open_folder(folder)
        return True

    @rpc
    def machines_unlink_project(self, mid):
        """Take the by-hand project link back: the row finds its project by itself again."""
        from ..core import machines
        if self._mach(mid) is None or not machines.set_project(self.app._settings, mid, ""):
            return False
        self._mach_save()
        self._machines_refresh()
        return True

    @rpc
    def machines_open_project(self, mid):
        return self._open_machine_project(mid) is not None

    @rpc
    def machines_extract(self, mid):
        """No project yet: the Extract tab with the machine's card picked."""
        r = self._row(mid)
        if not r or r["card_missing"] or not self._enter(r["mfr"], r["card"]):
            return False
        self.window.extract_input_var.set(r["card"])
        self.window.select_tab("extract")
        return True

    @rpc
    def machines_transfer(self, mid):
        """Transfer Mods: the machine's project opened and preselected as the
        one whose mods move (field 1), on the Mod Pack tab."""
        r = self._open_machine_project(mid)
        if r is None:
            return False
        self.window.select_tab("modpack")
        if not r.get("transfer"):
            # a maker without the transfer: its Mod Pack only exports and
            # imports, and there is no field 1 to fill
            return True
        src = getattr(self.window, "transfer_src_var", None)
        dst = getattr(self.window, "transfer_dst_var", None)
        if src is not None:
            src.set(r["project"])
            # the tab fills field 2 with the open project (the usual flow:
            # the NEW extract is open); here the open one is the OLD one
            if dst is not None and _same(dst.get(), r["project"]):
                dst.set("")
        return True

    @rpc
    def machines_update(self, mid, raw=None):
        """PAD-1585: Update to <newer build> - this machine's project carried onto the maker's new file by the
        app (app._start_machine_update), told first what can't be carried.  Built, the machine is shown on the
        update and the Write tab is set to put it on the machine: Send to machine (over the network, its
        settings, audits and high scores stay) or Build / flash SD card.  *raw*: the maker's file already downloaded
        (PAD-2443), else one is picked."""
        r = self._row(mid)
        if not r or not r.get("transfer") or r["card_missing"]:
            return False
        if r.get("multi"):
            # every image of the game on the card, each with its own project: none is opened
            if not self._enter(r["mfr"], r["card"]):
                return False
        else:
            r = self._open_machine_project(mid)
            if r is None:
                return False

        def updated(card, replaced, plan):
            if os.path.isfile(card):
                self.machines_rebind(mid, card)
            if r.get("shared_move"):
                # PAD-2500: a maker's own install ISO or update file: nothing here is a card or goes over the network
                n, where = len(replaced), _same(card, r["card"])
                compat.messagebox.showinfo(
                    "Multi-boot updated",
                    "%s's multi-boot is updated. Games changed: %d. The other games and the menu are as they were. %s\n    %s\n\n"
                    "Put it on the machine the way you installed the last one. Each game keeps its settings and high "
                    "scores."
                    % (r["name"] or "The machine", n,
                       "The same file is changed:" if where else "The new file is:", card))
                return
            n = "%d image%s of the game" % (len(replaced), "" if len(replaced) == 1 else "s")
            if _same(card, r["card"]):
                how = ("%s's card is updated in place: %s replaced, every other image and the menu as they "
                       "were." % (r["name"] or "The machine", n))
            else:
                how = ("%s's update is on a new card, built beside the old one, because the new release does not "
                       "fit the old card's layout: %s replaced, every other image and the menu as they were." % (r["name"] or "The machine", n))
            compat.messagebox.showinfo(
                "Card updated",
                "%s\n    %s\n\nPut it on the machine: Send to machine sends only what changed and keeps the "
                "machine's settings, audits and high scores; a card write keeps them with Keep the card's own "
                "settings." % (how, card))

        def built(build, workspace, raw, made_only=False):
            self._update_built(mid, r, build, workspace, raw, made_only)

        return bool(self.app._start_machine_update(mid, r["project"], r["card"], on_built=built,
                                                   on_multi=updated, raw=raw))

    def _update_built(self, mid, r, build, workspace, raw, made_only=False):
        """Row *r*'s update is built: the machine is shown on it and the Write tab is set to put it there."""
        if r.get("address"):
            # PAD-1585: the machine remote access reaches this one at is the one Send to machine uses
            try:
                from ..core import pad_ssh_key
                pad_ssh_key.select_machine(r["address"])
            except Exception:                           # noqa: BLE001
                log.exception("select the machine for Send")
        w = self.window
        w.write_upd_var.set(raw)
        w.write_assets_var.set(workspace)
        w.write_output_var.set(os.path.dirname(build))
        w.write_filename_var.set(os.path.basename(build))
        # the update's extract is the machine's project from now on: known to the app, so the
        # row (which finds a machine's project among the known ones) still names one
        touch = getattr(self.app, "_registry_touch", None)
        if touch is not None and workspace:
            touch(workspace)
            self.app._save_settings()
        if made_only:
            # PAD-2209: the new project only, no card yet: the machine keeps its card
            w.select_tab("write")
            if r.get("shared_move"):
                compat.messagebox.showinfo(
                    "New project made",
                    "The new project is made:\n    %s\n\nCheck it, then build it on the Write tab." % workspace)
                return
            compat.messagebox.showinfo(
                "New project made",
                "The new project is made:\n    %s\n\nCheck it, then build the card from the Write "
                "tab with Build / flash SD card." % workspace)
            return
        if os.path.isfile(build):
            self.machines_rebind(mid, build)
        w.select_tab("write")
        # parity: Spike 1 machines have no network updater, so nothing here says Send to machine
        if r.get("shared_move") or r.get("spike1"):
            compat.messagebox.showinfo(
                "Update built",
                "%s is built:\n    %s\n\nPut it on the machine the way you install any build of yours. The Write "
                "tab is set to it." % (r["name"] or "The update", build))
            return
        compat.messagebox.showinfo(
            "Update built",
            "%s is built:\n    %s\n\nPut it on the machine from the Write tab: Send to machine sends only "
            "what changed over your network and keeps the machine's settings, audits and high scores. Or "
            "Build / flash SD card writes a card; tick Keep the card's own settings there to keep them "
            "when you write over the machine's card." % (r["name"] or "The update", build))

    # -- PAD-2601: power from a smart plug (power_host.py) ----------------------------------------------------
    @rpc
    def power_turn(self, key, on):
        return self.power.press(key, bool(on))

    @rpc
    def power_add(self, name=None):
        return self.power.add_by_name(name)

    @rpc
    def power_rename(self, key, name=None):
        return self.power.rename(key, name)

    @rpc
    def power_forget(self, key):
        return self.power.forget(key)

    @rpc
    def power_form(self, key):
        return self.power.form(key)

    @rpc(loop=False)
    def power_switches(self, form):
        return self.power.switches(form)

    @rpc(loop=False)
    def power_test(self, form):
        return self.power.test(form)

    @rpc
    def power_save(self, form):
        return self.power.save_form(form)

    @rpc
    def power_unplug(self, key):
        return self.power.unplug(key)

    # -- PAD-2777: house rules (rules_host.py) ----------------------------------------------------------------
    @rpc
    def rules_switch(self, key, ident):
        return self.rules.press(key, ident)

    @rpc(loop=False)
    def rules_form(self, key):
        return self.rules.form(key)

    @rpc
    def rules_save(self, sets, pin, code="", key=""):
        return self.rules.save(sets, pin, code, key)

    @rpc
    def machines_write(self, mid):
        r = self._open_machine_project(mid)
        if r is None:
            return False
        self.window.select_tab("write")
        return True


#: how often the open page checks again which machines answer
ONLINE_EVERY_MS = 30000


def _network_machines():
    """PAD-1585: the machines remote access found (Network tab, remote_access/machines.json), each
    ``{"address", "game", "title"}``; [] when it has none or the file cannot be read."""
    try:
        from ..core import pad_ssh_key
        found = pad_ssh_key.machines()
    except Exception:                                   # noqa: BLE001
        return []
    out = []
    for m in found:
        game = m.get("game") or ""
        title = ""
        if game:
            try:
                from ..core import machines
                rel = machines.release_info({"manufacturer": "stern", "sidx": game + "-0_00_0.sidx"}) or {}
                # PAD-1627: the whole edition ("LE / Premium": one build runs both, so the machine cannot say
                # which it is; David's Premium read "Godzilla LE")
                title = " ".join(x for x in (rel.get("title"), rel.get("edition")) if x)
            except Exception:                           # noqa: BLE001
                title = ""
        out.append({"address": m["address"], "game": game, "title": title or game.replace("_", " ").title(),
                    # the owner's own name for it, and whether anything ever answered there (False: an address
                    # only typed in on the Network tab)
                    "name": m.get("name") or "", "known": bool(game or m.get("host_key")),
                    # True once the machine has said where it is by itself (core/machine_announce.py)
                    "announces": bool(m.get("announces"))})
        out[-1].update(_network_build(m.get("build")))
    return out


def _network_build(build):
    """PAD-2443: what a machine said it runs (:mod:`..core.machine_build`), for the page: its build, and a newer
    one Stern has out for it (as of the last look at Stern's page)."""
    from ..core import code_watch, machine_build, machine_kinds
    got = {"key": "", "build": "", "version": [], "newer": "", "newer_url": ""}
    found = machine_build.split(build)
    if found is None:
        return got
    from ..plugins.stern.machine_info import short_version, watch_key
    key, version, spike3 = found
    got.update(key=watch_key(key, spike3), build=short_version(version), version=list(version))
    newest = code_watch.newest("stern", got["key"])
    if machine_kinds.newer(newest, version):
        got.update(newer=short_version(newest), newer_url=code_watch.page_url("stern", key))
    return got


def machine_runs(rows, network):
    """PAD-2443: *rows* with ``runs``: the build the row's machine itself says it runs, when that is not the build
    of the row's card file (updated from a USB stick, say); "" otherwise."""
    by = {n["address"]: n for n in network}
    out = []
    for r in rows:
        n = by.get(r.get("address") or "") or {}
        other = (n.get("game") == r.get("game") and n.get("build") and r.get("version")
                 and list(n["version"]) != list(r["version"]))
        r = dict(r, runs=n["build"] if other else "")
        if other and not r.get("project") and not r.get("multi") and not n["newer"] and list(n["version"]) > list(r["version"]):
            r["newer"] = ""         # updated already; a project's changes would still have to go onto the new build
        out.append(r)
    return out


def _find_careful(recs):
    """Whether the page's look over the network goes on to the slow pass: while a machine this computer knows
    is not accounted for (a machine just switched on is missed by the quick sweep, PAD-1456), or when it knows
    none and none let it in.  A known machine is accounted for by its identity, or by a machine of its game that
    let this computer in (its card written again has a new identity)."""
    from ..core import pad_ssh_key
    # a machine that says where it is (PAD-1627) is asked, not swept for: when it is on it has answered
    known = [m for m in pad_ssh_key.machines() if (m["host_key"] or m["game"]) and not m.get("announces")]
    if not known and any(m.get("announces") for m in pad_ssh_key.machines()):
        return False
    seen = {tuple(r["host_key"]) for r in recs if r.get("host_key")}
    games = {r.get("game") for r in recs if r.get("lets_in") and r.get("game")}
    if known:
        return not all(m["host_key"] in seen or m["game"] in games for m in known)
    return not any(r.get("lets_in") for r in recs)


def find_words(ours, moved, before, network):
    """What Find my machines found, in a line for the page."""
    by = {n["address"]: n for n in network}

    def said(a):
        n = by.get(a) or {}
        return n.get("name") or n.get("title") or "A machine"
    if not ours:
        return ("No machine that lets this computer in answered. Is it switched on, on this network, and its card "
                "set up for remote access (Network tab)?")
    new_at = {v: k for k, v in moved.items()}
    parts = []
    for r in ours:
        a = r["address"]
        if a in new_at:
            parts.append("%s is on at %s (it was at %s)" % (said(a), a, new_at[a]))
        elif a not in before:
            parts.append("found %s at %s" % (said(a), a))
        else:
            parts.append("%s is on at %s" % (said(a), a))
    text = "; ".join(parts)
    return text[:1].upper() + text[1:] + "."


def _game_base(key):
    """``godzilla_le`` -> ``godzilla``: one game whatever its edition (a multi-boot card holds the LE and the Pro)."""
    for suffix in ("_le", "_pro", "_prem", "_premium"):
        if (key or "").endswith(suffix):
            return key[:-len(suffix)]
    return key or ""


def machine_waiting(rows, views):
    """PAD-2208 (eyeamred2u: "I don't see what you are referring to in the Machine Row"): a Stern update the
    machine has downloaded and is holding is newer code for its row too, so the row offers Update to it even with
    the daily game-code check off.  *views* is address -> :func:`machine_card_view.view`.  Rows the daily check
    already marked, and updates for another game than the row's, are left as they are."""
    from ..core import machine_kinds, machines
    out = []
    for r in rows:
        view = views.get(r.get("address") or "") if r.get("address") else None
        # PAD-2215: a card not read since the app started: the update it was last seen holding
        saved = (r.get("waiting") or {}) if view is None else {}
        upd = (view or {}).get("stern_update") or saved
        build = upd.get("build") or []
        # the download's own name says its game (a multi-boot card may be running another of its games)
        game = upd.get("game") or (view or {}).get("game_dir") or ""
        # parity: Stern's Insider Connected is the only maker's updater PAD reads off a machine
        if (r.get("mfr") == "stern" and not r.get("newer") and build
                and _game_base(game) == _game_base(r.get("game"))
                and machine_kinds.newer(build, r.get("version"))):
            r = dict(r, newer=machines.version_words("stern", build), newer_from="machine")
        # PAD-2215: the machine runs a PAD multi-boot card, but the card file the row has is a single game
        runs_multi = view.get("kind") == "menu" if view is not None else bool(saved.get("multi"))
        if runs_multi and not r.get("multi") and not r.get("card_missing"):
            r = dict(r, card_mismatch=True)
        r = dict(r, update_why=update_why(r))
        out.append(r)
    return out


def waiting_of(view):
    """PAD-2215: what :func:`machines.set_waiting` keeps of a card read (:func:`machine_card_view.view`): the
    update the machine holds and whether it runs a multi-boot card; None when it holds no update."""
    upd = (view or {}).get("stern_update") or {}
    if not upd.get("build"):
        return None
    return {"build": list(upd["build"]), "game": upd.get("game") or view.get("game_dir") or "",
            "multi": view.get("kind") == "menu", "seen": datetime.date.today().isoformat()}


def update_why(r):
    """PAD-2215 (eyeamred2u, after PAD-2208: "It is still not showing"): why the row's Update to can't run, said
    on the button, which shows greyed out rather than not at all; "" when it can (or there is nothing newer)."""
    if not r.get("newer"):
        return ""
    if r.get("card_missing"):
        return ("PAD can't find this machine's %s on this computer. Pick it again with Change card in the "
                "row's More menu." % (r.get("noun") or "card image"))
    if r.get("card_mismatch"):
        return ("The machine runs a multi-boot card, but this row has a single-game card image. Pick the "
                "multi-boot card image with Change card in the row's More menu, then Update to can run.")
    if r.get("multi_fixed"):
        return ("PAD can't swap a new version into this multi-boot card. Build its games for the new version, then make "
                "a new card on the Multi-boot tab.")
    if not r.get("multi") and (not r.get("project") or r.get("project_missing")):
        return ("PAD has no project of this card yet, so it has no changes to carry onto %s. Extract the card "
                "or open its project first." % r["newer"])
    return ""


def link_network(rows, network):
    """*rows* with each one's network address - the one it was linked to, else the one machine remote access found
    running its game (several of the same game: none is guessed) - and the found machines no row runs.
    -> ``(rows, unlinked)``."""
    from ..core.pad_ssh_key import same_game
    rows = [dict(r) for r in rows]
    taken = {r["address"] for r in rows if r.get("address")}
    for r in rows:
        if r.get("address") or not r.get("game"):
            continue
        same = [n for n in network if same_game(n["game"], r["game"]) and n["address"] not in taken]
        if len(same) == 1:
            r["address"] = same[0]["address"]
            taken.add(r["address"])
    return rows, [n for n in network if n["address"] not in taken]


def _games(card):
    """PAD-1632: the name of every game image on the card *card*, boot-menu order ([] when it cannot be read)."""
    try:
        from ..plugins.stern import multiimage
        names = [multiimage.pretty(img) for img in multiimage.images_for_path(card)]
    except Exception:                                   # noqa: BLE001
        return []
    if len(names) > 1:
        # a multi-boot card: as its own boot menu names them (three builds of one game are all "Godzilla LE")
        from . import card_preview
        titles = card_preview.menu_titles(card)
        if len(titles) == len(names):
            names = [t or n for t, n in zip(titles, names)]
    return names


def _art(card):
    """PAD-1632: small pictures of the card's game splashes (webui/card_preview.thumbs); [] in a test run, which
    has no card worth reading."""
    if os.environ.get("PAD_UI_NO_ART"):
        return []
    from . import card_preview
    return card_preview.thumbs(card)


def _card_games(mfr, card):
    """``(names, small pictures)`` of the games on the card.  A Spike 2 card is read here; any other maker's file
    only says what webui/multi_games.py has kept, since reading it takes seconds (PAD-2483:
    :meth:`MachinesMixin._machines_look` reads it while the page is open)."""
    from . import multi_games
    platform = multi_games.platform_of(mfr, card)
    if platform == "stern":     # parity: dispatch, a Spike 2 card is read straight off its partitions
        games = _games(card)
        return games, _art(card) if games else []
    got = multi_games.cached(card, platform) or {}
    return list(got.get("titles") or []), [] if os.environ.get("PAD_UI_NO_ART") else list(got.get("thumbs") or [])


def _file_multi(mfr, card):
    """:func:`_multi` for the other makers' files (PAD-2500), once the page has read the file's games."""
    from . import multi_games
    return multi_games.updatable(mfr, card)


def _multi(card):
    """True when the card image *card* carries more than one game image (cached on the file's identity)."""
    try:
        from ..plugins.stern import multiimage
        return len(multiimage.images_for_path(card)) > 1
    except Exception:                                   # noqa: BLE001
        return False


_MULTI_S3 = {}


def _is_spike3(card):
    """True for a Spike 3 card image (or SD card) at *card*: a few sectors read, never raises."""
    if not card:
        return False
    try:
        from ..plugins.stern import spike3
        return bool(spike3.is_spike3_card(card))  # parity: dispatch, each era has its own card detection
    except Exception:                                   # noqa: BLE001 - no card, no plugin: Spike 2 as before
        return False


def _is_spike1(card):
    """True for a Spike 1 card image at *card* (PAD-2446): its partition table read, never raises."""
    if not card:
        return False
    try:
        from ..plugins.stern.formats import detect_spike1_game
        return detect_spike1_game(card) is not None
    except Exception:                                   # noqa: BLE001 - unreadable: Spike 2 as before
        return False


def _multi_s3(card):
    """PAD-2122: True when *card* is a Stern Spike 3 multi-boot card (cached on the file's identity)."""
    try:
        st = os.stat(card)
    except OSError:
        return False
    key = (os.path.normcase(os.path.abspath(card)), st.st_size, st.st_mtime_ns)
    if key not in _MULTI_S3:
        from ..core import game_update
        _MULTI_S3[key] = game_update.spike3_multiboot(card)
    return _MULTI_S3[key]


def _and(words):
    words = list(words)
    return words[0] if len(words) == 1 else \
        ", ".join(words[:-1]) + " and " + words[-1]


def _cap(text):
    return text[:1].upper() + text[1:]


def _stamp(ts):
    when = datetime.datetime.fromtimestamp(float(ts))
    return when.strftime("%H:%M") if when.date() == datetime.date.today() \
        else when.strftime("%b %d")


def _same(a, b):
    if not a or not b:
        return False
    return os.path.normcase(os.path.normpath(a)) == \
        os.path.normcase(os.path.normpath(b))
