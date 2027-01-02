"""House rules in the app (PAD-2777): what My machines, its window and the phone page show, and the switch itself.
The ``shellx`` service owns one (shellx_machines.py); core/house_rules.py talks to the machines.

Nothing is read from a machine and nothing is shown on a phone until the owner has saved the sets once.  From then on
the settings of a machine that answers are read while somebody looks, to say which set is on.

:meth:`turn`, :meth:`form` and :meth:`for_phones` run on any thread; everything else on the UI loop.
"""
import logging
import threading
import time

from . import compat
from .power_host import SETTLING as POWER_SETTLING, SLOW, TICK_MS, _host
from ..core import house_rules, machine_care

log = logging.getLogger(__name__)

#: how often a machine's settings are read while somebody looks; after one that did not answer; after the first time one
#: that did answer doesn't, as when its game is just saving them (seconds)
READ_EVERY, TRY_EVERY, AGAIN = 60.0, 180.0, 10.0
#: wrong PINs in a row before the phones have to wait, and for how long
TRIES, WAIT = 5, 60.0

GONE = "This set or machine is not in the app any more."
BUSY = "This machine's rules are being switched already."
WRITING = "PAD is working on a card or a machine. Switch the rules when that is done."
SETTLING = "PAD just sent to this machine and it is starting again. Try again in a couple of minutes."
GOING_OFF = "%s is being switched off."
TOO_MANY = "Too many wrong PINs. Try again in a minute."
UNREACHED = "%s did not answer. Is it on?"
FAILED = "The rules could not be switched: %s"


class RulesHost:
    def __init__(self, shell, rules=house_rules, clock=time.monotonic):
        self.shell, self.window, self.loop = shell, shell.window, shell.ctx.loop
        self.rules, self._clock = rules, clock
        self._rows = {}                                 # key -> (name, address) of the machines that can have rules
        self._makers = {}                               # key -> whose machine it is
        self._now = {}                                  # key -> what core's current() said last
        self._next, self._reading = {}, set()           # key -> when to read it again
        self._missed = set()                            # did not answer the last time; still shown
        self._going = {}                                # key -> the set on its way
        self._pressed = set()                           # pressed on My machines, its answer not here yet
        self._wrong, self._wait_until = 0, 0.0          # PINs typed on the phones
        self._lock = threading.Lock()
        self._phones = ()                               # what the phones are told, replaced whole
        self._publish()
        self.loop.after(TICK_MS, self._tick)

    # -------------------------------------------------------------------------------- what is kept
    def _kept(self):
        got = (self.shell._mach_settings() or {}).get("house_rules")
        got = got if isinstance(got, dict) else {}
        return {"sets": self.rules.clean(got.get("sets")), "pin": got.get("pin") is True,
                "code": self.rules.clean_code(got.get("code")),     # never in the state, on a phone or in the log
                "last": got["last"] if isinstance(got.get("last"), dict) else {}}

    def _keep(self, **changed):
        settings = self.shell._mach_settings()
        if settings is not None:
            settings["house_rules"] = dict(self._kept(), **changed)
            self.shell._mach_save()

    # -------------------------------------------------------------------------------- which machines
    def follow(self, rows, network):
        """My machines read its rows again."""
        mine = {r["id"]: (r.get("name") or r.get("title") or "", r["address"]) for r in rows
                if r.get("address") and self.rules.offered(r.get("mfr"))}
        # what remote access found by itself is a Stern machine, as everywhere on that page
        mine.update({"net:" + n["address"]: (n.get("name") or n.get("title") or "", n["address"]) for n in network
                     if n.get("known")})
        self._makers = dict({r["id"]: r.get("mfr") for r in rows if r["id"] in mine},
                            **{k: "stern" for k in mine if k.startswith("net:")})
        for key in [k for k in self._now if mine.get(k, ("", ""))[1] != self._rows.get(k, ("", ""))[1]]:
            del self._now[key]
            self._next.pop(key, None)
        self._rows = mine
        self._publish()

    def _name(self, key):
        return self._rows.get(key, ("",))[0] or "The machine"

    def switching(self, address):
        """The name of the machine at *address* while its rules are switched, else ''."""
        host = _host(address)
        return next((self._name(k) for k in self._going if host and _host(self._rows.get(k, ("", ""))[1]) == host), "")

    # -------------------------------------------------------------------------------- what is shown
    def _publish(self):
        kept = self._kept()
        sets, views = kept["sets"], {}
        for key in self._rows:
            now = self._now.get(key)
            views[key] = {"on": self.rules.which_on(now, sets, kept["last"].get(key, "")) if now else "",
                          "known": bool(now), "going": self._going.get(key, ""), "asking": key in self._pressed,
                          "live": self.rules.live(self._makers.get(key))}
        named = [{"id": s["id"], "name": s["name"]} for s in sets]
        self.shell.set(rules={"sets": named, "machines": views})
        self._phones = {"sets": named, "pin": kept["pin"], "machines": [
            {"id": k, "name": self._name(k), "on": v["on"], "going": v["going"]}
            for k, v in views.items() if sets and (v["known"] or v["going"])]}

    def for_phones(self):
        return self._phones

    def _connect(self, address):
        from ..core import remote_send
        return remote_send.connect(address, look=False)

    def _read(self, key):
        """Read a machine's settings on a worker."""
        address = self._rows[key][1]
        if key in self._reading or key in self._going:
            return
        self._reading.add(key)

        def work():
            now = None
            try:
                machine = self._connect(address)
                try:
                    now = self.rules.current(machine)
                finally:
                    machine.close()
            except Exception as e:                      # noqa: BLE001 - off, or nothing PAD can read: not shown
                log.info("no settings read from a machine: %s", e)
            self.loop.post(done, now)

        def done(now):
            self._reading.discard(key)
            if key not in self._going and self._rows.get(key, ("", ""))[1] == address:
                self._learn(key, now)
        threading.Thread(target=work, name="pad-rules-read", daemon=True).start()

    def _learn(self, key, now):
        if not now and key in self._now and key not in self._missed:
            self._missed.add(key)
            self._next[key] = self._clock() + AGAIN
            return
        self._missed.discard(key)
        self._next[key] = self._clock() + (READ_EVERY if now else TRY_EVERY)
        if now != self._now.get(key):
            if now:
                self._now[key] = now
            else:
                del self._now[key]
            self._publish()

    def _tick(self):
        try:
            if self.shell.power._looked_at() and self._kept()["sets"]:
                online = (self.shell.get("machines") or {}).get("online") or {}
                for key, (_name, address) in self._rows.items():
                    if self._clock() >= self._next.get(key, 0.0) and online.get(address) is not False:
                        self._read(key)
        except Exception:                               # noqa: BLE001 - one bad tick must not end the looking
            log.exception("the house rules")
        self.loop.after(TICK_MS, self._tick)

    # -------------------------------------------------------------------------------- the window
    def form(self, key):
        """What the window starts from, with the machine's settings read now.  Not on the UI loop."""
        row = self._rows.get(key)
        if row is None:
            return None
        now, why = None, ""
        try:
            machine = self._connect(row[1])
            try:
                now = self.rules.current(machine)
            finally:
                machine.close()
        except machine_care.CareError as e:
            why = str(e)
        except Exception as e:                          # noqa: BLE001 - said in the window
            log.info("no settings read from a machine: %s", e)
            why = UNREACHED % self._name(key)
        kept = self._kept()
        if now:
            self.loop.post(lambda: key in self._rows and key not in self._going and self._learn(key, now))
        return {"key": key, "name": self._name(key), "sets": kept["sets"] or self.rules.starters((now or {}).get("values")),
                "saved": bool(kept["sets"]), "pin": kept["pin"], "code": bool(kept["code"]),
                "live": self.rules.live(self._makers.get(key)), "card_pin": self.rules.own_pin(self._makers.get(key)), "now": now, "why": why, "most": self.rules.MOST_SETS,
                "longest": self.rules.LONGEST_NAME,
                "settings": [{"id": k, "label": label, "low": low, "high": high, "words": {str(n): w for n, w in words.items()}}
                             for k, (label, low, high, words) in self.rules.SETTINGS.items()]}

    def save(self, sets, pin, code="", key=""):
        """'' when they are kept, else what has to be changed first.  *code* '' leaves the app's own PIN as it is; *key* is
        the machine the window is open for."""
        why = self.rules.wrong(sets)
        if why:
            return why
        code = str(code or "").strip()
        new = self.rules.clean_code(code)
        none = not new and not self._kept()["code"] and key in self._makers and not self.rules.own_pin(self._makers[key])
        if pin is True and ((code and not new) or none):
            return house_rules.NEED_CODE
        self._keep(sets=self.rules.clean(sets), pin=pin is True, **({"code": new} if new else {}))
        self._publish()
        return ""

    # -------------------------------------------------------------------------------- the switch
    def _on_loop(self, fn, undo):
        """*fn* on the UI loop.  Given up after 5 s: then it doesn't run any more, or *undo* does."""
        gate, state = threading.Lock(), {"late": False, "ran": False}

        def run():
            with gate:
                if state["late"]:
                    return None
                state["ran"] = True
                return fn()
        try:
            return self.loop.call(run, timeout=5)
        except TimeoutError:
            with gate:
                state["late"] = True
                if state["ran"]:
                    self.loop.post(undo)
            raise

    def _guess(self, address, machine, typed, name):
        """'' when the PIN *typed* on a phone is right, else what to say.  One at a time, so nobody can try faster."""
        with self._lock:
            if self._clock() < self._wait_until:
                return TOO_MANY
            why = self.rules.check_pin(machine, typed, name, self._kept()["code"])
            if why == house_rules.WRONG_PIN:
                self._wrong += 1
                if self._wrong >= TRIES:
                    self._wrong, self._wait_until = 0, self._clock() + WAIT
            elif not why:
                self._wrong = 0
            return why

    def turn(self, key, ident, sure=False, pin=None, who="app"):
        """Put a set on a machine.  ``(reason, ask, said)``: the reason is '' when it was done, and *said* is then what to
        tell; *ask* says the reason is a question, to be asked again with *sure*.  Never on the UI loop: it waits for
        the machine."""
        try:
            return self._turn(key, ident, sure, pin, who)
        except (TimeoutError, RuntimeError):            # the app is closing, or stuck
            return SLOW, False, ""

    def _turn(self, key, ident, sure, pin, who):
        def begin():
            kept = self._kept()
            one = next((s for s in kept["sets"] if s["id"] == ident), None)
            row = self._rows.get(key)
            if one is None or row is None:
                return GONE
            if self.switching(row[1]):
                return BUSY
            power = self.shell.power
            if power.going_off(row[1]):
                return GOING_OFF % self._name(key)
            why = power._writing(key)
            if why:
                return SETTLING if why == POWER_SETTLING else WRITING
            # from here on Send and the smart plug stay away
            self._going[key] = ident
            self._publish()
            return one, self._name(key), row[1], kept["pin"]
        got = self._on_loop(begin, lambda: self._over(key))
        if got is None or isinstance(got, str):
            return got or SLOW, False, ""
        one, name, address, guarded = got
        now, text = None, ""
        try:
            try:
                machine = self._connect(address)
            except Exception as e:                      # noqa: BLE001 - said, never raised into a page
                log.info("a machine did not answer: %s", e)
                return UNREACHED % name, False, ""
            try:
                if guarded and who == "phone":
                    why = self._guess(address, machine, pin, name)
                    if why:
                        return why, False, ""
                told = self._told(address)
                if told:
                    return house_rules.PLAYING % name, False, ""
                from ..core import machine_backups
                res = self.rules.switch(machine, one["values"], name, sure=sure, over=told is False,
                                        keep=machine_backups.keep_of(self.shell._mach_settings() or {}))
            finally:
                machine.close()
            if res["status"] == "ask":
                return house_rules.UNSURE % name, True, ""
            now = res["now"]
            text = ("%s already plays by %s." if res["status"] == "same" else
                    "%s plays by %s now." if res.get("live") else
                    "%s plays by %s now. Its game is starting again.") % (name, one["name"])
            if res["lacks"]:
                text += " This game has no setting for: %s." % ", ".join(res["lacks"])
            return "", False, text
        except machine_care.CareError as e:
            return str(e), False, ""
        except Exception as e:                          # noqa: BLE001 - said, never raised into a page
            log.exception("switching a machine's rules")
            return FAILED % e, False, ""
        finally:
            self.loop.post(self._over, key, now, ident, text, who)

    def _told(self, address):
        """Whether a game is on, by the machine's own score posts: True, False or None."""
        phone = getattr(self.window.service("network"), "phone", None)
        server = getattr(phone, "server", None)
        return server.board.playing(_host(address)) if server is not None else None

    def _over(self, key, now=None, ident="", text="", who="app"):
        self._going.pop(key, None)
        if now:
            self._now[key], self._next[key] = now, self._clock() + READ_EVERY
            self._keep(last=dict({k: v for k, v in self._kept()["last"].items() if k in self._rows}, **{key: ident}))
            self.window.append_log(text + (" Switched from the phone page." if who == "phone" else ""), "info")
        self._publish()

    def press(self, key, ident, sure=False):
        """A set picked on My machines."""
        if key not in self._rows or key in self._pressed:
            return False
        self._pressed.add(key)
        self._publish()

        def work():
            why, ask, text = SLOW, False, ""
            try:
                why, ask, text = self.turn(key, ident, sure)
            finally:
                self.loop.post(said, why, ask, text)

        def said(why, ask, text):
            self._pressed.discard(key)
            self._publish()
            if not why:
                self.window.toast(text, "success", ms=9000)
            elif ask:
                if compat.messagebox.askyesno("House rules", why, icon="warning"):
                    self.press(key, ident, True)
            else:
                compat.messagebox.showwarning("House rules", why)
        threading.Thread(target=work, name="pad-rules", daemon=True).start()
        return True
