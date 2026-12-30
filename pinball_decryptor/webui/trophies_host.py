"""The trophies' side in the app (PAD-2718): the page where they are made (static/js/tabs/trophies.js), and what the TV,
the stream's overlay and the phone page show of them. phone_host.py owns one of these; the rules, the awards and their
file are core/trophies.py.

The server's threads call :meth:`heard`, :meth:`shown` and :meth:`listing`; the rest runs on the UI loop."""

import base64
import os
import threading
import time

from . import compat
from ..core import config, trophies

PICTURES = "*.png *.jpg *.jpeg *.webp *.gif *.bmp"
#: a game that began before the oldest trophy was made may have ended after it
LONGEST_GAME = 6 * 3600


def store_path():
    """No project's: a trophy is for the people who play here, on any machine."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "trophies.json")


def pictures_folder():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "trophies")


class TrophiesHost:
    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.store = trophies.Trophies(store_path(), pictures_folder(), people=phone.players.all)
        self._list = int(time.time()), []                   # its number and what the phones get
        self._busy, self._why = "", {}                      # the trophy whose picture is being read; -> why one was not
        self._reading = threading.Lock()

    @property
    def on(self):
        return self.store.any()

    # ------------------------------------------------------------------------------------------------ the app's page
    def publish(self):
        """Like the players it changes rarely, so it is not part of the phone page's own publish."""
        rows, mfr = self.store.view(), self.net.mfr
        live = self.phone.live
        titles = [t["game"] for t in live.records.view()["champions"]] if live.records.any() else []
        titles += [title for _key, title in live.topper.games()] + [self.net.get("machine_game") or ""]
        titles += [t["game"] for t in rows]
        games = {}
        for title in titles:
            if trophies.game_key(title):
                games.setdefault(trophies.game_key(title), trophies.game_name(title))
        modes = {}
        for name in [*live.modes(), *self.store.modes(), *live.topper.modes("")]:
            modes.setdefault(trophies.mode_key(name), name)
        self.net.set(trophies=dict(
            items=[dict(id=t["id"], name=t["name"], rule=t["rule"], game=t["game"], first=t["first"], words=trophies.said(t),
                        picture=os.path.join(self.store.folder, t["picture"] + ".png") if t["picture"] else "",
                        busy=t["id"] == self._busy, why=self._why.get(t["id"], ""),
                        has=[dict(id=a["id"], name=a["name"], at=a["at"], game=a["game"], score=a["score"]) for a in t["has"]])
                   for t in rows],
            games=sorted(games.values(), key=str.casefold), modes=list(modes.values()), won=trophies.tells_won(mfr)))
        self._publish_list(rows)

    def _publish_list(self, rows):
        """What the phone page lists: the players, each with their trophies."""
        say, people = self.phone._translate(), {}
        for t in rows:
            thumb = self.store.thumb(t["picture"])
            thumb = "data:image/png;base64," + base64.b64encode(thumb).decode("ascii") if thumb else ""
            for a in t["has"]:
                people.setdefault(a["name"].casefold(), (a["name"], []))[1].append(
                    {"id": a["id"], "title": t["name"], "words": trophies.said(t, say), "at": int(a["at"]), "thumb": thumb})
        out = [{"name": name, "trophies": sorted(got, key=lambda a: -a["at"])} for name, got in people.values()]
        out.sort(key=lambda p: (-len(p["trophies"]), p["name"].casefold()))
        if out != self._list[1]:
            self._list = self._list[0] + 1, out

    # ------------------------------------------------------------------------------------------------ on the server's threads
    def listing(self):
        rev, people = self._list
        return {"rev": rev, "players": people}

    @property
    def rev(self):
        return self._list[0]

    def shown(self):
        """The trophies earned last, for the TV and the overlay."""
        return [{"id": a["id"], "title": a["title"], "who": a["name"], "game": a["game"],
                 "picture": "/live/trophy/%s.png" % a["picture"] if a["picture"] else ""} for a in self.store.latest()]

    def heard(self, address, doc, names=()):
        self._given(self.store.rev, self.store.heard(address, doc, names))

    def _given(self, before, given):
        if self.store.rev != before:
            self.net.ctx.loop.post(self._after, given)

    def _after(self, given):
        names = {t["id"]: t["name"] for t in self.store.view()} if given else {}
        for a in given:
            self.net.log("%s earned the trophy %s." % (a["name"], names.get(a["trophy"], "")), "success")
        self.publish()
        if given:
            self._tell()

    def _tell(self):
        """The TV that is open asks again now."""
        if self.phone.server is not None:
            self.phone.server.news.tell()

    # ------------------------------------------------------------------------------------------------ the recorded games
    def read_recorded(self):
        """The games the machines recorded by themselves, as far as they were copied here. Slow: never on the UI loop."""
        if not self.on or not self._reading.acquire(blocking=False):
            return
        try:
            from ..core import play_stats
            from .tabs.play_stats import machines
            since = self.store.since() - LONGEST_GAME
            games = [g for m in machines() for g in play_stats.finished(m["id"], since)]
            before = self.store.rev
            self._given(before, self.store.recorded(games))
        finally:
            self._reading.release()

    def look(self):
        """...on a worker."""
        if self.on:
            threading.Thread(target=self.read_recorded, daemon=True, name="pad-trophies-recorded").start()

    # ------------------------------------------------------------------------------------------------ what the app's page asks
    def do(self, what, *args):
        return DOES[what](self, *args) if what in DOES else False

    def _changed(self, was_on):
        self.publish()
        self._tell()
        if self.on != was_on:
            self.phone.on_or_off()                          # the first one starts the server that hears the scores

    def _save(self, one, draft):
        """Make or change a trophy: '' when it is done, else why not."""
        draft, was_on = draft if isinstance(draft, dict) else {}, self.on
        _id, why = self.store.put(one or "", draft.get("name"), draft.get("rule"), draft.get("game") or "", draft.get("first") is True)
        self._changed(was_on)
        return why

    def _remove(self, one):
        t, was_on = next((t for t in self.store.view() if t["id"] == one), None), self.on
        if t is None:
            return False
        if t["has"] and not compat.messagebox.askyesno(
                "Remove the trophy", "%s is taken away from everyone who earned it. This can't be undone.\n\nRemove it?" % t["name"],
                icon="warning"):
            return False
        self._why.pop(one, None)
        self.store.remove(one)
        self._changed(was_on)
        return True

    def _take_back(self, award):
        t, a = next(((t, a) for t in self.store.view() for a in t["has"] if a["id"] == award), (None, None))
        if a is None or not compat.messagebox.askyesno(
                "Take the trophy back", "%s loses the trophy %s, and can earn it again in a later game.\n\nTake it back?"
                % (a["name"], t["name"]), icon="warning"):
            return False
        self.store.take_back(award)
        self._changed(True)
        return True

    def _picture(self, one):
        if self._busy or one not in [t["id"] for t in self.store.view()]:
            return False
        path = compat.filedialog.askopenfilename(title="Choose a picture for the trophy", filetypes=[
            ("Pictures", PICTURES), ("All files", "*.*")])
        if not path or self._busy:
            return False
        self._busy = one
        self._why.pop(one, None)
        self.publish()

        def work():
            try:
                why = self.store.set_picture(one, trophies.read_picture(path))
            except ValueError as e:
                why = str(e)
            except Exception:                               # noqa: BLE001 - said on the row, not lost with the thread
                why = trophies.NOT_A_PICTURE

            def done():
                self._busy = ""
                if why:
                    self._why[one] = why
                self._changed(True)
            self.net.ctx.loop.post(done)
        threading.Thread(target=work, daemon=True, name="pad-trophy-picture").start()
        return True

    def _no_picture(self, one):
        self._why.pop(one, None)
        self.store.set_picture(one, None)
        self._changed(True)
        return True


DOES = {"save": TrophiesHost._save, "remove": TrophiesHost._remove, "take_back": TrophiesHost._take_back,
        "picture": TrophiesHost._picture, "no_picture": TrophiesHost._no_picture}
