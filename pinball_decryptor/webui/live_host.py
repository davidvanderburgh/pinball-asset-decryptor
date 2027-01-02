"""The live pages' side in the app (PAD-2608): a scoreboard for a TV, one for a stream and the topper screen's clips
(PAD-2669, core/topper.py), on the phone page's server.
phone_host.py owns one of these. The scores are kept in a file (core/live_pages.py ``Records``); what is being played
is the server's own ScoreBoard. The server's threads call :meth:`heard` and :meth:`shown`; the rest runs on the UI loop."""

import ipaddress
import json
import os
import re
import threading
import time

from . import compat
from ..core import config, desktop, league, live_pages, players, qr, topper
from ..core.atomic_file import write_json_atomic


def settings_path():
    """The scores belong to no project: they are those of every machine in the room."""
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "live_pages.json")


def clips_folder():
    return os.path.join(os.path.dirname(config.SETTINGS_FILE), "topper")


def _load():
    """``(on, machine, records, topper)``. A file that can't be read is kept beside the new one."""
    path = settings_path()
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        kept = got["on"] is True, _address(got.get("machine")), live_pages.Records(got["records"])
        clips = topper.Topper(clips_folder(), got.get("topper"))
        clips.sweep()                                       # only here: with no list to go by, every clip looks unused
        return *kept, clips
    except OSError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        try:
            os.replace(path, path + ".bad")
        except OSError:
            pass
    return False, "", live_pages.Records(), topper.Topper(clips_folder())


def _address(value):
    try:
        return str(ipaddress.IPv4Address(value))
    except ValueError:
        return ""


def project_modes(mfr, source, project):
    """``(words of the game's name, [the names of the modes])`` of the open project."""
    if mfr is None or not project or not os.path.isdir(project):
        return "", []
    # here and not above: the card tools, which PAD in the tray does without (PAD-2776)
    from .translate import game_title
    from ..core import staged_modes
    from ..plugins.stern import mode_project
    found = mode_project.list_modes(project)[0]             # Spike 2 and 3 keep them in the project itself
    if found:
        return game_title(project), [spec.name or slug for slug, spec in found]
    cap = staged_modes.capability(mfr)
    if not cap:
        return game_title(project), []
    mod = staged_modes.module(cap)
    label = staged_modes.label_for(mod, source, project)
    return label or game_title(project), [
        name for _file, name in staged_modes.staged(mod, label, examples=cap in staged_modes.PACKS_EXAMPLES)]


def is_game(words, key):
    """Whether the project called *words* (``godzilla le``, ``Godfather-v02.03``) is the game *key* (``thegodfather``)."""
    longest = max(re.findall(r"[^\W\d_]+", words), key=len, default="")
    return len(longest) > 2 and longest.casefold() in key


class LiveHost:
    def __init__(self, net, phone):
        self.net, self.phone = net, phone
        self.on, self.machine, self.records, self.topper = _load()      # machine: the one the overlay's link is for, '' any
        self._game = topper.ANY                             # the game whose clips the app shows, ANY for every game
        self._jobs, self._failed = {}, {}                   # (game, what, mode) -> the clip being made; -> why it was not
        self._one = threading.Lock()                        # one clip is made at a time
        self._modes, self._looked, self._looking = ("", []), float("-inf"), False
        self._heard, self._race = [], None
        self._drawn = {}

    def _save(self):
        if self.phone.gone:                                 # the files are another program's now (PAD-2776)
            return
        path = settings_path()
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            write_json_atomic(path, {"on": self.on, "machine": self.machine, "records": self.records.keep(),
                                     "topper": self.topper.keep()})
        except OSError as e:
            self.net.log("The TV, stream and topper pages' settings could not be saved: %s" % e, "error")

    # ------------------------------------------------------------------------------------------------ the pages
    def link(self, page):
        at, server = self.phone.address(), self.phone.server
        if not (at and server and self.on):
            return ""
        return "http://%s:%d/%s" % (at, server.port, self._path(page))

    def _path(self, page):
        machine = {"overlay": self.machine, "topper": self.topper.machine}.get(page)
        return page + ("?machine=" + machine if machine else "")

    def publish(self):
        phone, drawn = self.phone, self._drawn
        self._race_changed()
        tv, top = [(at, drawn.get(at) or qr.svg_path(at)) if at else ("", None) for at in (self.link("tv"), self.link("topper"))]
        self._drawn = dict((tv, top))
        machines = [dict(m) for m in self._heard]
        for one in (self.machine, self.topper.machine):
            if one and one not in [m["id"] for m in machines]:
                machines.append({"id": one, "game": ""})
        self.net.set(live=dict(on=self.on, tv=tv[0], code=tv[1], overlay=self.link("overlay"), machine=self.machine,
                               machines=machines, screens=phone._live_screens, scores=self.records.any(),
                               why=phone.trouble() if self.on else "", topper=self._topper_view(*top)))

    def _topper_view(self, link, code):
        known, key, t = self.topper.games(), self._game, self.topper
        clips, modes = t.clips(key)
        words, mine = self._modes
        heard = t.modes(key)
        if key != topper.ANY and not is_game(words, key) and not set(mine) & set(heard):
            mine = []                                       # the open project is another game
        names = list(dict.fromkeys([*mine, *modes, *(m for k, w, m in (*self._jobs, *self._failed) if k == key and w == "mode")]))
        every = t.clips(topper.ANY) if key != topper.ANY else ({}, {})
        return dict(link=link, code=code, machine=t.machine, sound=t.sound, game=key,
                    games=[{"key": k, "title": title} for k, title in known],
                    rows=[self._row(what, "", clips.get(what), every[0].get(what)) for what in topper.WHATS]
                    + [self._row("mode", name, modes.get(name), every[1].get(name)) for name in names],
                    others=[n for n in heard if n not in names])

    def _row(self, what, mode, clip, every):
        at = self._game, what, mode
        job = self._jobs.get(at)
        return dict(what=what, mode=mode, busy=job is not None, pct=job["pct"] if job else 0, why=self._failed.get(at, ""),
                    clip=clip and dict(name=clip["name"], kind=clip["kind"], seconds=clip["seconds"],
                                       thumb=os.path.join(self.topper.folder, clip["id"] + topper.THUMB)),
                    every=every["name"] if every and not clip else "")

    def tick(self):
        """Once a second while the server runs: a machine that was not heard before joins the overlay's list."""
        if self.on and time.monotonic() - self._looked > 15 and self.net.shown() and self.net.get("sub") == "live":
            self.look()
        server = self.phone.server
        self.race_heard()                                   # one that is over for a while goes away by itself
        heard = [{"id": m["source"], "game": league.base_game(m["game"])} for m in server.board.all()] if self.on and server else []
        if heard != self._heard:
            self._heard = heard
            self.publish()

    def modes(self):
        """The names of the open project's own modes, once :meth:`look` read them."""
        return self._modes[1]

    def look(self):
        """Read the open project's modes, on a worker."""
        self._looked = time.monotonic()
        if self._looking:
            return
        self._looking = True
        mfr = self.net.mfr
        source, project = (self.net._source(), self.net._project()) if mfr else ("", "")

        def work():
            try:
                got = project_modes(mfr, source, project)
            except Exception:                               # noqa: BLE001 - the modes that were heard are there still
                got = "", []

            def done():
                self._looking = False
                if got != self._modes:
                    self._modes = got
                    self.publish()
                    self.phone.trophies.publish()
            self.net.ctx.loop.post(done)
        threading.Thread(target=work, daemon=True, name="pad-topper-modes").start()

    # ------------------------------------------------------------------------------------------------ on the server's threads
    def heard(self, address, doc, names=()):
        if not (self.on or self.phone.phone_on()):
            return
        before = self.records.best(doc.get("game"))
        changed = self.records.heard(address, doc, names)
        if self.on:                                         # the phone page has the scores too, but no clips
            changed = self.topper.heard(address, doc, beat=0 < before < self.records.best(doc.get("game"))) or changed
        if changed:
            self.net.ctx.loop.post(self._changed)

    def races(self):
        server = self.phone.server
        return [dict(r, game=league.base_game(r["game"])) for r in server.board.duels()] if server else []

    def race_heard(self):
        """A post was taken: the app's Duel card draws the same race, without waiting for :meth:`tick` (PAD-2725)."""
        if next(iter(self.races()), None) != self._race:
            self.net.ctx.loop.post(self._race_changed)

    def _race_changed(self):
        self._race = next(iter(self.races()), None)         # as it is now: posts of two machines come on two threads
        self.net.set(duel_race=self._race)

    def _champions(self, champions):
        """*champions* as the records have them, each with the address of a photo of them, or ""."""
        known = players.known_as(self.phone.players.all())
        who = lambda name: known.get(name.casefold(), name.casefold())                       # noqa: E731

        def photo(c):
            one = self.phone.photos.face(c["game"], int(c["score"]), lambda e: bool(c["who"]) and who(c["who"]) in [
                who(n) for n in (e["name"], e["initials"]) if n])
            return "/live/photo/%s.jpg" % one if one else ""
        return [dict(c, photo=photo(c)) for c in champions]

    def photo(self, one):
        """The face in photo *one* (PAD-2760), b"" unless it is a champion's who is on the TV page now."""
        if not any(c["photo"] == "/live/photo/%s.jpg" % one for c in self._champions(self.records.view()["champions"])):
            return b""
        return self.phone.photos.thumb(one, 320)

    def shown(self, machines):
        view = self.records.view()
        return dict(view, champions=self._champions(view["champions"]), trophies=self.phone.trophies.shown(), duels=self.races(), machines=[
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
        self.tell()
        self.phone.on_or_off()
        if on:
            self.phone.shown()
            self.look()

    def tell(self):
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
        self.tell()


    # ------------------------------------------------------------------------------------------------ the topper's clips
    def _topper_kept(self):
        self._changed()
        self.tell()

    def _topper_machine(self, machine):
        self.topper.machine = _address(machine)
        self._topper_kept()

    def _topper_sound(self, on):
        self.topper.sound = bool(on)
        self._topper_kept()

    def _topper_game(self, key):
        self._game = key if key in dict(self.topper.games()) else topper.ANY
        self.publish()

    def _moment(self, what, mode):
        """What a row is for, or None when it is for nothing."""
        ok = isinstance(mode, str) and (what in topper.WHATS and not mode or what == "mode" and 0 < len(mode) <= 80)
        return (self._game, what, mode) if ok else None

    def _topper_pick(self, what, mode=""):
        at = self._moment(what, mode)
        if at is None or at in self._jobs:
            return False
        path = compat.filedialog.askopenfilename(title="Choose a clip or a picture", filetypes=[
            ("Clips and pictures", "%s %s" % (topper.VIDEO_TYPES, topper.PICTURE_TYPES)), ("All files", "*.*")])
        if not path or at in self._jobs:
            return False
        job = self._jobs[at] = {"pct": 0, "stop": False}
        self._failed.pop(at, None)
        self.publish()
        loop, folder = self.net.ctx.loop, self.topper.folder

        def progress(pct):
            if pct != job["pct"]:
                loop.post(self._topper_progress, job, pct)

        def work():
            clip, why = None, ""
            try:
                with self._one:
                    if not job["stop"]:
                        clip = topper.convert(path, folder, progress, lambda: job["stop"])
            except topper.ClipError as e:
                why = str(e)
            except Exception as e:                          # noqa: BLE001 - said on the row, not lost with the thread
                why = "%s (%s)" % (topper.NOT_MADE, e)
            loop.post(self._topper_made, at, job, clip, why)
        threading.Thread(target=work, daemon=True, name="pad-topper-clip").start()
        return True

    def _topper_progress(self, job, pct):
        job["pct"] = pct
        self.publish()

    def _topper_made(self, at, job, clip, why):
        if self._jobs.get(at) is job:
            del self._jobs[at]
        if clip and job["stop"]:
            self.topper._remove([clip["id"]])
        elif clip:
            self.topper.put(*at, clip)
            return self._topper_kept()
        elif why:
            self._failed[at] = why
        return self.publish()

    def _topper_clear(self, what, mode=""):
        """Stop making a row's clip, or take the one it has away."""
        at = self._moment(what, mode)
        if at is None:
            return False
        self._failed.pop(at, None)
        job = self._jobs.pop(at, None)
        if job:
            job["stop"] = True
            self.publish()
        else:
            self.topper.put(*at, None)
            self._topper_kept()
        return True

    def _topper_show(self, what, mode=""):
        """Play a row's clip on the screens now, with no game."""
        at = self._moment(what, mode)
        if at is None:
            return False
        clips, modes = self.topper.clips(at[0])
        clip = modes.get(mode) if what == "mode" else clips.get(what)
        if not clip:
            return False
        self.topper.moments.show(clip)
        self.tell()
        return True


PAGES = ("tv", "overlay", "topper")
DOES = {"turn": LiveHost._turn, "pick": LiveHost._pick, "copy": LiveHost._copy, "open": LiveHost._open, "clear": LiveHost._clear,
        "topper_pick": LiveHost._topper_pick, "topper_clear": LiveHost._topper_clear, "topper_show": LiveHost._topper_show,
        "topper_game": LiveHost._topper_game, "topper_machine": LiveHost._topper_machine, "topper_sound": LiveHost._topper_sound}
