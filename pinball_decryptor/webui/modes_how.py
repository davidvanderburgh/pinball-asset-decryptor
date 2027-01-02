"""PAD-1064: How it works, on the page of each of the game's own modes - read-only, from the game program.

A tester asked to see "the code or logic behind the game's built-in modes": its rules, what starts it, and "which
sound effects and callouts are associated with specific modes". A stock mode is compiled C++ in the game program,
so there is no source to show; what the app reads off the program is shown instead, in words:

* what starts it - the rule (or the other mode) whose code calls its start, from the card's stock-mode table
  (``start`` lines: :mod:`..plugins.stern.stock_modes`; a generated table names the class too since
  :data:`..plugins.stern.stock_reader.READER_REV` 6), and a screen it is picked on. On a Spike 3 C++ title
  (PAD-2826, :mod:`..plugins.stern.spike3_starts`) also the rule that picks it, a playfield switch whose own code
  starts it, and a mode whose own code starts itself. What the program does not settle is left unsaid;
* the clips its own code plays (:mod:`..plugins.stern.clip_modes`, the Video tab's reading);
* the sounds and callouts its own code asks for by a fixed number, each with its Sound Test name and the file the
  extract made of it (:attr:`..plugins.stern.clip_sounds.SoundReading.modes`). EMULATOR-CHECKED against PAD-455's
  census on Godzilla LE 1.16: of the 40 listed calls the census heard, 40 played the listed request and 39 while
  their own mode was forced (the 40th, Planet X Hurry Up, while Planet X Multiball ran - the multiball starts it);
* PAD-1475: the light shows its own code starts by number (:attr:`..plugins.stern.clip_shows.ShowReading.modes`),
  each named where the build's port names that show, and marked when a mode of the user's can play it too.

Its timers and awards are the page's other section, as before. The card's clips and sounds are read on a worker,
once per card (``clip_modes.read_card`` keeps the reading by the card file, so after the Video tab's first look it
is instant).
"""

import os
import re
import threading

from .tabs.base import rpc

#: the most clips and sounds a page lists before "and N more"
CLIPS_MAX = 40
SOUNDS_MAX = 60
SHOWS_MAX = 60

HOW_NOTE = ("Read from the game program: the game's modes are compiled into it, so there is no code to show, "
            "only what the app can read off it.")
SOUNDS_NOTE = ("The sounds this mode's own code asks for by a fixed number. A sound the game works out while it "
               "plays (a random pick, one of a list) or asks for from code several modes share is not listed.")

SHOWS_NOTE = ("The game's light shows this mode plays: the ones its own code starts by a fixed number, then the ones "
              "that are its own code but that it picks as it plays. The app names the ones it has seen play in the "
              "emulator; the rest go by the game's own number. A show that code several modes share starts is not "
              "listed.")

_START = re.compile(r"^(start|select):\s*(.*)$")
_IN = re.compile(r",\s*in ([A-Za-z_][\w:]*?)::v\[\d+\]\s*$")
_PICKED = re.compile(r",\s*picked by ([A-Za-z_]\w*)\s*$")
_SWITCH = re.compile(r",\s*from a switch\s*$")


def _camel_words(name):
    """``RuleBuildingLocks`` -> ``Building Locks``, ``Rule_Danger_Room`` -> ``Danger Room``."""
    s = re.sub(r"^(Rule|crule|Mode|cmode)_?", "", name) or name
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s.replace("_", " "))
    return " ".join(w if w.isupper() else w[:1].upper() + w[1:] for w in s.split())


def _note_apart():
    from ..plugins.stern import clip_modes as CM
    return CM.NOTE_APART


def start_words(build, mode):
    """``[sentence]``: what starts *mode* (a :class:`.stock_modes.Mode` of *build*), one line per way the table
    names, in its order; ``[]`` when the table names none in words a person can use."""
    from ..plugins.stern import clip_modes as CM
    by_cls = {m.cls: m for m in build.modes.values()}
    out = []
    for line in getattr(mode, "starts", None) or ():
        m = _START.match(line.strip())
        if not m:
            continue                                        # a stop line
        kind, rest = m.groups()
        if kind == "select" or "select screen" in rest:
            words = "Picked by the player on one of the game's selection screens."
        elif _SWITCH.search(rest):
            words = "Started by a playfield switch: the switch's own code starts it."
        elif _PICKED.search(rest):
            words = "Picked by the game's %s rule." % _camel_words(_PICKED.search(rest).group(1))
        else:
            got = _IN.search(rest)
            if not got:
                continue
            cls = got.group(1)
            if cls == mode.cls and sum(o.cls == cls for o in build.modes.values()) == 1:
                words = "It starts itself: its own code decides when."
            elif cls in by_cls:
                words = "Started by the game's own %s mode, while it runs." % by_cls[cls].name
            elif cls.startswith("cmode_") or cls.startswith("BDL"):
                words = "Started by the game's own %s mode, while it runs." % CM.mode_label(cls)
            else:
                words = "Started by the game's %s rule (the code that counts its shots)." % _camel_words(cls)
        if words not in out:
            out.append(words)
    return out


def _natural(name):
    """A clip name's sort key: its numbers as numbers (``G_multiball2_2`` before ``G_multiball2_10``)."""
    return [(0, int(t), "") if t.isdigit() else (1, 0, t) for t in re.split(r"(\d+)", name.lower()) if t]


class HowItWorksMixin:
    """Mixed into the Modes tab: ``self._how`` is the card's :class:`.clip_modes.CardClips` once read."""

    def _init_how(self):
        self._how = None
        self._how_key = None
        self._how_run = 0
        self._how_names = None              # (sound_requests.tsv rows, {idx: audio file}) of the project

    def _how_card(self, project):
        from ..plugins.stern import mode_project as MP
        try:
            card = MP.project_card(project)
        except Exception:                                   # noqa: BLE001 - no card, nothing to read
            card = None
        return getattr(card, "image", "") or ""

    def _how_kick(self):
        """Read the project's card's clips and sounds on a worker, once per card; the open game mode's page
        follows when it is done."""
        project = self.project()
        card = self._how_card(project) if project else ""
        try:
            st = os.stat(card) if card else None
        except OSError:
            st = None
        key = (os.path.normcase(project or ""), card, st.st_size if st else 0, int(st.st_mtime) if st else 0)
        if key == self._how_key:
            return
        self._how_run += 1
        run = self._how_run
        self._how_key, self._how, self._how_names = key, None, None
        self.set(mode_shows=[], show_pick={})                                     # PAD-1476: another card's are not these
        if not card:
            return

        def _work():
            from ..plugins.stern import clip_modes as CM
            try:
                got = CM.read_card(card, CM.manifest_rows(project), cancel=lambda: self._how_run != run)
            except Exception as e:                          # noqa: BLE001 - never break the tab
                got = CM.CardClips(card=card, note="the card could not be read (%s)" % e)

            def _apply():
                if self._how_run != run:
                    return
                self._how = got
                if self._game_mode is not None:
                    self._publish_game_mode()
                self.set(mode_shows=self._mode_show_rows(), show_pick=self._show_pick())        # PAD-1476: the picks for a mode's shows
            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, daemon=True, name="modes-how").start()

    def _how_class(self, clips, mode):
        """The reading's class for the table's *mode*: the same class (a C++ title), else the one whose words
        are the mode's name (a plain-C title's mode key)."""
        reading = clips.reading
        known = set(reading.labels) | set(clips.sound_reading.modes) | set(clips.show_reading.modes)
        if mode.cls in known:
            return mode.cls

        def flat(t):
            return re.sub(r"[^a-z0-9]", "", (t or "").lower())
        for c in sorted(known):
            if flat(reading.label(c)) == flat(mode.name):
                return c
        return ""

    def _how_sound_names(self):
        if self._how_names is None:
            from ..plugins.stern import clip_sounds as CS
            project = self.project() or ""
            self._how_names = (CS.read_requests(project), CS.audio_files(project))
        return self._how_names

    def _how_sound(self, sr, req, calls):
        """One listed sound: its file (where the extract made one), else its Sound Test name, else its number."""
        rows, audio = self._how_sound_names()
        row = rows.get(req) or {}
        name = sr.names.get(req) or row.get("name", "")
        files = [audio[i] for i in row.get("idx", ()) if i in audio]
        project = self.project() or ""
        text = os.path.splitext(os.path.basename(files[0]))[0] if files else (name or "Sound request %d" % req)
        if len(files) > 1:
            text += " (+%d)" % (len(files) - 1)
        lines = ["Sound request %d" % req]
        if name:
            lines.append("Sound Test: %s" % name)
        lines += [os.path.basename(f) for f in files]
        if calls > 1:
            lines.append("Asked for in %d places of its code" % calls)
        return {"key": str(req), "text": text, "name": name if files and name and name not in text else "",
                "path": os.path.join(project, *files[0].split("/")) if files and project else "",
                "tip": {"head": text, "lines": lines}}

    @staticmethod
    def _how_show(sh, num, calls, seen="", mode_name=""):
        """PAD-1475: one listed light show: its name where the port names it, else the game's number. *seen* is
        what the show reel saw of it (:func:`.mode_project.show_checked`); *calls* 0 = a show whose body is this
        mode's own code that its code starts by a number it works out as it plays (PAD-1475 reopened)."""
        name = sh.names.get(str(num), "")
        text = name or "Light show %d" % num
        lines = ["The game's light show %d" % num]
        if not calls:
            lines.append("This mode's own show: its code picks it as it plays (a number it works out)")
        picks = sh.pickable.get(str(num)) or []
        if seen == "hangs":                                 # PAD-1475 reopened: the port's show_hangs
            lines.append("It stops the game when one of ours starts it, so a mode of yours cannot use it")
        elif not picks and seen == "dark":                  # PAD-1476: measured, and it lights nothing alone
            lines.append("It lights only while this mode runs, so a mode of yours cannot use it")
        elif not picks:                                     # PAD-1476: any of them, by the game's own number
            lines.append('A mode of yours and the co-op intro can play it too: "%s (%s)" on its Lights page'
                         % (text, mode_name) if mode_name else
                         'A mode of yours and the co-op intro can play it too, on its Lights page')
        if len(picks) == 1:
            lines.append('A mode of yours can play it too: "%s" on its Lights page' % picks[0])
        elif picks:
            lines.append('A mode of yours can play it too, in one of %d colors: "%s" and the rest on its Lights '
                         'page' % (len(picks), picks[0]))
        if calls > 1:
            lines.append("Started in %d places of its code" % calls)
        return {"key": str(num), "text": text, "num": num if name else 0, "named": bool(name),
                "tip": {"head": text, "lines": lines}}

    @staticmethod
    def _how_clip(project, name, rel):
        """One listed clip; ``path`` is its extracted file (PAD-1274: the page plays it on a click)."""
        path = os.path.join(project, *rel.split("/")) if project and rel else ""
        if path and not os.path.isfile(path):
            path = ""
        lines = [rel] if rel else ["Not in this project's extract"]
        if path:
            lines.append("Click to play it")
        return {"key": name, "text": name, "rel": rel, "path": path, "tip": {"head": name, "lines": lines}}

    @rpc
    def how_clip_video(self, rel):
        """PAD-1274: the clip's own slot on the Video tab (the tab is shown and the slot picked)."""
        video = self.window.service("video")
        fn = getattr(video, "reveal_video_slot", None)
        if not rel or fn is None:
            return False
        return bool(fn(rel))

    @rpc
    def clip_proxy(self, path, fmt="mp4"):
        """PAD-1274: the page's engine can't play a clip it was handed: make the Video tab's preview copy
        of it (``video_helpers.browser_proxy``, cached) and hand it over as ``clip_proxy``."""
        if not path or not os.path.isfile(path):
            return False
        cur = self.get("clip_proxy") or {}
        if cur.get("path") == path and (cur.get("busy") or cur.get("proxy")):
            return True
        self.set(clip_proxy={"path": path, "busy": True, "proxy": "", "err": ""})

        def _work():
            from . import video_helpers as vh
            try:
                out, err = vh.browser_proxy(path, fmt), ""
            except Exception as e:                          # noqa: BLE001 - shown on the player
                out, err = "", str(e) or e.__class__.__name__

            def _apply():
                if (self.get("clip_proxy") or {}).get("path") == path:
                    self.set(clip_proxy={"path": path, "busy": False, "proxy": out or "", "err": err})
            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, daemon=True, name="modes-clip-proxy").start()
        return True

    def _how_for(self, build, mid):
        """``{"starts", "clips", "sounds", ...}`` for the game's mode *mid*: what the page's How it works shows."""
        mode = build.modes.get(mid)
        out = {"note": HOW_NOTE, "starts": start_words(build, mode) if mode else [], "clips": [], "clips_more": "",
               "sounds": [], "sounds_more": "", "sounds_note": SOUNDS_NOTE, "shows": [], "shows_more": "",
               "shows_note": SHOWS_NOTE, "reading": False, "unread": ""}
        clips = self._how
        if mode is None:
            return out
        if clips is None:
            out["reading"] = bool(self._how_key and self._how_key[1])
            out["unread"] = ("Reading the card's clips, sounds and light shows..." if out["reading"] else
                             "The card the project was extracted from is not on this PC, so its clips, sounds and "
                             "light shows can't be read.")
            return out
        cls = self._how_class(clips, mode)
        if not cls:
            out["unread"] = ("The app can't tell this mode's code apart in the game program, so its clips, sounds "
                             "and light shows are not listed." if not clips.note
                             else "The app can't tell which clips, sounds and light shows this mode plays, so they "
                             "are not listed." if clips.note == _note_apart()
                             else "Clips, sounds and light shows: %s." % clips.note)
            return out
        reading = clips.reading
        by_name = {}
        for rel, name in clips.name_of.items():
            by_name.setdefault(name, rel)
        names = sorted((n for n in reading.refs if cls in reading.modes_of(n)), key=_natural)
        project = self.project() or ""
        out["clips"] = [self._how_clip(project, n, by_name.get(n, "")) for n in names[:CLIPS_MAX]]
        if len(names) > CLIPS_MAX:
            out["clips_more"] = "And %d more." % (len(names) - CLIPS_MAX)
        sr = clips.sound_reading
        rows = sr.modes.get(cls) or []
        out["sounds"] = [self._how_sound(sr, req, n) for req, _at, n in rows[:SOUNDS_MAX]]
        if len(rows) > SOUNDS_MAX:
            out["sounds_more"] = "And %d more." % (len(rows) - SOUNDS_MAX)
        if not rows and sr.note and not sr.modes:
            out["sounds_note"] = "Sounds: %s." % sr.note
        sh = clips.show_reading
        from ..plugins.stern import mode_project as MP
        # PAD-1475 reopened: and the ones whose body is its own code, started by a number it works out
        shows = [(num, n) for num, _at, n in sh.modes.get(cls) or ()] + [(num, 0) for num in sh.own_shows(cls)]
        p = self._title() if hasattr(self, "_title") else None          # PAD-1476: the build's measured shows
        fixed = {r[0] for rows in sh.modes.values() for r in rows}
        name = clips.reading.label(cls) if clips.reading is not None else ""
        out["shows"] = [self._how_show(sh, num, n, MP.show_checked(p, num, fixed) if p is not None else "", name)
                        for num, n in shows[:SHOWS_MAX]]
        if len(shows) > SHOWS_MAX:
            out["shows_more"] = "And %d more." % (len(shows) - SHOWS_MAX)
        if not shows and sh.note and not sh.modes:
            out["shows_note"] = "Light shows: %s." % sh.note
        return out
