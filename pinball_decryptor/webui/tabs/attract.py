"""Attract tab (PAD-782): the attract mode editor of a Stern Spike 2 game.

The page lists the screens the game shows in attract (read off its program: the last scores, PRESS START, the high
scores and champions, the tutorial clips, the logos) and lets the owner put items of their own between them - photos
(several at once: a slideshow), a clip, a text card - each with its time on the glass, moved up and down past the
game's screens, and take the game's own screens off (PAD-1407: Replace the game's attract keeps only its high score
and champion screens, for a whole new game's own title and attract). The modes' challenge champions (PAD-660) are
switched on or off here, and the attract flipper sounds
(PAD-641, kept by the Audio tab with the project's other sounds) are set here too, so attract has one home. Run in
emulator starts the Emulate tab with the project's changes.

Everything is the project's (``attract_items`` in ``.staged_changes.json``,
:mod:`...plugins.stern.attract_items`); the build makes the items clips of the game's video bank and the mode runtime
plays them between the game's screens.

PAD-2136: on a Jersey Jack Pinball, Spooky or Pinball Brothers card the page edits the title's own items instead
(:mod:`...plugins.jjp.maker_attract`, the ``mk`` state and the ``mk_*`` calls): a round of photos, clips and text
cards the game shows full screen in its attract every so often, kept in the title's mode folder with its modes.
"""

import os
import shutil
import threading

from .. import compat
from .base import TabService, rpc

INTRO = ("Put your own photos, clips and text cards between the game's own attract screens, each for as long as "
         "you like.")
PHOTO_TYPES = [("Pictures", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"), ("All files", "*.*")]
CLIP_TYPES = [("Videos", "*.mp4 *.mov *.m4v *.mkv *.avi *.webm *.wmv *.mpg *.mpeg"), ("All files", "*.*")]
#: PAD-1747: the files an item's sound may come from (a clip's track too)
SOUND_TYPES = [("Sounds", "*.wav *.mp3 *.ogg *.flac *.m4a *.aac *.wma *.opus"),
               ("Videos (their sound)", "*.mp4 *.mov *.m4v *.mkv *.avi *.webm *.wmv *.mpg *.mpeg"), ("All files", "*.*")]
NEW_TEXT = "Your words here"
#: PAD-1843: the fonts a text card may be drawn in
FONT_TYPES = [("Fonts", "*.ttf *.otf *.ttc"), ("All files", "*.*")]
#: the look editor's preview, this wide (the game's screen shape)
PREVIEW_W = 640


def _font_dir():
    """Where the font picker opens: the system's fonts."""
    import sys
    if sys.platform == "win32":
        return os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    for d in ("/System/Library/Fonts", "/Library/Fonts", "/usr/share/fonts"):
        if os.path.isdir(d):
            return d
    return ""


def _sound_of(it):
    """PAD-1747: an item's sound as the page shows it."""
    src = it.sound_source()
    return {"sound": it.sound, "sound_label": it.sound_label(),
            "sound_missing": bool(src) and it.sound != "own" and not os.path.isfile(src)}

#: PAD-2136: the page on the card of a maker whose games carry PAD's mode runtime
MK_INTRO = ("Put your own photos, clips and text cards in the game's attract mode. Every so often the game shows "
            "them full screen, one after another, then goes back to its own attract.")
MK_NONE = "Pick the game's card on the Select card tab first: its attract items are kept with that game's modes."
#: by the name of the maker's custom modes module (AP's and DP's are copies of Spooky's, so they come first)
MK_MAKERS = {"._proc_ap": "American Pinball", "._proc_dp": "Dutch Pinball", ".bof.": "Barrels of Fun",
             ".jjp.": "Jersey Jack Pinball", ".spooky.": "Spooky", ".pb.": "Pinball Brothers"}
MK_ITEM_TYPES = [("Pictures and clips", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff *.mp4 *.mov *.m4v *.mkv "
                  "*.avi *.webm *.wmv *.mpg *.mpeg *.ogv"), ("All files", "*.*")]
MK_TEXT = "YOUR WORDS HERE"

#: PAD-1407: the title card Replace the game's attract puts first when the project has no item of its own yet
TITLE_TEXT = "YOUR GAME'S NAME\nPRESS START"


class AttractTab(TabService):
    ns = "attract"
    key = "Attract"
    label = "Attract"
    group = "Make"
    icon = "film"

    def __init__(self, window):
        super().__init__(window)
        self._project = ""
        self._prof = None
        self._pages = []
        self._rec = None
        self._read_id = 0
        self.set(project="", available=False, why="", reading=False, pages=[], seq=[], champions=True, hidden=0,
                 replaced=False,
                 champions_tip="", champions_shown=False, insider="", insider_kind="warn", running=False, intro=INTRO,
                 count=0, max=0, code="", code_words="", code_set=[], code_loop=True, code_min=3, code_max=16,
                 code_items_max=16, code_seconds_max=1200, code_why="", look=None)
        self._look = None               # PAD-1843: the item whose look is open: ("round" | "set", index)
        self._screen = None             # the game's screen size the items are made at
        self._seq = 0
        self._play = None               # PAD-2350: (what it was made for, attract_preview.Preview)
        self._play_lock = threading.Lock()
        self._mk_making = {}            # PAD-2836: title.cfg line -> the seconds of sound being made for it
        self.set(mk=None)               # PAD-2136: the JJP / Spooky / Pinball Brothers page

    # -- PAD-2136: a JJP, Spooky or Pinball Brothers card -----------------------------------------------------------
    def _mk(self):
        """(custom modes module, title label) of the picked card when its maker's games show attract items, else (None, "")."""
        from ...plugins.jjp import maker_attract as MA
        CM = MA.maker(getattr(self.window, "current_mfr", None))
        if CM is None:
            return None, ""
        v = getattr(self.window, "extract_input_var", None)
        try:
            card = (v.get() if v is not None else "").strip()
        except Exception:                               # noqa: BLE001
            card = ""
        try:
            label = CM.label_for_card(card) if card else ""
        except Exception:                               # noqa: BLE001
            label = ""
        return CM, label or ""

    def _mk_publish(self, error=""):
        """Paint the maker page; False on a maker whose games do not show them (and on Stern)."""
        from ...plugins.jjp import maker_attract as MA
        CM, label = self._mk()
        if CM is None:
            if self.get("mk") is not None:
                self.set(mk=None, intro=INTRO)
            return False
        maker = next((v for k, v in MK_MAKERS.items() if k in CM.__name__), "")
        st = {"maker": maker, "label": label, "title": "", "items": [], "every": 60, "champions": True,
              "champions_shown": bool(label) and MA.has_champions(CM, label), "why": "" if label else MK_NONE, "error": error,
              "limits": MA.limits(CM), "accept": "", "sounds": MA.has_sounds(CM)}
        if label:
            try:
                st["title"] = CM.display_name(label)
                st["why"] = MA.why_not(CM, label)
                got = MA.read(CM, label)
                st.update(items=[dict(it, i=n, sound_busy=self._mk_key(got["items"], n) in self._mk_making)
                                 for n, it in enumerate(got["items"])], every=got["every"],
                          champions=got["champions"])
                ex = MA.exts(CM, label)
                st["accept"] = ", ".join(ex["picture_file"] + ex["video_file"])
            except Exception as e:                      # noqa: BLE001
                st["error"] = error or "Could not read this game's mode folder: %s" % e
        self.set(mk=st, intro=MK_INTRO, available=False, reading=False, why="")
        return True

    def _mk_items(self):
        from ...plugins.jjp import maker_attract as MA
        CM, label = self._mk()
        if CM is None or not label or MA.why_not(CM, label):
            raise ValueError("no card of a game that shows attract items picked")
        return MA, CM, label, MA.read(CM, label)

    def _mk_save(self, MA, CM, label, got, what="", **kw):
        MA.write(CM, label, got["items"], **kw)
        if what:
            self.log("Attract: %s." % what, "info")
        self._mk_publish()
        modes = self.window.service("modes")            # the Modes tab shows the same title.cfg
        if modes is not None and hasattr(modes, "jjp_refresh") and getattr(modes, "_jjp_label", ""):
            try:
                modes.jjp_refresh()
            except Exception:                           # noqa: BLE001
                pass
        return True

    @rpc
    def mk_add_files(self, paths=None):
        """Add pictures and clips (a dialog when *paths* is None), each copied into the title's mode folder."""
        MA, CM, label, got = self._mk_items()
        room = MA.limits(CM)["max"] - len(got["items"])
        if room <= 0:
            compat.messagebox.showinfo("Attract", "A game takes at most %d attract items." % MA.limits(CM)["max"])
            return False
        if paths is None:
            start = self.window.last_browse_dir("attract")
            picked = compat.filedialog.askopenfilenames(
                title="Choose photos and clips for the attract mode", filetypes=MK_ITEM_TYPES,
                initialdir=start if start and os.path.isdir(start) else "")
            paths = list(picked) if isinstance(picked, (list, tuple)) else ([picked] if picked else [])
        paths = [os.path.normpath(p) for p in paths if p][:room]
        if not paths:
            return False
        self.window.remember_browse_dir("attract", os.path.dirname(paths[0]))
        added, why = [], []
        for p in paths:
            it, w = MA.bring_in(CM, label, p)
            if it is None:
                why.append(w)
                continue
            got["items"].append(it)
            added.append(it["file"])
        if why:
            self.log("Attract: " + " ".join(why), "warn")
        if not added:
            self._mk_publish(error=" ".join(why))
            return False
        return self._mk_save(MA, CM, label, got, "added %s" % ", ".join(added))

    @rpc
    def mk_add_text(self, text=None):
        MA, CM, label, got = self._mk_items()
        if len(got["items"]) >= MA.limits(CM)["max"]:
            return False
        lines = (text or MK_TEXT).replace("|", "\n").splitlines()
        got["items"].append({"kind": "text", "file": "", "seconds": MA.limits(CM)["picture_seconds"],
                             "text": "\n".join(lines)})
        return self._mk_save(MA, CM, label, got, "a text card")

    @rpc
    def mk_text(self, i, text):
        MA, CM, label, got = self._mk_items()
        it = got["items"][int(i)]
        lim = MA.limits(CM)
        lines = [x.strip()[:lim["chars"]] for x in str(text or "").splitlines() if x.strip()][:lim["lines"]]
        if not lines or it["kind"] != "text":
            self._mk_publish()
            return False
        it.update(text="\n".join(lines), problem="")
        return self._mk_save(MA, CM, label, got)

    @rpc
    def mk_seconds(self, i, seconds):
        MA, CM, label, got = self._mk_items()
        it = got["items"][int(i)]
        lim = MA.limits(CM)
        try:
            s = int(float(seconds))
        except (TypeError, ValueError):
            s = it["seconds"]
        was = MA.own_seconds(CM, got["items"], it["file"])
        it.update(seconds=max(0 if it["kind"] == "clip" else 1, min(lim["seconds_max"], s)), problem="")
        self._mk_save(MA, CM, label, got)
        if it["sound"] == "own" and MA.own_seconds(CM, got["items"], it["file"]) > was:
            self._mk_make(MA, CM, label, int(i), "")    # PAD-2836: its track was cut shorter than that
        return True

    # -- PAD-2836: the sound of an item, where the maker's runtime plays one
    @rpc
    def mk_sound(self, i, choice):
        """The sound of item *i*: ``off`` (silent), ``own`` (a clip's own) or ``file`` (choose one)."""
        MA, CM, label, got = self._mk_items()
        it = got["items"][int(i)]
        if not MA.has_sounds(CM) or it["problem"] or self._mk_key(got["items"], int(i)) in self._mk_making:
            return False
        if choice == "off":
            old = it["sound_file"]
            if not old:
                return False
            it["sound_file"] = ""
            self._mk_save(MA, CM, label, got, "%s is silent" % self._mk_name(it))
            MA.drop_sound(CM, label, old)
            return True
        if choice == "own" and it["kind"] == "clip":
            if it["sound"] == "own" and not it["sound_missing"]:
                return False
            return self._mk_make(MA, CM, label, int(i), "")
        if choice == "file":
            path = self._ask_sound(self._mk_name(it))
            return bool(path) and self._mk_make(MA, CM, label, int(i), path)
        return False

    @staticmethod
    def _mk_name(it):
        return it["file"] or "the text card"

    @staticmethod
    def _mk_key(items, i):
        """Item *i* by its line, and which one of those that read the same."""
        return items[i]["line"], sum(x["line"] == items[i]["line"] for x in items[:i])

    def _mk_make(self, MA, CM, label, i, path):
        """Make item *i*'s sound off the loop (a long clip takes seconds): *path*'s, or "" for the clip's own."""
        items = MA.read(CM, label)["items"]
        key, clip = self._mk_key(items, i), items[i]["file"]
        secs = MA.own_seconds(CM, items, clip)
        self._mk_making[key] = secs
        self._mk_publish()

        def work():
            try:
                name, why = MA.make_picked(CM, label, path) if path else MA.make_own(CM, label, clip, secs)
            except Exception as e:                      # noqa: BLE001 - said on the page
                name, why = None, "Could not make the sound: %s" % e
            self.ctx.loop.post(lambda: self._mk_made(MA, CM, label, key, name, why, clip if not path else ""))
        threading.Thread(target=work, daemon=True, name="attract-sound").start()
        return True

    def _mk_made(self, MA, CM, label, key, name, why, own):
        made = self._mk_making.pop(key, 0)
        if name is None:
            self.log("Attract: " + why, "warn")
            self._mk_publish(error=why)
            return
        got = MA.read(CM, label)
        items = got["items"]
        i = next((n for n in range(len(items)) if self._mk_key(items, n) == key), None)
        if i is None:                                   # taken off or changed meanwhile
            MA.drop_sound(CM, label, name)
            self._mk_publish()
            return
        it = items[i]
        old, it["sound_file"] = it["sound_file"], name
        self._mk_save(MA, CM, label, got, "%s plays %s" % (self._mk_name(it), "its own sound" if own else name))
        if old != name:
            MA.drop_sound(CM, label, old)
        if own and MA.own_seconds(CM, items, own) > made:       # another item shows it longer since
            self._mk_make(MA, CM, label, i, "")

    @rpc
    def mk_move(self, i, delta):
        MA, CM, label, got = self._mk_items()
        i, j = int(i), int(i) + int(delta)
        items = got["items"]
        if 0 <= i < len(items) and 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            return self._mk_save(MA, CM, label, got)
        return False

    @rpc
    def mk_move_by(self, i, steps):
        """A drag: item ``i`` moved ``steps`` places."""
        MA, CM, label, got = self._mk_items()
        return self._shift(got["items"], i, steps) and self._mk_save(MA, CM, label, got)

    @staticmethod
    def _shift(items, i, steps):
        """Item ``i`` of a plain list moved ``steps`` places: False when it can't."""
        i, j = int(i), int(i) + int(steps)
        if i == j or not 0 <= i < len(items) or not 0 <= j < len(items):
            return False
        items.insert(j, items.pop(i))
        return True

    @rpc
    def mk_remove(self, i):
        MA, CM, label, got = self._mk_items()
        it = got["items"].pop(int(i))
        self._mk_save(MA, CM, label, got, "took off %s" % (it["file"] or "a text card"))
        MA.drop_sound(CM, label, it["sound_file"])
        return True

    @rpc
    def mk_set_every(self, seconds):
        MA, CM, label, got = self._mk_items()
        try:
            s = int(float(seconds))
        except (TypeError, ValueError):
            return self._mk_publish()
        return self._mk_save(MA, CM, label, got, every=s)

    @rpc
    def mk_champions(self, on):
        MA, CM, label, got = self._mk_items()
        return self._mk_save(MA, CM, label, got, champions=bool(on))

    @rpc
    def mk_open_folder(self):
        _MA, CM, label, _got = self._mk_items()
        from ...core import desktop
        desktop.open_path(CM.title_dir(label))
        return True

    def on_manufacturer(self, mfr):
        if self.shown():
            if not self._mk_publish():
                self._read()

    def rail_needs(self):
        # PAD-2136: a JJP, Spooky or PB title's items are its mode folder's, like the Modes tab's: no project
        from ...plugins.jjp import maker_attract as MA
        return "none" if MA.maker(getattr(self.window, "current_mfr", None)) is not None else None

    # -- the project ---------------------------------------------------------------------------------------------
    def _folder(self):
        var = getattr(self.window, "write_assets_var", None)
        return ((var.get() if var is not None else "") or "").strip()

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._project = self._rec = None

    def on_project(self, folder):
        if self.shown() and not self._mk_publish():      # PAD-1546: else on_show reads it
            self._read()

    def on_show(self):
        if self._mk_publish():                         # PAD-2136
            return
        if self._folder() != self._project or self._rec is None:
            self._read()
        self._audio_ready()

    def on_running(self, running, mode):
        self.set(running=bool(running))

    def _audio_ready(self):
        """The attract flipper sounds are the Audio tab's (saved with the project's other sounds): its scan of this
        project is what reads them, so start one when it has not read this project."""
        audio = self.window.service("audio")
        folder = self._folder()
        if audio is None or not folder:
            return
        if getattr(audio, "_scan_dir", "") != folder and not getattr(audio, "_scanning", False):
            try:
                audio.scan()
            except Exception:                           # noqa: BLE001 - the section just stays empty
                pass

    def _read(self):
        """The project's record now, and the game's screens off its card (a worker: it may open the card)."""
        from ...plugins.stern import attract_items as AI
        folder = self._folder()
        self._project = folder
        self._rec = AI.load(folder) if folder else AI.Record()
        self._read_id += 1
        rid = self._read_id
        if not folder:
            self._pages, self._prof = [], None
            self.set(project="", available=False, reading=False,
                     why="Set the project folder on the Extract tab first: the items are the project's.")
            self._paint()
            return
        self.set(project=folder, reading=True)

        def work():
            from ...plugins.stern import clip_variants as CV
            why, pages, prof = "", [], None
            try:
                prof = CV.project_title(folder, probe=True)
                why = AI.title_refusal(prof) if prof is not None else AI.no_title(folder)
                if not why:
                    pages = AI.project_pages(folder, prof)
                    why = AI.project_refusal(folder, prof) if pages else ""
                    if not pages:
                        why = ("The card this project was extracted from is not on this PC, and the project has no "
                               "built card, so the app cannot read which screens the game shows. Point the project "
                               "at its card on the Extract tab.")
            except Exception as e:                      # noqa: BLE001 - said on the page
                why = "The game's attract screens could not be read: %s" % e
            self.ctx.loop.post(lambda: self._read_done(rid, prof, pages, why))
        threading.Thread(target=work, daemon=True, name="attract-read").start()

    def _read_done(self, rid, prof, pages, why):
        if rid != self._read_id:
            return
        self._prof, self._pages = prof, pages
        self.set(reading=False, available=not why, why=why)
        self._paint()

    # -- the sequence ----------------------------------------------------------------------------------------------
    def _sequence(self):
        """The game's screens and the items in play order: ``[("game", page index) | ("item", item index)]``."""
        rec = self._rec
        out = []
        for k, p in enumerate(self._pages):
            out += [("item", i) for i, it in enumerate(rec.items) if it.entry == p.entry and it.where == "before"]
            out.append(("game", k))
            out += [("item", i) for i, it in enumerate(rec.items) if it.entry == p.entry and it.where == "after"]
        n = len(self._pages)
        out += [("item", i) for i, it in enumerate(rec.items) if it.entry >= n]       # past the game's: kept, said
        return out

    def _paint(self):
        from ...plugins.stern import attract_items as AI
        rec = self._rec or AI.Record()
        hidden = set(rec.hidden)
        seq, run = [], None
        for kind, k in self._sequence():
            if kind == "game":
                p = self._pages[k]
                off = p.entry in hidden
                if run is not None and run["name"] == p.name and run["sometimes"] == p.sometimes \
                        and run["hidden"] == off:
                    run["last"] = p.entry
                    run["n"] += 1
                    continue
                run = {"t": "game", "name": p.name, "first": p.entry, "last": p.entry, "n": 1,
                       "sometimes": p.sometimes, "seconds": round(p.seconds, 1), "hidden": off,
                       "kept": AI.kept_on_replace(p)}
                seq.append(run)
            else:
                run = None
                it = rec.items[k]
                seq.append({"t": "item", "i": k, "kind": it.kind, "label": it.label(), "text": it.text,
                            "file": os.path.basename(it.file) if it.file else "", "seconds": it.seconds,
                            "missing": bool(it.file) and not os.path.isfile(it.file),
                            "past": it.entry >= len(self._pages), "styled": bool(it.look), **_sound_of(it)})
        # the modes' challenge champions (PAD-660): a part of the mode maker, so only with its preview on
        from ...core import preview
        shown = bool(preview.enabled("modes"))
        n_off = sum(1 for p in self._pages if p.entry in hidden)
        code_set = [{"i": k, "kind": it.kind, "label": it.label(), "text": it.text,
                     "file": os.path.basename(it.file) if it.file else "", "seconds": it.seconds,
                     "missing": bool(it.file) and not os.path.isfile(it.file), "styled": bool(it.look),
                     **_sound_of(it)}
                    for k, it in enumerate(rec.code_items)]
        code_only = rec.round_empty() and rec.code_live()
        self.set(hidden=n_off, replaced=bool(self._pages) and n_off == sum(
                     1 for p in self._pages if not AI.kept_on_replace(p)) and n_off > 0,
                 pages=len(self._pages), seq=seq, champions=bool(rec.champions), count=len(rec.items),
                 max=AI.MAX_ITEMS, insider=AI.CODE_INSIDER_WORDS if code_only else AI.INSIDER_WORDS,
                 insider_kind="info" if code_only else "warn",
                 code=rec.code, code_words=AI.code_words(rec.code), code_set=code_set, code_loop=bool(rec.code_loop),
                 code_min=AI.CODE_MIN, code_max=AI.CODE_MAX, code_items_max=AI.CODE_ITEMS,
                 code_seconds_max=AI.CODE_SECONDS,
                 code_why=("" if not rec.code_items or len(rec.code) >= AI.CODE_MIN else
                           "Press at least %d flipper buttons for the code: the set is left out until then."
                           % AI.CODE_MIN),
                 champions_shown=shown,
                 champions_tip=("The champion of each mode's challenge game, shown in attract after the game's own "
                                "champions. Off: only the game's own.") if shown else "")

    def _save(self, what):
        from ...plugins.stern import attract_items as AI
        if not self._project:
            return False
        AI.save(self._project, self._rec)
        if what:
            self.log("Attract: %s." % what, "info")
        self._paint()
        return True

    # -- PAD-2350: the preview that plays through ------------------------------------------------------------------
    def _preview(self):
        """The drawn attract mode of the project as last read, or None."""
        folder, prof, pages = self._project, self._prof, self._pages
        if not folder or prof is None or not pages:
            return None
        from ...core import pad_temp
        from ...plugins.stern import attract_preview as PV
        with self._play_lock:
            if self._play is None or self._play[0] != folder or self._play[1] is not pages:
                old = self._play
                self._play = (folder, pages, PV.Preview(folder, prof, pages,
                                                        pad_temp.mkdtemp(prefix="pad-attract-play-")))
                if old is not None:
                    shutil.rmtree(old[2].folder if old[1] is not None else old[2].out, ignore_errors=True)
            return self._play[2]

    def _mk_preview(self):
        """PAD-2371: the same for a JJP, Spooky or Pinball Brothers card: its owner's items, or None."""
        from ...core import pad_temp
        from ...plugins.jjp import maker_attract as MA, maker_attract_play as MP
        try:
            CM, label = self._mk()
            if CM is None or not label or MA.why_not(CM, label):
                return None
            folder, got = CM.title_dir(label), MA.read(CM, label)
        except Exception:                               # noqa: BLE001 - the page says what is wrong with the folder
            return None
        with self._play_lock:
            if self._play is None or self._play[0] != folder:
                old = self._play
                self._play = (folder, None, MP.Preview(folder, pad_temp.mkdtemp(prefix="pad-attract-play-")))
                if old is not None:
                    shutil.rmtree(old[2].folder if old[1] is not None else old[2].out, ignore_errors=True)
            self._play[2].take(got)
            return self._play[2]

    @rpc(loop=False)
    def play_plan(self):
        """What Play shows, round by round (core/attract_play.rounds), or None when there is nothing to play."""
        from ...plugins.stern import attract_items as AI
        if self.get("mk") is not None:
            pv = self._mk_preview()
            return {"rounds": pv.rounds(), "guess": False} if pv is not None else None
        pv = self._preview()
        if pv is None:
            return None
        return {"rounds": pv.rounds(AI.load(pv.project)), "guess": pv.guess}

    @rpc(loop=False)
    def play_picture(self, key):
        """The picture of a step as a file ("" when the app cannot draw it): a game's screen, or an item's card."""
        from ...plugins.stern import attract_items as AI
        if self.get("mk") is not None:
            pv = self._mk_preview()
            return pv.picture(str(key)) if pv is not None and str(key)[1:].isdigit() else ""
        pv, key = self._preview(), str(key)
        if pv is None or not key[1:].isdigit():
            return ""
        if key[0] == "g":
            return pv.slide(key)
        items = AI.load(pv.project).items
        return pv.card(items[int(key[1:])]) if int(key[1:]) < len(items) else ""

    @rpc(loop=False)
    def play_clip(self, name):
        """The game's clip *name* as a file the page can play, or ""."""
        pv = self._mk_preview() if self.get("mk") is not None else self._preview()
        return pv.clip(str(name)) if pv is not None else ""

    # -- the buttons -----------------------------------------------------------------------------------------------
    @rpc
    def refresh(self):
        if self._mk_publish():
            return True
        self._read()
        return True

    @rpc
    def add(self, kind, first, last, where):
        """Add items: ``photo`` (several files: a slideshow), ``clip`` or ``text``, after the game screen run
        ``first..last`` (``where`` after: after its last screen; before: before its first)."""
        from ...plugins.stern import attract_items as AI
        if not self.get("available") or self.get("running"):
            return False
        rec = self._rec
        room = AI.MAX_ITEMS - len(rec.items)
        if room <= 0:
            compat.messagebox.showinfo("Attract", "A card can carry at most %d attract items." % AI.MAX_ITEMS)
            return False
        entry = int(last) if where == "after" else int(first)
        where = "after" if where == "after" else "before"
        at = self._insert_at(entry, where)
        if kind == "text":
            rec.items.insert(at, AI.Item("text", entry, where, text=NEW_TEXT, seconds=AI.DEFAULT_SECONDS["text"]))
            return self._save("a text card %s the game's screen %d" % (where, entry + 1))
        start = self.window.last_browse_dir("attract")
        start = start if start and os.path.isdir(start) else ""
        fd = compat.filedialog
        if kind == "photo":
            got = fd.askopenfilenames(title="Choose photos for the attract mode (several: a slideshow)",
                                      initialdir=start, filetypes=PHOTO_TYPES)
            files = list(got) if isinstance(got, (list, tuple)) else ([got] if got else [])
        elif kind == "clip":
            got = fd.askopenfilename(title="Choose a clip for the attract mode", initialdir=start,
                                     filetypes=CLIP_TYPES)
            files = [got[0] if isinstance(got, (list, tuple)) else got] if got else []
        else:
            return False
        files = [os.path.normpath(f) for f in files if f][:room]
        if not files:
            return False
        self.window.remember_browse_dir("attract", os.path.dirname(files[0]))
        for n, f in enumerate(files):
            rec.items.insert(at + n, AI.Item(kind, entry, where, file=f, seconds=AI.DEFAULT_SECONDS[kind]))
        return self._save("%s %s the game's screen %d" % (
            "%d photo(s)" % len(files) if kind == "photo" else "the clip %s" % os.path.basename(files[0]),
            where, entry + 1))

    def _insert_at(self, entry, where):
        """Where in the record an item put ``where`` the game's screen ``entry`` goes: after the others there."""
        at = len(self._rec.items)
        for i, it in enumerate(self._rec.items):
            if it.entry == entry and it.where == where:
                at = i + 1
        return at

    @rpc
    def move(self, i, delta):
        """Move item ``i`` one step up (-1) or down (+1) in the sequence: past another item, or past a game screen
        (a run of them in one step), when it then plays on the other side of it."""
        return self._step(i, delta) and self._save("")

    def _step(self, i, delta):
        """``move`` without saving."""
        rec = self._rec
        i, delta = int(i), (1 if int(delta) > 0 else -1)
        if self.get("running") or not 0 <= i < len(rec.items):
            return False
        seq = self._sequence()
        pos = seq.index(("item", i))
        j = pos + delta
        if not 0 <= j < len(seq):
            return False
        it = rec.items[i]
        kind, k = seq[j]
        if kind == "item":                              # past its neighbour: its place, then just before / after it
            other = rec.items[k]
            rec.items.pop(i)
            kk = next(n for n, o in enumerate(rec.items) if o is other)
            it.entry, it.where = other.entry, other.where
            rec.items.insert(kk if delta < 0 else kk + 1, it)
            return True
        # past a game screen (and the rest of its run of the same name)
        name = self._pages[k].name
        while 0 <= j + delta < len(seq) and seq[j + delta][0] == "game" and self._pages[seq[j + delta][1]].name == name:
            j += delta
            k = seq[j][1]
        p = self._pages[k]
        it.entry, it.where = p.entry, ("after" if delta > 0 else "before")
        # in the record: after the items now before it at that place, before those after it
        rec.items.pop(i)
        same = [n for n, o in enumerate(rec.items) if o.entry == it.entry and o.where == it.where]
        rec.items.insert((same[-1] + 1) if (same and delta < 0) else (same[0] if same else len(rec.items)), it)
        return True

    @rpc
    def move_by(self, i, steps):
        """A drag: item ``i`` moved ``steps`` rows of the painted sequence (one at a time, as the arrows do)."""
        i, steps = int(i), int(steps)
        item = self._rec.items[i] if 0 <= i < len(self._rec.items) else None
        moved = False
        for _ in range(min(abs(steps), 400)):
            at = next((n for n, o in enumerate(self._rec.items) if o is item), -1)        # itself, not one just like it
            if at < 0 or not self._step(at, 1 if steps > 0 else -1):
                break
            moved = True
        return moved and self._save("")

    @rpc
    def remove(self, i):
        rec = self._rec
        i = int(i)
        if self.get("running") or not 0 <= i < len(rec.items):
            return False
        it = rec.items.pop(i)
        return self._save("%s taken off" % it.label())

    @rpc
    def set_seconds(self, i, seconds):
        from ...plugins.stern import attract_items as AI
        rec = self._rec
        i = int(i)
        if not 0 <= i < len(rec.items):
            return False
        it = rec.items[i]
        s = AI.clean_seconds(seconds, it.kind)
        if s == it.seconds:
            return False
        it.seconds = s
        return self._save("")

    @rpc
    def set_text(self, i, text):
        from ...plugins.stern import attract_items as AI
        rec = self._rec
        i = int(i)
        if not 0 <= i < len(rec.items) or rec.items[i].kind != "text":
            return False
        t = AI.clean_text(text)
        if not t or t == rec.items[i].text:
            return False
        rec.items[i].text = t
        return self._save("")

    # -- PAD-1407: the game's own screens taken off ------------------------------------------------------------------
    @rpc
    def set_hidden(self, first, last, off):
        """Take the game's screens ``first..last`` off the attract mode (``off``), or put them back."""
        from ...plugins.stern import attract_items as AI
        if self._rec is None or not self.get("available") or self.get("running"):
            return False
        span = {p.entry for p in self._pages if int(first) <= p.entry <= int(last)}
        hidden = set(self._rec.hidden)
        hidden = (hidden | span) if off else (hidden - span)
        if off and len(hidden) >= len(self._pages) and not self._rec.items:
            compat.messagebox.showinfo("Attract", "Add a title card or a clip of your own first: with every one of "
                                       "the game's screens taken off and nothing of yours, the attract mode would "
                                       "show nothing.")
            return False
        self._rec.hidden = sorted(e for e in hidden if e < AI.MAX_HIDE)
        what = AI.hidden_words(sorted(span)).replace("screen", "the game's screen", 1)
        return self._save("%s %s" % (what, "taken off the attract mode" if off else "shown again"))

    @rpc
    def replace_all(self, on):
        """Replace the game's attract (a whole new game's own): every screen of the game's taken off but its high
        score and champion screens, a title card of the owner's first when the project has no item yet; off: every
        screen of the game's shown again."""
        from ...plugins.stern import attract_items as AI
        if self._rec is None or not self.get("available") or self.get("running"):
            return False
        rec = self._rec
        if not on:
            rec.hidden = []
            return self._save("every one of the game's own attract screens is shown again")
        rec.hidden = sorted(p.entry for p in self._pages if not AI.kept_on_replace(p) and p.entry < AI.MAX_HIDE)
        added = ""
        if not rec.items and self._pages:
            first = self._pages[0].entry
            rec.items.insert(0, AI.Item("text", first, "before", text=TITLE_TEXT, seconds=6))
            added = "; a title card of yours comes first (type your game's name on it)"
        kept = len(self._pages) - len(rec.hidden)
        if not kept:
            compat.messagebox.showinfo("Attract", "The app could not tell which of this game's attract screens show "
                                       "its high scores, so every one of them is taken off. Use Show on the screens "
                                       "you want back (Run in emulator shows what each one is).")
            return self._save("the game's own attract replaced: all %d of its screens taken off (none known to show "
                              "its high scores)%s" % (len(rec.hidden), added))
        return self._save("the game's own attract replaced: %d of its screens taken off, its %d high score and "
                          "champion screen(s) kept%s" % (len(rec.hidden), kept, added))

    # -- PAD-1746: the flipper code and its set ----------------------------------------------------------------------
    def _code_ok(self):
        return self._rec is not None and bool(self._project) and not self.get("running")

    @rpc
    def code_keys(self, keys):
        """The flipper code: ``"LLRR"`` (anything but L and R is left out; "" clears it)."""
        from ...plugins.stern import attract_items as AI
        if not self._code_ok():
            return False
        keys = AI.clean_code(keys)
        if keys == self._rec.code:
            return False
        self._rec.code = keys
        return self._save("the flipper code is %s" % (AI.code_words(keys) if keys else "cleared"))

    @rpc
    def code_press(self, side):
        """One more press on the end of the code: ``L`` or ``R``; ``back`` takes the last one off."""
        from ...plugins.stern import attract_items as AI
        if not self._code_ok():
            return False
        code = self._rec.code
        if side == "back":
            return self.code_keys(code[:-1])
        if len(code) >= AI.CODE_MAX:
            return False
        return self.code_keys(code + ("L" if str(side).upper().startswith("L") else "R"))

    @rpc
    def code_add(self, kind):
        """Add to the code's set: ``clip`` (several files), ``photo`` (several) or ``text``."""
        from ...plugins.stern import attract_items as AI
        if not self._code_ok():
            return False
        rec = self._rec
        room = AI.CODE_ITEMS - len(rec.code_items)
        if room <= 0:
            compat.messagebox.showinfo("Attract", "A flipper code's set holds at most %d items." % AI.CODE_ITEMS)
            return False
        if not rec.code:
            rec.code = AI.CODE_DEFAULT
        if kind == "text":
            rec.code_items.append(AI.Item("text", AI.CODE_ENTRY, "after", text=NEW_TEXT,
                                          seconds=AI.DEFAULT_SECONDS["text"]))
            return self._save("a text card in the flipper code's set")
        start = self.window.last_browse_dir("attract")
        start = start if start and os.path.isdir(start) else ""
        fd = compat.filedialog
        if kind not in ("photo", "clip"):
            return False
        got = fd.askopenfilenames(title="Choose %s for the flipper code's set" % (
            "photos" if kind == "photo" else "clips"), initialdir=start,
            filetypes=PHOTO_TYPES if kind == "photo" else CLIP_TYPES)
        files = list(got) if isinstance(got, (list, tuple)) else ([got] if got else [])
        files = [os.path.normpath(f) for f in files if f][:room]
        if not files:
            return False
        self.window.remember_browse_dir("attract", os.path.dirname(files[0]))
        for f in files:
            # PAD-1747: a clip in the set plays with its own sound (the owner's music videos), as he can turn off
            rec.code_items.append(AI.Item(kind, AI.CODE_ENTRY, "after", file=f, seconds=AI.DEFAULT_SECONDS[kind],
                                          sound=AI.SOUND_OWN if kind == "clip" else ""))
        return self._save("%d %s in the flipper code's set" % (len(files), "photo(s)" if kind == "photo" else
                                                                "clip(s)"))

    @rpc
    def code_move(self, i, delta):
        items = self._rec.code_items if self._rec else []
        i = int(i)
        j = i + (1 if int(delta) > 0 else -1)
        if not self._code_ok() or not 0 <= i < len(items) or not 0 <= j < len(items):
            return False
        items[i], items[j] = items[j], items[i]
        return self._save("")

    @rpc
    def code_move_by(self, i, steps):
        """A drag: item ``i`` of the set moved ``steps`` places."""
        return bool(self._code_ok() and self._rec and self._shift(self._rec.code_items, i, steps) and self._save(""))

    @rpc
    def code_remove(self, i):
        items = self._rec.code_items if self._rec else []
        i = int(i)
        if not self._code_ok() or not 0 <= i < len(items):
            return False
        it = items.pop(i)
        return self._save("%s taken off the flipper code's set" % it.label())

    @rpc
    def code_seconds(self, i, seconds):
        from ...plugins.stern import attract_items as AI
        items = self._rec.code_items if self._rec else []
        i = int(i)
        if not 0 <= i < len(items):
            return False
        s = AI.clean_seconds(seconds, items[i].kind, AI.CODE_SECONDS)
        if s == items[i].seconds:
            return False
        items[i].seconds = s
        return self._save("")

    # -- PAD-1747: an item's sound --------------------------------------------------------------------------------
    @rpc
    def set_sound(self, i, choice):
        """The sound of the round's item *i*: ``off`` (silent), ``own`` (a clip's own) or ``file`` (choose one)."""
        rec = self._rec
        i = int(i)
        if self.get("running") or not rec or not 0 <= i < len(rec.items):
            return False
        return self._pick_sound(rec.items[i], choice)

    @rpc
    def code_sound(self, i, choice):
        """The sound of the flipper code set's item *i*, as :meth:`set_sound`."""
        items = self._rec.code_items if self._rec else []
        i = int(i)
        if not self._code_ok() or not 0 <= i < len(items):
            return False
        return self._pick_sound(items[i], choice)

    def _ask_sound(self, what):
        """The sound (or video) picked to play with *what*, or ""."""
        start = self.window.last_browse_dir("attract")
        got = compat.filedialog.askopenfilename(title="Choose a sound to play with %s" % what,
                                                initialdir=start if start and os.path.isdir(start) else "",
                                                filetypes=SOUND_TYPES)
        got = got[0] if isinstance(got, (list, tuple)) and got else got
        if not got:
            return ""
        got = os.path.normpath(got)
        self.window.remember_browse_dir("attract", os.path.dirname(got))
        return got

    def _pick_sound(self, it, choice):
        from ...plugins.stern import attract_items as AI
        if choice == "off":
            new = ""
        elif choice == "own":
            new = AI.SOUND_OWN if it.kind == "clip" else ""
        elif choice == "file":
            got = self._ask_sound(it.label())
            if not got:
                return False
            new = AI.clean_sound(got, it.kind)
            if not new:
                compat.messagebox.showinfo("Attract", "%s is not a sound file the machine can play."
                                           % os.path.basename(got))
                return False
        else:
            return False
        if new == it.sound:
            return False
        it.sound = new
        return self._save("%s plays %s" % (it.label(), it.sound_label()))

    @rpc
    def code_text(self, i, text):
        from ...plugins.stern import attract_items as AI
        items = self._rec.code_items if self._rec else []
        i = int(i)
        if not 0 <= i < len(items) or items[i].kind != "text":
            return False
        t = AI.clean_text(text)
        if not t or t == items[i].text:
            return False
        items[i].text = t
        return self._save("")

    @rpc
    def code_set_loop(self, on):
        if not self._code_ok():
            return False
        self._rec.code_loop = bool(on)
        return self._save("the flipper code's set %s" % (
            "plays round until Action is pressed" if on else "ends after its last item"))

    @rpc
    def set_champions(self, on):
        if self._rec is None or self.get("running"):
            return False
        self._rec.champions = bool(on)
        return self._save("the modes' challenge champions are %s in attract mode"
                          % ("shown" if on else "not shown"))

    @rpc
    def try_it(self):
        """Run in emulator: the Emulate tab, started with the project's changes (the attract items among them)."""
        from ..modes_tryit import run_spike3_project
        handed = run_spike3_project(self.window, self._folder())          # PAD-1379: a Spike 3 card's
        if handed is not None:
            return handed
        emu = self.window.service("emulate")
        if emu is None:
            return False
        var = getattr(emu, "emulate_overrides_var", None)
        if var is not None and not var.get():
            var.set(True)
        self.window.select_tab("emulate")
        try:
            return bool(emu.toggle()) if not (getattr(emu, "_last_up", False) or emu._launched()) else True
        except Exception:                               # noqa: BLE001 - the Emulate tab says why
            return False


    # -- PAD-1843: an item's look (font, colours, background, pictures turned, cropped, several on one slide) ------
    def _look_item(self):
        if not self._look or self._rec is None:
            return None
        where, i = self._look
        items = self._rec.code_items if where == "set" else self._rec.items
        return items[i] if 0 <= i < len(items) and items[i].kind in ("text", "photo") else None

    def _screen_size(self):
        """The game's screen, as the build makes the items (its biggest clip), else 16:9."""
        if self._screen is None:
            from ...plugins.stern import attract_items as AI
            w, h = 1920, 1080
            try:
                rel, info = AI.reference_slot(self._project, self._prof) if self._prof else (None, None)
                if rel is not None and info.width and info.height:
                    w, h = int(info.width), int(info.height)
            except Exception:                           # noqa: BLE001 - 16:9, as most of the games are
                pass
            self._screen = (w, h)
        return self._screen

    def _look_paint(self):
        from ...plugins.stern import attract_items as AI
        it = self._look_item()
        if it is None:
            self._look = None
            self.set(look=None)
            return
        lk = dict(AI.DEFAULT_LOOK, **it.look)
        w, h = self._screen_size()
        pw, ph = PREVIEW_W, max(1, int(round(PREVIEW_W * h / w)))
        from ...core import pad_temp
        self._seq += 1
        if not getattr(self, "_tmp", None) or not os.path.isdir(self._tmp):
            self._tmp = pad_temp.mkdtemp(prefix="pad-attract-look-")
        for old in os.listdir(self._tmp):               # the last preview only
            try:
                os.remove(os.path.join(self._tmp, old))
            except OSError:
                pass
        out = os.path.join(self._tmp, "look%d.png" % self._seq)
        try:
            _png, missing = AI.render_card(it, out, pw, ph, quick=True)
        except Exception as e:                          # noqa: BLE001 - said in the editor
            out, missing = "", ["(%s)" % e]
        font = lk.get("font") or ""
        pics = [{"name": os.path.basename(p["file"]), "turn": int(p.get("turn") or 0),
                 "crop": list(p.get("crop") or [0, 0, 0, 0]), "fill": bool(p.get("fill")),
                 "missing": not os.path.isfile(p["file"])} for p in it.pictures()]
        self.set(look={"where": self._look[0], "i": self._look[1], "kind": it.kind, "label": it.label(),
                       "text": it.text, "color": lk["color"], "bg": lk["bg"], "size": lk["size"],
                       "place": lk["place"], "font": AI.font_name(font) if font else "",
                       "font_missing": bool(font) and not os.path.isfile(font),
                       "bg_file": os.path.basename(lk.get("bg_file") or ""),
                       "bg_missing": bool(lk.get("bg_file")) and not os.path.isfile(lk["bg_file"]),
                       "pics": pics, "max_pics": AI.LOOK_PICS, "crop_max": AI.CROP_MAX,
                       "preview": out, "pw": pw, "ph": ph, "screen": "%d x %d" % (w, h),
                       "missing": [os.path.basename(m) for m in missing if m]})

    def _look_save(self, it, look, what=""):
        from ...plugins.stern import attract_items as AI
        it.look = AI.clean_look(look, it.kind, it.file)
        if it.kind == "photo":
            pics = it.look.get("pics") or []
            if pics:
                it.file = pics[0]["file"]
        self._save(what)
        self._look_paint()
        return True

    @rpc
    def look_open(self, where, i):
        """Open the look editor on a photo or text card (``where``: "round" or "set")."""
        if self._rec is None:
            return False
        self._look = ("set" if where == "set" else "round", int(i))
        self._look_paint()
        return self._look is not None

    @rpc
    def look_close(self):
        self._look = None
        self.set(look=None)
        return True

    @rpc
    def look_set(self, key, value):
        """A plain setting of the look: ``color``, ``bg``, ``size``, ``place`` or (a text card's) ``text``."""
        from ...plugins.stern import attract_items as AI
        it = self._look_item()
        if it is None or self.get("running"):
            return False
        if key == "text":
            if it.kind != "text":
                return False
            t = AI.clean_text(value)
            if not t or t == it.text:
                return False
            it.text = t
            self._save("")
            self._look_paint()
            return True
        if key not in ("color", "bg", "size", "place"):
            return False
        look = dict(it.look)
        look[key] = value
        return self._look_save(it, look)

    @rpc
    def look_file(self, what, action):
        """The text card's font (``font``) or the slide's background picture (``bg_file``): ``pick`` or ``clear``."""
        from ...plugins.stern import attract_items as AI
        it = self._look_item()
        if it is None or self.get("running") or what not in ("font", "bg_file"):
            return False
        look = dict(it.look)
        if action == "clear":
            if not look.pop(what, None):
                return False
            return self._look_save(it, look, "%s: %s" % (
                it.label(), "the app's own font" if what == "font" else "no background picture"))
        if what == "font":
            start = _font_dir()
            got = compat.filedialog.askopenfilename(title="Choose a font for the text card", initialdir=start,
                                                    filetypes=FONT_TYPES)
        else:
            start = self.window.last_browse_dir("attract")
            got = compat.filedialog.askopenfilename(title="Choose a background picture", filetypes=PHOTO_TYPES,
                                                    initialdir=start if start and os.path.isdir(start) else "")
        got = got[0] if isinstance(got, (list, tuple)) and got else got
        if not got:
            return False
        got = os.path.normpath(got)
        if what == "font":
            if os.path.splitext(got)[1].lower() not in AI.FONT_EXTS:
                compat.messagebox.showinfo("Attract", "%s is not a font file (TTF or OTF)." % os.path.basename(got))
                return False
        else:
            self.window.remember_browse_dir("attract", os.path.dirname(got))
        look[what] = got
        return self._look_save(it, look, "%s: %s %s" % (
            it.label(), "font" if what == "font" else "background picture", os.path.basename(got)))

    @rpc
    def look_pic(self, n, action, value=None):
        """A picture of the slide: ``add`` (several files), ``remove``, ``up``, ``down``, ``turn`` (value +90 or
        -90), ``crop`` (value [left, top, right, bottom] percent) or ``fill`` (value true / false)."""
        from ...plugins.stern import attract_items as AI
        it = self._look_item()
        if it is None or self.get("running"):
            return False
        pics = [dict(p) for p in it.pictures()]
        look = dict(it.look)
        n = int(n or 0)
        if action == "add":
            room = AI.LOOK_PICS - len(pics)
            if room <= 0:
                return False
            start = self.window.last_browse_dir("attract")
            got = compat.filedialog.askopenfilenames(title="Choose pictures for this slide", filetypes=PHOTO_TYPES,
                                                     initialdir=start if start and os.path.isdir(start) else "")
            files = list(got) if isinstance(got, (list, tuple)) else ([got] if got else [])
            files = [os.path.normpath(f) for f in files if f][:room]
            if not files:
                return False
            self.window.remember_browse_dir("attract", os.path.dirname(files[0]))
            pics += [{"file": f} for f in files]
        elif not 0 <= n < len(pics):
            return False
        elif action == "remove":
            if it.kind == "photo" and len(pics) == 1:
                return False                            # a photo slide keeps a picture: take the item off instead
            pics.pop(n)
        elif action in ("up", "down"):
            m = n - 1 if action == "up" else n + 1
            if not 0 <= m < len(pics):
                return False
            pics[n], pics[m] = pics[m], pics[n]
        elif action == "turn":
            pics[n]["turn"] = (int(pics[n].get("turn") or 0) + (90 if int(value or 90) > 0 else 270)) % 360
        elif action == "crop":
            pics[n]["crop"] = list(value or [0, 0, 0, 0])
        elif action == "fill":
            pics[n]["fill"] = bool(value)
        else:
            return False
        look["pics"] = pics
        if it.kind == "photo":
            it.file = pics[0]["file"]
        return self._look_save(it, look)

    @rpc
    def look_reset(self):
        """The item drawn as it always was: white words on black, a photo alone and whole."""
        it = self._look_item()
        if it is None or self.get("running") or not it.look:
            return False
        return self._look_save(it, {}, "%s: back to the plain look" % it.label())


TAB = AttractTab
