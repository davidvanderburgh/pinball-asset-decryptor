"""The live pages' side in the app (PAD-2608): a scoreboard for a TV and one for a stream, on the phone page's server.
phone_host.py owns one of these. The scores are kept in a file (core/live_pages.py ``Records``); what is being played
is the server's own ScoreBoard. The server's threads call :meth:`heard` and :meth:`shown`; the rest runs on the UI loop."""

import ipaddress
import json
import os
import threading

from . import compat
from ..core import config, desktop, league, live_pages, qr
from ..core.atomic_file import write_json_atomic


def settings_path():
    """The scores belong to no project: they are those of every machine in the room."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "live_pages.json")


def _load():
    """``(on, machine, records)``. A file that can't be read is kept beside the new one."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        return got["on"] is True, _address(got.get("machine")), live_pages.Records(got["records"])
    except OSError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass
    return False, "", live_pages.Records()


def _address(value):
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        return ""


class LiveHost:
    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.on, self.machine, self.records = _load()       # machine: the one the overlay's link is for, '' any
        self._heard = []
        self._drawn = "", None

    def _save(self):
        path = settings_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_json_atomic(path, {"on": self.on, "machine": self.machine, "records": self.records.keep()})
        except OSError as e:
            self.net.log("The TV page's scores could not be saved: %s" % e, "error")

    # ------------------------------------------------------------------------------------------------ the pages
    def link(self, page):
        at, server = self.phone.address(), self.phone.server
        if not (at and server and self.on):
            return ""
        return "http://%s:%d/%s" % (at, server.port, self._path(page))

    def _path(self, page):
        return page + ("?machine=" + self.machine if page == "overlay" and self.machine else "")

    def publish(self):
        tv, phone = self.link("tv"), self.phone
        if tv != self._drawn[0]:
            self._drawn = tv, qr.svg_path(tv) if tv else None
        machines = [dict(m) for m in self._heard]
        if self.machine and self.machine not in [m["id"] for m in machines]:
            machines.append({"id": self.machine, "game": ""})
        self.net.set(live=dict(on=self.on, tv=tv, code=self._drawn[1], overlay=self.link("overlay"), machine=self.machine,
                               machines=machines, screens=phone._live_screens, scores=self.records.any(),
                               why=phone.trouble() if self.on else ""))

    def tick(self):
        """Once a second while the server runs: a machine that was not heard before joins the overlay's list."""
        server = self.phone.server
        heard = [{"id": m["source"], "game": league.base_game(m["game"])} for m in server.board.all()] if self.on and server else []
        if heard != self._heard:
            self._heard = heard
            self.publish()

    # ------------------------------------------------------------------------------------------------ on the server's threads
    def heard(self, address, doc, names=()):
        if (self.on or self.phone.phone_on()) and self.records.heard(address, doc, names):
            self.net.ctx.loop.post(self._changed)

    def shown(self, machines):
        return dict(self.records.view(), machines=[
            {"id": m["source"], "game": league.base_game(m["game"]), **{k: m[k] for k in (
                "playing", "player", "ball", "scores", "names", "modes", "last", "silent", "ended")}} for m in machines])

    # ------------------------------------------------------------------------------------------------ what the app's page asks
    def _changed(self):
        self._save()
        self.publish()

    def do(self, what, *args):
        return what in DOES and DOES[what](self, *args) is not False

    def _turn(self, on):
        self.on = bool(on)
        self._save()
        self._tell()
        self.phone.on_or_off()
        if on:
            self.phone.shown()

    def _tell(self):
        """The pages that are open ask again now."""
        if self.phone.server is not None:
            self.phone.server.news.tell()

    def _pick(self, machine):
        self.machine = _address(machine)
        self._changed()

    def _copy(self, page):
        link = self.link(page) if page in PAGES else ""
        if link:
            self.net.ctx.bus.publish("clipboard", text=link)
        return bool(link)

    def _open(self, page):
        server = self.phone.server
        if server is None or not self.on or page not in PAGES:
            return False
        threading.Thread(target=desktop.open_url, args=("http://127.0.0.1:%d/%s" % (server.port, self._path(page)),),
                         daemon=True).start()
        return True

    def _clear(self):
        if not compat.messagebox.askyesno(
                "Clear the scores", "Today's best and the champions are removed from the TV page and the phone page. The machines keep their own "
                "high scores.\n\nClear them?", icon="warning"):
            return False
        self.records.clear()
        self._changed()
        self._tell()


PAGES = ("tv", "overlay")
DOES = {"turn": LiveHost._turn, "pick": LiveHost._pick, "copy": LiveHost._copy, "open": LiveHost._open, "clear": LiveHost._clear}
