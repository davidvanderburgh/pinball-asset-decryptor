"""Phone alerts' side in the app (PAD-2552): on or off, the topic the owner's phone gets them from, whose scores are
theirs, and what was found already. core/phone_alerts.py decides what is worth a notice and sends it.

phone_host.py owns one of these, as it owns the league's: the machines post their scores to the same server, which runs
while any of the three is on. :meth:`heard`, :meth:`asked` and :meth:`ticked` are called on the server's threads,
:meth:`look_at`, :meth:`seen` and :meth:`service` on workers, everything else on the UI loop."""

import json
import logging
import os
import threading
import time

from . import compat
from ..core import config, phone_alerts, qr
from ..core.atomic_file import write_json_atomic

KINDS = ("beaten", "high", "health", "service")
LOOK_EVERY = 6 * 3600                                       # a machine with no new games is still looked at this often

log = logging.getLogger(__name__)


def settings_path():
    """A file of its own, not settings.json: it holds the topic, which is all it takes to read the alerts."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "phone_alerts.json")


def _load():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError, RecursionError):
        got = {}
    got = got if isinstance(got, dict) else {}
    topic, mine = got.get("topic"), got.get("mine")
    return {"on": got.get("on") is True,
            "topic": topic if isinstance(topic, str) and phone_alerts.TOPIC.fullmatch(topic) else "",
            "mine": phone_alerts.names_in(",".join(n for n in mine if isinstance(n, str))) if isinstance(mine, list) else [],
            **{k: got.get(k) is not False for k in KINDS}, "bests": got.get("bests"), "problems": got.get("problems")}


class AlertsHost:
    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.kept = _load()
        self.watcher = phone_alerts.Watcher(self._tell, self.kept.pop("bests"))
        self.watcher.start_names(self.kept["mine"])
        self.problems = phone_alerts.Problems(self.kept.pop("problems"))
        self.sender = phone_alerts.Sender(self._said)
        self._looks = {}                                    # machine id -> when its problems were looked for
        self._sent, self._kind, self._drawn = "", "", ("", None)
        self._saved = self._dump()
        self._kinds()

    @property
    def on(self):
        return self.kept["on"]

    def _kinds(self):
        self.watcher.beaten, self.watcher.high = self.kept["beaten"], self.kept["high"]

    def _dump(self):
        return json.dumps(dict(self.kept, bests=self.watcher.keep(), problems=self.problems.keep()))

    def _save(self):
        if self.phone.gone:                                 # the files are another program's now (PAD-2776)
            return
        now = self._dump()
        if now == self._saved:
            return
        path = settings_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_json_atomic(path, json.loads(now))
            self._saved = now
        except OSError as e:
            self.net.log("The phone alerts could not be saved: %s" % e, "error")

    def publish(self):
        topic = self.kept["topic"] if self.on else ""
        if topic != self._drawn[0]:
            self._drawn = topic, qr.svg_path(phone_alerts.topic_link(topic)) if topic else None
        self.net.set(alerts=dict(
            {k: self.kept[k] for k in KINDS}, on=self.on, topic=topic, code=self._drawn[1], mine=", ".join(self.kept["mine"]),
            sent=self._sent, sent_kind=self._kind,
            why=self.phone.trouble() if self.on else ""))

    # -------------------------------------------------------------------------------- what the card asks
    def do(self, what, *args):
        if what not in DOES:
            return False
        done = DOES[what](self, *args) is not False
        self._save()
        self.publish()
        return done

    def _turn(self, on):
        self.kept["on"] = bool(on)
        if on and not self.kept["topic"]:
            self.kept["topic"] = phone_alerts.new_topic()
        self._sent = self._kind = ""
        if on:
            self._learn()
        else:
            self.sender.forget()
        self.phone.on_or_off()
        if on:
            self.phone.shown()

    def _set_kind(self, kind, on):
        if kind not in KINDS:
            return False
        self.kept[kind] = bool(on)
        self._kinds()

    def _set_names(self, text):
        names = phone_alerts.names_in(text)
        if names == self.kept["mine"]:
            return
        self.kept["mine"] = names
        self.watcher.set_names(names)
        self._learn()

    def _learn(self):
        """The owner's best scores in the games recorded on this computer, read on a worker."""
        names = list(self.kept["mine"])
        if not names:
            return

        def work():
            from ..core import play_stats
            try:
                bests = play_stats.best_scores(names)
            except Exception:                               # noqa: BLE001 - it learns them from the next games instead
                log.exception("phone alerts: the recorded games")
                return

            def done():
                if names == self.kept["mine"]:
                    self.watcher.learn(bests)
                    self._save()
            self.net.ctx.loop.post(done)
        threading.Thread(target=work, daemon=True, name="pad-alerts-bests").start()

    def _new_topic(self):
        if not compat.messagebox.askyesno(
                "New name", "Make a new name? Your phone gets no more alerts until you add the new name in the ntfy app.",
                icon="warning"):
            return False
        self.sender.forget()
        self.kept["topic"] = phone_alerts.new_topic()
        self._sent = self._kind = ""

    def _copy(self):
        if not self.kept["topic"]:
            return False
        self.net.ctx.bus.publish("clipboard", text=self.kept["topic"])

    def _test(self):
        if not self.on:
            return False
        self._sent, self._kind = "Sending a test…", ""
        self._tell({"title": "Phone alerts are on", "text": "This is a test from PAD.", "tag": "white_check_mark"})

    # -------------------------------------------------------------------------------- the notices
    def _tell(self, notice):
        """Any thread."""
        if not self.on or not self.kept["topic"]:
            return
        say = self.phone._translate()
        self.sender.put(self.kept["topic"], dict(notice, title=say(notice["title"]), text=say(notice["text"])))

    def _said(self, ok, why, notice):
        """The sender's thread: *notice* was sent, or not."""
        def done():
            if ok:
                self._sent, self._kind = "Last alert sent at %s: %s" % (time.strftime("%H:%M"), notice["title"]), "ok"
            else:
                self._sent, self._kind = "The last alert could not be sent: %s." % why.rstrip("."), "err"
                self.net.log("A phone alert could not be sent: %s." % why.rstrip("."), "warning")
            self.publish()
        self.net.ctx.loop.post(done)

    # -------------------------------------------------------------------------------- the scores
    def heard(self, address, doc, names):
        if self.on:
            self.watcher.heard(address, doc, names)

    def asked(self, address, game, mode):
        if self.on:
            self.watcher.asked(address, game, mode)

    def ticked(self):
        if self.on:
            self.watcher.tick()

    def tick(self):
        """Once a second while the server runs, on the UI loop."""
        if self.on:
            self._save()

    # -------------------------------------------------------------------------------- the machine's problems
    def look_at(self, machine, record, result):
        """The pass over My machines has *machine* connected and collected its new games (*result*): look for problems.
        Never raises: the pass goes on to the next machine."""
        if not self.on or not self.kept["health"]:
            return
        mid, now = record["id"], time.monotonic()
        if not result.get("new") and now - self._looks.get(mid, float("-inf")) < LOOK_EVERY:
            return
        try:
            from ..core import machine_check, machine_health, play_stats
            ev = machine_check.evidence_from_machine(machine, mid, lambda title: machine_health.names_for_title(title, []))
            if not ev.games and not ev.crashes and not ev.health:
                return
            self._looks[mid] = now
            news = self.problems.found(mid, machine_check.run(ev)["findings"])
            if news:
                name = play_stats.title_name(record["game"]) if record.get("game") else "Your machine"
                self._tell(phone_alerts.problem_notice(name, news))
        except Exception:                                   # noqa: BLE001 - tried again at the next pass
            log.exception("phone alerts: the check of a machine")
        else:
            self.net.ctx.loop.post(self._save)

    def service(self, name, jobs):
        """Jobs of a machine's service log just became due (PAD-2716). Any thread. False: alerts are off, so nobody
        was told."""
        if not self.on or not self.kept["service"] or not self.kept["topic"]:
            return False
        self._tell(phone_alerts.service_notice(name, jobs))
        return True

    def seen(self, mid, findings):
        """The owner ran Check this machine themselves: what it shows is no news."""
        self.problems.found(mid, findings)
        self.net.ctx.loop.post(self._save)


DOES = {"turn": AlertsHost._turn, "kind": AlertsHost._set_kind, "names": AlertsHost._set_names,
        "new_topic": AlertsHost._new_topic, "copy": AlertsHost._copy, "test": AlertsHost._test}
