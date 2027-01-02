"""The phone page's side in the app (PAD-2292): on or off, its link and code, and what core/phone_page.py's server
asks for. The Network tab owns one of these; its rpcs are thin calls into here. The league page (league_host.py) is on
the same server and so are the TV, stream and topper pages (live_host.py), the phone alerts (alerts_host.py) hear the scores from
it and the chat votes (twitch_host.py) reach the machine through it; it runs while any of the five is on, and for the trophies
(trophies_host.py), which hear the scores too.

The server's threads call :meth:`state`, :meth:`press`, :meth:`power`, :meth:`watch`, :meth:`unwatch`, :meth:`frame`,
:meth:`page_text`, :meth:`ticked`, :meth:`phone_on`, :meth:`alerts_on`, :meth:`type_names`, :meth:`names_for`, :meth:`players_list`, :meth:`change_player`, :meth:`voice`, :meth:`champions`,
:meth:`champion_picture`, :meth:`trophies_list`, :meth:`trophy_picture`, :meth:`photo_taken`, :meth:`photo_skipped`, the ``league_`` and the ``live_`` ones; everything else runs on the UI loop."""

import base64
import json
import os
import re
import sys
import threading
import time

from . import compat
from .alerts_host import AlertsHost
from .league_host import LeagueHost
from .live_host import LiveHost
from .trophies_host import TrophiesHost
from .twitch_host import TwitchHost
from ..core import champion_photos, config, machine_scan, pages_state, phone_firewall, phone_page, player_names, players, qr, trophies
from ..core.atomic_file import write_json_atomic

BUSY = "The app is working on your card or machine. Try again when it is done."
NO_MACHINE = "The app has no address for your machine yet. Find the machine on the app's Remote access page first."
NO_SCREEN = "This machine's screen can't be shown here."
SLOW = "The app did not answer in time. Try again."
NO_MAKER = "Pick your machine's maker in the app, and this page shows what it can do."
#: under the names on the phone, while they can't reach the machine or be spoken
NOT_HEARD = "No machine has sent anything to the app yet. The names show on the machine once it sends its scores here."
NOT_TAKEN = ("This machine can't show names yet. In the app, choose Send scores here on the Phone page, then write the card "
             "or send the modes again.")
LEAGUE_NAMES = "League night filled in the names for this match."
NO_HANDICAP = ("This machine gives no handicaps yet. In the app, tick Handicap per player on the Service menu tab, then write the "
               "card again.")
#: the same on every maker but Stern, whose option has another name and tab
NO_HANDICAP_MAKERS = ("This machine gives no handicaps yet. In the app, tick Handicap on the Play options tab, then write and install the "
                      "game again.")
NOT_SPOKEN = "This computer has no voice for these names, so the machine only shows them."
NO_NETWORK = "This computer is not on a home network right now, so no phone can open the page."
PORT_TAKEN = ("The page can't start: another program on this computer uses its port (%d). If PAD is open twice, close "
              "one of them, then turn the page off and on.")
#: how often the computer's address is read again, and the firewall while it is in the way
ADDRESS_EVERY, FIREWALL_EVERY = 60.0, 20.0
#: how often the games are counted again for the suggested handicaps, while the Phone page in the app is open
GAMES_EVERY = 300.0


def settings_path():
    """A file of its own, not settings.json: it holds the key to the page."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "phone_page.json")


def machine_path():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "pages_machine.json")


def load_machine():
    """The machine :meth:`PhoneHost.remember` kept, or None."""
    try:
        with open(machine_path(), encoding="utf-8") as f:
            got = pages_state.unpack(json.load(f))
        parts = got["parts"]
        return got if (got["maker"] and isinstance(got["host"], str) and isinstance(got["address"], str) and "screen" in parts
                       and "buttons" in parts and len(got["words"]) == 3 and got["no_buttons"] and "levels" in got and "machine" in got
                       and isinstance(got["labels"], list)) else None
    except (OSError, ValueError, LookupError, TypeError):
        return None


def players_path():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "players.json")


def photos_path():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "champion_photos")


def _load():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    key = got.get("key")
    names = got.get("names")
    return {"names": player_names.clean(names) if isinstance(names, list) else [], "on": got.get("on") is True, "address": got.get("address") if isinstance(got.get("address"), str) else "",
            "key": key if isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,64}", key) else ""}


def _played():
    """Every recorded game of every machine this computer knows (core/play_stats.py `played`)."""
    from ..core import play_stats
    from .tabs.play_stats import machines
    return [game for m in machines() for game in play_stats.played(m["id"])]


class PhoneHost:
    port, bind = phone_page.PORT, "0.0.0.0"                 # the tests' own

    def __init__(self, net, given=None):
        """*given*: ``(state, listening socket)`` from the program that served the pages until now (PAD-2776)."""
        self.net = net
        self.gone = False                                   # given on: another program owns the pages and their files
        self.server = None
        self.kept = _load()
        self.addresses = []
        self.why = ""
        self.firewall, self.can_open, self.opening = "", False, False
        self._phones = self._screens = self._live_screens = 0
        self._looked = {"address": float("-inf"), "firewall": float("-inf"), "games": float("-inf")}
        self._looking = set()
        self._live, self._live_why = None, ""               # the live view the phones are watching
        self._snap, self._drawn = {}, ("", None)
        #: PAD-2776: what the phones were told of the machine, for as long as no maker is open here (never, in the tray)
        self._kept_snap, self._written = (pages_state.unpack(given[0].get("snap")) if given else None) or (load_machine() if getattr(net, "tray", False) else None), None
        self.book = player_names.Book(self.kept["names"])
        self.players = players.Players(players_path(), self.kept["names"])
        self._games, self._listed = [], (int(time.time()), [])             # what the suggestions come from; what the phones get
        self._over = frozenset()                            # the league's matches the phone's names were typed over
        self.photos = champion_photos.Store(photos_path())
        self.offers = champion_photos.Offers(self.photos)
        self._thumbs = {}
        self.league = LeagueHost(net, self)
        self.live = LiveHost(net, self)
        self.alerts = AlertsHost(net, self)
        self.twitch = TwitchHost(net, self)
        self.trophies = TrophiesHost(net, self)
        self.publish_photos()
        if given is not None:
            self._go_on(*given)
        elif self.serving():
            net.ctx.loop.after(1000, self._start)           # it was on when the app closed

    # -------------------------------------------------------------------------------- from and to PAD in the tray (PAD-2776)
    def _go_on(self, state, listener):
        """Serve where the other program stopped: the games that are played, and the connections that wait already."""
        self.refresh()
        if not self.serving():
            listener.close()
            return
        self.server = phone_page.PhoneServer(self, self.port, self.bind, listener=listener)
        pages_state.restore(self, state)
        self.server.start()

        def show():
            if not self.gone:
                self.publish()
                self._look("address")
        self.net.ctx.loop.after(1000, show)                 # the window is not built yet

    def release(self):
        """Stop, with everything saved: ``(state, listening socket)`` for the program that goes on, the socket None when
        nothing was served. On the UI loop. This host is over then."""
        server, done, loop = self.server, threading.Event(), self.net.ctx.loop

        def stop():
            try:
                if server is not None:
                    server.detach()
                self.alerts.sender.stop()
            finally:
                loop.post(done.set)                         # after everything the last posts left for the loop
        threading.Thread(target=stop, daemon=True, name="pad-pages-release").start()
        loop.pump_until(done, 6.0)
        self.end_watching("")
        self.twitch.stop()
        for host in (self.league, self.live, self.alerts):
            host._save()
        state = pages_state.dump(self)
        self.gone = self.trophies.store.gone = True
        self.server = None
        return state, server.socket if server is not None else None

    def drop(self):
        """Over, with nothing saved: another program owned the files meanwhile."""
        self.gone = self.trophies.store.gone = True
        self.close()
        self.alerts.sender.stop()
        self.twitch.stop()

    def snapshot(self):
        """What a program without the maker's tools has to know of the machine."""
        power, kept = self._power(), self._kept_snap or {}
        return dict(self._snap, address=self.net.get("address") or kept.get("address") or "",
                    lang=kept.get("lang") or self.net.ctx.store.get("shell", "lang") or "en",
                    rows=dict(getattr(power, "_rows", None) or kept.get("rows") or {}))

    def remember(self):
        """Keep :meth:`snapshot` for PAD in the tray, which may start before PAD does."""
        snap = dict(self.snapshot(), running=False)
        if snap != self._written and snap.get("maker") and not self.gone:
            self._written = snap
            try:
                os.makedirs(os.path.dirname(machine_path()), exist_ok=True)
                write_json_atomic(machine_path(), pages_state.pack(snap))
            except OSError as e:
                self.net.log("The machine could not be kept for PAD in the tray: %s" % e, "error")

    # -------------------------------------------------------------------------------- on, off and the link
    def _save(self):
        if self.gone:
            return
        path = settings_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_json_atomic(path, self.kept)
        except OSError as e:
            self.net.log("The Phone page's setting could not be saved: %s" % e, "error")

    def serving(self):
        return self.kept["on"] or self.league.on or self.live.on or self.alerts.on or self.twitch.on or self.trophies.on

    def turn(self, on):
        self.kept["on"] = bool(on)
        if not on:
            self.end_watching("")
            if self.server is not None:
                self.server.forget_phones()
        self._save()
        self.on_or_off()

    def on_or_off(self):
        """One of the pages, the alerts or the chat votes were turned on or off, or the first trophy was made."""
        if self.serving():
            self._start()
        else:
            self.close()
        self.publish()

    def _start(self):
        if self.server is not None or self.gone or not self.serving():
            return
        if not self.kept["key"]:
            self.kept["key"] = phone_page.new_key()
            self._save()
        self.why = ""
        self.refresh()
        try:
            self.server = phone_page.PhoneServer(self, self.port, self.bind).start()
        except phone_page.PortTaken:
            self.why = PORT_TAKEN % self.port
        self.publish()
        self._look("address")

    def close(self):
        server, self.server = self.server, None
        self.end_watching("")
        self._phones = self._screens = self._live_screens = 0
        self.firewall, self.can_open, self.why = "", False, ""
        if server is not None:
            server.close()

    def new_code(self):
        self.kept["key"] = phone_page.new_key()
        self._save()
        if self.server is not None:
            self.server.forget_phones()
        self.publish()

    def pick_address(self, address):
        if address in self.addresses:
            self.kept["address"] = address
            self._save()
            self.publish()

    def address(self):
        if self.kept["address"] in self.addresses:
            return self.kept["address"]
        return self.addresses[0] if self.addresses else ""

    def link(self):
        at = self.address()
        return "http://%s:%d/p#k=%s" % (at, self.server.port, self.kept["key"]) if at and self.server and self.kept["on"] else ""

    def scores_address(self):
        at = self.address()
        return "http://%s:%d/scores" % (at, self.server.port) if at and self.server else ""

    def _code(self, link):
        if link != self._drawn[0]:
            self._drawn = link, qr.svg_path(link) if link else None
        return self._drawn[1]

    def trouble(self):
        """Why no page can be opened and no scores arrive, or ''."""
        if self.why or not self.server or self.address() or "address" in self._looking:
            return self.why
        return NO_NETWORK

    def publish(self, menu=True):
        """What the Phone page in the app draws, and (*menu*) its dot in the left menu."""
        link = self.link()
        self.net.set(phone=dict(
            on=self.kept["on"], link=link, code=self._code(link), address=self.address(),
            addresses=list(self.addresses), phones=self._phones, scores_to=self.scores_address(),
            parts=self._snap.get("parts") or {}, why=self.trouble(),
            firewall=self.firewall, can_open=self.can_open, opening=self.opening))
        self.league.publish()
        self.live.publish()
        self.alerts.publish()
        self.twitch.publish()
        if menu:
            self.net.refresh_subs()

    # -------------------------------------------------------------------------------- what takes a moment to read
    def _look(self, what):
        """Read this computer's addresses, or its firewall, on a worker."""
        if what in self._looking:
            return
        self._looking.add(what)
        self._looked[what] = time.monotonic()

        def work():
            try:
                got = ([str(a) for a in machine_scan.local_addresses()] if what == "address"
                       else _played() if what == "games" else self._firewall(phone_firewall.check))
            except Exception:                               # noqa: BLE001 - what was known stays
                got = None
            self.net.ctx.loop.post(self._found, what, got)
        threading.Thread(target=work, daemon=True, name="pad-phone-look").start()

    def _firewall(self, ask, *args):
        """*ask* core/phone_firewall.py, for PAD in the tray too while it takes over: Windows' rules name a program."""
        if sys.platform == "win32" and self._kept_on():     # parity: dispatch, only Windows' firewall asks by program
            from ..tray import launch
            return ask(*args, more=[launch.program()[0]])
        return ask(*args)

    def _kept_on(self):
        return getattr(self.net, "pages_kept", bool)()

    def _found(self, what, got):
        self._looking.discard(what)
        if what == "address" and got is not None:
            self.addresses = got
        elif what == "firewall" and got is not None and self.server is not None:
            # a phone or a TV that has a page open got through, whatever the rules say
            self.firewall, self.can_open = got if not self._open_now() else ("", False)
        elif what == "games":
            if got is not None:
                self._games = got
                self.publish_players()
            return
        self.publish()

    def shown(self):
        """The Phone page, League night, TV, stream and topper, Trophies or Twitch chat in the app opened."""
        self._look("address")
        self._look("games")
        if self.live.on or self.net.get("sub") == "trophies":
            self.live.look()                                # the project's modes, for the topper's clips and the trophies
        if self.server is not None and not self._open_now():
            self._look("firewall")

    def _open_now(self):
        """How many phones and other screens have one of the pages open."""
        return self._phones + self._screens + self._live_screens

    def let_phones_in(self):
        if self.opening or self.server is None:
            return False
        self.opening = True
        port = self.server.port
        self.publish()

        def work():
            self._firewall(phone_firewall.let_in, port)
            got = self._firewall(phone_firewall.check)

            def done():
                self.opening = False
                self._found("firewall", got)
            self.net.ctx.loop.post(done)
        threading.Thread(target=work, daemon=True, name="pad-phone-firewall").start()
        return True

    def _tick(self, phones, screens, live_screens=0):
        """Once a second while the server runs."""
        if self.server is None:
            return
        now = time.monotonic()
        self.league.tick()
        self.live.tick()
        self.alerts.tick()
        self.twitch.tick()
        if (phones, screens, live_screens) != (self._phones, self._screens, self._live_screens):
            self._phones, self._screens, self._live_screens = phones, screens, live_screens
            if self._open_now():
                self.firewall, self.can_open = "", False
            self.publish()
        looking_at_it = self.net.shown() and self.net.get("sub") in ("phone", "league", "live", "trophies", "twitch")
        if now - self._looked["address"] > ADDRESS_EVERY:
            self._look("address")
        if looking_at_it and now - self._looked["games"] > GAMES_EVERY:
            self._look("games")
        if looking_at_it and not self._open_now() and now - self._looked["firewall"] > FIREWALL_EVERY:
            self._look("firewall")

    # -------------------------------------------------------------------------------- what the phones are told
    def refresh(self):
        """The maker, the machine or a run changed: a new snapshot for the server's threads."""
        net = self.net
        mfr, address = net.mfr, net.get("address") or ""
        host = address.rsplit("@", 1)[-1].split(":", 1)[0]
        if mfr is None and self._kept_snap:
            kept = self._kept_snap
            self._snap = dict({k: v for k, v in kept.items() if k not in ("address", "lang", "rows")}, running=bool(net.get("running")), host=host or kept["host"])
        else:
            self._kept_snap = None
            self._snap = self._look_at(mfr, host)
        if net.get("players_levels") != self._snap["levels"]:
            net.set(players_levels=self._snap["levels"])
        if not net.get("trophies"):
            self.trophies.publish()
        if getattr(net, "pages_kept", lambda: False)():
            self.remember()
        live = self._live
        if live is not None:
            if self._snap["running"]:
                self.end_watching(BUSY)
            elif live.get("address") != address or not self._snap["parts"]["screen"]:
                self.end_watching("")

    def _look_at(self, mfr, host):
        net = self.net
        if mfr is None and getattr(net, "tray", False):     # PAD-2776: no maker to ask, and asking loads the card tools
            return dict(phone_page.NO_MAKER, words=phone_page.NO_MAKER["words"] + (host,), running=bool(net.get("running")), host=host)
        from ..core import remote_buttons
        labels = remote_buttons.labels(remote_buttons.platform_of(mfr) if mfr else "")
        return dict(parts=phone_page.parts(mfr), labels=labels, words=phone_page.buttons_words(mfr, host), running=bool(net.get("running")), host=host, maker=bool(mfr),
                          machine=net.get("machine_game") or "", levels=bool(mfr) and players.offered(mfr),
                          no_handicap=NO_HANDICAP if getattr(mfr, "key", "stern") == "stern" and getattr(mfr, "current_era", "") != "spike1" else NO_HANDICAP_MAKERS,     # parity: the wording only, each names its own tab
                    no_buttons=remote_buttons.NOT_ON_CARD)

    def ticked(self):
        server = self.server
        self.alerts.ticked()
        self.twitch.ticked()
        if server is not None:
            self.net.ctx.loop.post(self._tick, server.phones(), server.screens(), server.screens("live"))

    def phone_on(self):
        return self.kept["on"]

    def alerts_on(self):
        return self.alerts.on

    def chat_on(self):
        return self.twitch.on

    def chat_asked(self, address, doc):
        return self.twitch.asked(address, doc)

    def league_on(self):
        return self.league.on

    def league_state(self):
        return self.league.shown_state

    def league_text(self):
        return self._words(phone_page.NIGHT_TEXT)

    def live_on(self):
        return self.live.on

    def live_state(self, machines):
        return self.live.shown(machines)

    def live_photo(self, one):
        return self.live.photo(one)

    def topper_state(self, machine):
        return self.live.topper.shown(machine)

    def topper_clip(self, one):
        return self.live.topper.file(one)

    def live_text(self):
        return self._words(phone_page.LIVE_TEXT)

    def score_posted(self, address, doc):
        server = self.server
        self.live.race_heard()
        if doc.get("event") == "duel":                      # PAD-2725: only the race is in it, and it may come after the game
            return
        names = server.board.players(address) if server is not None else ()
        self.live.heard(address, doc, names)
        if self.kept["on"] and server is not None:
            self.offers.heard(address, doc, names)
        self.alerts.heard(address, doc, names)
        self.trophies.heard(address, doc, names)
        self.net.ctx.loop.post(self.league.take, address, doc)

    def key(self):
        return self.kept["key"]

    def _translate(self):
        from .i18n import translator
        return translator(self.net.ctx.store.get("shell", "lang"))

    def page_text(self):
        return self._words(phone_page.PAGE_TEXT)

    def _words(self, texts):
        say = self._translate()
        return {"lang": self.net.ctx.store.get("shell", "lang") or "en",
                "words": {t: say(t) for t in texts}}

    # ---- the players' names
    def _players(self, address, game):
        """``(names, whether they are the league's)`` for the machine at *address*: the match it is about to play or
        plays, unless names were typed on the phone since that match came up; else the phone's."""
        match, names = self.league.match_names(address, game)
        if names and match not in self._over:
            return names, True
        return (self.book.typed if self.kept["on"] else []), False

    def names_for(self, address, game, plain=False, levels=False):
        """*levels*: this machine gives a player the handicap that comes with their name."""
        names = self._players(address, game)[0]
        return self.book.answer(names, plain, self.players.levels(names) if levels else ()) if names else None

    def voice(self, rev, player):
        return self.book.wav(rev, player)

    def type_names(self, names):
        names = self.book.type(names)
        self.players.keep(names)
        self._over = self.league.match_ids() if names else frozenset()
        self.net.ctx.loop.post(self._keep_names)
        return names

    def _keep_names(self):
        self.kept["names"] = self.book.typed
        self._save()
        self.league.publish()
        self.publish_players()

    # ---- the Players list (PAD-2655)
    def publish_players(self):
        """The list for the app and the phones. Like the photos it changes rarely, so it is not part of :meth:`publish`."""
        everyone = self.players.all()
        known, faces = players.known_as(everyone), {}
        for e in self.photos.all():
            for who in (e["name"], e["initials"]):
                if who and who.casefold() in known:
                    faces.setdefault(known[who.casefold()], self._thumbs.get(e["id"]) or "")
        better = players.suggest(everyone, self._games)
        out = [dict(id=e["id"], name=e["name"], level=e["level"], thumb=faces.get(e["id"], ""), suggested=better.get(e["id"]))
               for e in everyone]
        if out != self._listed[1]:
            self._listed = self._listed[0] + 1, out
        self.net.set(players=out)
        self.trophies.publish()                             # under the names of today

    def players_list(self):
        rev, everyone = self._listed
        return {"rev": rev, "players": [{k: e[k] for k in ("id", "name", "level", "thumb")} for e in everyone]}

    def trophies_list(self):
        return self.trophies.listing()

    def trophy_picture(self, one):
        return self.trophies.store.picture(one)

    def add_player(self, name):
        why = self.players.add(name)
        self.publish_players()
        return why

    def change_player(self, one, what, value=None):
        """*what*: ``level``, ``name`` or ``remove``. '' when it is done, else why not."""
        why = ""
        if what == "level":
            self.players.set_level(one, value)
        elif what == "remove":
            self.players.remove(one)
        else:
            was, why = self.players.rename(one, value)
            names = self.book.typed
            if was and was.casefold() in [n.casefold() for n in names]:
                over = self._over                           # who plays is as it was, only spelled another way
                self.type_names([value if n.casefold() == was.casefold() else n for n in names])
                self._over = over
        self.net.ctx.loop.post(self.publish_players)
        return self._translate()(why) if why else ""

    # ---- the photos of the high scores
    def champions(self, address, game, mode):
        self.alerts.asked(address, game, mode)
        self.live.topper.moments.asked(address, mode)
        if not self.kept["on"]:
            return champion_photos.NOTHING                  # the alerts or the topper ask: photos belong to the phone page
        self.offers.asked(address, mode)
        return self.photos.listing(game)

    def champion_picture(self, one, w, h, kind):
        return self.photos.picture(one, w, h, kind)

    def photo_taken(self, offer, data, initials):
        """A phone sent a photo for the high score *offer*; '' when it is kept, else why not."""
        entry, why = self.offers.take(offer, data, initials)
        if entry is not None:
            self.net.ctx.loop.post(self.publish_photos)
            self.live.tell()
        return self._translate()(why) if why else ""

    def photo_skipped(self, offer):
        self.offers.drop(offer)

    def publish_photos(self):
        """The app's list of photos; it changes rarely, so it is not part of :meth:`publish`."""
        out, thumbs = [], {}
        for e in self.photos.all():
            thumb = self._thumbs.get(e["id"])
            if thumb is None:
                jpeg = self.photos.thumb(e["id"])
                thumb = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii") if jpeg else ""
            thumbs[e["id"]] = thumb
            out.append(dict(id=e["id"], game=e["game"], initials=e["initials"], name=e["name"], score=format(e["score"], ","),
                            thumb=thumb))
        self._thumbs = thumbs
        self.net.set(champions=out)
        self.publish_players()

    def remove_photo(self, one):
        gone = self.photos.remove(one)
        self.publish_photos()
        self.live.tell()
        return gone

    def _names_state(self, game, say):
        names, league = self._players(game["source"], game["game"]) if game else (self.book.typed, False)
        note = (NOT_HEARD if game is None else NOT_TAKEN if not game["takes"] else self._snap.get("no_handicap", NO_HANDICAP) if self._snap.get("levels") and not game["levels"]
                and any(self.players.levels(names)) else
                LEAGUE_NAMES if league else NOT_SPOKEN if names and self.book.said(names) is False else "")
        return {"names": names, "note": say(note) if note else ""}

    def state(self):
        snap, say, server = self._snap, self._translate(), self.server
        game = server.board.view(snap["host"]) if server else None
        who = self._names_state(game, say)
        if game:
            if game["playing"]:
                game["names"] = who["names"]
            del game["source"], game["takes"], game["levels"]
        best = self.live.records.of(game["game"]) if game else None
        night = self.league.shown_state if self.league_on() else None       # replaced whole, so one look at it is enough
        return {"title": (game or {}).get("game") or snap["machine"] or say("Pinball machine"), "parts": snap["parts"],
                "offers": [{"id": o["id"], "initials": o["initials"], "name": o["name"], "player": o["player"], "score": str(o["score"]),
                            "game": o["game"]} for o in self.offers.waiting()],
                "power": self._power_state(), "rules": self._rules_state(),
                "scores": game, "best": best, "names": who, "players": self._listed[0], "trophies": self.trophies.rev, "levels": snap["levels"], "buttons": [[name, say(label)] for name, label in snap["labels"]],
                "buttons_words": [say(w) for w in snap["words"][:2]] + [snap["words"][2]],
                "note": "" if snap["maker"] else say(NO_MAKER),
                "night": night and {k: night[k] for k in ("state", "won", "winners")}}

    # ---- power: every machine on a smart plug, whatever maker the app has open (PAD-2601, power_host.py)
    def _power(self):
        shell = self.net.window.service("shellx")
        return getattr(shell, "power", None)

    def _power_state(self):
        power = self._power()
        return power.for_phones() if power is not None else []

    def power(self, one, on, sure=False):
        """``(reason, ask)`` as :meth:`press`."""
        power = self._power()
        if power is None:
            return self._translate()(SLOW), False
        reason, ask = power.turn(one, on, sure=sure, who="phone")
        return self._translate()(reason), ask

    # ---- house rules: every machine that can have them (PAD-2777, rules_host.py)
    def _rules(self):
        return getattr(self.net.window.service("shellx"), "rules", None)

    def _rules_state(self):
        rules = self._rules()
        return rules.for_phones() if rules is not None else {"sets": [], "pin": False, "machines": []}

    def rules(self, one, ident, sure=False, pin=None):
        """``(reason, ask, said)``."""
        rules, say = self._rules(), self._translate()
        if rules is None:
            return say(SLOW), False, ""
        reason, ask, said = rules.turn(one, ident, sure=sure, pin=pin, who="phone")
        return say(reason), ask, say(said)

    def _ask(self, fn, undo):
        """*fn* on the UI loop. Given up after 5 s: then it doesn't run any more, or *undo(what it gave)* does."""
        asked, loop = {}, self.net.ctx.loop

        def run():
            if not asked.get("late"):
                asked["got"] = fn()
                return asked["got"]

        def late():
            if "got" in asked:
                undo(asked["got"])
        try:
            return loop.call(run, timeout=5)
        except TimeoutError:
            asked["late"] = True
            loop.post(late)
            raise

    def press(self, name, sure=False):
        """Press one button for a phone: ``(reason, ask)``. The reason is '' when the machine took it. *ask* is True when
        it is a question the phone has to answer first (then it asks again with *sure*)."""
        net, say = self.net, self._translate()
        if not self._snap["parts"]["buttons"]:
            return say(self._snap["no_buttons"]), False
        if not self._snap["host"]:
            return say(NO_MACHINE), False
        try:
            go = self._ask(lambda: net._press_begin(name), lambda go: go and net._press_done())
        except Exception:                                   # noqa: BLE001 - the app is closing, or stuck
            return say(SLOW), False
        if go is None:
            return say(BUSY), False
        ok = False
        try:
            text, _kind, need = net._press_run(name, *go, sure=sure)
            ok = not text
        finally:
            net.ctx.loop.post(net._press_done, ok)
        return say(text), need == "sure"

    # ---- the machine's screen: one live view, shared with the app's own Machine screen page
    def watch(self):
        """A phone wants the screen: '' when it is on its way, else why not."""
        try:
            return self._translate()(self._ask(self._watch, lambda why: why or self.end_watching("")))
        except Exception:                                   # noqa: BLE001 - the app is closing, or stuck
            return self._translate()(SLOW)

    def _watch(self):
        net = self.net
        if self.server is None or not self._snap["parts"]["screen"]:
            return NO_SCREEN
        if self._snap["running"]:
            return BUSY
        if not self._snap["host"]:
            return NO_MACHINE
        self._live = net._live_for("phone")
        return ""

    def unwatch(self):
        self.net.ctx.loop.post(self.end_watching, "")

    def end_watching(self, why):
        live, self._live, self._live_why = self._live, None, why
        if live is not None:
            self.net._live_drop(live, "phone")

    def frame(self, after, timeout):
        """``(seq, jpeg, None)`` of a picture newer than *after* (jpeg None: none came in time), or
        ``(0, None, reason)`` once there is no live view."""
        live = self._live
        if live is None:
            return 0, None, self._translate()(self._live_why)
        with live["cond"]:
            if live["seq"] == after and not live["done"]:
                live["cond"].wait(timeout)
            if live["done"]:
                return 0, None, self._translate()(live.get("why") or "")
            return live["seq"], live["jpeg"] if live["seq"] != after else None, None

    # -------------------------------------------------------------------------------- scores to this computer
    def send_scores_here(self):
        """Point the project's (or the game's) score feed at this computer, during the game too."""
        modes, to = self.net.window.service("modes"), self.scores_address()
        if modes is None or not to or not modes.get("feed_shown"):
            return False
        now = (modes.get("feed_url") or "").strip()
        if modes.get("feed_on") and now and now != to and not is_ours(now) and not compat.messagebox.askyesno(
                "Send scores here",
                "The score feed sends this game's scores to %s now.\n\nSend them to this computer instead?" % now,
                icon="warning"):
            return False
        if not modes.set_score_feed(True, to):
            return False
        # parity: SAM keeps to the finished games it was asked for. Spike 1's names come back during a game (PAD-2736)
        if not modes.get("feed_live") and not self.net.get("sam"):
            modes.set_score_feed_live(True)
        return True


def is_ours(url):
    """An address this page gave out before, on whatever address the computer had then."""
    return re.fullmatch(r"http://[0-9.]+:%d/scores" % phone_page.PORT, url or "") is not None

