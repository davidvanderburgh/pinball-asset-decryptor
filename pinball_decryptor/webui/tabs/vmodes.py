"""Video modes tab (PAD-1658): a video mode's pictures, brought in and packed for the machine.

The first page of the video mode maker (docs/plans/video_mode_maker.md): the project's video modes
(``<project>/modes/<slug>/video_mode.json``), and for the one picked its **pictures**: art brought in from a
picture, a numbered run of PNGs, a GIF, a sprite sheet (sliced by a grid or at its empty gutters) or a stretch of
video (cut out with a colour key or the video's own alpha), each a named sprite with frames, a frame rate, loop or
once, an anchor point and a hit box; its phases' **backgrounds** (still, tiled and scrolling layers, each with its
own speed); a frame opened in the pixel editor for touch-up; and **Pack for the machine**, which trims, packs and
premultiplies the pictures into atlases and reports what the mode costs against the machine's budgets before
anything is written. The editor proper (stage, layers, inspector) is PAD-1661's.

**Play** (PAD-1659) opens the player (static/js/tabs/vmodes_play.js): the machine's own engine, built for the browser
(core/video_mode/engine/vm_engine.wasm), plays the mode at 60 steps a second and WebGL draws its draw list. This
side compiles the document (:meth:`play_open`) and keeps the input recordings (``<mode>/replays/``).

The rules live in :mod:`...core.video_mode.art` and :mod:`...core.video_mode.pack`; this is the page.
"""

import base64
import copy
import json
import logging
import os
import re
import shutil
import threading
import time

from .. import compat
from .base import TabService, rpc
from ..vmode_words_ui import VmodeWordsMixin
from ..vmodes_machine import VmMachineMixin
from ...core.video_mode import sound as SND
from ...core.hidden_data import bring_in as _bring_in
from ...core import mode_notes as MN
from ...core import name_order as NO   # PAD-2265

log = logging.getLogger(__name__)

INTRO = ("Small games played on the screen with the flipper buttons and Action while the ball is held. Bring in "
         "their pictures here and see what they cost on the machine.")
#: PAD-1667: the sound files a video mode takes (Web Audio plays them in the app; the build makes the machine's WAVs)
SOUND_TYPES = [("Sounds", "*.wav *.ogg *.mp3 *.flac *.m4a *.aac *.opus"), ("All files", "*.*")]
CLIP_TYPES = [("Videos", "*.mp4 *.mov *.m4v *.webm *.mkv *.avi"), ("All files", "*.*")]
#: a sound longer than this comes in as music, a shorter one as an effect
MUSIC_FROM_S = 8.0
ART_TYPES = [("Pictures, GIFs and videos", "*.png *.jpg *.jpeg *.bmp *.gif *.apng *.webp *.tif *.tiff *.mp4 *.mov "
              "*.m4v *.mkv *.avi *.webm *.wmv *.mpg *.mpeg"), ("All files", "*.*")]
REPLAYS = "replays"       # a mode's input recordings (PAD-1659)
TOUCH_MAX = 512          # the pixel editor's canvas: a frame up to this a side


def _mods():
    from ...core.video_mode import art as A, budgets as B, document as D, pack as P
    return A, B, D, P


def _deliver():
    from ...core.video_mode import deliver
    return deliver


class VideoModesTab(VmodeWordsMixin, VmMachineMixin, TabService):
    ns = "vmodes"
    key = "Video Modes"
    label = "Video modes"
    group = "Make"
    icon = "play"

    def __init__(self, window):
        super().__init__(window)
        self._project = ""
        self._slug = ""
        self._place = None            # PAD-1674/1675: a JJP or Spooky title's mode folder ({"kind": "jjp"|"spooky", "label", ...}), else the Stern project
        self._doc = None
        self._draft = None            # (path, kind, opts, Sprite)
        self._draft_id = 0
        self._pack_id = 0
        self._tmp = None
        self._peaks = {}                  # (path, mtime) -> {"seconds", "peaks"}
        self._beat_busy = set()
        self.set(project="", available=False, why="", intro=INTRO, modes=[], slug="", title="", problems=[],
                 pictures=[], phases=[], draft=None, machine="spike2", machines=[], place=None, report=None, packing=False,
                 written="", kinds=[], bg_kinds=[], running=False, stage_bg="#000000", play_mem=None, history=None,
                 sounds=[], cues=[], cue_on=[], sound_plan=None, music_phases=[], peaks={}, beat_busy=[],
                 words=None, go=None)
        self._play_id = 0
        self._hist = None             # the open mode's undo history (core/video_mode/history.py, PAD-1661)
        self._saved = None            # the document as last written, what the next step is measured from
        self._init_machine()          # PAD-1669: Try on the machine, the match check

    # -- the project -------------------------------------------------------------------------------------------
    def _place_mods(self, kind=None):
        """``(custom_modes, video_modes)`` of the place's maker: JJP's (PAD-1674) or Spooky's (PAD-1675)."""
        kind = kind or (self._place or {}).get("kind", "jjp")
        if kind == "bof":                     # PAD-2358: a Barrels of Fun title's, played by Spooky's Godot runtime
            from ...plugins.bof import custom_modes as CM
            from ...plugins.spooky import video_modes as VM
        elif kind == "spooky":
            from ...plugins.spooky import custom_modes as CM
            from ...plugins.spooky import video_modes as VM
        elif kind in ("ap", "dp"):            # PAD-2492: played by Spooky's P-ROC runtime
            from ...plugins import proc_modes as PM
            from ...plugins.spooky import video_modes as VM
            CM = PM.maker(kind)
        elif kind == "pb":                    # PAD-2037: a Pinball Brothers title's video modes
            from ...plugins.pb import custom_modes as CM
            from ...plugins.pb import video_modes as VM
        else:
            from ...plugins.jjp import custom_modes as CM
            from ...plugins.jjp import video_modes as VM
        return CM, VM

    def _folder(self):
        if self._place:                       # PAD-1674/1675: a JJP or Spooky title's mode folder
            CM, _VM = self._place_mods()
            return CM.title_dir(self._place["label"])
        var = getattr(self.window, "write_assets_var", None) or getattr(self.window, "extract_output_var", None)
        return ((var.get() if var is not None else "") or "").strip()

    # -- the place: the Stern project, or a JJP title (PAD-1674) ------------------------------------------------
    def use_jjp(self, label):
        """The editor on a JJP title's video modes (the JJP Modes tab's New video mode and its video rows): their
        documents in the title's mode folder, packed for the JJP machine, compiled with the title's button words."""
        self._use_place("jjp", label)

    def use_spooky(self, label):
        """PAD-1675: the editor on a Spooky title's video modes (the Spooky Modes page's New video mode and its video
        rows), packed for the Spooky machine, compiled with the cabinet's button words."""
        self._use_place("spooky", label)

    def use_pb(self, label):
        """PAD-2037: the editor on a Pinball Brothers title's video modes (the PB Modes page's New video mode and its
        video rows): each started by one of the title's custom modes, built into the same update."""
        self._use_place("pb", label)

    def use_bof(self, label):
        """PAD-2358: the editor on a Barrels of Fun title's video modes (the BoF Modes page's New video mode and its
        video rows): each started by one of the title's custom modes, packed as Spooky's runtime reads it."""
        self._use_place("bof", label)

    def use_maker(self, kind, label):
        """PAD-2492: the editor on an American Pinball ("ap") or Dutch Pinball ("dp") title's video modes, each started
        by one of the title's custom modes."""
        self._use_place(kind, label)

    @staticmethod
    def _place_machine(kind):
        """The machine a place's video modes are packed for: Spooky's runtime plays Barrels of Fun's."""
        return {"spooky": "spooky", "bof": "spooky", "pb": "pb", "ap": "ap", "dp": "dp"}.get(kind, "jjp")

    def _use_place(self, kind, label):
        _CM, VM = self._place_mods(kind)
        pl = VM.place(label)
        if self._place != pl:
            self._place = pl
            self._slug = ""
            self._doc = None
        self.set(place=pl, machine=self._place_machine(kind), report=None, written="")
        self._publish_machines()
        self._rail_again()

    def use_stern(self):
        """Back on the Stern project (the Stern Modes tab's video modes)."""
        if self._place is not None:
            self._place = None
            self._slug = ""
            self._doc = None
            self.set(place=None, machine=self._home_machine() or "spike2", report=None, written="")
            self._publish_machines()
            self._rail_again()

    def rail_needs(self):
        # PAD-2037: a game's own mode folder (JJP, Spooky, Pinball Brothers) needs no project open
        return "none" if self._place else None

    def _rail_again(self):
        win = getattr(self, "window", None)
        if win is not None and hasattr(win, "refresh_rail"):
            win.refresh_rail()

    def _words(self):
        if not self._place:
            return None
        _CM, VM = self._place_mods()
        return VM.button_words(self._place["label"]) or None

    def forget_project(self):
        """PAD-2343: the project goes back to an earlier state: nothing held here may be shown or written again."""
        self._doc = self._hist = self._saved = None

    def on_project(self, folder):
        if self.shown() and not self._place:
            self.refresh()

    def on_running(self, running, mode):
        self.set(running=bool(running))

    def on_manufacturer(self, mfr):
        """PAD-1761: a new manufacturer or era in the header is a new machine to pack for."""
        if self._place is None:
            self._publish_machines()
            home = self._home_machine()
            if home and self.get("machine") != home:
                self.set(machine=home, report=None, written="")
                if self._doc is not None:
                    self._paint_sounds()

    def on_show(self):
        self._follow_maker()
        if self._folder() != self._project or self._doc is None:
            self.refresh()

    def _follow_maker(self):
        """PAD-1674: on a JJP card the tab is that card's title's video modes; PAD-1675: on a Spooky update, its
        title's (where its runtime plays them); on any other, the Stern project's."""
        mfr = getattr(self.window, "current_mfr", None)
        if mfr is None and self._place is not None:
            return                    # no maker picked: the title a Modes page handed over stays (PAD-1675)
        if mfr is not None and getattr(mfr.capabilities, "pb_modes", False):
            self._follow_handed("pb")
            return
        if mfr is not None and getattr(mfr.capabilities, "bof_modes", False):
            self._follow_handed("bof")
            return
        for kind in ("ap", "dp"):             # PAD-2492
            if mfr is not None and getattr(mfr.capabilities, kind + "_modes", False):
                self._follow_handed(kind)
                return
        spooky = mfr is not None and getattr(mfr.capabilities, "spooky_modes", False)
        if mfr is None or not (getattr(mfr.capabilities, "jjp_modes", False) or spooky):
            self.use_stern()
            return
        CM, VM = self._place_mods("spooky" if spooky else "jjp")
        v = getattr(self.window, "extract_input_var", None)
        try:
            card = (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            card = ""
        label = CM.label_for_card(card) if card else ""
        if label and spooky and VM.can_play(label)[0]:
            self.use_spooky(label)
        elif label and not spooky and (CM.load_port(label) or {}).get("can_run_modes"):
            self.use_jjp(label)
        elif self._place is not None:
            self._place = None
            self._slug, self._doc = "", None
            self.set(place=None, report=None, written="")

    def _follow_handed(self, kind):
        """PAD-2037, PAD-2358, PAD-2492: on a Pinball Brothers, Barrels of Fun, American or Dutch Pinball update the tab stays on the title its Modes page
        handed over while that title's update is selected; else it is the project's stand-alone video modes."""
        pl = self._place or {}
        if pl.get("kind") == kind:
            PM, _VM = self._place_mods(kind)
            v = getattr(self.window, "extract_input_var", None)
            try:
                card = (v.get() if v is not None else "").strip()
            except Exception:                               # noqa: BLE001
                card = ""
            if card and PM.label_for_card(card) == pl.get("label"):
                return
        self.use_stern()

    def _spooky_why(self):
        """PAD-1675: why the tab is empty on this Spooky update: which titles take video modes, or why this one cannot."""
        from ...plugins.spooky import custom_modes as SM
        from ...plugins.spooky import video_modes as SV
        v = getattr(self.window, "extract_input_var", None)
        try:
            card = (v.get() if v is not None else "").strip()
        except Exception:                                   # noqa: BLE001
            card = ""
        label = SM.label_for_card(card) if card else ""
        if label:
            ok, why = SV.can_play(label)
            if not ok:
                return "No video modes on %s: %s." % (SM.display_name(label), why)
        names = sorted({SM.display_name(t["label"]) for t in SM.titles() if SV.can_play(t["label"])[0]})
        return ("Select the update of a Spooky game that plays video modes (%s): its video modes are kept with its "
                "other modes." % (", ".join(names) or "none yet"))

    def _modes_dir(self):
        if self._place:                       # a JJP or Spooky title: each video mode a folder beside its .mode files
            return self._project
        return os.path.join(self._project, "modes")

    def _mode_dir(self, slug=None):
        return os.path.join(self._modes_dir(), slug or self._slug)

    def _doc_path(self, slug=None):
        _, _, D, _ = _mods()
        return os.path.join(self._mode_dir(slug), D.FILE_NAME)

    def _tmpdir(self):
        if not self._tmp or not os.path.isdir(self._tmp):
            from ...core import pad_temp
            self._tmp = pad_temp.mkdtemp(prefix="pad_vmodes_")
        return self._tmp

    @rpc
    def refresh(self):
        A, B, D, _ = _mods()
        folder = self._folder()
        self._project = folder
        from ...core.video_mode import starters as ST    # PAD-1670: the games to start from
        self.set(kinds=[{"key": k, "label": A.KIND_LABELS[k]} for k in A.KINDS],
                 starters=ST.catalog(), bg_kinds=list(A.BACKGROUND_KINDS),
                 )
        self._publish_machines()
        if self._place is None:
            home = self._home_machine()
            if home and self.get("machine") != home:     # PAD-1761: the machine of the manufacturer we are in
                self.set(machine=home, report=None, written="")
        mfr = getattr(self.window, "current_mfr", None)
        if self._place is None and mfr is not None and getattr(mfr.capabilities, "jjp_modes", False):
            self._doc = None
            self.set(project="", available=False, modes=[], pictures=[], phases=[], slug="",
                     why="Select the card of a Jersey Jack game that can run modes (its stock install ISO): its video "
                         "modes are kept with its other modes.")
            return False
        if self._place is None and mfr is not None and getattr(mfr.capabilities, "spooky_modes", False):
            self._doc = None
            self.set(project="", available=False, modes=[], pictures=[], phases=[], slug="", why=self._spooky_why())
            return False
        if not folder or not os.path.isdir(folder):
            self._doc = None
            self.set(project="", available=False, modes=[], pictures=[], phases=[], slug="",
                     why="Pick the game on the Modes tab first." if self._place else
                     "Set the project folder on the Extract tab first: these games are kept in the project.")
            return False
        modes = self._list_modes()
        self.set(project=folder, available=True, why="", modes=modes)
        slug = self._slug if any(m["slug"] == self._slug for m in modes) else (modes[0]["slug"] if modes else "")
        self._open(slug)
        return True

    def _list_modes(self):
        """The project's video modes, by name."""
        _, _, D, _ = _mods()
        modes = []
        try:
            names = sorted(os.listdir(self._modes_dir()))
        except OSError:
            names = []
        for slug in names:
            if slug.startswith("."):
                continue
            p = os.path.join(self._modes_dir(), slug, D.FILE_NAME)
            if not os.path.isfile(p):
                continue
            try:
                doc = D.load(p)
                modes.append({"slug": slug, "title": doc.get("title") or slug,
                              "pictures": len((doc.get("assets") or {}).get("pictures") or []), "broken": ""})
            except (OSError, ValueError) as e:
                modes.append({"slug": slug, "title": slug, "pictures": 0, "broken": str(e)[:300]})
        return NO.by_name(modes, lambda m: m["title"])       # PAD-2265

    def _open(self, slug):
        _, _, D, _ = _mods()
        self._slug = slug
        self._doc = None
        problems = []
        if slug:
            try:
                self._doc = D.load(self._doc_path())
            except (OSError, ValueError) as e:
                problems = list(getattr(e, "problems", None) or [str(e)])
        # PAD-2221: the mode's own notes, kept in notes.md in its folder
        notes = {"slug": slug, "text": MN.read_notes(MN.notes_path(self._mode_dir(slug)))} if slug else {}
        self.set(slug=slug, title=(self._doc or {}).get("title", ""), problems=problems, report=None, written="", notes=notes)
        self._hist_open()
        self._paint()

    # -- the undo history: every change to the document is one step (PAD-1661) --------------------------------
    def _hist_open(self):
        from ...core.video_mode import history as H
        self._hist = H.History(self._mode_dir()).open(self._doc) if self._doc is not None else None
        self._saved = copy.deepcopy(self._doc)
        self._hist_state()

    def _hist_state(self):
        self.set(history=self._hist.state() if self._hist else None)

    @rpc
    def select(self, slug):
        self._draft = None
        self.set(draft=None)
        self._open(str(slug or ""))
        return True

    @rpc
    def notes_save(self, text, slug=""):
        """PAD-2221: keep the open video mode's notes in notes.md in its folder; blank notes remove the file."""
        if not self._slug or (slug and slug != self._slug):
            return {"ok": False, "error": "That mode is not open.", "notes": ""}
        res = MN.save(MN.notes_path(self._mode_dir()), text)
        self.set(notes={"slug": self._slug, "text": res["notes"]})
        return res

    # PAD-1838: the recorded games a video mode was played in, as the Modes tab's mode page lists a mode's (PAD-1792).
    # Only a Stern project's video modes: the game history is the Stern card's flight recorder.
    @rpc
    def recorded_games(self, slug):
        if self._place or not slug:
            return []
        from ...core import game_timeline
        try:
            if slug == self._slug and self._doc is not None:
                title = self._doc.get("title") or slug
            else:
                _, _, D, _ = _mods()
                title = D.load(os.path.join(self._mode_dir(slug), D.FILE_NAME)).get("title") or slug
            return game_timeline.games_with_mode(title, video=True)
        except Exception:                               # noqa: BLE001 - an empty list, never an error on the page
            return []

    @rpc
    def open_recorded_game(self, mid, file, mode=None):
        net = self.window.service("network")
        if net is None:
            return False
        net.open_sub("care")                            # PAD-2273: the recorded games are on Machine care
        return net.timeline_open(mid, file, focus=mode)

    @rpc
    def kinds(self):
        """The game kinds' catalog (PAD-1662): what the phase picker offers and what each kind's inspector page shows."""
        from ...core.video_mode import kinds as K, compiler as C
        out = K.catalog()
        out["played"] = sorted(C.PLAYED_KINDS)
        from ...core.video_mode import rules as RU       # PAD-1665: the rule cards' events and steps
        out["rules"] = RU.catalog()
        return out

    @rpc
    def starters(self):
        """The starter games a new video mode can start from (PAD-1670): id, title, kind, blurb, phases, preview."""
        from ...core.video_mode import starters as ST
        return ST.catalog()

    @rpc
    def new_mode(self, title, kind=None, starter=None, look=None):
        """A new video mode named ``title``: empty, a whole mode of one ready-made ``kind`` phase (PAD-1662), or a copy
        of one of the starter games (``starter``, PAD-1670: its art, sounds and clips come with it; ``look``, PAD-1757:
        which look of its example art). Returns its slug."""
        return self._make_mode(title, kind, starter, look)

    def _make_mode(self, title, kind=None, starter=None, look=None, fill=None, show=True):
        """:meth:`new_mode`. *fill(mode folder, document file)* puts something else in it before it is opened (PAD-2783:
        the mode made from a sentence). Without *show* the mode that is open stays open."""
        _, _, D, _ = _mods()
        # the project as it is now: a mode made before the tab ever loaded it went into the working folder
        if not self._project or self._project != self._folder():
            self.refresh()
        if not self._project or not os.path.isdir(self._project):
            return ""
        if self._place:                    # PAD-1674/1675: a JJP or Spooky title's video mode, and the .mode that plays it
            _CM, VM = self._place_mods()
            slug, _fn = VM.new_video_mode(self._place["label"], title, kind, starter=starter, look=look)
            return self._made_mode(slug, fill, show)
        import re
        title = (title or "").strip() or "My video mode"
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40] or "video-mode"
        if not slug[0].isalnum():
            slug = "vm-" + slug
        base, n = slug, 2
        while os.path.exists(self._mode_dir(slug)):
            slug = "%s-%d" % (base[:44], n)
            n += 1
        os.makedirs(self._mode_dir(slug), exist_ok=True)
        if starter:   # PAD-1670: a starter game copied in, under this mode's own id and title
            from ...core.video_mode import starters as ST
            ST.copy_into(str(starter), self._mode_dir(slug), slug, title, look)
        elif kind:   # a whole mode of one ready-made phase, its placeholder art drawn into the folder (PAD-1662)
            from ...core.video_mode import kinds as K
            doc, art = K.new_doc(str(kind), slug, title)
            K.write_files(self._mode_dir(slug), doc, art)
            D.save(self._doc_path(slug), doc)
        else:
            D.save(self._doc_path(slug), D.new(slug, title))
        return self._made_mode(slug, fill, show)

    def _made_mode(self, slug, fill, show):
        if fill is not None:
            fill(self._mode_dir(slug), self._doc_path(slug))
        if show or self._doc is None:
            self._slug = slug
            self.refresh()
        else:
            self.set(modes=self._list_modes())
        return slug

    @rpc
    def delete_mode(self, slug=None, ask=True):
        """PAD-1702: Delete: the video mode gone, its folder (document, pictures, sounds, what was built for the
        machine) and, on a JJP or Spooky title, the .mode files that play it. Asks first. Returns True when deleted."""
        _, _, D, _ = _mods()
        slug = str(slug or self._slug or "")
        if not slug or os.sep in slug or "/" in slug or slug.startswith(".") or not self._project:
            return False
        folder = self._mode_dir(slug)
        if not os.path.isfile(os.path.join(folder, D.FILE_NAME)):
            return False
        title = slug
        try:
            title = D.load(os.path.join(folder, D.FILE_NAME)).get("title") or slug
        except (OSError, ValueError):
            pass
        if ask and not compat.messagebox.askyesno(
                "Delete video mode", "Delete %s, with its pictures and sounds? This cannot be undone." % title):
            return False
        try:
            if self._place:                     # a JJP or Spooky title: the modes that play it go with it
                CM, VM = self._place_mods()
                label = self._place["label"]
                for fn in list(CM.mode_files(label)):
                    if CM.read_mode(label, fn).get("video_mode", "") == slug:
                        CM.delete_mode(label, fn)
                if os.path.isdir(folder):
                    VM.delete(label, slug)
            else:
                from ...plugins.stern import mode_project as MP
                if os.path.isfile(os.path.join(folder, MP.MODE_FILE)):   # never a form mode's folder
                    return False
                shutil.rmtree(folder)
                from ...core import mode_groups as MG       # PAD-2264: and its place in a folder of the list
                MG.drop(os.path.dirname(folder), os.path.basename(folder))
        except OSError as e:
            compat.messagebox.showerror("Video modes", "Not deleted: %s" % e)
            return False
        if slug == self._slug:
            self._slug, self._doc, self._hist = "", None, None
            self._draft = None
            self.set(draft=None)
        self.refresh()
        modes = self.window.service("modes")    # the Modes tab lists video modes too (PAD-1659)
        if modes is not None and hasattr(modes, "_publish_rows") and not self._place:
            try:
                modes._publish_rows()
            except Exception:                   # noqa: BLE001 - its list catches up when it is next shown
                pass
        return True

    # -- the document ------------------------------------------------------------------------------------------
    def _save(self, what=""):
        _, _, D, _ = _mods()
        from ...core.video_mode import history as H
        try:
            # PAD-1671, crash safety: the step goes into the history BEFORE the document is written (history.py)
            H.save_step(self._hist, self._doc_path(), self._saved, self._doc, what or "Change")
        except (ValueError, OSError) as e:
            # the change is not kept: read the file back as it is on disk
            self._open(self._slug)
            compat.messagebox.showerror("Video modes", "Not saved: %s" % e)
            return False
        self._saved = copy.deepcopy(self._doc)
        self._hist_state()
        self.set(report=None, written="")
        self._paint()
        return True

    def _picture(self, pid):
        for p in (self._doc or {}).get("assets", {}).get("pictures") or []:
            if p.get("id") == pid:
                return p
        return None

    def _uses(self, pid):
        out = []
        for t in self._doc.get("things") or []:
            if t.get("picture") == pid:
                out.append('thing "%s"' % t.get("id"))
        for ph in self._doc.get("phases") or []:
            if any(lay.get("picture") == pid for lay in ph.get("background") or []):
                out.append('phase "%s" background' % ph.get("id"))
        return out

    def _paint(self):
        A, _, _, _ = _mods()
        doc = self._doc
        if doc is None:
            self.set(pictures=[], phases=[])
            return
        md = self._mode_dir()
        pics = []
        for p in (doc.get("assets") or {}).get("pictures") or []:
            path = A.picture_path(md, p)
            sw = sh = 0
            try:
                from PIL import Image
                with Image.open(path) as im:
                    sw, sh = im.size
                missing = False
                mtime = int(os.path.getmtime(path))
            except OSError:
                missing, mtime = True, 0
            fw, fh = int(p.get("frame_w") or sw), int(p.get("frame_h") or sh)
            anim = (p.get("animations") or [{}])[0]
            pics.append({"id": p["id"], "path": path, "v": mtime, "missing": missing, "sheet_w": sw, "sheet_h": sh,
                         "fw": fw, "fh": fh, "cols": max(1, sw // fw) if fw else 1, "frames": int(p.get("frames") or 1),
                         "fps": anim.get("fps", A.DEFAULT_FPS), "loop": anim.get("loop", True),
                         "anim": anim.get("id", ""), "anim_frames": anim.get("frames") or [0],
                         "anchor": p.get("anchor") or [0.5, 0.5], "hitbox": p.get("hitbox"),
                         "uses": self._uses(p["id"]), "file": p.get("file"), "sharp": self._sharp_info(md, p)})
        phases = []
        for ph in doc.get("phases") or []:
            phases.append({"id": ph["id"], "title": ph.get("title") or ph["id"], "kind": ph.get("kind"),
                           "layers": [dict(lay, kind=A.layer_kind(lay)) for lay in ph.get("background") or []]})
        # PAD-1670: a mode made from a starter game: what is still the starter's placeholder (swapping the art is the
        # first thing the page suggests; a picture replaced drops off by itself)
        from ...core.video_mode import starters as ST
        held = ST.placeholders(md, doc)
        for row in pics:
            row["placeholder"] = bool(held and row["id"] in held["pictures"])
        self.set(pictures=pics, phases=phases, title=doc.get("title", ""), starter=held,
                 stage_bg=(doc.get("stage") or {}).get("background") or "#000000")
        self._paint_sounds()

    # -- sounds (PAD-1667) -------------------------------------------------------------------------------------
    def _sound(self, sid):
        for x in (self._doc or {}).get("assets", {}).get("sounds") or []:
            if x.get("id") == sid:
                return x
        return None

    def _paint_sounds(self):
        """The Sounds card: each sound with its settings, what plays it, its file's waveform (made off the page's
        thread, once per file), the cues, the music of each phase, and how it all goes on the machine."""
        from ...core.video_mode import compiler as C
        doc, md = self._doc, self._mode_dir()
        plan = SND.machine_plan(doc, self.get("machine") or SND.DEFAULT)
        on_machine = {r["id"]: r for r in plan["calls"] + plan["beds"] + ([plan["music"]] if plan["music"] else [])}
        duck = SND.ducks(doc)
        rows, want = [], []
        for n, x in enumerate(SND.sounds(doc)):
            path = SND.file_of(md, x)
            missing = not path
            if missing:                                 # its placeholder: heard, and its waveform drawn, as it plays
                path = self._placeholder_sound(x, n)
            mtime = int(os.path.getmtime(path)) if path else 0
            key = "%s|%d" % (path, mtime) if path else ""
            if key and key not in self._peaks:
                want.append((key, path))
            sid = x.get("id")
            phases = [ph.get("title") or ph.get("id") for ph in doc.get("phases") or [] if SND.phase_music(ph) == sid]
            cues = [c.get("on") for c in doc.get("cues") or [] if c.get("sound") == sid]
            m = on_machine.get(sid)
            rows.append({"id": sid, "role": x.get("role"), "file": x.get("file", ""), "path": path, "v": mtime,
                         "missing": missing, "peaks_key": key, "volume": float(x.get("volume", 1.0)),
                         "loop": bool(x.get("loop", False)), "loop_start_s": x.get("loop_start_s"),
                         "fade_s": SND.fade_s(x), "has_fade": "fade_s" in x, "grid": SND.sound_grid(x),
                         "tempo_bpm": x.get("tempo_bpm"), "beat_offset_s": x.get("beat_offset_s"),
                         "beats_per_bar": x.get("beats_per_bar"), "phases": phases, "cues": cues,
                         "duck": bool(duck.get(sid)), "machine": m["name"] if m else "",
                         "priority": m.get("priority") if m else None, "index": n})
        music_phases = [{"id": ph.get("id"), "title": ph.get("title") or ph.get("id"), "kind": ph.get("kind"),
                         "music": SND.phase_music(ph) or "", "from_settings": not ph.get("music") and bool(SND.phase_music(ph))}
                        for ph in doc.get("phases") or []]
        cues = [{"on": c.get("on"), "sound": c.get("sound"), "duck_music": bool(c.get("duck_music"))}
                for c in doc.get("cues") or []]
        self.set(sounds=rows, cues=cues, cue_on=list(C.CUE_ON), sound_plan=plan, music_phases=music_phases)
        if want:
            def work(todo=tuple(want)):
                got = {}
                for key, path in todo:
                    try:
                        got[key] = SND.peaks(path, 600)
                    except (ValueError, OSError, Exception):    # noqa: BLE001 - no waveform, the row says so
                        got[key] = {"seconds": 0.0, "peaks": [], "error": True}

                def done():
                    self._peaks.update(got)
                    self.set(peaks={k: v for k, v in self._peaks.items()})
                self.ctx.loop.post(done)
            for key, _p in want:
                self._peaks.setdefault(key, None)
            threading.Thread(target=work, daemon=True, name="vmodes-peaks").start()

    @rpc(loop=False)
    def levels(self, path):
        """The levels the Sound card's bars follow while *path* plays (PAD-2302)."""
        from .. import audio_media
        return audio_media.sound_levels(path)

    @rpc
    def add_sound(self):
        """Choose a sound file: it is copied into the mode's sound/ folder and added (music when it is long)."""
        _, _, D, _ = _mods()
        if self._doc is None:
            return False
        start = self.window.last_browse_dir("vmodes_sound") if hasattr(self.window, "last_browse_dir") else ""
        got = compat.filedialog.askopenfilename(title="Bring a sound into the video mode", filetypes=SOUND_TYPES,
                                                initialdir=start if start and os.path.isdir(start) else "")
        path = got[0] if isinstance(got, (list, tuple)) and got else got
        if not path:
            return False
        return self.add_sound_file(os.path.normpath(path))

    @rpc
    def swap_file(self, kind, aid, path=None):
        """PAD-1670: put a file of the person's own in place of sound or clip ``aid`` (``kind`` "sounds" or "clips"),
        keeping its id and settings, so every cue, phase and card that names it plays the new one. The file is copied
        in as sound/<id><ext> or clips/<id><ext>; the old one goes when nothing else names it. ``path`` empty: ask."""
        if self._doc is None or kind not in ("sounds", "clips"):
            return False
        assets = self._doc.setdefault("assets", {})
        entry = next((a for a in assets.get(kind) or [] if a.get("id") == aid), None)
        if entry is None:
            return False
        if not path:
            key = "vmodes_sound" if kind == "sounds" else "vmodes_clip"
            start = self.window.last_browse_dir(key) if hasattr(self.window, "last_browse_dir") else ""
            got = compat.filedialog.askopenfilename(
                title=("Swap the sound %s" if kind == "sounds" else "Swap the clip %s") % aid,
                filetypes=SOUND_TYPES if kind == "sounds" else CLIP_TYPES,
                initialdir=start if start and os.path.isdir(start) else "")
            path = got[0] if isinstance(got, (list, tuple)) and got else got
            if not path:
                return False
            if hasattr(self.window, "remember_browse_dir"):
                self.window.remember_browse_dir(key, os.path.dirname(path))
        path = os.path.normpath(str(path))
        if not os.path.isfile(path):
            return False
        if kind == "sounds" and SND.seconds(path) <= 0:
            compat.messagebox.showerror("Video modes", "%s does not read as a sound." % os.path.basename(path))
            return False
        sub = "sound" if kind == "sounds" else "clips"
        ext = os.path.splitext(path)[1].lower() or (".wav" if kind == "sounds" else ".mp4")
        rel = "%s/%s%s" % (sub, re.sub(r"[^0-9A-Za-z_.-]+", "_", str(aid))[:40], ext)
        dest = os.path.join(self._mode_dir(), *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        old = str(entry.get("file") or "")
        if os.path.normcase(os.path.abspath(path)) != os.path.normcase(os.path.abspath(dest)):
            tmp = dest + ".part"
            _bring_in(path, tmp)  # Simon (2026-12-04): no hidden personal data
            os.replace(tmp, dest)
        entry["file"] = rel
        named = {str(a.get("file") or "") for k in ("pictures", "sounds", "clips") for a in assets.get(k) or []}
        if old and old != rel and old not in named:
            try:
                os.remove(os.path.join(self._mode_dir(), *old.split("/")))
            except OSError:
                pass
        return self._save(("Swap the sound %s" if kind == "sounds" else "Swap the clip %s") % aid)

    @rpc
    def add_sound_file(self, path):
        if self._doc is None or not os.path.isfile(str(path or "")):
            return False
        if hasattr(self.window, "remember_browse_dir"):
            self.window.remember_browse_dir("vmodes_sound", os.path.dirname(path))
        secs = SND.seconds(path)
        if secs <= 0:
            compat.messagebox.showerror("Video modes", "%s does not read as a sound." % os.path.basename(path))
            return False
        base = os.path.basename(path)
        stem = re.sub(r"[^0-9A-Za-z_.-]+", "_", os.path.splitext(base)[0])[:40] or "sound"
        ext = os.path.splitext(base)[1].lower()
        folder = os.path.join(self._mode_dir(), "sound")
        os.makedirs(folder, exist_ok=True)
        name, k = stem + ext, 2
        while os.path.exists(os.path.join(folder, name)):
            name = "%s_%d%s" % (stem, k, ext)
            k += 1
        _bring_in(path, os.path.join(folder, name))  # Simon (2026-12-04): no hidden personal data
        sounds = self._doc.setdefault("assets", {}).setdefault("sounds", [])
        taken = {x.get("id") for x in sounds}
        sid = re.sub(r"[^a-z0-9_]+", "_", stem.lower()).strip("_") or "sound"
        if not sid[0].isalpha():
            sid = "s_" + sid
        sid, base_id, k = sid[:40], sid[:36], 2
        while sid in taken:
            sid = "%s_%d" % (base_id, k)
            k += 1
        row = {"id": sid, "file": "sound/" + name, "role": "music" if secs >= MUSIC_FROM_S else "effect", "volume": 1.0}
        if row["role"] == "music":
            row["loop"] = True
        sounds.append(row)
        return self._save("Bring a sound in")

    @rpc
    def set_sound(self, sid, changes):
        """A sound's settings: role, volume, loop, loop_start_s, fade_s, tempo_bpm, beat_offset_s, beats_per_bar
        (None takes a field off), or a new id (every use follows)."""
        x = self._sound(sid)
        if x is None:
            return False
        ch = dict(changes or {})

        def num(k, lo, hi, nd=3):
            v = ch[k]
            if v is None or v == "":
                x.pop(k, None)
                return
            x[k] = round(min(hi, max(lo, float(v))), nd)
        if "role" in ch and ch["role"] in ("music", "effect", "callout"):
            x["role"] = ch["role"]
            if x["role"] != "music":
                for k in ("fade_s", "tempo_bpm", "beat_offset_s", "beats_per_bar"):
                    x.pop(k, None)
        try:
            if "volume" in ch:
                num("volume", 0, 1)
            if "loop" in ch:
                x["loop"] = bool(ch["loop"])
            if "loop_start_s" in ch:
                num("loop_start_s", 0, 600)
            for k, lo, hi in (("fade_s", 0, 10), ("tempo_bpm", 30, 300), ("beat_offset_s", 0, 60)):
                if k in ch:
                    num(k, lo, hi)
            if "beats_per_bar" in ch:
                if ch["beats_per_bar"] in (None, ""):
                    x.pop("beats_per_bar", None)
                else:
                    x["beats_per_bar"] = int(min(16, max(1, int(float(ch["beats_per_bar"])))))
        except (TypeError, ValueError):
            return False
        if x.get("role") == "music" and "tempo_bpm" not in x:
            x.pop("beat_offset_s", None)
            x.pop("beats_per_bar", None)
        if "id" in ch and ch["id"] != sid:
            new = re.sub(r"[^a-z0-9_]+", "_", str(ch["id"]).lower()).strip("_")[:40]
            if not new or not new[0].isalpha():
                return False
            if self._sound(new) is not None:
                compat.messagebox.showerror("Video modes", 'There is a sound "%s" already.' % new)
                return False
            for ph in self._doc.get("phases") or []:
                if ph.get("music") == sid:
                    ph["music"] = new
                st = ph.get("settings") or {}
                if ph.get("kind") == "rhythm" and st.get("music") == sid:
                    st["music"] = new
            for c in self._doc.get("cues") or []:
                if c.get("sound") == sid:
                    c["sound"] = new
            x["id"] = new
        return self._save("Change a sound")

    @rpc
    def remove_sound(self, sid):
        x = self._sound(sid)
        if x is None:
            return False
        uses = ['phase "%s"' % ph.get("id") for ph in self._doc.get("phases") or [] if SND.phase_music(ph) == sid]
        uses += ['the cue on %s' % c.get("on") for c in self._doc.get("cues") or [] if c.get("sound") == sid]
        if uses:
            compat.messagebox.showerror("Video modes", 'Sound "%s" is played by %s; take it off there first.'
                                        % (sid, ", ".join(uses)))
            return False
        self._doc["assets"]["sounds"].remove(x)
        return self._save("Remove a sound")

    @rpc
    def find_beat(self, sid):
        """Find a music bed's tempo and first beat from its file (a worker); they are set on it, as one change."""
        x = self._sound(sid)
        path = SND.file_of(self._mode_dir(), x) if x else ""
        if not path or sid in self._beat_busy:
            return False
        self._beat_busy.add(sid)
        self.set(beat_busy=sorted(self._beat_busy))
        slug = self._slug

        def work():
            try:
                got = SND.beat_of(path)
            except (ValueError, OSError, Exception):    # noqa: BLE001
                got = None

            def done():
                self._beat_busy.discard(sid)
                self.set(beat_busy=sorted(self._beat_busy))
                if slug != self._slug:
                    return
                if not got:
                    compat.messagebox.showerror("Video modes", "No steady beat found in %s." % os.path.basename(path))
                    return
                self.set_sound(sid, {"tempo_bpm": got["bpm"], "beat_offset_s": got["offset_s"]})
            self.ctx.loop.post(done)
        threading.Thread(target=work, daemon=True, name="vmodes-beat").start()
        return True

    @rpc
    def set_phase_music(self, phase_id, sid):
        """The music a phase plays ("" = none). A rhythm phase's is its settings.music, which its beat grid reads."""
        for ph in (self._doc or {}).get("phases") or []:
            if ph.get("id") != phase_id:
                continue
            if sid and (self._sound(sid) or {}).get("role") != "music":
                return False
            if ph.get("kind") == "rhythm":
                if not sid:
                    return False                              # a rhythm phase plays to its music
                ph.setdefault("settings", {})["music"] = sid
                ph.pop("music", None)
            elif sid:
                ph["music"] = sid
            else:
                ph.pop("music", None)
            return self._save("Change a phase's music")
        return False

    @rpc
    def set_cues(self, cues):
        """The sounds on events, as a list [{on, sound, duck_music}] (the page edits a copy and hands it back)."""
        from ...core.video_mode import compiler as C
        if self._doc is None:
            return False
        out = []
        for c in cues or []:
            if not isinstance(c, dict) or c.get("on") not in C.CUE_ON or self._sound(c.get("sound")) is None:
                continue
            row = {"on": c["on"], "sound": c["sound"]}
            if c.get("duck_music"):
                row["duck_music"] = True
            out.append(row)
        if out:
            self._doc["cues"] = out
        else:
            self._doc.pop("cues", None)
        return self._save("Change the sounds on events")

    # -- bringing art in ---------------------------------------------------------------------------------------
    @rpc
    def pick(self, replace=None):
        """Choose a file; it opens as a draft with its kind guessed and a preview. ``replace``: the picture it is to
        replace (Swap on a starter's placeholder, PAD-1670): the draft takes that id, so Add puts it in its place."""
        A, _, _, _ = _mods()
        if self._doc is None:
            return False
        start = self.window.last_browse_dir("vmodes") if hasattr(self.window, "last_browse_dir") else ""
        got = compat.filedialog.askopenfilename(title="Bring art into the video mode", filetypes=ART_TYPES,
                                                initialdir=start if start and os.path.isdir(start) else "")
        path = got[0] if isinstance(got, (list, tuple)) and got else got
        if not path:
            return False
        path = os.path.normpath(path)
        if hasattr(self.window, "remember_browse_dir"):
            self.window.remember_browse_dir("vmodes", os.path.dirname(path))
        return self.draft(path, A.guess_kind(path), {"_id": replace} if replace else {})

    # -- PAD-1671: files dropped from the desktop onto the editor's stage or its assets -----------------------
    @rpc
    def drop_art(self, names, phase_id=None, x=None, y=None):
        """Files dropped on the editor (``names``: each dropped file's name; the window's own drop handler knows
        where they live). Pictures, GIFs and numbered runs come in as pictures at once, as one undo step; with
        ``phase_id`` and a point (a drop on the stage) each also becomes a thing placed there. Sounds come in as
        sounds. A video or anything else that needs choices opens Bring art in on it when it was dropped alone,
        and is otherwise named in ``skipped`` with the way forward. The reply is the editor's, with ``added``,
        ``sounds``, ``placed`` (indices in the phase) and ``skipped`` ([{"name", "why"}])."""
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        paths = self.ctx.drops.take(names or [])
        if not paths:
            return {"ok": False, "problems": ["This window could not tell where the dropped files are. "
                                              "Use Bring art in… to pick them instead."]}
        return self._drop_paths(paths, phase_id, x, y)

    def _drop_paths(self, paths, phase_id=None, x=None, y=None):
        A, _, D, _ = _mods()
        added, sounds, placed, skipped, seen_runs = [], [], [], [], set()
        sound_ext = tuple(e.lstrip("*") for e in SOUND_TYPES[0][1].split())
        pictures, alone = [], len(paths) == 1
        for path in paths:
            base = os.path.basename(path)
            ext = os.path.splitext(base)[1].lower()
            if os.path.isdir(path):
                skipped.append({"name": base, "why": "a folder: drop the pictures inside it"})
            elif ext in sound_ext:
                sounds.append(path)
            elif ext in A.VIDEO_EXT:
                if alone:
                    self.draft(path, "video")
                    return {"ok": True, "draft": True, "added": [], "sounds": [], "placed": [], "skipped": []}
                skipped.append({"name": base, "why": "a video: drop it on its own to pick the stretch to use"})
            elif ext in A.PICTURE_EXT or ext in A.ANIM_EXT:
                pictures.append(path)
            else:
                skipped.append({"name": base, "why": "not a picture, a GIF, a video or a sound"})
        before = copy.deepcopy(self._doc)
        for path in pictures:
            base = os.path.basename(path)
            try:
                kind = A.guess_kind(path)
                if kind == "numbered":
                    run = tuple(os.path.normcase(q) for q in A.numbered_run(path))
                    if run in seen_runs:
                        continue                     # the run came in with its first file
                    seen_runs.add(run)
                sp = A.import_art(kind, path)
                name = os.path.splitext(base)[0]
                if kind == "numbered":
                    name = re.sub(r"[_\-. ]*\d+$", "", name) or name
                pid = A.free_id(self._doc, name)
                A.save_sprite(self._mode_dir(), self._doc, pid, sp)
                added.append(pid)
            except (A.ArtError, OSError, ValueError) as e:
                skipped.append({"name": base, "why": str(e)})
        ph = next((q for q in self._doc.get("phases") or [] if q.get("id") == phase_id), None)
        if added and ph is not None and x is not None and y is not None:
            things = self._doc.setdefault("things", [])
            taken = {t.get("id") for t in things}
            for k, pid in enumerate(added):
                tid, n = pid, 2
                while tid in taken:
                    tid = "%s_%d" % (pid, n)
                    n += 1
                taken.add(tid)
                things.append({"id": tid, "picture": pid, "team": "scenery"})
                ph.setdefault("place", []).append({"thing": tid, "x": round(float(x) + 24 * k, 2),
                                                   "y": round(float(y) + 24 * k, 2)})
                placed.append(len(ph["place"]) - 1)
        if added:
            probs = D.check(self._doc)
            if probs:
                self._doc = before
                return {"ok": False, "problems": probs[:12]}
            what = ("Drop %s" % added[0]) if len(added) == 1 else "Drop %d pictures" % len(added)
            if not self._save(what + (" onto the stage" if placed else "")):
                return {"ok": False, "problems": ["The pictures were not saved."]}
        got = []
        for path in sounds:
            n0 = len((self._doc.get("assets") or {}).get("sounds") or [])
            if self.add_sound_file(path):
                got.append(self._doc["assets"]["sounds"][n0]["id"])
            else:
                skipped.append({"name": os.path.basename(path), "why": "does not read as a sound"})
        if not added and not got:
            return {"ok": False, "skipped": skipped,
                    "problems": ["Nothing dropped could be brought in."] + ["%s: %s" % (k["name"], k["why"]) for k in skipped[:8]]}
        out = self._edit_reply(self._doc, with_doc=True, assets_changed=True)
        out.update(added=added, sounds=got, placed=placed, skipped=skipped)
        return out

    @rpc
    def starter_look(self, look):
        """PAD-1757: show a starter-made mode's example art in another look (Simple, the drawn art, or Detailed, the
        generated): each picture and clip that is still the starter's placeholder takes that look's file; one the
        person has swapped for their own stays. An edit of the document like any other, so Undo takes it back."""
        from ...core.video_mode import starters as ST
        if not self._doc or not self._slug:
            return False
        n = ST.switch_look(self._doc, self._mode_dir(self._slug), str(look))
        if n is None:
            return False
        title = next((x["title"] for x in (ST.placeholders(self._mode_dir(self._slug), self._doc) or {}).get("looks") or []
                      if x["id"] == look), str(look))
        return self._save("Show the example art as %s" % title)

    @rpc
    def starter_note(self, dismiss=True):
        """Hide (or bring back) the note on a mode made from a starter that its art is still placeholder."""
        st = ((self._doc or {}).get("editor") or {}).get("starter")
        if not isinstance(st, dict):
            return False
        st["dismissed"] = bool(dismiss)
        return self._save("Hide the starter note" if dismiss else "Show the starter note")

    @rpc
    def draft(self, path, kind, opts=None):
        """(Re)read ``path`` as ``kind`` with ``opts``; the preview lands in ``draft`` (a worker: a video takes a
        moment)."""
        A, _, _, _ = _mods()
        opts = dict(opts or {})
        self._draft_id += 1
        did = self._draft_id
        name = os.path.splitext(os.path.basename(path))[0]
        if A.numbered_run(path)[1:] and kind == "numbered":
            import re
            name = re.sub(r"[_\-. ]*\d+$", "", name) or name
        base = {"path": path, "name": os.path.basename(path), "kind": kind, "opts": opts, "busy": True, "error": "",
                "id": opts.pop("_id", None) or A.free_id(self._doc or {}, name)}
        if kind == "video":
            base["opts"] = dict({"start": "0:00", "length": "2", "fps": 12, "cut": "key", "key": "#00ff00",
                                 "tolerance": 0.18}, **opts)
        elif kind == "grid":
            base["opts"] = dict({"frame_w": 64, "frame_h": 64, "margin": 0, "spacing": 0}, **opts)
        self.set(draft=base)
        tmp = self._tmpdir()

        def work():
            out = dict(base)
            try:
                sp = A.import_art(kind, path, **self._num_opts(base["opts"]))
                sheet = A.make_sheet(sp.frames)
                f = os.path.join(tmp, "draft_%d.png" % did)
                sheet.save(f, format="PNG", compress_level=1)
                fw, fh = sp.size
                out.update(busy=False, sheet=f, sheet_w=sheet.width, sheet_h=sheet.height, fw=fw, fh=fh,
                           cols=sheet.width // fw, frames=len(sp.frames), fps=sp.fps, loop=sp.loop,
                           source=sp.source, notes=sp.notes)
                if kind == "grid" or kind == "auto":
                    from PIL import Image
                    with Image.open(path) as im:
                        out.update(src_w=im.width, src_h=im.height)
                draft = (path, kind, base["opts"], sp)
            except Exception as e:                       # noqa: BLE001 - said in the dialog
                out.update(busy=False, error=str(e))
                draft = None
            self.ctx.loop.post(lambda: self._draft_done(did, out, draft))
        threading.Thread(target=work, daemon=True, name="vmodes-draft").start()
        return True

    @staticmethod
    def _num_opts(opts):
        out = {}
        for k, v in opts.items():
            if k in ("frame_w", "frame_h", "margin", "spacing", "count", "min_gap", "width"):
                out[k] = int(float(v)) if str(v).strip() else None
            elif k in ("fps", "tolerance", "softness"):
                out[k] = float(v)
            elif k == "loop":
                out[k] = bool(v)
            else:
                out[k] = v
        return out

    def _draft_done(self, did, out, draft):
        if did != self._draft_id:
            return
        self._draft = draft
        self.set(draft=out)

    @rpc
    def draft_close(self):
        self._draft_id += 1
        self._draft = None
        self.set(draft=None)
        return True

    @rpc
    def add(self, pid, fps=None, loop=None):
        """The draft into the mode as picture ``pid`` (a new id, or one it replaces)."""
        A, _, _, _ = _mods()
        if not self._draft or self._doc is None:
            return False
        _, _, _, sp = self._draft
        if fps is not None:
            sp.fps = float(fps)
        if loop is not None:
            sp.loop = bool(loop)
        pid = A.valid_id(pid)
        try:
            A.save_sprite(self._mode_dir(), self._doc, pid, sp)
        except A.ArtError as e:
            compat.messagebox.showerror("Video modes", str(e))
            return False
        if self._save("Bring art in"):
            self._draft = None
            self.set(draft=None)
            return pid
        return False

    # -- a picture's settings ----------------------------------------------------------------------------------
    @rpc
    def set_picture(self, pid, changes):
        A, _, _, _ = _mods()
        p = self._picture(pid)
        if p is None:
            return False
        ch = dict(changes or {})
        if "anchor" in ch:
            ax, ay = (float(v) for v in ch["anchor"])
            p["anchor"] = [round(min(1, max(0, ax)), 4), round(min(1, max(0, ay)), 4)]
        if "hitbox" in ch:
            hb = ch["hitbox"]
            if hb is None:
                p.pop("hitbox", None)
            elif hb.get("shape") == "circle":
                p["hitbox"] = {"shape": "circle", "x": round(float(hb.get("x", 0)), 1),
                               "y": round(float(hb.get("y", 0)), 1), "r": max(1, round(float(hb.get("r", 1)), 1))}
            else:
                p["hitbox"] = {"shape": "box", "x": round(float(hb.get("x", 0)), 1),
                               "y": round(float(hb.get("y", 0)), 1), "w": max(1, round(float(hb.get("w", 1)), 1)),
                               "h": max(1, round(float(hb.get("h", 1)), 1))}
        if ("fps" in ch or "loop" in ch) and p.get("animations"):
            a = p["animations"][0]
            if "fps" in ch:
                a["fps"] = round(min(60.0, max(0.1, float(ch["fps"]))), 3)
            if "loop" in ch:
                a["loop"] = bool(ch["loop"])
        if "id" in ch and ch["id"] != pid:
            new = A.valid_id(ch["id"])
            if self._picture(new) is not None:
                compat.messagebox.showerror("Video modes", 'There is a picture "%s" already.' % new)
                return False
            for t in self._doc.get("things") or []:
                if t.get("picture") == pid:
                    t["picture"] = new
            for ph in self._doc.get("phases") or []:
                for lay in ph.get("background") or []:
                    if lay.get("picture") == pid:
                        lay["picture"] = new
            p["id"] = new
        return self._save("Change a picture")

    @staticmethod
    def _sharp_info(md, p):
        """PAD-1673: a picture's sharper art for the inspector: {file, w, h, k}, or None."""
        A, _, _, _ = _mods()
        got = A.sharp_sheet(md, p) if p.get("sharp") else None
        if not got:
            return None
        return {"file": p["sharp"], "w": got[0].width, "h": got[0].height, "k": round(got[1], 4)}

    @rpc
    def set_sharp(self, pid, on=True, path=None):
        """PAD-1673: bring in (a file chosen, or ``path``) or take out picture ``pid``'s sharper art."""
        A, _, _, _ = _mods()
        if self._doc is None or self._picture(pid) is None:
            return False
        if not on:
            A.set_sharp(self._mode_dir(), self._doc, pid, None)
            return self._save("Take out sharper art")
        if not path:
            start = self.window.last_browse_dir("vmodes") if hasattr(self.window, "last_browse_dir") else ""
            got = compat.filedialog.askopenfilename(title="Sharper art for %s" % pid, filetypes=ART_TYPES,
                                                    initialdir=start if start and os.path.isdir(start) else "")
            path = got[0] if isinstance(got, (list, tuple)) and got else got
            if not path:
                return False
        try:
            k = A.set_sharp(self._mode_dir(), self._doc, pid, os.path.normpath(path))
        except A.ArtError as e:
            compat.messagebox.showerror("Video modes", str(e))
            return False
        return k if self._save("Add sharper art") else False

    @rpc
    def remove_picture(self, pid):
        p = self._picture(pid)
        if p is None:
            return False
        uses = self._uses(pid)
        if uses:
            compat.messagebox.showerror("Video modes", 'Picture "%s" is used by %s; take it off there first.'
                                        % (pid, ", ".join(uses)))
            return False
        self._doc["assets"]["pictures"].remove(p)
        return self._save("Remove a picture")

    # -- backgrounds -------------------------------------------------------------------------------------------
    @rpc
    def set_layers(self, phase_id, layers):
        """A phase's background layers, back to front: [{picture, kind, speed, y, alpha}]."""
        A, _, _, _ = _mods()
        if self._doc is None:
            return False
        try:
            out = [A.layer(lay["picture"], lay.get("kind", "still"), float(lay.get("speed") or 0),
                           float(lay.get("y") or 0), lay.get("alpha")) for lay in layers or []]
            A.set_backgrounds(self._doc, phase_id, out)
        except (A.ArtError, KeyError, ValueError) as e:
            compat.messagebox.showerror("Video modes", str(e))
            return False
        return self._save("Change the backgrounds")

    # -- touch-up in the pixel editor --------------------------------------------------------------------------
    def _frame_ref(self, rel):
        pid, _, idx = str(rel).rpartition("#")
        return self._picture(pid), pid, int(idx or 0)

    @rpc
    def frame_open(self, rel):
        A, _, _, _ = _mods()
        import base64
        p, pid, idx = self._frame_ref(rel)
        if p is None:
            return None
        frames = A.load_frames(self._mode_dir(), p)
        f = frames[idx]
        if max(f.size) > TOUCH_MAX:
            compat.messagebox.showinfo("Video modes", "The pixel editor opens frames up to %d pixels a side; "
                                       "this one is %dx%d." % (TOUCH_MAX, f.width, f.height))
            return None
        d = os.path.join(self._tmpdir(), "touch_%s" % pid)
        shutil.rmtree(d, ignore_errors=True)
        os.makedirs(d)
        listed = []
        for i, fr in enumerate(frames[:600]):
            fp = os.path.join(d, "%04d.png" % i)
            fr.save(fp, compress_level=1)
            listed.append({"rel": "%s#%d" % (pid, i), "name": "Frame %d" % (i + 1), "path": fp})
        data = base64.b64encode(f.tobytes()).decode("ascii")
        return {"rel": rel, "name": '%s, frame %d' % (pid, idx + 1), "w": f.width, "h": f.height, "data": data,
                "orig": data, "edited": False, "budget": None, "cell": None, "ring": False, "ringmap": None,
                "frames": listed if len(listed) > 1 else [], "index": idx}

    @rpc
    def frame_save(self, rel, w, h, data):
        A, _, _, _ = _mods()
        from .pixel_edit import decode_rgba
        p, pid, idx = self._frame_ref(rel)
        if p is None:
            return {"ok": False, "msg": "That picture is gone."}
        try:
            A.replace_frame(self._mode_dir(), p, idx, decode_rgba(int(w), int(h), data))
        except (A.ArtError, ValueError) as e:
            return {"ok": False, "msg": str(e)}
        self.set(report=None, written="")
        self._paint()
        return {"ok": True, "same": False, "msg": "Frame %d of %s saved." % (idx + 1, pid), "path": ""}

    #: PAD-1761: the machine a manufacturer's project is made for (Stern by its Spike generation; the dot-matrix
    #: machines are one). JJP and Spooky titles come in as a place and name theirs there.
    _HOME = {"stern": {"spike2": "spike2", "spike3": "spike3", "spike1": "dots", "sam": "dots", "whitestar": "dots"},
             "cgc": "dots", "pedretti": "dots", "bof": "bof", "pb": "pb", "dp": "dp", "ap": "ap"}

    def _home_machine(self):
        """The one machine the tab works for, off the manufacturer (and era) picked in the header; "" when it can't
        tell, and then every machine is offered."""
        mfr = getattr(self.window, "current_mfr", None)
        home = self._HOME.get(getattr(mfr, "key", "") or "")
        if isinstance(home, dict):
            home = home.get(getattr(mfr, "current_era", "") or "spike2", "")
        return home or ""

    #: PAD-2119: the makers whose own Write builds the project's video mode into the card, with the words that say so
    WRITE_NOTE = ("Write builds the video mode into the card. A card takes one video mode: the first in the "
                  "project, by name.")

    PEDRETTI_NOTE = ("Write builds the video mode into the update for Tales of the Arabian Nights. An update takes one "
                     "video mode: the first in the project, by name. Every third ball in the Bazaar eject starts it. "
                     "Funhouse 2.0 cannot play video modes.")

    def _write_note(self):
        mfr = getattr(self.window, "current_mfr", None)
        key = getattr(mfr, "key", "") or ""
        # parity: dispatch, one of its two games plays video modes (PAD-2510)
        if key == "pedretti":
            return self.PEDRETTI_NOTE
        # parity: dispatch, only Spike 1 and Chicago Gaming need this write note
        if key == "cgc" or (key == "stern" and (getattr(mfr, "current_era", "") or "") == "spike1"):
            return self.WRITE_NOTE
        return ""

    def _publish_machines(self):
        _, B, _, _ = _mods()
        note = "" if self._place is not None else self._write_note()
        # PAD-2119: recorded games come from a Stern Spike 2 / Spike 3 card's flight recorder; other machines keep none
        # parity: recorded games come from the Stern flight recorder
        self.set(recorded=self._home_machine() in ("", "spike2", "spike3"))
        self.set(machines=[{"key": k, "label": B.MACHINES[k]["label"], "files": k in _deliver().SOURCES,
                            "note": note if k == "dots" else ""}
                           for k in self._machine_keys(B)])

    def _machine_keys(self, B):
        """The machines to offer: a title's own (a place), else the manufacturer's, else all (PAD-1761: no picking
        Spike 3 or Jersey Jack while on a Stern Spike 2 project)."""
        if self._place is not None:
            kind = self._place.get("kind")
            return tuple(k for k in B.ORDER if k == self._place_machine(kind))
        home = self._home_machine()
        return (home,) if home in B.MACHINES else tuple(B.ORDER)

    # -- packing -----------------------------------------------------------------------------------------------
    @rpc
    def set_machine(self, key):
        _, B, _, _ = _mods()
        if key in self._machine_keys(B):
            self.set(machine=key, report=None, written="")
            if self._doc is not None:
                self._paint_sounds()                   # PAD-1667: the sounds count against this machine's route
        return True

    @rpc
    def pack(self, write=False):
        """Pack for the machine picked and report the cost; ``write``: also write it for the card (refused over
        budget, naming the sprites to shrink)."""
        _, _, _, P = _mods()
        if self._doc is None:
            return False
        self._pack_id += 1
        pid = self._pack_id
        machine = self.get("machine") or "spike2"
        md, doc = self._mode_dir(), self._doc
        self.set(packing=True, written="")

        def work():
            written, report = "", None
            try:
                if write:
                    try:
                        pk = P.for_card(md, doc, machine)
                        report = pk.report
                        written = "Packed into %s." % os.path.join("build", pk.machine["backend"])
                    except P.OverBudget as e:
                        report = e.report
                        written = "Not written: the mode is over what the machine takes."
                else:
                    report = P.pack(md, doc, machine).report
            except Exception as e:                       # noqa: BLE001 - said on the page
                report = {"ok": False, "problems": ["The pack failed: %s" % e], "sprites": [], "atlases": []}
            self.ctx.loop.post(lambda: self._pack_done(pid, report, written))
        threading.Thread(target=work, daemon=True, name="vmodes-pack").start()
        return True

    @rpc
    def make_files(self):
        """Make the machine's files (PAD-1677): from the game's own file the user brings, what the machine picked
        takes - a Pinball Brothers update, an American Pinball package, or the folder a Barrels of Fun / Big
        Lebowski multi-boot update carries. Packed first, and refused over budget as Pack for the card is."""
        _, _, _, P = _mods()
        V = _deliver()
        machine = self.get("machine") or "spike2"
        if self._doc is None or machine not in V.SOURCES:
            return False
        what, types = V.SOURCES[machine]
        start = self.window.last_browse_dir("vmodes_game") if hasattr(self.window, "last_browse_dir") else ""
        got = compat.filedialog.askopenfilename(title="Bring %s" % what, filetypes=types,
                                                initialdir=start if start and os.path.isdir(start) else "")
        src = got[0] if isinstance(got, (list, tuple)) and got else got
        if not src:
            return False
        self._pack_id += 1
        pid = self._pack_id
        md, doc, slug = self._mode_dir(), self._doc, self._slug
        self.set(packing=True, written="Making the machine's files from %s…" % os.path.basename(src))

        def work():
            written, report = "", None
            try:
                pk = P.for_card(md, doc, machine)
                report = pk.report
                written = V.make(machine, md, doc, slug, src)["msg"]
            except P.OverBudget as e:
                report = e.report
                written = "Not made: the mode is over what the machine takes."
            except V.Refused as e:
                written = "Not made: %s" % e
            except Exception as e:                       # noqa: BLE001 - said on the page
                log.exception("vmodes: make the machine's files")
                written = "Not made: %s" % e
            self.ctx.loop.post(lambda: self._pack_done(pid, report, written))
        threading.Thread(target=work, daemon=True, name="vmodes-files").start()
        return True

    def _pack_done(self, pid, report, written):
        if pid != self._pack_id:
            return
        self.set(packing=False, report=report, written=written)

    # -- playing it in the app (PAD-1659) ----------------------------------------------------------------------
    def _replays_dir(self):
        return os.path.join(self._mode_dir(), REPLAYS)

    def _recordings(self):
        out = []
        d = self._replays_dir()
        try:
            names = sorted(os.listdir(d), reverse=True)
        except OSError:
            return out
        for n in names:
            if not n.endswith(".json"):
                continue
            try:
                with open(os.path.join(d, n), encoding="utf-8") as f:
                    meta = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(meta, dict) and os.path.isfile(os.path.join(d, n[:-5] + ".inputs")):
                out.append(dict(meta, name=n[:-5]))
        return out[:20]

    def _play_pictures(self, doc, names):
        """Each picture the engine names by index (its quads' ``atlas``), as the player loads it: the sheet's file
        and size, or a placeholder of the size the compiler gave it (compiler.py build_pictures)."""
        A, _, _, _ = _mods()
        teams = {}
        for t in doc.get("things") or []:
            teams.setdefault(t.get("picture"), t.get("team", "scenery"))
        by_id = {p["id"]: p for p in (doc.get("assets") or {}).get("pictures") or []}
        md = self._mode_dir()
        out = []
        for pid in names.get("pictures") or []:
            p = by_id.get(pid) or {}
            path = A.picture_path(md, p) if p.get("file") else ""
            size = None
            if path and os.path.isfile(path):
                try:
                    from PIL import Image
                    with Image.open(path) as im:
                        size = im.size
                except OSError:
                    size = None
            n = int(p.get("frames") or 1)
            if size:
                fw, fh = int(p.get("frame_w") or size[0]), int(p.get("frame_h") or p.get("frame_w") or size[1])
                out.append({"id": pid, "path": path, "w": size[0], "h": size[1], "team": teams.get(pid, "scenery"),
                            "v": int(os.path.getmtime(path)), "fw": fw, "fh": fh, "frames": n,
                            "cols": max(1, size[0] // max(1, fw))})
                continue
            if p.get("frame_w"):
                fw, fh = int(p["frame_w"]), int(p.get("frame_h", p["frame_w"]))
            else:
                hb = p.get("hitbox") or {}
                if hb.get("shape") == "circle":
                    fw = fh = int(round(2 * hb.get("r", 32)))
                elif hb.get("shape") == "box":
                    fw, fh = int(round(hb.get("w", 64))), int(round(hb.get("h", 64)))
                else:
                    fw = fh = 64
            fw, fh = max(1, fw), max(1, fh)
            out.append({"id": pid, "path": "", "w": fw, "h": fh * n, "fw": fw, "fh": fh, "frames": n, "cols": 1,
                        "team": teams.get(pid, "scenery")})
        return out

    def _placeholder_sound(self, snd, index):
        """The stand-in WAV of a sound whose file is not there yet (core.video_mode.sound.placeholder_wav), made once
        per look of it in the tab's own temp folder. "" when it could not be written."""
        import hashlib
        key = hashlib.sha1(json.dumps([snd, index], sort_keys=True).encode("utf-8")).hexdigest()[:16]
        path = os.path.join(self._tmpdir(), "sounds", "%s_%s.wav" % (re.sub(r"[^0-9A-Za-z_-]", "_", str(snd.get("id", "s")))[:24], key))
        if not os.path.isfile(path):
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path + ".part", "wb") as f:
                    f.write(SND.placeholder_wav(snd, index))
                os.replace(path + ".part", path)
            except OSError:
                return ""
        return path

    def _compile(self, doc):
        """The document compiled with its fonts as baked (PAD-1666): the card's own face, or the file the font names,
        with its outline and gradient glyphs, the same glyphs the machine's pack carries. The sheets are made once per
        look of the fonts, in the tab's temp folder; ``comp.font_files`` says where each is."""
        from ...core.video_mode import compiler as C
        from ...core.video_mode import fonts as F
        try:
            files, metrics = F.sheets(self._mode_dir(), doc, os.path.join(self._tmpdir(), "fonts"))
        except Exception:       # noqa: BLE001 - a face that will not bake: the compiler's stand-in grid draws instead
            files, metrics = {}, {}
        comp = C.compile_doc(doc, self._mode_dir(), fonts=metrics, words=self._words())
        comp.font_files = files
        return comp

    def _page_fonts(self, comp, doc):
        """Each font as the page loads it: its sheet (or the stand-in grid's size when there is none)."""
        out = []
        files = getattr(comp, "font_files", {}) or {}
        ids = [f.get("id") for f in (doc.get("assets") or {}).get("fonts") or []]
        for i, fm in enumerate(comp.names.get("fonts") or []):
            ff = files.get(ids[i]) if i < len(ids) else None
            row = {"atlas": fm["atlas"], "size": fm["size"], "cell_w": max(1, int(round(fm["size"] * 0.6)))}
            if ff and os.path.isfile(ff["path"]):
                row.update(path=ff["path"], v=os.path.basename(ff["path"])[-20:-4], source=ff["source"],
                           stand_in=bool(ff["stand_in"]))
            out.append(row)
        return out

    @staticmethod
    def _play_pays(doc):
        """PAD-1668: what the play pays into the pinball game, as the machine works it out (engine/vm_pays.h): its
        table, the saved values it sets, and its rules in words for the panel's tip."""
        from pinball_decryptor.core.video_mode import pays as vm_pays
        p = vm_pays.compile_pays(doc)
        return {"words": p.words, "names": p.names, "lines": vm_pays.describe(doc),
                "multiplier_in": bool((doc.get("pays") or {}).get("multiplier_in"))}

    @rpc
    def play_open(self):
        """Compile the mode for the player. Returns what it needs to play, or {"problems": [...]}: the pack (base64),
        the engine's files, each picture / font / sound / clip by the index the engine names it, the flow's cards
        (for Start here), the budgets of the machine picked and the recordings kept."""
        from ...core.video_mode import compiler as C
        _, B, _, P = _mods()
        if self._doc is None:
            return {"problems": ["Pick a video mode first."]}
        comp = self._compile(self._doc)
        if not comp.ok:
            return {"problems": comp.problems[:20]}
        doc, names, md = self._doc, comp.names, self._mode_dir()
        assets = doc.get("assets") or {}

        def files(kind, ids):
            by_id = {a["id"]: a for a in assets.get(kind) or []}
            out = []
            for n, i in enumerate(ids):
                a = by_id.get(i) or {}
                path = os.path.join(md, *str(a.get("file") or "").split("/")) if a.get("file") else ""
                row = {"id": i, "path": path if path and os.path.isfile(path) else "", "file": a.get("file", ""),
                       "loop": bool(a.get("loop", False)), "volume": float(a.get("volume", 1.0)),
                       "role": a.get("role", ""), "loop_start_s": float(a.get("loop_start_s", 0) or 0)}
                if kind == "sounds":
                    # PAD-1667: a sound without its file yet plays a placeholder made here, as a picture without one is
                    # drawn as a placeholder; and how long each plays (the machine's one voice skips an effect still
                    # sounding, so the player needs it)
                    if not row["path"]:
                        row["path"], row["placeholder"] = self._placeholder_sound(a, n), True
                    row["seconds"] = round(SND.seconds(row["path"]), 4) if row["path"] else 0.0
                    row["duck"] = bool(duck.get(i))
                out.append(row)
            return out
        duck = SND.ducks(doc)
        phases = {ph["id"]: ph for ph in doc.get("phases") or []}
        cards = []
        for c in (doc.get("flow") or {}).get("cards") or []:
            ph = phases.get(c.get("phase")) or {}
            if c.get("card") == "phase":
                label, kind = ph.get("title") or c.get("phase"), ph.get("kind", "")
            elif c.get("card") == "clip":
                label, kind = c.get("clip", ""), "clip"
            else:
                label, kind = "Ends: " + str(c.get("outcome", "")), "end"
            cards.append({"id": c["id"], "card": c.get("card"), "label": label, "kind": kind,
                          "phase": c.get("phase", ""), "length_s": ph.get("length_s")})
        machine = self.get("machine") or B.DEFAULT
        m = B.MACHINES.get(machine) or B.MACHINES[B.DEFAULT]
        eng = os.path.join(os.path.dirname(C.__file__), "engine")
        fonts = self._page_fonts(comp, doc)
        self._play_id += 1
        pid = self._play_id
        self.set(play_mem=None)

        pic_ix = {pid: i for i, pid in enumerate(names.get("pictures") or [])}
        font_ix = {"font:%s" % f.get("id"): fm["atlas"]
                   for f, fm in zip(assets.get("fonts") or [], names.get("fonts") or [])}

        def work():
            """What the pictures cost the machine, and which of its atlases each frame lands in (so the player counts
            draw calls as the machine makes them: one per atlas and blend run): PAD-1658's pack, off the page's
            thread."""
            try:
                pk = P.pack(md, doc, machine)
                atlas = {}
                for it in pk.items:
                    if it.place is None:
                        continue
                    if it.owner in font_ix:
                        atlas.setdefault(str(font_ix[it.owner]), [it.place[0]])
                    elif it.owner in pic_ix:
                        fr = atlas.setdefault(str(pic_ix[it.owner]), [])
                        while len(fr) <= it.index:
                            fr.append(it.place[0])
                        fr[it.index] = it.place[0]
                mem = {"used": int(pk.report.get("memory") or 0), "budget": int(m["memory"]), "atlas": atlas,
                       "atlases": len(pk.atlases)}
            except Exception:             # noqa: BLE001 - the meters just stay as the app counts
                mem = None
            self.ctx.loop.post(lambda: pid == self._play_id and self.set(play_mem=mem))
        threading.Thread(target=work, daemon=True, name="vmodes-play-cost").start()
        stage = doc.get("stage") or {}
        return {
            "problems": [], "notes": comp.notes[:20], "slug": self._slug, "title": doc.get("title") or self._slug,
            "pack": base64.b64encode(comp.pack).decode("ascii"),
            "engine_js": os.path.join(eng, "vm_engine.js"), "engine_wasm": os.path.join(eng, "vm_engine.wasm"),
            "stage": [int(stage.get("width", 1360)), int(stage.get("height", 768))],
            "seed": 1, "pictures": self._play_pictures(doc, names), "fonts": fonts,
            "sounds": files("sounds", names.get("sounds") or []), "clips": files("clips", names.get("clips") or []),
            "things": names.get("things") or [], "phases": names.get("phases") or [], "cards": cards,
            "start": (doc.get("flow") or {}).get("start", ""),
            "skip_clips": (doc.get("entry") or {}).get("skip_clips", "none"),
            "machine": {"key": machine, "label": m["label"], "things": m.get("things", 0), "quads": m.get("quads", 0),
                        "quads_red": m.get("quads_red", 0), "draw_calls": m.get("draw_calls", 0), "memory": m["memory"]},
            "recordings": self._recordings(),
            "pays": self._play_pays(doc),
        }

    @rpc
    def play_dots(self):
        """PAD-1676: what the player's dots preview needs, made as the dot-matrix machines get it: the band (the
        stage's and each phase's own), and the dots picture set (core/video_mode/dots.py, from the pictures the
        machine build takes), the same bytes the CGC Write puts in its library."""
        from ...core.video_mode import dots as DT
        from ...plugins.stern import video_mode_build as VMB
        if self._doc is None:
            return {"problems": ["Pick a video mode first."]}
        md, doc = self._mode_dir(), self._doc
        try:
            comp, font_files = VMB.compile_for_machine(md, doc)
            if not comp.ok:
                return {"problems": comp.problems[:20]}
            blob = DT.set_blob(DT.picture_set(VMB.pictures(md, doc, comp, font_files)))
        except Exception as e:                       # noqa: BLE001 - the preview says why rather than breaking the player
            return {"problems": ["The dots could not be made: %s" % e]}
        return {"problems": [], "band_top": DT.band_top(doc), "bands": DT.phase_bands(doc, comp.names.get("phases")),
                "set": base64.b64encode(blob).decode("ascii"), "set_bytes": len(blob), "mono": DT.MONO_RGB}

    @rpc
    def play_save(self, data_b64, meta):
        """Keep a recording of the buttons a play was given (one byte a step, the engine's input word) beside its
        seed, start card, steps and the run's draw list hash, in ``<mode>/replays/``. Returns its name."""
        if self._doc is None:
            return ""
        data = base64.b64decode(data_b64 or "")
        if not data:
            return ""
        d = self._replays_dir()
        os.makedirs(d, exist_ok=True)
        name = time.strftime("%Y%m%d-%H%M%S")
        base, n = name, 2
        while os.path.exists(os.path.join(d, name + ".inputs")):
            name = "%s-%d" % (base, n)
            n += 1
        keep = {k: meta.get(k) for k in ("seed", "level", "card", "card_id", "steps", "hash", "outcome", "score", "audio_offset")
                if isinstance(meta, dict) and k in meta}
        keep["made"] = time.strftime("%Y-%m-%d %H:%M:%S")
        with open(os.path.join(d, name + ".inputs"), "wb") as f:
            f.write(data)
        with open(os.path.join(d, name + ".json"), "w", encoding="utf-8", newline="\n") as f:
            json.dump(keep, f, indent=1, sort_keys=True)
        return name

    @rpc
    def play_recording(self, name):
        """A kept recording: {"data": base64 inputs, ...its meta}, or None."""
        if self._doc is None or not re.fullmatch(r"[0-9A-Za-z_-]{1,64}", str(name or "")):
            return None
        d = self._replays_dir()
        try:
            with open(os.path.join(d, name + ".inputs"), "rb") as f:
                data = f.read()
            with open(os.path.join(d, name + ".json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(meta, dict):
            return None
        return dict(meta, name=name, data=base64.b64encode(data).decode("ascii"))


    # -- the editor (PAD-1661): the stage, the layers and the inspector ----------------------------------------
    def _stage_parts(self, comp, doc):
        """What the page needs to draw a compiled document: the pack, the engine's files, the pictures and fonts by
        the index the engine names them, and where each phase's places start in the engine's place table."""
        from ...core.video_mode import compiler as C
        names = comp.names
        eng = os.path.join(os.path.dirname(C.__file__), "engine")
        stage = doc.get("stage") or {}
        return {
            "pack": base64.b64encode(comp.pack).decode("ascii"),
            "engine_js": os.path.join(eng, "vm_engine.js"), "engine_wasm": os.path.join(eng, "vm_engine.wasm"),
            "stage": [int(stage.get("width", 1360)), int(stage.get("height", 768))],
            "pictures": self._play_pictures(doc, names),
            "fonts": self._page_fonts(comp, doc),
            "place0": names.get("place0") or [], "phases": names.get("phases") or [],
            "track_keys": names.get("track_keys") or [],          # PAD-1664: each track's first key in the engine
        }

    def _edit_reply(self, doc, with_doc=False, assets_changed=False):
        from ...core.video_mode import feel as FEEL
        _, B, _, _ = _mods()
        comp = self._compile(doc)
        out = {"ok": True, "history": self._hist.state() if self._hist else None, "notes": comp.notes[:20],
               "problems": comp.problems[:20], "feel": FEEL.costs(doc, self.get("machine") or B.DEFAULT),
               "emitters": comp.names.get("emitters") or []}
        if comp.ok:
            parts = self._stage_parts(comp, doc)
            if not assets_changed and not with_doc:
                parts.pop("pictures")
                parts.pop("fonts")
            out.update(parts)
        else:
            out["pack"] = None
            if with_doc:
                # PAD-1671: a mode that does not compile (a file bigger than a machine holds) still opens: the page
                # gets the engine and the stage's size, draws no still, and says what is wrong in plain words. It
                # used to get none of them and die on the first thing it read.
                from ...core.video_mode import compiler as C
                eng = os.path.join(os.path.dirname(C.__file__), "engine")
                stage = doc.get("stage") or {}
                out.update(engine_js=os.path.join(eng, "vm_engine.js"), engine_wasm=os.path.join(eng, "vm_engine.wasm"),
                           stage=[int(stage.get("width", 1360)), int(stage.get("height", 768))], pictures=[], fonts=[],
                           place0=[], phases=[], track_keys=[])
        if with_doc:
            out["doc"] = doc
        return out

    @rpc
    def edit_open(self):
        """Open the editor on the mode picked: the document, the compiled pack and what draws it, and the history."""
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        _, B, _, _ = _mods()
        from ...core.video_mode import feel as FEEL
        out = self._edit_reply(self._doc, with_doc=True)
        out["slug"] = self._slug
        out["machine"] = self.get("machine") or B.DEFAULT
        # PAD-1666: the look and feel panel's words: the presets, each switch, the particle presets
        out["presets"] = [{"key": k, "label": v["label"], "about": v["about"]} for k, v in FEEL.STYLE_PRESETS.items()]
        out["switches"] = [{"key": key, "label": FEEL.SWITCH_WORDS[key][0], "about": FEEL.SWITCH_WORDS[key][1], "on": on}
                           for _bit, key, on in FEEL.SWITCHES]
        out["particle_presets"] = FEEL.PARTICLE_PRESETS
        # PAD-1671: how the mode was when this sitting began is a version to go back to (kept once, and only when
        # it differs from the newest version)
        try:
            from ...core.video_mode import versions as V
            V.keep(self._mode_dir(), self._doc, auto=True)
        except OSError:
            pass
        return out

    # -- PAD-1671: the History panel: every step, and the versions kept ---------------------------------------
    @rpc
    def edit_history(self):
        """What the History panel lists: the steps (oldest first, each with the cursor's place after it), where the
        document is among them, and the versions (newest first)."""
        from ...core.video_mode import versions as V
        if self._doc is None or self._hist is None:
            return {"ok": False, "steps": [], "pos": 0, "versions": []}
        return {"ok": True, "steps": self._hist.listing(), "pos": self._hist.pos, "total": len(self._hist.steps),
                "versions": V.listing(self._mode_dir(), self._doc)}

    @rpc
    def edit_goto(self, pos):
        """The document as step ``pos`` left it (0: before the first step): as many undos or redos as that takes,
        in one go. The reply is undo's."""
        return self._edit_move("goto", pos)

    @rpc
    def edit_version_keep(self, name=""):
        """Keep the document as it is now as a version called ``name``."""
        from ...core.video_mode import versions as V
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        try:
            row = V.keep(self._mode_dir(), self._doc, name)
        except OSError as e:
            return {"ok": False, "problems": ["The version could not be written: %s" % e]}
        return {"ok": True, "version": row, "versions": V.listing(self._mode_dir(), self._doc)}

    @rpc
    def edit_version_rename(self, vid, name):
        from ...core.video_mode import versions as V
        if self._doc is None:
            return {"ok": False}
        try:
            ok = V.rename(self._mode_dir(), vid, name)
        except OSError:
            ok = False
        return {"ok": ok, "versions": V.listing(self._mode_dir(), self._doc)}

    @rpc
    def edit_version_remove(self, vid):
        from ...core.video_mode import versions as V
        if self._doc is None:
            return {"ok": False}
        return {"ok": V.remove(self._mode_dir(), vid), "versions": V.listing(self._mode_dir(), self._doc)}

    @rpc
    def edit_version_restore(self, vid):
        """Version ``vid`` put back as the document: one more undo step, so going back can itself be undone. Refused
        in plain words when the version no longer checks (a picture file it uses has gone from the mode's folder)."""
        from ...core.video_mode import versions as V
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        rec = V.load(self._mode_dir(), vid)
        if rec is None:
            return {"ok": False, "problems": ["That version is no longer in the mode's folder."]}
        doc = copy.deepcopy(rec["doc"])
        doc["id"] = self._doc.get("id", doc.get("id"))        # the mode is the folder it is in, whatever it was called
        if doc == self._doc:
            return {"ok": False, "problems": ["The mode is already as that version has it."]}
        missing = [pc.get("id") for pc in (doc.get("assets") or {}).get("pictures") or []
                   if pc.get("file") and not os.path.isfile(os.path.join(self._mode_dir(), pc["file"]))]
        r = self.edit_commit(doc, "Go back to: " + V.label(V._row(rec)))
        if r.get("ok"):
            r["doc"] = self._doc
            r["versions"] = V.listing(self._mode_dir(), self._doc)
            if missing:
                r["notes"] = (["These pictures' files are no longer in the mode's folder, so they show as "
                               "placeholders until they are brought in again: " + ", ".join(missing[:8])]
                              + list(r.get("notes") or []))
        return r

    @rpc
    def edit_preset(self, name):
        """PAD-1666: style preset ``name`` on the whole HUD and feel (core/video_mode/feel.py apply_preset), saved as
        one undo step like any change. Returns the editor's reply with the document."""
        from ...core.video_mode import feel as FEEL
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        if name not in FEEL.STYLE_PRESETS:
            return {"ok": False, "problems": ["There is no style preset called %s." % name]}
        r = self.edit_commit(FEEL.apply_preset(self._doc, name), "Style: " + FEEL.STYLE_PRESETS[name]["label"])
        if r.get("ok"):
            r["doc"] = self._doc
        return r

    @rpc
    def edit_commit(self, doc, label=""):
        """One change made in the editor: the whole document after it. Checked, saved (there is no save button)
        and kept as one undo step. Refused, with every reason, when it does not check or compile; the page then
        puts its copy back."""
        from ...core.video_mode import compiler as C
        _, _, D, _ = _mods()
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        try:
            doc = D.migrate(doc)
        except ValueError as e:
            return {"ok": False, "problems": list(getattr(e, "problems", None) or [str(e)])}
        probs = D.check(doc)
        if not probs:
            comp = self._compile(doc)
            probs = [] if comp.ok else comp.problems
            # PAD-1671: a mode that already does not compile (a file bigger than a machine holds, brought in or
            # written by hand) can still be changed, or it could never be cut down to fit: the change is kept and
            # the reply says what is still wrong. A mode that compiles is never let slip into one that does not.
            if probs and not self._compile(self._doc).ok:
                probs = []
        if probs:
            return {"ok": False, "problems": probs[:12], "doc": self._doc}
        assets_changed = (doc.get("assets") or {}) != (self._doc.get("assets") or {})
        self._doc = doc
        if not self._save(str(label or "Change")[:80]):
            return {"ok": False, "problems": ["The change was not saved."], "doc": self._doc}
        return self._edit_reply(self._doc, assets_changed=assets_changed)

    @rpc
    def edit_add_phase(self, kind):
        """The phase picker (PAD-1662): a ``kind`` phase added to the mode, already playable: its things, pictures
        (placeholder art drawn into the mode's art folder), values and HUD parts, its card last in the storyboard.
        Saved as one undo step; the reply carries the document and the new phase's index."""
        from ...core.video_mode import kinds as K, compiler as C
        _, _, D, _ = _mods()
        if self._doc is None:
            return {"ok": False, "problems": ["Pick a video mode first."]}
        if kind not in K.KINDS:
            return {"ok": False, "problems": ["There is no game kind called %s." % kind]}
        doc, pid, art = K.add_phase(self._doc, kind)
        probs = D.check(doc)
        if not probs:
            K.write_files(self._mode_dir(), doc, art)
            comp = C.compile_doc(doc, self._mode_dir(), words=self._words())
            probs = [] if comp.ok else comp.problems
        if probs:
            return {"ok": False, "problems": probs[:12]}
        self._doc = doc
        if not self._save("Add a %s phase" % K.KINDS[kind]["label"].lower()):
            return {"ok": False, "problems": ["The change was not saved."]}
        out = self._edit_reply(self._doc, with_doc=True, assets_changed=True)
        out["phase"] = [p["id"] for p in doc["phases"]].index(pid)
        return out

    def _edit_move(self, which, pos=None):
        _, _, D, _ = _mods()
        if self._doc is None or self._hist is None:
            return {"ok": False}
        was = self._hist.pos
        if which == "goto":
            try:
                pos = int(pos)
            except (TypeError, ValueError):
                return {"ok": False}
            label = "%d steps" % abs(pos - was)
            doc = self._hist.goto(self._doc, pos)
        else:
            label = self._hist.undo_label() if which == "undo" else self._hist.redo_label()
            doc = self._hist.undo(self._doc) if which == "undo" else self._hist.redo(self._doc)
        if doc is None:
            return {"ok": False}
        assets_changed = (doc.get("assets") or {}) != (self._doc.get("assets") or {})
        try:
            D.save(self._doc_path(), doc)
        except (ValueError, OSError) as e:
            # a step that no longer leads to a document that checks: step back over it and say so
            self._hist.goto(doc, was)
            return {"ok": False, "problems": list(getattr(e, "problems", None) or [str(e)])}
        self._doc = doc
        self._saved = copy.deepcopy(doc)
        self._hist_state()
        self.set(report=None, written="")
        self._paint()
        out = self._edit_reply(doc, with_doc=True, assets_changed=assets_changed)
        out["label"] = label
        return out

    @rpc
    def edit_undo(self):
        """One step back. Returns the document and its pack, or {"ok": False} at the start of the history."""
        return self._edit_move("undo")

    @rpc
    def edit_redo(self):
        return self._edit_move("redo")

    @rpc
    def phase_template(self, doc, kind):
        """PAD-1664, the storyboard's Add a phase: ``doc`` (the page's copy) with a new playable phase of game kind
        ``kind`` and the placeholder things it needs. Nothing is saved: the page wires the phase into the flow and
        commits the whole change as one step."""
        from ...core.video_mode import kinds as K
        _, _, D, _ = _mods()
        try:
            doc = D.migrate(doc)
            if kind in K.KINDS and self._doc is not None:
                # PAD-1662: a kind of the catalog drops in its own starter, playable at once with its placeholder
                # art drawn into the mode's folder (pictures nothing names are harmless if the page does not commit)
                new, _, art = K.merge_starter(doc, kind)
                K.write_files(self._mode_dir(), new, art)
            else:
                new = D.phase_template(doc, str(kind or ""))
        except ValueError as e:
            return {"ok": False, "problems": list(getattr(e, "problems", None) or [str(e)])}
        return {"ok": True, "doc": new, "phase": new["phases"][-1]["id"]}


TAB = VideoModesTab
