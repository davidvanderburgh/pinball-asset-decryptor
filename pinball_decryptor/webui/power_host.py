"""Machines on a smart plug, in the app (PAD-2601): what My machines and the phone page show, the On / Off button, and
the schedule. The ``shellx`` service owns one (shellx_machines.py); core/machine_power.py talks to the plugs and
core/power_schedule.py knows the times.

Every Off, whoever asks for it, goes through :meth:`turn`: refused while PAD writes to a card or a machine or a game is
known to be played; asked about when nothing can say whether one is. The schedule can't be asked, so it goes ahead
then, and waits out a game or a write.

:meth:`turn`, :meth:`for_phones`, :meth:`test` and :meth:`switches` run on any thread; everything else on the UI loop.
"""

import datetime
import logging
import threading
import time
import uuid

from . import compat
from ..core import machine_power, power_schedule
from ..core.keep_awake import KeepAwake

log = logging.getLogger(__name__)

TICK_MS = 5000
#: how often a plug's state is read while somebody looks, and how long a schedule waits between tries (seconds)
READ_EVERY, TRY_EVERY = 10.0, 60.0
#: after a Send the machine starts its game again, or puts an update in, for about this long
SETTLE = 120.0

WRITING = "PAD is building or writing a card. Switch the machine off when that is done."
SENDING = "PAD is sending to a machine. Switch the machine off when that is done."
SETTLING = "PAD just sent to this machine and it is starting again. Switch it off in a couple of minutes."
CHANGING = "PAD is changing something on this machine. Switch it off when that is done."
PLAYING = "A game is being played on %s. Switch it off when the game is over."
UNSURE = "PAD can't tell whether a game is being played on %s. Switch it off anyway?"
GONE = "This machine has no smart plug set up any more."
BUSY = "The plug is being switched already."
SLOW = "The app did not answer in time. Try again."


def _host(address):
    return (address or "").rsplit("@", 1)[-1].split(":", 1)[0]


class PowerHost:
    def __init__(self, shell, store=None, plugs=machine_power, now=time.time, clock=time.monotonic):
        self.shell, self.app, self.window, self.loop = shell, shell.app, shell.window, shell.ctx.loop
        self.store, self.plugs = store or machine_power.Store(), plugs
        self._now, self._clock = now, clock
        self._on = {}                                   # key -> True / False / None (its plug can't be read)
        self._why = {}                                  # key -> why not
        self._read_at, self._reading = {}, set()
        self._going = {}                                # key -> True / False, on its way now
        self._pressed = set()                           # pressed on My machines, its answer not here yet
        self._due = {}                                  # key -> the scheduled time being carried out
        self._rows = {}                                 # key -> (name, address), of My machines' rows
        self._loaded, self._asked = False, None         # My machines' rows are read; when they were asked for
        self._phones = ()                               # what the phones are told, replaced whole
        self._awake, self._held = KeepAwake("Pinball Asset Decryptor switches a machine on and off by a schedule"), False
        self._closed = False
        self._publish()
        self.loop.after(TICK_MS, self._tick)

    # -------------------------------------------------------------------------------- which machines
    def follow(self, rows, network):
        """My machines read its rows again: names and addresses, and a machine that has another key now."""
        store, before = self.store, dict(self.store.machines)
        for r in rows:
            if r.get("address"):
                store.rekey("net:" + r["address"], r["id"])
        try:
            from ..core import pad_ssh_key
            who = {m["address"]: list(m.get("host_key") or ()) for m in pad_ssh_key.machines()}
        except Exception:                               # noqa: BLE001 - then nothing moved
            who = {}
        for key, one in list(store.machines.items()):
            if not key.startswith("net:"):
                continue
            address = key[4:]
            if address in who:
                one["who"] = who[address] or one.get("who")
            elif one.get("who"):                        # the router gave it another address
                to = next((a for a, w in who.items() if w == one["who"]), None)
                row = next((r["id"] for r in rows if to and r.get("address") == to), None)
                if to:
                    store.rekey(key, row or "net:" + to)
        self._rows = {r["id"]: (r.get("name") or r.get("title") or "", r.get("address") or "") for r in rows}
        self._rows.update({"net:" + n["address"]: (n.get("name") or n.get("title") or "", n["address"])
                           for n in network})
        self._loaded = True
        renamed = False
        for key, one in store.machines.items():
            name = self._rows.get(key, ("",))[0]
            if name and name != one["name"]:
                one["name"], renamed = name, True
        if renamed or before.keys() != store.machines.keys():
            self._save()
        self._publish()

    def has(self, key):
        return key in self.store.machines

    def _name(self, key):
        return (self.store.machines.get(key) or {}).get("name") or self._rows.get(key, ("",))[0] or "the machine"

    def _address(self, key):
        return self._rows.get(key, ("", ""))[1] or (key[4:] if key.startswith("net:") else "")

    def _save(self):
        try:
            self.store.save()
        except OSError as e:
            self.window.append_log("The smart plugs could not be saved: %s" % e, "error")

    def _forget_state(self, key):
        for kept in (self._on, self._why, self._read_at, self._due):
            kept.pop(key, None)

    def drop(self, key):
        if self.store.drop(key):
            self._forget_state(key)
            self._save()
            self._publish()

    def add_by_name(self, name=None):
        """A machine PAD has no card and no address of: any game with a power cord."""
        if name is None:
            name = compat.simpledialog.askstring("Add a machine by name", "A name for this machine (yours to choose):",
                                                 initialvalue="")
        name = (name or "").strip()[:80]
        if not name:
            return None
        key = "own:" + uuid.uuid4().hex[:12]
        self.store.machines[key] = {"name": name, "plug": None, "rules": [], "done": 0, "who": None}
        self._save()
        self._publish()
        return key

    def rename(self, key, name=None):
        one = self.store.machines.get(key)
        if one is None:
            return False
        if name is None:
            name = compat.simpledialog.askstring("Rename machine", "A name for this machine:", initialvalue=one["name"])
        name = (name or "").strip()[:80]
        if not name:
            return False
        one["name"] = name
        self._save()
        self._publish()
        return True

    def forget(self, key):
        if not self.has(key) or not compat.messagebox.askyesno(
                "Remove machine", "Take %s off My machines?%s" % (self._name(key), self.shell.machine_goes(key))):
            return False
        self.drop(key)
        self.shell.service_drop(key)
        return True

    # -------------------------------------------------------------------------------- the dialog
    def form(self, key):
        """What the dialog starts from. A saved password or token never goes to the page: only that there is one."""
        one = self.store.machines.get(key) or {}
        plug = one.get("plug") or {}
        return {"key": key, "name": self._name(key), "set": bool(plug), "kind": plug.get("kind") or "",
                "address": plug.get("address") or "", "outlet": plug.get("outlet") or 1, "entity": plug.get("entity") or "",
                "password": "", "has_password": bool(plug.get("password")), "ha_address": self.store.ha["address"],
                "token": "", "has_token": bool(self.store.ha["token"]), "rules": [dict(r) for r in one.get("rules") or []],
                "awake": self.store.awake}

    @staticmethod
    def _same_place(now, saved, kind):
        """A saved password or token goes to the address it was saved for, never to another one (PAD-2632: an agent can
        make these calls too)."""
        if machine_power.base(now, kind) != machine_power.base(saved, kind):
            raise machine_power.PowerError("The address changed. Type the %s again." % ("token" if kind == "ha" else "password"))

    def _typed(self, form):
        """The plug as the dialog has it, with what is saved where a password was left alone."""
        saved = (self.store.machines.get(form.get("key")) or {}).get("plug") or {}
        kind = form.get("kind")
        if kind == "ha":
            token = (form.get("token") or "").strip()
            if not token and self.store.ha["token"]:
                self._same_place(form.get("ha_address"), self.store.ha["address"], kind)
                token = self.store.ha["token"]
            return {"kind": kind, "entity": form.get("entity") or "", "address": form.get("ha_address") or "", "token": token}
        password = form.get("password") or ""
        if not password and form.get("has_password") and saved.get("kind") == kind:
            password = saved.get("password") or ""
            if password:
                self._same_place(form.get("address"), saved.get("address"), kind)
        return {"kind": kind, "address": form.get("address") or "", "password": password, "outlet": form.get("outlet") or 1}

    def switches(self, form):
        try:
            return {"switches": self.plugs.ha_switches(self._typed(form)), "why": ""}
        except (machine_power.PowerError, ValueError) as e:
            return {"switches": [], "why": str(e)}

    def test(self, form):
        """Read the plug as typed. Nothing is switched."""
        try:
            on = self.plugs.read(self._typed(form))
        except (machine_power.PowerError, ValueError) as e:
            return {"ok": False, "text": str(e)}
        if on is None:
            return {"ok": False, "text": "Home Assistant knows this switch, but can't reach it right now."}
        return {"ok": True, "text": "It answers. The plug is on." if on else "It answers. The plug is off."}

    def save_form(self, form):
        """'' when it is kept, else what has to be changed first."""
        key = form.get("key") or ""
        if not self.has(key) and key not in self._rows:
            return GONE
        try:
            typed = self._typed(form)
            plug = machine_power.clean_plug(typed)
            rules = machine_power.clean_rules(form.get("rules"))
            if typed["kind"] == "ha":
                machine_power.base(typed["address"], "ha")
                if not typed["token"]:
                    raise machine_power.PowerError("Home Assistant needs a token.")
        except (machine_power.PowerError, ValueError) as e:
            return str(e)
        if typed["kind"] == "ha":
            self.store.ha = {"address": typed["address"].strip(), "token": typed["token"]}
        one = self.store.machines.setdefault(key, {"name": self._name(key), "rules": [], "done": 0, "who": None})
        if rules != one["rules"]:
            one["done"] = self._now()                   # a time that has gone by today is not made up for
        one.update(plug=plug, rules=rules)
        self.store.awake = form.get("awake") is not False
        self._forget_state(key)
        self._save()
        self._publish()
        self._read(key)
        return ""

    def unplug(self, key):
        """The machine is on no plug any more; one added by name stays in the list."""
        one = self.store.machines.get(key)
        if one is None:
            return False
        if key.startswith("own:"):
            one.update(plug=None, rules=[])
            self._forget_state(key)
            self._save()
            self._publish()
        else:
            self.drop(key)
        return True

    # -------------------------------------------------------------------------------- what is shown
    def _view(self, key, one):
        ahead = power_schedule.upcoming(one["rules"], self._now()) if one["plug"] else None
        return {"key": key, "name": self._name(key), "plug": bool(one["plug"]), "on": self._on.get(key),
                "asking": key in self._pressed,
                "going": {True: "on", False: "off"}.get(self._going.get(key), ""), "why": self._why.get(key, ""),
                "next": [ahead[0], ahead[1]] if ahead else None,
                "waiting": self._due.get(key, {}).get("waiting", "")}

    def _publish(self):
        views = {key: self._view(key, one) for key, one in self.store.machines.items()}
        # one with no row of its own: added by name, or its row went without it
        own = [key for key in views if key.startswith("own:") or self._loaded and key not in self._rows]
        self.shell.set(power={"machines": views, "own": own})
        self._phones = tuple({"id": key, "name": v["name"], "on": v["on"], "going": v["going"], "why": bool(v["why"]),
                              "next": v["next"], "waiting": bool(v["waiting"])} for key, v in views.items() if v["plug"])
        want = self.store.awake and any(one["plug"] and one["rules"] for one in self.store.machines.values())
        if want != self._held and not self._closed:
            self._held = want
            (self._awake.acquire if want else self._awake.release)()

    def for_phones(self):
        return list(self._phones)

    def _looked_at(self):
        phone = getattr(self.window.service("network"), "phone", None)
        return bool(getattr(self.shell, "_mach_open", False) or getattr(phone, "_phones", 0))

    def _read(self, key):
        """Read a plug's state on a worker."""
        plug = self.store.plug(key)
        if plug is None or key in self._reading or key in self._going:
            return
        self._reading.add(key)
        self._read_at[key] = self._clock()

        def work():
            on, why = None, ""
            try:
                on = self.plugs.read(plug)
                if on is None:
                    why = "Home Assistant can't reach this plug."
            except machine_power.PowerError as e:
                why = str(e)
            except Exception:                           # noqa: BLE001 - shown as not answering
                log.exception("reading a smart plug")
                why = "The plug could not be read."
            self.loop.post(done, on, why)

        def done(on, why):
            self._reading.discard(key)
            if self.store.plug(key) != plug or key in self._going:
                return                                  # changed, or switched, meanwhile
            if (self._on.get(key), self._why.get(key, "")) != (on, why):
                self._on[key], self._why[key] = on, why
                self._publish()
        threading.Thread(target=work, name="pad-power-read", daemon=True).start()

    # -------------------------------------------------------------------------------- on and off
    def going_off(self, address):
        """The name of the machine at *address* when its Off is on its way, else ''. Send asks before it starts."""
        host = _host(address)
        return next((self._name(k) for k, on in self._going.items() if not on and host and _host(self._address(k)) == host), "")

    def _writing(self, key):
        """Why nothing may be switched off now, or ''."""
        app, window = self.app, self.window
        if getattr(app, "_send_active", False):
            return SENDING
        queue = getattr(app, "_queue_driving", None)
        if getattr(app, "_flash_run_active", False) or getattr(app, "_port_active", False) \
                or getattr(app, "_revert_active", False) \
                or getattr(window, "_running", False) and getattr(window, "_run_mode", None) == "write" \
                and not (queue and queue()):             # builds of the queue and of the night only make files
            return WRITING
        parts = window.service("partitions")
        if getattr(parts, "_busy_kind", None) == "replace":
            return WRITING
        net = window.service("network")
        if (getattr(self.shell, "_sg", None) or {}).get("step") == "copy" or net is not None and net.get("setup_busy"):
            return WRITING
        host = _host(self._address(key))
        if net is not None and (net.get("direct_busy") or net.get("care_busy")) \
                and (not host or _host(net.get("address")) == host):
            return CHANGING
        if getattr(self.shell, "_mach_restoring", 0):
            return CHANGING
        rules = getattr(self.shell, "rules", None)      # PAD-2777
        if rules is not None and host and rules.switching(host):
            return CHANGING
        to, when = getattr(app, "_last_send", ("", None))
        if when is not None and host and _host(to) == host and self._clock() - when < SETTLE:
            return SETTLING
        return ""

    def _playing(self, key, address):
        """Whether a game is on, on a worker: True, False or None (nothing can say)."""
        host = _host(address)
        if not host:
            return None
        phone = getattr(self.window.service("network"), "phone", None)
        server = getattr(phone, "server", None)
        said = server.board.playing(host) if server is not None else None
        if said is not None:
            return said
        try:
            from ..core import machine_care, remote_send
            machine = remote_send.connect(address, look=False)
            try:
                return machine_care.playing_now(machine)
            finally:
                machine.close()
        except Exception:                               # noqa: BLE001 - not reachable: nothing can say
            return None

    def turn(self, key, on, sure=False, who="app"):
        """Switch a machine. ``(reason, ask)``: the reason is '' when it was done; *ask* says the reason is a question,
        to be asked again with *sure*. Never call it on the UI loop: it waits for the plug."""
        try:
            return self._turn(key, bool(on), sure, who)
        except (TimeoutError, RuntimeError):            # the app is closing, or stuck
            return SLOW, False

    def _turn(self, key, on, sure, who):
        def begin():
            plug = self.store.plug(key)
            if plug is None:
                return GONE
            if key in self._going:
                return BUSY
            why = "" if on else self._writing(key)
            return why or (plug, self._name(key), self._address(key))
        got = self.loop.call(begin, timeout=5)
        if isinstance(got, str):
            return got, False
        plug, name, address = got
        if not on:
            playing = self._playing(key, address)
            if playing:
                return PLAYING % name, False
            if playing is None and not sure and who != "schedule":
                return UNSURE % name, True

        gate = threading.Lock()
        state = {"late": False}

        def go():
            """The last look, on the loop, where every run starts: from here on Send stays away."""
            with gate:
                if state["late"]:
                    return SLOW
                if self.store.plug(key) != plug:
                    return GONE
                if key in self._going:
                    return BUSY
                why = "" if on else self._writing(key)
                if not why:
                    self._going[key] = on
                    self._publish()
                return why
        try:
            why = self.loop.call(go, timeout=5)
        except TimeoutError:
            with gate:
                state["late"] = True
                if key in self._going:
                    self.loop.post(self._turned, key, plug, on, who, SLOW)
            raise
        if why:
            return why, False
        try:
            self.plugs.switch(plug, on)
        except machine_power.PowerError as e:
            why = str(e)
        except Exception:                               # noqa: BLE001 - said, never raised into a page
            log.exception("switching a smart plug")
            why = "The plug could not be switched."
        self.loop.post(self._turned, key, plug, on, who, why)
        return why, False

    def _turned(self, key, plug, on, who, why):
        self._going.pop(key, None)
        if self.store.plug(key) == plug:
            if why:
                self._on[key], self._why[key] = None, why
                self._read_at[key] = 0.0                # look again soon: which way it stands now is not known
            else:
                self._on[key], self._why[key], self._read_at[key] = on, "", self._clock()
                if who != "schedule":                   # the owner had their say: what the schedule waited to do is off
                    due = self._due.pop(key, None)
                    if due:
                        self._done(key, due["when"])
                self.window.append_log("%s switched %s%s." % (
                    self._name(key), "on" if on else "off",
                    {"schedule": " by its schedule", "phone": " from the phone page"}.get(who, "")), "info")
        self._publish()

    def press(self, key, on, sure=False):
        """The button on My machines."""
        if not self.has(key) or key in self._pressed:
            return False
        self._pressed.add(key)                          # asking a machine that is off about its game takes seconds
        self._publish()

        def work():
            why, ask = SLOW, False
            try:
                why, ask = self.turn(key, on, sure)
            finally:
                self.loop.post(said, why, ask)

        def said(why, ask):
            self._pressed.discard(key)
            self._publish()
            if not why:
                return
            if ask:
                if compat.messagebox.askyesno("Switch off", why, icon="warning"):
                    self.press(key, on, True)
            else:
                compat.messagebox.showwarning("Switch on" if on else "Switch off", why)
        threading.Thread(target=work, name="pad-power", daemon=True).start()
        return True

    # -------------------------------------------------------------------------------- the schedule
    def _tick(self):
        if self._closed:
            return
        try:
            if self._known():
                for key in list(self.store.machines):
                    self._schedule(key)
            if self._looked_at():
                now, moved = self._clock(), False
                for key in list(self.store.machines):
                    moved = True
                    if now - self._read_at.get(key, float("-inf")) >= READ_EVERY:
                        self._read(key)
                if moved:
                    self._publish()                     # the next time moves on by itself
        except Exception:                               # noqa: BLE001 - one bad tick must not end the schedule
            log.exception("the power schedule")
        self.loop.after(TICK_MS, self._tick)

    def _known(self):
        """Whether the machines' addresses are read. My machines reads them when it is opened; the schedule needs them
        with the page closed too, or it could not ask a machine whether a game is on."""
        if self._loaded or not self.store.machines:
            return True
        if self._asked is None:
            self._asked = self._clock()
            self.shell._machines_refresh()
        return self._clock() - self._asked > TRY_EVERY  # they can't be read: the plugs still work

    def _done(self, key, when):
        one = self.store.machines.get(key)
        if one is not None:
            one["done"] = max(when, one["done"])
            self._save()

    def _schedule(self, key):
        one = self.store.machines[key]
        if not one["plug"] or not one["rules"]:
            self._due.pop(key, None)
            return
        now = self._now()
        if one["done"] > now:                           # the computer's clock was set back
            one["done"] = now
        gone = power_schedule.events(one["rules"], one["done"], now)
        if not gone:
            return
        when, on = gone[-1]                             # only the last one says how the machine should be now
        due = self._due.get(key)
        if due is None or due["when"] != when:
            if now - when > power_schedule.LATE:
                self._say(key, "%s was not switched %s at %s: PAD was closed or the computer was asleep." % (
                    self._name(key), "on" if on else "off", self._at(when)))
                self._done(key, when)
                return
            due = self._due[key] = {"when": when, "on": on, "next": 0.0, "busy": False, "failed": None, "waiting": ""}
        if due["busy"] or self._clock() < due["next"]:
            return
        due["busy"] = True

        def work():
            why = ""
            try:
                plug = self.store.plug(key)
                try:
                    there = plug is not None and self.plugs.read(plug) is on
                except machine_power.PowerError:
                    there = False
                if not there:
                    why = self.turn(key, on, who="schedule")[0]
            except Exception:                           # noqa: BLE001 - tried again
                log.exception("the power schedule")
                why = SLOW
            self.loop.post(self._scheduled, key, due, why)
        threading.Thread(target=work, name="pad-power-schedule", daemon=True).start()

    def _scheduled(self, key, due, why):
        due["busy"] = False
        if self._due.get(key) is not due:
            return                                      # the owner, or a later time, came first
        name, word = self._name(key), "on" if due["on"] else "off"
        if not why:
            del self._due[key]
            self._done(key, due["when"])
            self._publish()
            return
        due["next"] = self._clock() + TRY_EVERY
        # a game or a write ends by itself, so that is waited out; a plug that does not answer is given up on
        waits = why in (WRITING, SENDING, SETTLING, CHANGING, BUSY) or why == PLAYING % name
        if waits:
            due["failed"] = None
            if not due["waiting"]:
                self._say(key, "%s should go %s now, at %s. PAD waits: %s" % (name, word, self._at(due["when"]), why))
            due["waiting"] = why
        else:
            due["waiting"] = ""
            if due["failed"] is None:
                due["failed"] = self._clock()
                self._say(key, "%s could not be switched %s: %s PAD keeps trying for half an hour." % (name, word, why),
                          "warning")
            elif self._clock() - due["failed"] > power_schedule.LATE:
                self._say(key, "%s was not switched %s at %s: %s" % (name, word, self._at(due["when"]), why), "error")
                del self._due[key]
                self._done(key, due["when"])
        self._publish()

    def _say(self, key, text, level="info"):
        self.window.append_log(text, level)

    @staticmethod
    def _at(when):
        return datetime.datetime.fromtimestamp(when).strftime("%H:%M")

    def close(self):
        self._closed = True
        if self._held:
            self._held = False
            self._awake.release()
