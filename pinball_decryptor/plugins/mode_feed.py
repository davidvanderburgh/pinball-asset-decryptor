"""The score feed kept in a title's mode folder (PAD-2101): Jersey Jack's (:mod:`.jjp.score_feed`) and Spooky's
(:mod:`.spooky.score_feed`).  Stern's is kept in the project (:mod:`.stern.score_feed`); these go to the machine with
the title's custom modes, as ``scorefeed.cfg`` beside them, and the title's mode runtime reads it there.

``scorefeed.cfg``, one setting a line::

    feed http://192.168.1.50:8080/scores     where it posts (an IPv4 http:// address)
    title The Godfather 02.03                 the report's "game"
    port Godfather 02.03                      the report's "port"
    live                                      the events while a game is played too
    off                                       kept, but not sent (the tick is off)
    initials                                  PAD-2645: ask the players first (a maker whose runtime can)
    lights chase #ff8000 slow                 PAD-2816: the playfield's lights meanwhile, when they are not as they come

PAD-2137: with online co-op on (the Network tab's Online co-op, kept in ``onlinecoop.json`` beside it) the file
posts to the campaign's server and names the campaign, as Stern's does (:func:`.stern.online_coop.cfg_lines`)::

    # own http://192.168.1.50:8080/scores live    the owner's own feed, kept for when online co-op goes off
    feed http://192.168.1.60:8090/report          the campaign's server
    online Ghost Hunt                             the campaign, the machine's team, its name, the join key
    team Red
    machine Dave's Godfather
    key letmein

PAD-2293: a line for each mode board one of the title's modes is on (:mod:`.mode_boards`), whether the feed is on or
off::

    board http://192.168.1.60:8091/|<board id>|<this machine's key>|<rules>|<machine>|<mode>

PAD-2529: the room lights (the Network tab's Room lights, kept in ``roomlights.json`` beside it), feed or no feed: which
of the game's sounds say a jackpot was scored, then :func:`..core.room_lights.cfg_lines`::

    jackpot sound <the sound's name>
    light 1 wled http://192.168.1.50/json/state
    look 1 multiball 0 {"on":true,...}

What the machine posts is Stern's, field for field, so one server reads every maker's games."""
import os

from . import mode_boards as _MB
from ..core import initials_lights as _IL, jackpot_sounds as _JS, room_lights as _RL
from .stern import score_feed as _SF

CFG_NAME = "scorefeed.cfg"
ONLINE_NAME = "onlinecoop.json"                         # PAD-2137
LIGHTS_NAME = "roomlights.json"                         # PAD-2529
#: how the mode boards' lines of scorefeed.cfg start
BOARD_WORDS = ("board ", "weekly ", "weekmode ")
#: how the room lights' lines of scorefeed.cfg start
LIGHT_WORDS = ("light ", "look ", "jackpot ")


class ModeFolderFeed:
    """The setting for one maker: *cm* returns its ``custom_modes`` module (``modes_root``, ``title_dir``,
    ``load_port``, ``display_name``), *version* a title's version from its label and port."""

    def __init__(self, cm, version):
        self._cm = cm
        self._version = version
        self.seeds = lambda label: True                 # PAD-2755: whether a folder made here gets the starter modes
        self.sees_tilt = lambda port: True              # PAD-2529: whether the runtime can tell this title's tilt

    def _folder(self, label):
        """*label*'s mode folder, made when there is none yet. PAD-2755: where Write puts the starter modes on the machine too,
        a folder made for a setting of the Network tab starts without them: nobody asked for a mode."""
        CM = self._cm()
        fresh = not os.path.isdir(os.path.join(CM.modes_root(), label))
        folder = CM.title_dir(label)
        if fresh and not self.seeds(label):
            for fn in os.listdir(folder):
                if fn.endswith(".mode"):
                    os.remove(os.path.join(folder, fn))

    def knows_weeks(self, label):
        """PAD-2629: whether *label*'s machine can have a challenge of the week. A title with no port yet is taken to."""
        try:
            port = self._cm().load_port(label) or {}
        except Exception:                                   # noqa: BLE001 - no port to read
            return True
        return port.get("engine") != "pinheck"              # parity: its board has no network connection

    def cfg_path(self, label):
        """Where *label*'s ``scorefeed.cfg`` is kept (its mode folder; not made by asking)."""
        return os.path.join(self._cm().modes_root(), label, CFG_NAME)

    def read(self, label):
        """``{"on", "url", "live"}`` from the file, and ``"initials"`` when it is ticked, ``"glow"``
        the initials' playfield lights when they were picked (:mod:`..core.initials_lights`); off with no address when there is none."""
        out = {"on": False, "url": "", "live": False}
        try:
            with open(self.cfg_path(label), encoding="utf-8", errors="replace") as f:
                lines = [ln.strip() for ln in f]
        except OSError:
            return out
        own = [ln[6:].split() for ln in lines if ln.startswith("# own ")]
        if own:                                         # online co-op is on: the owner's feed is kept here
            words = own[0]
            out["on"] = "off" not in words
            out["live"] = "live" in words
            if "initials" in words:
                out["initials"] = True
            glow = next((w for w in words if w.startswith("lights:")), "")
            if glow:
                out["glow"] = _IL.cfg_read(glow.split(":")[1:])
            out["url"] = next((w for w in words if w not in ("off", "live", "initials", "-", glow)), "")
            return out
        out["on"] = "off" not in lines
        for ln in lines:
            if ln.startswith("feed "):
                out["url"] = ln[5:].strip()
            elif ln in ("live", "initials"):
                out[ln] = True
            elif ln.startswith("lights "):
                out["glow"] = _IL.cfg_read(ln.split()[1:])
        return out

    def load(self, label):
        """``(on, url)`` of *label*'s feed."""
        if not label:
            return False, ""
        r = self.read(label)
        return r["on"], r["url"]

    def live_on(self, label):
        """The "Also during the game" tick (kept while the feed itself is off)."""
        return bool(label) and self.read(label)["live"]

    def initials_on(self, label):
        """PAD-2645: the "Ask players for their initials" tick (kept while the feed itself is off)."""
        return bool(label) and self.read(label).get("initials", False)

    def initials_lights(self, label):
        """PAD-2816: the playfield's lights while the players are asked, ``{effect, color, speed}``."""
        return dict(_IL.DEFAULT, **(self.read(label).get("glow", {}) if label else {}))

    def wanted(self, label):
        """The address the machine posts to: the campaign's server with online co-op on, else the owner's own
        feed's when it is on and the machine can post to it, else ``""``."""
        oc = self.online_wanted(label)
        if oc:
            return oc["url"].strip()
        on, url = self.load(label)
        return url if on and not _SF.url_problem(url) else ""

    # ---- PAD-2137: online co-op -------------------------------------------------------------------------------
    def online_path(self, label):
        return os.path.join(self._cm().modes_root(), label, ONLINE_NAME)

    def online_load(self, label):
        """*label*'s online co-op settings (:func:`.stern.online_coop.load`'s keys; off when it has none)."""
        import json
        from .stern import online_coop as OC
        raw = {}
        if label:
            try:
                with open(self.online_path(label), encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError):
                raw = {}
        return OC.normal(raw)

    def online_wanted(self, label):
        """The settings when *label* plays in a campaign and the card can carry them, else None."""
        from .stern import online_coop as OC
        if not label:
            return None
        s = self.online_load(label)
        return s if s["on"] and not OC.problems(s) else None

    def online_counts(self, label):
        """The online counts *label*'s modes add to (their ``online`` lines, and PAD-2369: their blocks), sorted."""
        from .stern import online_coop as OC
        CM, names = self._cm(), set()
        try:
            files = [m["file"] for m in CM.list_modes(label)]
        except Exception:                               # noqa: BLE001 - no folder yet: none
            return []
        for fn in files:
            try:
                values = CM.read_mode(label, fn)
                v = values.get("online") or ""
            except Exception:                           # noqa: BLE001 - an unreadable mode counts nothing
                continue
            names.update(self._block_counts(label, fn, values.get("code") or ""))
            for ln in (v if isinstance(v, (list, tuple)) else str(v).splitlines()):
                w = str(ln).split()
                if len(w) >= 2 and not OC.count_problem(w[1]):
                    names.add(w[1])
        return sorted(names)

    def _block_counts(self, label, fn, code):
        """The counts the mode *fn*'s blocks add to: Jersey Jack keeps them under the code's name, the others under
        the mode file's."""
        import json
        from .stern import online_coop as OC
        for base in (code, fn[:-5] if fn.endswith(".mode") else fn):
            path = os.path.join(self._cm().modes_root(), label, base + ".blocks.json")
            if not base or not os.path.isfile(path):
                continue
            try:
                with open(path, encoding="utf-8") as f:
                    tree = json.load(f)
            except (OSError, ValueError):
                return set()
            return {b["count"] for b in OC._ops(tree)
                    if b.get("op") == "online_add" and not OC.count_problem(b.get("count"))}
        return set()

    def online_save(self, label, **changes):
        """Change *label*'s online co-op settings (:func:`.stern.online_coop.save`'s keys and checks; raises its
        ``OnlineCoopError``), then ``scorefeed.cfg`` to match. Returns the settings now kept."""
        import json
        from .stern import online_coop as OC
        new = OC.settle(self.online_load(label), **changes)
        self._folder(label)
        with open(self.online_path(label), "w", encoding="utf-8", newline="\n") as f:
            json.dump(new, f, indent=2)
        r = self.read(label)
        self.write(label, r["on"], r["url"], r["live"])
        return new

    # ---- PAD-2293: mode boards --------------------------------------------------------------------------------
    def boards_path(self, label):
        return os.path.join(self._cm().modes_root(), label, _MB.FILE_NAME)

    def boards_load(self, label):
        """The boards *label*'s modes joined (:func:`.mode_boards.normal`)."""
        import json
        raw = None
        if label:
            try:
                with open(self.boards_path(label), encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError):
                raw = None
        return _MB.normal(raw)

    def boards_modes(self, label):
        """*label*'s modes as :func:`.mode_boards.mode` rows."""
        return _MB.folder_modes(self._cm(), label) if label else []

    def boards_save(self, label, settings):
        """Keep *label*'s joined boards, then ``scorefeed.cfg`` to match. Returns the settings now kept."""
        import json
        new, path = _MB.normal(settings), self.boards_path(label)
        if new["boards"]:
            self._folder(label)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(new, f, indent=2)
        elif os.path.isfile(path):
            os.remove(path)
        r = self.read(label)
        self.write(label, r["on"], r["url"], r["live"])
        return new

    def board_lines(self, label):
        s = self.boards_load(label)
        return _MB.cfg_lines(s, self.boards_modes(label), self.knows_weeks(label)) if s["boards"] else []

    # ---- PAD-2529: room lights --------------------------------------------------------------------------------
    def lights_path(self, label):
        return os.path.join(self._cm().modes_root(), label, LIGHTS_NAME)

    def lights_load(self, label):
        """*label*'s room lights, cleaned; the defaults when it has none."""
        import json
        raw = None
        if label:
            try:
                with open(self.lights_path(label), encoding="utf-8") as f:
                    raw = json.load(f)
            except (OSError, ValueError):
                raw = None
        return _RL.clean(raw)

    def lights_save(self, label, rec):
        """Keep *label*'s room lights, then ``scorefeed.cfg`` to match. Returns the settings now kept."""
        import json
        rec, path = _RL.clean(rec), self.lights_path(label)
        if rec != _RL.default():
            self._folder(label)
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                json.dump(rec, f, indent=2)
        elif os.path.isfile(path):
            os.remove(path)
        r = self.read(label)
        self.write(label, r["on"], r["url"], r["live"])
        return rec

    def lights_wanted(self, label):
        """The settings when *label*'s machine should drive a light, else None."""
        rec = self.lights_load(label)
        return rec if _RL.wanted(rec) else None

    def light_moments(self, label):
        """The moments of a game *label*'s runtime can tell: a jackpot needs a sound of the game's own that says so."""
        port = self._cm().load_port(label) or {}
        return tuple(m[0] for m in _RL.MOMENTS if (m[0] != "jackpot" or _JS.pick(port.get("sounds")))
                     and (m[0] != "tilt" or self.sees_tilt(port)))

    def light_lines(self, label):
        rec = self.lights_wanted(label)
        if not rec:
            return []
        port = self._cm().load_port(label) or {}
        return _JS.lines(_JS.pick(port.get("sounds"))) + _RL.cfg_lines(rec, self.light_moments(label))

    def room_into(self, label, folder):
        """PAD-2616: *folder* is the copy of *label*'s modes an emulator run plays from: which sounds say a jackpot, for the
        app's drawn room, when its ``scorefeed.cfg`` does not say already. The title's own folder never gets them so."""
        path = os.path.join(folder, CFG_NAME)
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            text = ""
        lines = _JS.lines(_JS.pick((self._cm().load_port(label) or {}).get("sounds")))
        if not lines or any(ln.startswith("jackpot ") for ln in text.splitlines()):
            return
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text + ("\n" if text and not text.endswith("\n") else "") + "".join(ln + "\n" for ln in lines))

    def cfg_text(self, label, on, url, live, initials=False, glow=None):
        """``scorefeed.cfg``: the address, the game's name and port for the reports, ``live``, ``initials`` and its
        ``lights`` (*glow*), ``off`` when unticked."""
        glow = _IL.cfg_words(glow)
        CM = self._cm()
        port = CM.load_port(label) or {}
        title = " ".join(CM.display_name(label, port).split())[:63]
        game, ver = port.get("game") or label, self._version(label, port)
        oc = self.online_wanted(label)
        if oc:                                          # PAD-2137: the campaign's server gets the reports alone
            from .stern import online_coop as OC
            own = " ".join([url or "-"] + (["live"] if live else [])
                           + (["initials"] if initials else [])
                           + ([":".join(["lights"] + glow)] if glow else []) + ([] if on else ["off"]))
            return ("# PAD-2137: online co-op - every game goes to the campaign's server (the Network tab's Online "
                    "co-op)\n# own %s\nfeed %s\ntitle %s\nport %s\n" % (own, oc["url"].strip(), title,
                                                                    (" ".join((game, ver)).strip())[:63])
                    + "".join(ln + "\n" for ln in OC.cfg_lines(oc) + self.board_lines(label)
                              + self.light_lines(label)))
        return ("# PAD-2101: each game's final scores, posted to the owner's own server (the Network tab's Score feed)\n"
                + ("feed %s\n" % url if url else "") + "title %s\n" % title
                + "port %s\n" % (" ".join((game, ver)).strip())[:63]
                + ("live\n" if live else "") + ("initials\n" if initials else "")
                + ("lights %s\n" % " ".join(glow) if glow else "") + ("" if on else "off\n")
                + "".join(ln + "\n" for ln in self.board_lines(label) + self.light_lines(label)))

    def write(self, label, on, url, live, initials=None, glow=None):
        """Write the file (or take it away when it would say nothing); *initials* and *glow*, the lights picked for them,
        are kept as they were with None."""
        path = self.cfg_path(label)
        if initials is None:
            initials = self.initials_on(label)
        if glow is None:
            glow = self.read(label).get("glow", {})
        if not on and not url and not live and not initials and not glow and not self.online_wanted(label) \
                and not self.boards_load(label)["boards"] and not self.lights_wanted(label):
            if os.path.isfile(path):
                os.remove(path)
            return
        self._folder(label)                            # seeded as the Modes tab seeds it
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(self.cfg_text(label, on, url, live, initials, glow))

    def save(self, label, on, url=None):
        """Tick (or untick) it; *url* None keeps the address there was. Returns ``(on, url)`` as it was. The address
        and the live tick are kept when it goes off, so ticking it again needs no retyping."""
        r = self.read(label)
        new_url = r["url"] if url is None else (url or "").strip()
        self.write(label, bool(on), new_url, r["live"])
        return r["on"], r["url"]

    def save_live(self, label, on):
        """Tick (or untick) "Also during the game"; returns how it was."""
        r = self.read(label)
        self.write(label, r["on"], r["url"], bool(on))
        return r["live"]

    def save_initials(self, label, on):
        """PAD-2645: tick (or untick) "Ask players for their initials"; returns how it was."""
        r = self.read(label)
        self.write(label, r["on"], r["url"], r["live"], bool(on))
        return r.get("initials", False)

    def save_initials_lights(self, label, field, value):
        """PAD-2816: keep *value* for the initials' lights' *field*; :class:`..core.initials_lights.LightsError` when it is none."""
        r = self.read(label)
        self.write(label, r["on"], r["url"], r["live"], glow=_IL.picked(r.get("glow", {}), field, value))


def refresh_boards(module, label):
    """PAD-2293: the mode boards' lines of *label*'s ``scorefeed.cfg`` again, for the check every build makes first: a mode
    changed since it joined its board has other rules. PAD-2529: the room lights' lines too, which name the sounds of
    the version they were written for. *module* is the maker's ``custom_modes`` globals."""
    from types import SimpleNamespace
    cm = SimpleNamespace(**module)
    f = ModeFolderFeed(lambda: cm, None)
    path = f.cfg_path(label)
    boards, lights = os.path.isfile(f.boards_path(label)), os.path.isfile(f.lights_path(label))
    if not (boards or lights) or not os.path.isfile(path):
        return
    with open(path, encoding="utf-8", errors="replace") as fh:
        was = fh.read()
    words = (BOARD_WORDS if boards else ()) + (LIGHT_WORDS if lights else ())
    new = "".join(ln for ln in was.splitlines(True) if not ln.startswith(words)) + "".join(
        ln + "\n" for ln in (f.board_lines(label) if boards else []) + (f.light_lines(label) if lights else []))
    if new != was:
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(new)


#: PAD-2633: the live events every maker but Stern sends, in Stern's names and the order a game sends them
LIVE_EVENTS = ("game_start", "ball_start", "player_change", "score", "mode_start", "mode_result", "mode_end", "ball_end", "game_end")
_CARD_MODES = {"mode_start": "one of the modes you added started: mode is its name", "mode_end": "it ended",
               "mode": "mode_start, mode_result and mode_end only: the mode's name",
               "kind": 'mode_start, mode_result and mode_end only: always "card", a mode you added'}


def live_events_text():
    """Those events with Stern's words for each. Only the modes PAD put in the game are told, not the game's own."""
    return tuple((n, _CARD_MODES.get(n, w)) for n, w in _SF.LIVE_EVENTS if n in LIVE_EVENTS)


def live_fields():
    """The fields of a live event, as :func:`contract` takes them."""
    return tuple((n, t, "what happened: " + ", ".join(LIVE_EVENTS) if n == "event" else _CARD_MODES.get(n, w))
                 for n, t, w in _SF.LIVE_FIELDS if n not in ("duel", "game_type", "minutes"))     # only Stern Spike 2 has a duel (PAD-2725) or a timed game (PAD-2778)


def contract(url, sample, fields, live_sample, live_fields, live_events_text, live_answer):
    """The Network tab's API contract for a maker's feed, in Stern's shape (:func:`.stern.score_feed.contract`)."""
    import json
    import re
    good = url and not _SF.url_problem(url)
    req = _SF.sample_request(url.strip() if good else _SF.PLACEHOLDER)
    head, _sep, _body = req.partition("\n\n")
    body = json.dumps(sample, separators=(",", ":"))
    head = re.sub(r"Content-Length: \d+", "Content-Length: %d" % len(body), head)
    return {"request": head + "\n\n" + body, "body": json.dumps(sample, indent=2),
            "fields": [{"name": n, "type": t, "what": w} for n, t, w in fields], "answer": _SF.ANSWER,
            "live": {"body": json.dumps(live_sample, indent=2),
                     "fields": [{"name": n, "type": t, "what": w} for n, t, w in live_fields],
                     "events": [{"name": n, "what": w} for n, w in live_events_text], "answer": live_answer}}
