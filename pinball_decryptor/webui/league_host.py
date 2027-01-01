"""League night's side in the app (PAD-2340): keeps the night (core/league.py) in a file, gives it the scores the
machines post to core/phone_page.py's server, and publishes it for the Network tab and for the page on a TV or a phone.
phone_host.py owns one of these. All of it runs on the UI loop; the server's threads only read :attr:`shown_state`."""

import json
import os
import threading

from . import compat
from ..core import config, desktop, league, qr
from ..core.atomic_file import write_json_atomic


def settings_path():
    """The night belongs to no project: it can have machines of several makers."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "league_night.json")


def _load():
    """``(on, night)``. A file that can't be read is kept beside the new one."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got["on"] is True, league.Night.load(got["night"])
    except OSError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass
    return False, league.Night()


class LeagueHost:
    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.on, self.night = _load()
        self._saved, self._stale, self._drawn = self._dump(), False, ("", None)
        self.shown_state, self._up = self.night.view(), self.night.up()

    def _dump(self):
        return json.dumps({"on": self.on, "night": self.night.keep()})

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
            self.net.log("The league night could not be saved: %s" % e, "error")

    # ------------------------------------------------------------------------------------------------ the page
    def link(self):
        at, server = self.phone.address(), self.phone.server
        return "http://%s:%d/night" % (at, server.port) if at and server and self.on else ""

    def publish(self):
        self._stale = False
        self.shown_state, self._up = self.night.view(), self.night.up()
        link, phone = self.link(), self.phone
        if link != self._drawn[0]:
            self._drawn = link, qr.svg_path(link) if link else None
        listed = {p["name"].casefold() for p in self.night.players}
        self.net.set(league=dict(self.night.full_view(), phone_names=[
                                     n for n in phone.book.typed if n and n.casefold() not in listed], on=self.on, link=link, code=self._drawn[1],
                                 screens=phone._screens, why=phone.trouble() if self.on else ""))

    # ---- who plays, for the machines (PAD-2467); on the server's threads
    def match_names(self, address, game):
        """``(match, its players in play order)`` that the machine at *address* plays next or now, or ``("", [])``."""
        return self._up.get((address, league.title_of(game)), ("", [])) if self.on else ("", [])

    def match_ids(self):
        return frozenset(match for match, _names in self._up.values())

    def tick(self):
        """Once a second while the server runs: what the games being played changed."""
        if self._stale or any(m["state"] == "playing" for m in self.shown_state["matches"]):
            self._save()
            self.publish()

    # ------------------------------------------------------------------------------------------------ the scores
    def take(self, address, doc):
        """A machine posted."""
        if not self.on:
            return
        what, got = self.night.take(address, doc)
        if what == "live":
            self._stale = True                              # many a second: the next tick shows them
            return
        if what == "filled":
            names = {p["id"]: p["name"] for p in self.night.players}
            told = ([_balls(b) for b in got["balls"]] if self.night.format == "golf"
                    else [format(s, ",") for s in got["scores"]])
            self.net.log("League night: %s: %s." % (self.night.machine(got["machine"])["name"], ", ".join(
                "%s %s" % (names[p], s) for p, s in zip(got["players"], told))), "success")
        elif what == "aside":
            self.net.log("League night: a game on %s was set aside. %s" % (got["machine"], got["why"]), "warning")
        self._save()
        self.publish()

    # ------------------------------------------------------------------------------------------------ what the page asks
    def do(self, what, *args):
        """One change to the night; False when it could not be made, which is said."""
        if what not in DOES:
            return False
        try:
            done = DOES[what](self, *args) is not False
        except league.LeagueError as e:
            self.net.toast(str(e), "warn")
            done = False
        self._save()
        self.publish()
        return done

    def _turn(self, on):
        self.on = bool(on)
        self.phone.on_or_off()
        if on:
            self.phone.shown()

    def _start(self):
        self.night.start()
        if not self.on:
            self._turn(True)

    def _finish(self):
        left = sum(1 for m in self.night.matches() if not m["scores"])
        if left and self.night.has_scores() and not compat.messagebox.askyesno(
                "End the night", "%d %s no scores yet and will not count.\n\nEnd the night now?" % (
                    left, "match has" if left == 1 else "matches have"), icon="warning"):
            return False
        self.night.finish()

    def _new(self):
        if self.night.has_scores() and not compat.messagebox.askyesno(
                "New night", "The scores and standings of this night are removed. The players and machines stay.\n\n"
                "Start a new night?", icon="warning"):
            return False
        self.night.new_night()

    def _phone_names(self):
        """Everyone typed on the phone page joins the night."""
        names = [n for n in self.phone.book.typed if n]
        if not names:
            raise league.LeagueError("No names are typed on the phone page yet.")
        if not self.night.add_players(names):
            raise league.LeagueError("Everyone typed on the phone page is on the list already.")

    def _copy(self):
        link = self.link()
        if link:
            self.net.ctx.bus.publish("clipboard", text=link)
        return bool(link)

    def _open(self):
        server = self.phone.server
        if server is None or not self.on:
            return False
        threading.Thread(target=desktop.open_url, args=("http://127.0.0.1:%d/night" % server.port,), daemon=True).start()
        return True


def _balls(n):
    return "missed" if not n else "1 ball" if n == 1 else "%d balls" % n


def _night(name):
    return lambda host, *args: getattr(host.night, name)(*args) and None


#: what the app's page may ask for
DOES = {
    "turn": LeagueHost._turn, "start": LeagueHost._start, "finish": LeagueHost._finish, "new": LeagueHost._new,
    "copy": LeagueHost._copy, "phone_names": LeagueHost._phone_names, "open": LeagueHost._open,
}
DOES.update({name: _night(name) for name in (
    "set_name", "set_format", "set_rounds", "add_players", "rename_player", "remove_player", "return_player",
    "add_machine", "add_heard", "remove_machine", "return_machine", "move_match", "type_scores", "clear_scores",
    "use_other", "drop_other", "set_target", "set_balls")})
