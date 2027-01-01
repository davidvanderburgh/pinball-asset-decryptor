"""Replace Video tab: a searchable list of the video files in the project
folder, each a slot the user can assign a replacement clip to, with the
Original and Replacement side by side.  Nothing is written here: picks live
in the folder's ``.staged_changes.json`` sidecar and the Write flow applies
them (``pending_video_assignments``).

A port of the Tk tab (gui/main_window.py ``_build_video_tab`` and the
``_video_*`` methods it wires, the shared Replace-tab helpers it calls, and
gui/video_quality_dialog.py).  The Tk-free logic lives in
``webui/video_helpers.py``; status: docs/plans/web_ui_tabs/video.md.

Store namespace ``video``:
  search, change_filter, trim, no_conversion   the Tk variables (exported)
  rows       every slot, in scan order: {rel, name, dir, len, res, fmt,
             fmt_bad, aud, rep, rep_cls, conv, conv_cls}
  view       indices into rows: the filtered + sorted list on screen
  sort       {key, desc}
  status     "12 of 99 slots changed  (4 shown)" (+ "still checking…")
  empty      the text over an empty list; scanning: a scan is running
  preview    {rel, orig: pane, rep: pane, note: {text, kind}, can_clear}
  play       {side, seq}: start that pane once it is loaded
  stop_seq   bumped to stop both panes (tab change, picker opening)
  quality    the "Check the videos on a card" report window
  best_quality  the "Best quality" option (exported)
  best       the "Best quality…" window (webui/video_best.py)
  gpu        the "Use graphics card" option (this PC's, not the project's)
  gpu_ok     whether this PC has a card that can: None until it was tested
  gpu_tip    its tooltip
  widths     {column key: px} the columns the user dragged (settings.json
             column_widths["video_cols"]); the rest fit their content
  compare    {open, max, tiles: [{id, rel, side, sides, pane, look}]}: the
             Compare view's players (PAD-440), each with its colour steps
  report_busy  the compare report CSV is being made (PAD-812)

A row's RANDOM CLIPS (PAD-446): more clips for one slot, the game playing
one of them at random each time it plays the slot's clip.  Kept in the
sidecar's ``video_variants`` ({rel: [file, ...]}); which slots can have them
is the plugin's answer (``Manufacturer.video_variants_offer``), asked once
per scan off the UI thread.
"""

import csv
import logging
import os
import queue as queue_mod
import threading
import time
from dataclasses import replace

from .. import compat
from ..shellx_common import reveal_menu_label, reveal_picked
from ...core import build_encoder, clip_maker, still_clip
from ...core.video import find_ffmpeg
from ...core.video_slots import (LENGTH_FULL, LENGTH_LOOP, LENGTH_STOCK,
                                 LENGTH_STRETCH, asis_conflict,
                                 asis_conflicts, length_seconds,
                                 pristine_slot)
from .. import look_switches, see_in_game
from ..live_extract import WAITING, LiveExtractMixin
from .. import video_helpers as vh
from ..clip_cut import ClipCutMixin
from ..cutting_room import CuttingRoomMixin
from ..video_record import VideoRecordMixin
from ..cutout import ClipCutoutMixin
from ..still_clip import StillClipMixin
from ..clip_maker_ui import ClipMakerMixin
from ..film_draft import FilmDraftMixin
from ..clip_own_sound import OwnSoundMixin
from ..clip_hover import ClipHoverMixin
from ..colour_save import ColourSaveMixin
from ..sharpen_ui import SharpenMixin
from ..video_full_frame import FullFrameMixin
from ..picture_index import ContentSearchMixin
from ..video_best import BEST_TIP, BestQualityMixin, image_words
from ..video_modes import ModesMixin
from ..video_undo import UndoMixin, undoable
from .base import TabService, rpc
from ..testcard_tags import TestTagMixin
from ..list_pick import ListPickMixin

log = logging.getLogger(__name__)

_LABEL = "Replace Video"          # MainWindow._REPLACE_LABELS["video"]


def _length_ok(choice):
    """A per-clip length choice worth keeping from a sidecar."""
    return choice in (LENGTH_STOCK, LENGTH_FULL, LENGTH_LOOP,
                      LENGTH_STRETCH) or bool(
        length_seconds(choice))


def _variants_from(raw, by_rel):
    """A sidecar's ``video_variants`` as ``{rel: [file, ...]}``, for the
    slots this scan found (PAD-446)."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for rel, files in raw.items():
        if rel in by_rel and isinstance(files, (list, tuple)):
            keep = [f for f in files if isinstance(f, str) and f.strip()]
            if keep:
                out[rel] = keep
    return out


def _clock(seconds):
    """*seconds* as the players show it: 0:03, 4:56."""
    s = int(round(seconds or 0))
    return "%d:%02d" % (s // 60, s % 60)


def _gap_words(mine, stock):
    """PAD-1232: how a *mine*-second replacement compares with the
    *stock*-second clip it replaces, for the Vs stock column: "−0.25 s •
    2.5% slower" (the speed change that would make it run exactly as
    long), "same length" within a frame or two."""
    from ...core.video import speed_words
    diff = mine - stock
    if abs(diff) < 0.05:
        return "same length"
    n = abs(diff)
    size = (("%.2f s" % n) if n < 10 else ("%.1f s" % n) if n < 60
            else _clock(n))
    return "%s%s • %s" % ("−" if diff < 0 else "+", size,
                              speed_words(mine, stock))


def _length_key(choice):
    """The row menu's name for a clip's length choice."""
    if choice is None:
        return "box"
    return "custom" if length_seconds(choice) else choice
_SCAN_LABEL = "Video"             # MainWindow._SCAN_LABELS["video"]

NO_PROJECT_TEXT = "Set the project folder on the Extract tab, then click Scan."
COMPARE_MAX = 4                   # clips side by side in Compare (PAD-440)
NO_PROJECT_MIRROR = "(no project yet — extract into one on the Extract tab)"
# a game's own clip with its color profile attached: Compare's title for it
# (PAD-336, PAD-448)
STOCK_COLOURED = "With its color profile"
# PAD-462: and the main Replacement player's words for it, which stays empty
GPU_TIP = ("Converts replacement clips on an NVIDIA graphics card, which is "
           "faster. Clips the card can't match still use the processor. Off "
           "by default.\n\nIf a clip plays black on the machine, untick this "
           "and write again: every clip the card made is converted again on "
           "the processor.")
# the same, on the games it is on for (_gpu_default)
GPU_TIP_ON = ("Converts replacement clips on an NVIDIA graphics card, which "
              "is faster. Clips the card can't match still use the processor. "
              "On by default.\n\nIf a clip plays black on the machine, untick "
              "this and write again: every clip the card made is converted "
              "again on the processor.")
NO_GPU_TIP = ("Converts replacement clips on an NVIDIA graphics card. This "
              "computer has none that works with ffmpeg, so clips are "
              "converted on the processor.")
STOCK_ON_ORIG = ("no replacement assigned: the game's own clip, its color "
                 "profile is on the Original player")


class VideoTab(OwnSoundMixin, FilmDraftMixin, ClipCutoutMixin, StillClipMixin, ClipMakerMixin, VideoRecordMixin, CuttingRoomMixin, ClipCutMixin, ClipHoverMixin, LiveExtractMixin, TestTagMixin, ListPickMixin, ColourSaveMixin, ModesMixin, BestQualityMixin, SharpenMixin, FullFrameMixin,
               UndoMixin, ContentSearchMixin, TabService):
    _tc_kind = "video"                # PAD-1279: a TEST tick puts the row on the test card

    def _tc_project(self):
        return self._assets_path()

    def _tc_file(self, rel):
        return self._cs_source(rel)

    ns = "video"
    key = "Replace Video"
    label = "Video"
    group = "Replace"
    icon = "video"
    exports = (
        "pending_video_assignments", "video_trim_var",
        "video_no_conversion_var", "video_search_var",
        "video_change_filter_var", "reveal_video_slot",
        "video_best_quality_var",
    )

    def __init__(self, window):
        super().__init__(window)
        self.video_search_var = self.var("search", "str", "")
        self.video_change_filter_var = self.var("change_filter", "str", "All")
        self.video_trim_var = self.var("trim", "bool", False)
        self.video_no_conversion_var = self.var("no_conversion", "bool", False)
        self.video_best_quality_var = self.var("best_quality", "bool", False)
        # PAD-1532: "Show unused", as on the Audio tab: unticked, the clips the
        # game never plays (Played in: Not played) leave the list; remembered
        # between sessions. The store holds the opposite (hide_unused).
        self.video_hide_unused_var = self.var("hide_unused", "bool", False)
        # PAD-2279: about this PC, so it is kept in its settings and never in
        # the project or a mod pack.
        build_encoder.set_enabled(self._gpu_on())
        self.video_hide_unused_var.set(
            self._pref("video_hide_unused", bool) is True)
        # PAD-1527: "Play sequentially", as on the Audio tab: a clip that plays
        # to its end moves the list on to the next row and plays that; the
        # box comes back as the last session left it
        self.video_play_through_var = self.var("play_through", "bool", False)
        self.video_play_through_var.set(
            self._pref("video_play_through", bool) is True)
        self.video_play_through_var.trace_add(
            "write", lambda *a: self._remember_pref(
                "video_play_through", bool(self.video_play_through_var.get())))
        self._advance_job = None
        self._slots = []                 # [VideoSlot] from the last scan
        self._by_rel = {}                # rel -> VideoSlot
        self._reveal_after_scan = ""     # PAD-1274: a jump waiting on the scan
        self._assign = {}                # rel -> replacement file path
        # recorded picks whose file can't be reached right now, kept in the project (Simon, 2026-12-21)
        self._missing = {}
        self._asis = {}                  # rel -> per-clip as-is override
        self._keep = {}                  # rel (or KEEP_ALL) -> Keep original size (Simon; core/video_sizes.py)
        self._ff_reset()
        self._sh_init()                  # PAD-2290: the clips ticked "Sharpen with AI"
        self._os_init()                  # PAD-2661: the clips' own sound (clip_own_sound.py)
        self._length = {}                # rel -> per-clip length choice
        self._color = {}                 # rel -> per-clip colour switch (PAD-312)
        self._variants = {}              # rel -> [extra clip, ...] (PAD-446)
        # PAD-446: the plugin's {"why", "slots", "max"} for this scan, or None
        # when it offers no random clips at all
        self._var_offer = None
        # the Advanced box (PAD-336): the game's own clips get a switch too,
        # and these are the ones switched on
        self._color_stock = False
        self._stock_on = set()
        # the preview's three switches on the players (PAD-329, PAD-330), as
        # they were left last time (PAD-348)
        self._lsw = look_switches.initial(window, "video")
        # PAD-454 (DragonRR): what each of the two players shows, as a Compare
        # player does: "plain" (its Original / Replacement as it is) or
        # "profile" (With its color profile); None = as the clip is set (the
        # Replacement with its profile when one is attached).  Back to None
        # for another clip, and the Replacement's when its switch moves
        self._pview = {"orig": None, "rep": None}
        self._pview_key = None
        self._color_all = False          # the Color profile tab's "every replaced video"
        self._scan_id = 0
        self._scan_dir = ""
        self._scan_dir_prev = ""
        self._changed = set()
        self._foreign = set()
        self._twins = {}
        self._conv_cache = {}
        # PAD-1232: seconds per file, {(path, size, mtime_ns): seconds}
        self._secs = {}
        self._secs_busy = set()
        self._dims = {}              # Simon (2026-11-21): (path, size, mtime) -> (w, h), with _secs
        self._conv_pass = 0
        self._conv_kick = False
        self._unplayable_warned = set()
        self._current = None
        self._sort = ("#0", False)
        self._change_id = 0
        self._change_running = False
        self._scan_t0 = None
        self._rep_names = {}
        self._rep_names_dir = ""
        self._foreign_notes = {}
        self._rows = []
        self._index = {}                 # rel -> index in _rows
        self._restoring = False
        self._pane_seq = 0
        self._cmp = []                   # the Compare players (PAD-440)
        self._report_busy = False        # the compare report is being made (PAD-812)
        self._cmp_open = False
        self._cmp_ids = 0
        # PAD-448: the players' colour tables still to build ({path: steps}),
        # newest last, and whether a worker is on them
        self._lut_lock = threading.Lock()
        self._gpu_checked = False
        self._lut_want = {}
        self._lut_busy = False
        self._play_seq = 0
        self._stop_seq = 0
        self._sel_seq = 0
        self._running = False
        self._assets_traced = False
        self._q_scan = 0
        self._q_cancel = False
        self._q_clips = []
        self._q_card = ""
        self._m_init()                  # PAD-444: Played in (video_modes.py)
        self._u_init()                  # PAD-453: Undo / Redo (video_undo.py)
        self._m_select_after = []
        self._ci_init()                 # PAD-2285: Search by content
        for v in (self.video_search_var, self.video_change_filter_var,
                  self.video_hide_unused_var):
            v.trace_add("write", lambda *_a: self._refresh_list())
        for v in (self.video_trim_var, self.video_no_conversion_var):
            v.trace_add("write", lambda *_a: self._on_option_var())
        self.set(rows=[], view=[], sort={"key": "#0", "desc": False},
                 status="", arrived="", empty=NO_PROJECT_TEXT, scanning=False,
                 ffmpeg_missing=False, project="", project_text=
                 NO_PROJECT_MIRROR, can_clear=False, running=False,
                 trim_enabled=True, trim_tip="", quality_report=False,
                 stern=False, preview=self._empty_preview(),
                 play={"side": None, "seq": 0}, stop_seq=0,
                 select={"rels": [], "seq": 0},
                 quality=self._quality_state(open_=False),
                 best_tip=BEST_TIP, best_supported=False,
                 gpu=self._gpu_on(), gpu_ok=None, gpu_tip=self._gpu_tip(),
                 words=image_words(None),
                 color_offered=False, color_stock=False,
                 compare={"open": False, "max": COMPARE_MAX, "tiles": []},
                 widths=self._saved_widths(), var_share=False,
                 report_busy=False)
        threading.Thread(target=vh.prune_cache, daemon=True,
                         name="video-cache-prune").start()

    # ==================================================================
    # manufacturer / show / running
    # ==================================================================
    def on_manufacturer(self, mfr):
        """apply_manufacturer's video part: a clean slate, the Trim
        tooltip's per-plugin note, and "Check card…" for the plugins that
        advertise video_quality_report."""
        self._trace_assets()
        self._hover_stop()
        self.record_close()
        self.clipcut_close()
        self.room_close()
        self.still_close()
        self.mc_close()
        self._cut_end()
        self._fd_end()
        self._scan_id += 1
        self._slots = []
        self._by_rel = {}
        self._assign = {}
        self._missing = {}
        self._asis = {}
        self._keep = {}
        self._ff_reset()
        self._sharp = set()
        self._length = {}
        self._color = {}
        self._color_all = False
        self._color_stock = False
        self._stock_on = set()
        self._scan_dir = ""
        self._ci.forget()
        self._changed = set()
        self._foreign = set()
        self._twins = {}
        self._conv_cache = {}
        # a report still reading the last manufacturer's card is dropped
        self._q_cancel = True
        self._q_scan += 1
        self._q_clips = []
        self._set_scan_ui(False, log_it=False)
        self._clear_preview()
        self._m_reset()
        self._u_reset()
        from ...core import film_draft, video_sizes
        try:
            note = (mfr.video_length_note() or "").strip()
        except Exception:                                   # noqa: BLE001
            note = ""
        caps = mfr.capabilities
        self.set(
            trim_tip=("When on, a replacement longer or shorter than the "
                      "original clip is trimmed or padded to the original "
                      "length during the re-encode. When off, the "
                      "replacement's own length is kept."
                      + (("\n\n" + note) if note else "")),
            quality_report=bool(getattr(caps, "video_quality_report", False)),
            best_supported=bool(getattr(caps, "video_source_search", False)),
            best_size=video_sizes.frame_cost(mfr) is not None,         # PAD-2440
            film_drafts=film_draft.offered(mfr),                       # PAD-2468
            full_frame=None,
            # parity: Video extras (scenes, modes, themes) read the Stern game program
            stern=getattr(mfr, "key", "") == "stern",
            # PAD-2127: a Stern card is a "card"; any other maker's an image.
            words=image_words(mfr), best_tip=image_words(mfr)["best_tip"],
            quality=self._quality_state(open_=False))
        build_encoder.set_enabled(self._gpu_on())
        self.set(gpu=self._gpu_on(), gpu_tip=self._gpu_tip())
        self._b_cancel = True
        self._b_run += 1
        self._b_rows = []
        self.set(best=self._best_state(open_=False))
        self._refresh_list()
        self._update_project()

    def on_show(self):
        """<<NotebookTabChanged>> for Replace Video: the ffmpeg banner, the
        project folder defaulted from Extract, and the auto-scan."""
        self._tc_publish()           # PAD-1279: the TEST column
        self._refresh_ffmpeg_warning()
        self._default_assets_from_extract()
        self._update_project()
        self._maybe_rescan()
        self._full_frame_async()            # PAD-2440: a Scenes tab revert drops it
        if self._m_seen_changed():          # PAD-827: an Emulate run saw clips since
            self._refresh_list()
        self.publish_look()

    # -- As on the machine on the players (PAD-329) ------------------------
    def publish_look(self):
        """The colour steps the two players draw through: the Color profile
        tab's profiles change elsewhere, so this is worked out again whenever
        the tab shows, a row loads, or a switch moves."""
        offered = self._per_file_colour()
        sw = dict(self._lsw)
        look = {"offered": offered, "on": any(sw.values()), "sw": sw, "parts": None,
                "orig": [], "rep": [], "lut": {"orig": None, "rep": None},
                "views": {"orig": None, "rep": None}}
        with self._lut_lock:
            self._lut_want.clear()
        folder = self._assets_path()
        rel = self._current
        switch = self._color_state(rel) if rel else None
        if offered and folder and os.path.isdir(folder):
            try:
                from ...core import colour_profile
                look["parts"] = colour_profile.preview_parts(folder)
            except Exception:                           # noqa: BLE001
                log.exception("preview parts")
            look["views"] = self._pane_views(folder, rel, switch)
        if offered and look["on"] and folder and os.path.isdir(folder):
            try:
                from ...core import colour_profile
                kw = dict(overlay_on=sw["overlay"], files_on=sw["files"],
                          screen_on=sw["screen"], rel=rel)
                own, done = self._own_colours(), {}
                prev = (self.get("look") or {}).get("lut") or {}
                for side, (part, on) in self._pane_sources(
                        switch, look["views"]).items():
                    if on not in done:
                        done[on] = (
                            colour_profile.video_look(folder, on, own, **kw),
                            colour_profile.video_look_exact(folder, on, own,
                                                            **kw))
                    steps, exact = done[on]
                    look[side] = steps[part]
                    look["lut"][side] = self._lut(exact[part], prev.get(side))
            except Exception:                           # noqa: BLE001
                log.exception("video machine look")
        if look != self.get("look"):
            self.set(look=look)
        if self._cmp_open:
            self._cmp_steps()
            self._cmp_publish()

    def _pane_views(self, folder, rel, switch):
        """Each player's Original / With its color profile switch (PAD-454):
        ``{side: {"plain", "view", "name", "on", "stock"} or None}``.  On a
        player with a clip when the clip has a color profile to show (its
        own, else the project's individual files one), attached or not:
        "plain" is the word for the player as it is, "view" which of the
        two is on show, "name" the profile's, "on" whether it is attached,
        "stock" a game's own clip on the Replacement player (never since
        PAD-462; the page still reads it).

        PAD-462 (DragonRR): the player of the file the profile is on (the
        Replacement, else for a game's own clip the Original) opens on With
        its color profile while it is attached, and turns to it when the
        Colors bar changes the profile (``profile_shown``); the other opens
        as it is.  Either is the user's to turn after that."""
        key = (rel, switch, self._assign.get(rel) if rel else None)
        if key != self._pview_key:
            old = self._pview_key
            if old is None or old[0] != rel or not (key[2] and old[2]):
                # the Original is the file the profile is on when the slot
                # has no replacement: it follows the switch then
                self._pview["orig"] = None
            self._pview["rep"] = None
            self._pview_key = key
        out = {"orig": None, "rep": None}
        if not rel:
            return out
        try:
            from ...core import colour_profile
            prof = colour_profile.asset_resolver(folder)("videos", rel)
        except Exception:                               # noqa: BLE001
            log.exception("video player views")
            prof = None
        pv = self.get("preview") or {}
        if prof is None or pv.get("rel") != rel:
            return out
        mine = self._profile_side(rel)
        for side in ("orig", "rep"):
            pane = pv.get(side) or {}
            if not pane.get("path"):
                continue
            out[side] = {"plain": pane.get("title") or "Original",
                         "name": prof.name or "", "on": bool(switch),
                         "stock": False,
                         "view": self._pview[side] or (
                             "profile" if side == mine and switch
                             else "plain")}
        return out

    def _profile_side(self, rel):
        """The player of the file *rel*'s color profile is on (PAD-462): its
        Replacement, else (a game's own clip) its Original."""
        return "rep" if rel and self._assign.get(rel) else "orig"

    def profile_shown(self, rels):
        """PAD-462 (DragonRR): the Colors bar changed the color profile of
        *rels*: the clip on the players, if it is one, is shown with it
        ("With its color profile" on the player of the file it is on: "the
        user wants to see what they have just done").  The bar redraws the
        players after."""
        rel = self._current
        if not rel or rel not in set(rels or ()):
            return False
        self._pview[self._profile_side(rel)] = "profile"
        return True

    @staticmethod
    def _pane_sources(switch, views):
        """Which of :func:`colour_profile.video_look`'s lists each player
        draws through, and for which Color switch: ``{side: (list,
        switch)}``.  With its color profile is the clip's list with the
        switch on; a Replacement shown as it is, the one with it off; an
        Original shown as it is, its own (PAD-462: a game's own clip is only
        ever on the Original player now)."""
        out = {"orig": ("orig", switch), "rep": ("rep", switch)}
        for side, v in (views or {}).items():
            if not v:
                continue
            if v["view"] == "profile":
                out[side] = ("rep", True)
            elif side == "rep":
                out[side] = ("rep", False)
        return out

    @rpc
    def set_pane_view(self, side, view):
        """One player's Original / With its color profile switch (PAD-454).
        Only that player changes: nothing is attached or detached."""
        if side not in self._pview or view not in ("plain", "profile"):
            return False
        self._pview[side] = view
        self.publish_look()
        return True

    def _own_colours(self):
        """The Scenes gear menu's setting: a clip with no color profile
        attached passes the machine screen by."""
        var = getattr(self.window, "scenes_own_colours_var", None)
        try:
            return False if var is None else bool(var.get())
        except Exception:                               # noqa: BLE001
            return False

    def _lut(self, steps, prev):
        """The colour table a player draws *steps* through (PAD-448: the
        exact maths, colour ranges too): its path once built, ``None`` for
        no steps.  One not built yet is built on a worker and the player
        keeps *prev* meanwhile, so a slider dragged in the Colors bar never
        holds the page up."""
        from ...core import colour_profile
        path = colour_profile.look_lut_path(steps)
        if path is None or os.path.isfile(path):
            return path
        with self._lut_lock:
            self._lut_want.pop(path, None)
            self._lut_want[path] = steps
            if self._lut_busy:
                return prev
            self._lut_busy = True
        threading.Thread(target=self._lut_work, daemon=True,
                         name="video-lut").start()
        return prev

    def _lut_work(self):
        """Build the wanted colour tables, newest first; each one built
        redraws the players, which then find it."""
        from ...core import colour_profile
        while True:
            with self._lut_lock:
                if not self._lut_want:
                    self._lut_busy = False
                    return
                _path, steps = self._lut_want.popitem()
            try:
                colour_profile.build_look_lut(steps)
            except Exception:                           # noqa: BLE001
                log.exception("video color table")
                continue
            self.ctx.loop.post(self.publish_look)

    @rpc
    def set_look_part(self, part, on):
        """One of the preview's three switches: "overlay", "files" or
        "screen" (PAD-330).  Only the players change."""
        if part not in self._lsw:
            return False
        self._lsw[part] = bool(on)
        look_switches.save(self.window, "video", self._lsw)
        self.publish_look()
        return True

    @rpc
    def set_machine_look(self, on):
        """All three switches at once: as on the machine, or the PC's own
        colours."""
        for k in self._lsw:
            self._lsw[k] = bool(on)
        look_switches.save(self.window, "video", self._lsw)
        self.publish_look()
        return True

    def on_running(self, running, mode):
        self._running = bool(running)
        if running:
            self._hover_stop()
        self.set(running=self._running)
        self._update_clear_all()
        self._ci.set_running(running)

    # PAD-2285: Search by content (picture_index.py)
    def _ci_project(self):
        return self._scan_dir if self._slots else ""

    def _ci_files(self):
        return [(s.rel_path, s.abs_path, "video") for s in self._slots]

    def _ci_relist(self):
        if (self.video_search_var.get() or "").strip():
            self._refresh_list()

    def on_close(self):
        self._rec_quit()
        self.clipcut_close()
        self.room_close()
        self._cut_quit()
        self._still_quit()
        self._mc_quit()
        self._fd_end()
        self._hover_stop()
        self._scan_id += 1
        self._conv_pass += 1
        self._q_cancel = True
        self._b_cancel = True
        self._ci.close()

    def _trace_assets(self):
        """Follow the shared project folder (the Tk mirror label).  Done on
        the first manufacturer, once every tab service exists."""
        if self._assets_traced:
            return
        self._assets_traced = True
        try:
            self.window.write_assets_var.trace_add(
                "write", lambda *_a: self._update_project())
        except Exception:                                   # noqa: BLE001
            log.exception("video: tracing the project folder")

    def _assets_path(self):
        try:
            return (self.window.write_assets_var.get() or "").strip()
        except Exception:                                   # noqa: BLE001
            return ""

    def _update_project(self):
        path = self._assets_path()
        self.set(project=path, project_text=path or NO_PROJECT_MIRROR)

    def _is_running(self):
        try:
            return bool(self.window._is_running())
        except Exception:                                   # noqa: BLE001
            return self._running

    def _mfr_key(self):
        return getattr(self.mfr, "key", "") or ""

    def _default_assets_from_extract(self):
        """MainWindow._default_assets_from_extract."""
        if self._assets_path():
            return
        try:
            out = (self.window.extract_output_var.get() or "").strip()
        except Exception:                                   # noqa: BLE001
            out = ""
        if out and os.path.isdir(out):
            self.window.write_assets_var.set(out)

    def _refresh_ffmpeg_warning(self):
        """MainWindow._refresh_video_ffmpeg_warning: re-probe on every visit
        so installing ffmpeg mid-session clears the banner."""
        from ...core import audio as _audio
        _audio._ffmpeg_path = None
        self.set(ffmpeg_missing=not bool(_audio.find_ffmpeg()))

    def _maybe_rescan(self):
        """MainWindow._maybe_rescan_video."""
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_video",
                                      False):
            return
        path = self._assets_path()
        if path and path != self._scan_dir:
            self._scan_async()

    def _tab_present(self):
        mfr = self.mfr
        return bool(mfr is not None and getattr(mfr.capabilities,
                                                "replace_video", False))

    # ==================================================================
    # the cross-tab calls the run logic fans out
    # ==================================================================
    def pending_video_assignments(self, assets_dir):
        """MainWindow.pending_video_assignments: ``(slots_by_rel,
        assignments, trim, no_conversion, asis_overrides)`` for
        *assets_dir*, or None.  Called from the Write worker thread; it
        only reads."""
        mfr = self.mfr
        if mfr is None or not getattr(mfr.capabilities, "replace_video",
                                      False):
            return None
        if not assets_dir:
            return None
        if not vh.same_dir(assets_dir, self._scan_dir or ""):
            return None
        by_rel = {rel: s for rel, s in self._by_rel.items()
                  if rel not in self._m_virtual}
        assignments = {rel: rep for rel, rep in dict(self._assign).items()
                       if rep and rel in by_rel}
        if not assignments:
            return None
        return (by_rel, assignments,
                bool(self.video_trim_var.get()),
                bool(self.video_no_conversion_var.get()),
                {rel: bool(v) for rel, v in dict(self._asis).items()
                 if rel in assignments},
                {rel: v for rel, v in dict(self._length).items()
                 if rel in assignments},
                frozenset(rel for rel in set(self._sharp) if rel in assignments))

    def replacement_folder_mismatches(self, assets_dir):
        """The video part of MainWindow.replacement_folder_mismatches."""
        if not assets_dir:
            return []
        live = [rel for rel, rep in self._assign.items()
                if rep and rel in self._by_rel]
        if not live:
            return []
        scanned = self._scan_dir or self._scan_dir_prev or ""
        if not vh.same_dir(scanned, assets_dir):
            return [("video", len(live), scanned or "(unknown)")]
        return []

    def invalidate_asset_scans(self, rescan_visible=True):
        """The video part of MainWindow.invalidate_asset_scans."""
        if rescan_visible and self._live_invalidate():      # PAD-2280
            return
        if self._scan_dir:
            self._scan_dir_prev = self._scan_dir
        self._scan_dir = ""
        if rescan_visible and self.window.current_tab_key() == self.key:
            self._scan_async()

    def reload_assets_tabs(self):
        """The video part of MainWindow.reload_assets_tabs: forget the scan
        stamp and re-scan against the current folder (every tab present
        for the manufacturer, not only the one on screen)."""
        self.invalidate_asset_scans(rescan_visible=False)
        try:
            self.window._relink_hint_for = None
        except Exception:                                   # noqa: BLE001
            pass
        if self._tab_present():
            self._scan_async()

    def stop_all_preview_playback(self):
        """Stop both preview panes (the page pauses its players), and
        drop a queued "Play sequentially" step (PAD-1527)."""
        self._cancel_advance()
        self._stop_seq += 1
        self.set(stop_seq=self._stop_seq)

    def clear_replace_assignments(self, assets_dir):
        """The video part of MainWindow.clear_replace_assignments: drop
        every pick and wipe the sidecar (keeping what Revert all keeps)."""
        from ...core import staged_changes
        self._assign = {}
        self._missing = {}
        self._asis = {}
        self._keep = {}
        self._ff_reset()
        self._sharp = set()
        self._length = {}
        self._color = {}
        self._color_stock = False
        self._stock_on = set()
        kept = {}
        try:
            from ...plugins.stern import stock_modes
            kept = stock_modes.kept_by_revert_all(
                staged_changes.load(assets_dir))
        except Exception:                                   # noqa: BLE001
            kept = {}
        staged_changes.save(assets_dir, kept)
        self._os_reset()
        self._u_reset()

    def forget_reset(self, assets_dir, kinds):
        """PAD-569 Reset…: forget the picks (and color switches) it resets, so a later save
        of this tab cannot write them back over the sidecar the reset just cleared."""
        if "videos" in kinds:
            self._os_forget()
            self._assign = {}
            self._missing = {}
            self._asis = {}
            self._keep = {}
            self._full = None
            self._length = {}
            self._sharp = set()
            self._variants = {}
        if "colours" in kinds:
            self._color = {}
            self._color_stock = False
            self._stock_on = set()

    def refresh_after_revert(self):
        """The video part of MainWindow.refresh_after_revert."""
        self._changed = set()
        self._foreign = set()
        self._refresh_list()
        if self._slots:
            self._start_change_scan()

    def _reveal_pending(self, scan_id):
        """PAD-1274: the slot a jump asked for while the scan ran."""
        rel = getattr(self, "_reveal_after_scan", "")
        if not rel or self._scan_id != scan_id:
            return
        self._reveal_after_scan = ""
        if rel in self._by_rel:
            self.reveal_video_slot(rel)

    def _show_all(self):
        """No filter hides a row."""
        self.video_search_var.set("")
        self.video_change_filter_var.set("All")
        self.video_hide_unused_var.set(False)
        if self._m_filter:                              # one music mode's clips
            self.set_mode_filter("")
        self._refresh_list()

    def reveal_video_slot(self, rel):
        """MainWindow.reveal_video_slot (the Scenes window): show one slot
        on this tab, clearing any filter that would hide it."""
        self.window.select_tab(self.ns)
        if rel not in self._by_rel:
            # PAD-1274: the tab's first scan is still running (it starts as the
            # tab is shown): show the slot once it has its list
            if self.get("scanning") or not self._slots:
                self._reveal_after_scan = rel
                return True
            return False
        self._reveal_after_scan = ""
        self._pick_reveal(rel)
        i = self._index.get(rel)
        if i is None or i not in set(self.get("view") or []):
            self._show_all()
        self._reselect([rel])
        self._load_track(rel)
        return True

    # ==================================================================
    # scanning
    # ==================================================================
    @rpc
    def scan(self):
        """The Scan button (Cancel scan while one runs)."""
        if self.get("scanning"):
            return self.cancel_scan()
        self._scan_async()
        return True

    @rpc
    def cancel_scan(self):
        """MainWindow._cancel_scan("video")."""
        self._scan_id += 1
        t0, self._scan_t0 = self._scan_t0, None
        if t0 is not None:
            self.log("%s scan canceled after %.1f s."
                     % (_SCAN_LABEL, time.monotonic() - t0), "info")
        self.set(scanning=False, rows=[], view=[],
                 empty="Scan canceled — click Scan to try again.")
        self._rows = []
        self._index = {}
        return True

    def _set_scan_ui(self, active, log_it=True):
        """MainWindow._set_tab_scanning("video", ...)."""
        if active:
            if self._scan_t0 is not None and log_it:
                self.log("%s scan replaced after %.1f s by a newer scan."
                         % (_SCAN_LABEL, time.monotonic() - self._scan_t0),
                         "info")
            self._scan_t0 = time.monotonic()
            if log_it:
                self.log("%s scan started." % _SCAN_LABEL, "info")
            self._rows = []
            self._index = {}
            self.set(scanning=True, rows=[], view=[],
                     empty="Scanning for video files…")
        else:
            t0, self._scan_t0 = self._scan_t0, None
            if t0 is not None and log_it:
                self.log("%s scan finished in %.1f s."
                         % (_SCAN_LABEL, time.monotonic() - t0), "info")
            self.set(scanning=False)

    def _scan_async(self):
        """MainWindow._scan_video_slots_async."""
        from ...core.video_slots import scan_video_slots
        path = self._assets_path()
        self._scan_id += 1
        scan_id = self._scan_id
        self._update_project()
        if not path or not os.path.isdir(path):
            self._slots = []
            self._by_rel = {}
            self._refresh_list()
            self.set(empty=NO_PROJECT_TEXT)
            self._set_scan_ui(False)
            return
        mfr = self.mfr

        def _work():
            try:
                roots = mfr.video_slot_dirs(path) if mfr else None
            except Exception:                               # noqa: BLE001
                roots = None
            try:
                exts = mfr.video_slot_exts(path) if mfr else None
            except Exception:                               # noqa: BLE001
                exts = None
            try:
                keep = mfr.slot_keep_dirs(path) if mfr else ()
            except Exception:                           # noqa: BLE001
                keep = ()
            expected = self._live_expected(path)            # PAD-2280
            try:
                slots = scan_video_slots(path, roots=roots, exts=exts,
                                         keep_dirs=keep,
                                         probe=False)
            except Exception:                               # noqa: BLE001
                slots = []
            slots = self._live_slots(slots, expected)
            if self._scan_id != scan_id:
                return
            # PAD-446: which slots can play one of several clips at random
            # (it may open the card image, so here and not on the UI thread)
            try:
                offer = (mfr.video_variants_offer(
                    path, [sl.rel_path for sl in slots]) if mfr else None)
            except Exception:                               # noqa: BLE001
                offer = None
            if self._scan_id != scan_id:
                return
            self.ctx.loop.post(self._populate_after_scan, slots, scan_id,
                               path, offer)
            self.ctx.loop.post(self._reveal_pending, scan_id)

        if not self._live_take_quiet(scan_id):
            self._set_scan_ui(True)
        threading.Thread(target=_work, daemon=True,
                         name="video-scan").start()

    def _populate_after_scan(self, slots, scan_id, scan_dir, offer=None):
        """MainWindow._populate_video_after_scan."""
        if self._scan_id != scan_id:
            return
        from ...core import staged_changes
        quiet = self._live_populate(slots, scan_id, scan_dir)
        self._set_scan_ui(False)
        self._slots = slots
        self._by_rel = {s.rel_path: s for s in slots}
        self._var_offer = offer if isinstance(offer, dict) else None
        if scan_dir != self._scan_dir:
            staged = self._load_staged(scan_dir)
            self._assign = staged_changes.live_assignments(
                staged.get("video"), self._by_rel)
            self._missing = staged_changes.missing_picks(
                staged.get("video"), self._by_rel)
            self._warn_dropped(staged.get("video"), scan_dir)
            self._restoring = True
            try:
                # A folder that doesn't say is at the default, never the
                # last project's setting.
                self.video_trim_var.set(bool(staged.get("video_trim")))
                self.video_no_conversion_var.set(
                    bool(staged.get("video_no_conversion")))
                self.video_best_quality_var.set(
                    bool(staged.get("video_best_quality")))
                self._asis = {
                    rel: bool(v) for rel, v in
                    (staged.get("video_asis_slots") or {}).items()
                    if rel in self._by_rel}
                self._length = {
                    rel: v for rel, v in
                    (staged.get("video_length_slots") or {}).items()
                    if rel in self._by_rel and _length_ok(v)}
                from ...core.video_sizes import KEEP_ALL, KEEP_KEY, saved_keep
                self._keep = {
                    rel: saved_keep(v) for rel, v in
                    (staged.get(KEEP_KEY) or {}).items()
                    if rel in self._by_rel or rel == KEEP_ALL}
                self._ff_load(staged)
                self._os_load(staged)
                self._sharp = {rel for rel in staged.get("video_sharpen") or ()
                               if rel in self._by_rel}
                self._color = {
                    rel: bool(v) for rel, v in
                    (staged.get("video_color_slots") or {}).items()
                    if rel in self._by_rel}
                self._color_all = bool(staged.get("color_all_videos"))
                self._color_stock = bool(staged.get("video_color_stock"))
                self._stock_on = {rel for rel, v in self._color.items()
                                  if v and not self._assign.get(rel)
                                  and self._color_stock}
                self._color = {rel: v for rel, v in self._color.items()
                               if self._assign.get(rel) or rel in self._missing}
                self._variants = _variants_from(staged.get("video_variants"),
                                                self._by_rel)
                val = staged.get("video_change_filter")
                if val in vh.CHANGE_FILTER_VALUES:
                    self.video_change_filter_var.set(val)
                elif "video_changed_only" in staged:
                    self.video_change_filter_var.set(
                        "Changed" if staged["video_changed_only"] else "All")
                hide = self._pref("video_hide_unused", bool)
                if hide is None:
                    hide = bool(staged.get("video_hide_unused"))
                self.video_hide_unused_var.set(hide)
            finally:
                self._restoring = False
            self._update_trim_enabled()
        else:
            self._assign = {rel: rep for rel, rep in self._assign.items()
                            if rel in self._by_rel}
            self._missing = {rel: rep for rel, rep in self._missing.items()
                             if rel in self._by_rel}
            for rel, rep in list(self._missing.items()):        # its drive is back
                if os.path.isfile(rep):
                    self._assign.setdefault(rel, rep)
                    del self._missing[rel]
            self._asis = {rel: v for rel, v in self._asis.items()
                          if rel in self._by_rel}
            self._length = {rel: v for rel, v in self._length.items()
                            if rel in self._by_rel}
            self._color = {rel: v for rel, v in self._color.items()
                           if rel in self._by_rel}
            self._stock_on = {rel for rel in self._stock_on
                              if rel in self._by_rel}
            self._sharp = {rel for rel in self._sharp if rel in self._by_rel}
            self._variants = {rel: v for rel, v in self._variants.items()
                              if rel in self._by_rel}
        folder_changed = scan_dir != self._scan_dir and not quiet
        self._scan_dir = scan_dir
        self._changed = set()
        self._foreign = set()
        if folder_changed:
            self._clear_preview()
            self._m_reset()
            self._u_reset()
            self._fd_there()                    # a draft of another project closes
        self._ci.kick(self)
        # the modes the card's program names (read once per card; a card read
        # before publishes now, so the rows below carry them)
        self._m_kick(scan_dir)
        self.set(var_share=self._var_offer is not None or bool(self._variants))
        self._refresh_list()
        # Default to the first clip so a poster frame shows on a fresh scan
        # (PAD-444: the row a copy was just made or dropped for, when it is listed)
        view = self.get("view") or []
        after = [r for r in self._m_select_after if r in self._index]
        self._m_select_after = []
        if after and self._index[after[0]] not in view:
            self.video_search_var.set("")
            self._m_filter = ""
            self.video_hide_unused_var.set(False)
            self._refresh_list()
            view = self.get("view") or []
        if after:
            self._reselect(after[:1])
            self._load_track(after[0])
        elif quiet and self._current in self._index:
            pass                            # PAD-2280: it stays, playing or not
        elif view:
            first = self._rows[view[0]]["rel"]
            self._reselect([first])
            self._load_track(first)
        self._start_change_scan()
        listed = getattr(self.window, "picks_listed", None)
        if listed is not None:
            listed()
        self._sh_kick()                     # PAD-2290
        self._probe_metadata_async(scan_id)
        self._screens_async(scan_id, scan_dir)
        self._full_frame_async()
        self._targets_read()                # the Colors bar's Copy count, asked before this tab had opened

    def _load_staged(self, assets_dir):
        """MainWindow._load_staged_changes (plus the replacement-name
        cache every Replace tab reads)."""
        from ...core import staged_changes
        data = staged_changes.load(assets_dir)
        self._rep_names_dir = assets_dir
        self._rep_names = {
            rel: str(name)
            for rel, name in (data.get("replacement_names") or {}).items()
            if isinstance(name, str) and name.strip()}
        return data

    def _remembered_rep_name(self, rel):
        """MainWindow._remembered_rep_name("video", rel)."""
        if not self._scan_dir or not self._rep_names:
            return ""
        if not vh.same_dir(self._scan_dir, self._rep_names_dir or "\0"):
            return ""
        return self._rep_names.get(rel, "")

    def _warn_dropped(self, saved, scan_dir):
        """MainWindow._warn_dropped_assignments("video", ...)."""
        from ...core import staged_changes, staged_originals
        dropped = staged_changes.dropped_assignments(saved, self._by_rel)
        if not dropped:
            return
        any_pending = False
        for rel, path, why in dropped[:6]:
            alt = staged_changes.same_stem_sibling(path)
            hint = ('\n        (a file named "%s" IS in that folder — same '
                    "name, different extension. If that's this clip "
                    "re-exported, re-pick it.)" % alt) if alt else ""
            if staged_originals.snapshot_path(scan_dir, rel):
                self.log(
                    'Note: "%s" already holds its %s replacement (changed on '
                    'disk) — nothing is lost.  But the source file it was '
                    'made from wasn\'t found (%s), so it can\'t be '
                    're-applied until it\'s re-picked:\n        %s%s'
                    % (rel, "video", why, path, hint), "info")
            elif rel in self._by_rel:
                # Simon (2026-12-21): kept in the project, not dropped
                self.log(
                    'The %s replacement for "%s" is kept, but its file can\'t '
                    'be found (%s):\n        %s%s'
                    % ("video", rel, why, path, hint), "warning")
            else:
                any_pending = True
                self.log(
                    'Saved %s replacement for "%s" wasn\'t restored — %s:\n'
                    '        %s%s' % ("video", rel, why, path, hint),
                    "error")
        if len(dropped) > 6:
            self.log("…and %d more saved %s replacement(s) like this."
                     % (len(dropped) - 6, "video"),
                     "error" if any_pending else "info")
        key = os.path.normcase(os.path.normpath(scan_dir or ""))
        if getattr(self.window, "_relink_hint_for", None) != key:
            try:
                self.window._relink_hint_for = key
            except Exception:                               # noqa: BLE001
                pass
            self.log(
                'Moved this project (or the files it points at) to another '
                'PC or drive? Project ▾ → "Relink moved files…" searches a '
                'folder you pick and re-points every one of these at once.',
                "info")

    # ---- PAD-1115: the game's screens that show a clip for a fixed time ----
    def _screens_async(self, scan_id, scan_dir):
        """Read the card's game program on a worker for the screens that show a clip for a fixed time
        (:mod:`.screen_time`), then flag their rows (the Length cell). Stern only; a card that cannot
        be read flags nothing."""
        self._screens = {}
        # parity: screen times are read from a Spike 2 or Spike 3 game program; no other has a reader
        if self._mfr_key() != "stern" or not scan_dir:
            return
        box = {}

        def _work():
            try:
                from ...plugins.stern import screen_time as ST
                box["found"] = ST.project_screens(scan_dir) or {}
            except Exception:                               # noqa: BLE001 - no flags
                box["found"] = {}

        def _poll():
            if self._scan_id != scan_id:
                return
            if "found" not in box:
                self.ctx.loop.after(250, _poll)
                return
            self._screens = box["found"]
            with self.row_batch("rows"):
                for rel, i in list(self._index.items()):
                    slot = self._by_rel.get(rel)
                    if slot is not None and self._screen_of(rel):
                        self._put_row(i, self._row(slot))

        threading.Thread(target=_work, name="video-screens", daemon=True).start()
        self.ctx.loop.after(250, _poll)

    def _screen_of(self, rel):
        """The screens that show *rel*'s clip (its file name is the clip's name), ``[]`` for none."""
        screens = getattr(self, "_screens", None) or {}
        return screens.get(os.path.splitext(os.path.basename(rel))[0]) or []

    def _scr_row(self, rel, s, rep, is_changed):
        """The Length cell's screen-time tag and its words (PAD-1115)."""
        found = self._screen_of(rel)
        if not found:
            return {}
        from ...plugins.stern import screen_time as ST
        clip_s = 0.0
        if s.info is not None and (is_changed or not rep):
            clip_s = float(getattr(s.info, "duration", 0) or 0)
        got = ST.flag(found, clip_s, bool(rep) or is_changed)
        if got is None:
            return {}
        tag, cls, head, lines = got
        return {"scr": tag, "scr_cls": cls, "scr_head": head, "scr_tip": lines}

    # ---- metadata probe (MainWindow._run_probe_pass) -------------------
    def _probe_metadata_async(self, scan_id):
        """MainWindow._probe_video_metadata_async: ffprobe each slot on a
        worker pool; a loop timer drains results in bounded batches.

        The project's probe cache (core.video.PROBE_CACHE_FILE, PAD-797)
        answers first: the slots it still answers for go straight to the
        page, only the misses reach ffprobe, and the cache is written
        back once at the end when a probe filled it (never in a capture
        run).  The cache is read, looked up and saved on the coordinator
        thread, so the loop never waits on a stat or a file."""
        from concurrent.futures import ThreadPoolExecutor, as_completed

        from ...core import video as video_mod
        from ...core.video import backend_for, detect_video_info
        pending = [s for s in self._slots
                   if s.info is None and backend_for(s.abs_path) is None]
        if not pending:
            return
        folder = self._scan_dir
        q = queue_mod.SimpleQueue()
        done = threading.Event()

        def _coordinator():
            cache, changed = {}, False
            try:
                cache = video_mod.load_probe_cache(folder) if folder else {}
                misses = []
                for s in pending:
                    if self._scan_id != scan_id:
                        return
                    hit = (video_mod.probe_cache_lookup(cache, s.rel_path,
                                                        s.abs_path)
                           if cache else None)
                    if hit is not None:
                        q.put((s.rel_path, hit))
                    else:
                        misses.append(s)
                if not misses:
                    return
                workers = min(8, (os.cpu_count() or 4))
                with ThreadPoolExecutor(max_workers=workers) as ex:
                    futs = {ex.submit(detect_video_info, s.abs_path): s
                            for s in misses}
                    for fut in as_completed(futs):
                        if self._scan_id != scan_id:
                            for f in futs:
                                f.cancel()
                            return
                        try:
                            info = fut.result()
                        except Exception:                   # noqa: BLE001
                            info = None
                        slot = futs[fut]
                        if video_mod.probe_cache_store(
                                cache, slot.rel_path, slot.abs_path, info):
                            changed = True
                        q.put((slot.rel_path, info))
            except Exception:                               # noqa: BLE001
                pass
            finally:
                if changed and folder:
                    video_mod.save_probe_cache(folder, cache)
                done.set()

        def _drain():
            if self._scan_id != scan_id:
                return
            with self.row_batch("rows"):
                for _ in range(500):
                    try:
                        rel, info = q.get_nowait()
                    except queue_mod.Empty:
                        break
                    self._apply_meta(scan_id, rel, info)
            if not (done.is_set() and q.empty()):
                self.ctx.loop.after(100, _drain)

        threading.Thread(target=_coordinator, daemon=True,
                         name="video-probe").start()
        self.ctx.loop.after(100, _drain)

    def _apply_meta(self, scan_id, rel, info):
        """MainWindow._apply_video_meta."""
        if self._scan_id != scan_id:
            return
        slot = self._by_rel.get(rel)
        if slot is None:
            return
        slot.info = info
        slot.probed = True
        self._warn_unplayable(rel, slot)
        if rel == self._current:
            self._update_note(rel)
        i = self._index.get(rel)
        if i is not None:
            self._put_row(i, self._row(slot))
        self._m_meta(rel)
        if rel in self._sharp:              # PAD-2290: its size is known now
            self._sh_kick()
        if rel == self._current:
            self._sh_publish()
        if self._assign.get(rel) and not self._conv_kick:
            # its Convert answer can be worked out properly now
            self._conv_kick = True
            self.ctx.loop.after(300, self._conv_kicked)

    def _conv_kicked(self):
        self._conv_kick = False
        self._probe_conv_async()

    def _warn_unplayable(self, rel, slot):
        """MainWindow._warn_unplayable_slot."""
        why = vh.slot_unplayable(self._mfr_key(), slot)
        if not why:
            return
        key = (self._scan_dir, rel)
        if key in self._unplayable_warned:
            return
        self._unplayable_warned.add(key)
        self.log(
            'Video slot "%s" currently holds a clip that %s — on the machine '
            'it will play its sound over a black picture. Assign a good '
            'replacement (or revert the slot) before building.' % (rel, why),
            "error")

    # ---- change diff (MainWindow._start_change_scan("video")) ---------
    def _start_change_scan(self):
        from ...core import checksums, staged_originals
        path = self._assets_path()
        rels = [s.rel_path for s in self._slots]
        self._change_id += 1
        change_id = self._change_id
        # (PAD-2280: a running Extract writes these files; it is asked at its end)
        if (not path or not os.path.isdir(path) or not rels
                or self._live_on()):
            self._changed = set()
            self._foreign = set()
            self._twins = {}
            self._mark_change_scan(False)
            return
        self._mark_change_scan(True)
        # PAD-444: a mode's own copy is the project's file, not the card's
        copies = {r.get("rel") for r in self._m_records() if r.get("state") != "shared"}

        def _work():
            from ...core import folder_match
            foreign, twins = set(), {}
            try:
                baseline = checksums.read_baseline_any(path)
                rel_set = set(rels)
                snaps = {r for r in staged_originals.snapshot_rels(path)
                         if r in rel_set}
                to_hash = [r for r in rels if r not in snaps]
                changed = snaps | checksums.changed_rels(
                    path, [r for r in to_hash if r not in copies],
                    baseline=baseline)
                if baseline:
                    foreign, twins = folder_match.foreign_twins(
                        [r for r in rels if r not in copies], baseline)
            except Exception:                               # noqa: BLE001
                changed = set()

            def _apply():
                if self._change_id != change_id:
                    return
                self._changed = set(changed)
                self._foreign = set(foreign)
                self._twins = dict(twins)
                self._change_running = False
                self._note_foreign(path, foreign, twins)
                self._refresh_list()
                if self._current:
                    self._reload_rep_pane(self._current)
            self.ctx.loop.post(_apply)

        threading.Thread(target=_work, daemon=True,
                         name="video-changes").start()

    def _mark_change_scan(self, running):
        """MainWindow._mark_change_scan: the count line wears the
        "still checking…" tail while the diff runs."""
        self._change_running = bool(running)
        text = self.get("status") or ""
        has = text.endswith(vh.CHANGE_SCAN_NOTE)
        if running and text and not has:
            self.set(status=text + vh.CHANGE_SCAN_NOTE)
        elif not running and has:
            self.set(status=text[:-len(vh.CHANGE_SCAN_NOTE)])

    def _note_foreign(self, assets_path, foreign, twins):
        """MainWindow._note_foreign_slots("video", ...)."""
        key = os.path.normcase(os.path.normpath(assets_path or ""))
        if self._foreign_notes.get(key) == len(foreign):
            return
        self._foreign_notes[key] = len(foreign)
        if not foreign:
            return
        shown = ", ".join(sorted(foreign)[:3])
        if len(foreign) > 3:
            shown += ", and %d more" % (len(foreign) - 3)
        self.log(
            "%s: %d file(s) in this folder aren't part of this extract (%s). "
            "They are listed here, but nothing on the card matches them so a "
            "build can't use them — usually files copied in from a different "
            "extract, or a mod pack built from a different card (importing "
            "that pack again takes them back out)."
            % (_SCAN_LABEL, len(foreign), shown), "warning")
        twins = twins or {}
        if twins:
            rel = sorted(twins)[0]
            self.log(
                "%s: %d of them are named like one of the card's files but "
                "are a different file type (%s where the card has %s), so "
                "they sit beside their slot instead of in it. Keep your files "
                "in a folder of their own and use \"Replace from folder…\": "
                "it matches names whatever the file type."
                % (_SCAN_LABEL, len(twins), os.path.basename(rel),
                   os.path.basename(twins[rel])), "warning")

    def _slot_changed_on_disk(self, rel):
        """MainWindow._slot_changed_on_disk("video", rel)."""
        if rel in self._changed:
            return True
        from ...core import staged_originals
        return staged_originals.snapshot_path(self._scan_dir, rel) is not None

    def _changed_cell(self, rel):
        """MainWindow._changed_on_disk_cell("video", rel)."""
        name = self._remembered_rep_name(rel)
        return "✓ changed on disk (%s)" % name if name else "✓ changed on disk"

    def _rep_pane_empty_text(self, rel, default):
        """MainWindow._rep_pane_empty_text("video", rel, default)."""
        from ...core import staged_originals
        follow = self._m_follow_text(rel)
        if follow:
            return follow
        if rel is None or not self._slot_changed_on_disk(rel):
            return default
        if rel in self._foreign:
            twin = self._twins.get(rel)
            if twin:
                fix = ("keep your files in a folder of their own and use "
                       "\"Replace from folder…\" above, which matches names "
                       "whatever the file type." if twin in self._by_rel else
                       "extract the card again into a fresh folder, keep your "
                       "files in a folder of their own, and use \"Replace "
                       "from folder…\" there, which matches names whatever "
                       "the file type.")
                return ("this file is not part of this extract. The card's "
                        "file is %s and this one is %s: a file dropped into "
                        "the project folder only counts under the card's "
                        "exact name, file type included, so the next build "
                        "cannot use it. Instead, %s"
                        % (os.path.basename(twin), os.path.basename(rel),
                           fix))
            return ("this file is not part of this extract — nothing on the "
                    "card matches its name, so the next build cannot put it "
                    "anywhere. Files copied in from a different extract do "
                    "this (a scene picture's or glyph's name ends in a "
                    "fingerprint of the card it came from, so a copy from "
                    "another card, or from one already built with changes, "
                    "is named differently), and so does a mod pack made from "
                    "an older extract. Use \"Transfer Mods to New Version\" on "
                    "the Mod Pack tab to carry changes over by content instead "
                    "of by name.")
        if staged_originals.snapshot_path(self._scan_dir, rel):
            return default
        return ("already changed on disk — the change is on the left, and it "
                "is what the next build puts on the card. No original was "
                "saved for this slot.")

    # ==================================================================
    # the list
    # ==================================================================
    def _stock_path(self, rel):
        """MainWindow._video_stock_path."""
        from ...core import staged_originals
        if not rel:
            return None
        return staged_originals.snapshot_path(self._scan_dir, rel)

    def _trim_for(self, rel):
        """Whether *rel* is matched to a length: its own Length choice,
        else the Trim / pad box."""
        choice = self._length.get(rel)
        if choice is None:
            return bool(self.video_trim_var.get())
        return choice != LENGTH_FULL

    def _length_cell(self, rel, length):
        """The Length column, with a clip's own length choice after it."""
        choice = self._length.get(rel)
        if choice is None or not self._assign.get(rel):
            return length
        secs = length_seconds(choice)
        word = ("%g s" % secs if secs else
                {LENGTH_STOCK: "stock", LENGTH_LOOP: "loop",
                 LENGTH_STRETCH: "speed"}.get(choice, "full"))
        return "%s • %s" % (length, word)

    def _asis_for(self, rel):
        """MainWindow._video_asis_for."""
        flag = self._asis.get(rel)
        if flag is None:
            return bool(self.video_no_conversion_var.get())
        return bool(flag)

    def _goes_asis(self, rel, path):
        """Whether *path* really goes on as it is: a clip bigger than its slot is converted all the same where that
        is known to go wrong, unless Keep original size is ticked (PAD-2421, core/video_sizes.oversized_asis)."""
        if not self._asis_for(rel):
            return False
        slot = self._by_rel.get(rel)
        mine = self._dims_of(path)
        if slot is None or not mine or not getattr(self.mfr, "VIDEO_BIGGER_RISK", None):
            return True
        from ...core import video_sizes
        stock = self._stock_dims(slot)
        return not (video_sizes.bigger(mine, stock) and not video_sizes.keeps_own(
            video_sizes.keep_of(self._keep, rel, False)))

    def _conv_key(self, rel, path):
        """MainWindow._video_conv_key, plus whether the slot's own clip has
        been probed yet: an answer worked out before the metadata pass
        reached the slot compares against nothing and says "Re-encode" for
        a clip that would repackage (the Tk cache kept that answer)."""
        try:
            st = os.stat(path)
            ident = (st.st_size, st.st_mtime_ns)
        except OSError:
            ident = (0, 0)
        slot = self._by_rel.get(rel)
        return (rel, path, ident, self._goes_asis(rel, path),
                self._trim_for(rel),
                bool(slot is not None and slot.info is not None))

    def _conv_cached(self, rel, path):
        """MainWindow._video_conv_cached."""
        if not path:
            return ""
        return self._conv_cache.get(self._conv_key(rel, path), "…")

    def _conv_cell(self, rel, path):
        """MainWindow._video_conv_cell."""
        text = self._conv_cached(rel, path)
        if text and self._asis.get(rel) is not None:
            return "• " + text
        return text

    @staticmethod
    def _conv_cls(text):
        t = (text or "").lstrip("• ")
        if t.startswith("✗"):
            return "bad"
        if t == vh.CONV_ASIS_NOISY:
            return "stray"
        return ""

    # ---- Simon (2026-12-16): a theme's own clips ("a Theme with changed video"; the tied version: the Images tab's
    # theme picker, one list of themes) - with theme 2 or later picked, the Replacement column, Choose, Clear and the
    # Replacement player are that theme's clips; a clip it does not name plays theme 1's ----
    def _video_theme(self):
        """The theme picked on the theme picker (1 = the project as it is; a project with themes only)."""
        svc = self.window.service("imgsets")
        try:
            return int(svc.current()) if svc is not None and svc._offered() else 1
        except Exception:                               # noqa: BLE001
            return 1

    def _theme_clips(self, n):
        from ...plugins.stern import scene_variants as SV
        try:
            return SV.set_clips((self._scan_dir or ""), n) if n > 1 else {}
        except Exception:                               # noqa: BLE001
            return {}

    def _theme_word(self, n):
        svc = self.window.service("imgsets")
        names = (svc.get("names") or []) if svc is not None else []
        return "theme %d (%s)" % (n, names[n - 1]) if n - 1 < len(names) else "theme %d" % n

    def on_image_set(self, n):
        """The theme picker changed theme: every row and the Replacement player show that theme's clips."""
        self._refresh_list()
        if self._current:
            self._load_track(self._current)

    def _theme_choose(self, rel, n):
        who = self._theme_word(n)
        path = self.window.ask_open("video_replacement", "Choose %s's clip for %s" % (who, rel),
                                    vh.PICK_OR_PICTURE_FILETYPES)
        if not path:
            return False
        return self._still_take(rel, os.path.normpath(path)) or self._theme_put(rel, n, path)

    def _theme_put(self, rel, n, path):
        """*path* is theme *n*'s clip for *rel* from here on."""
        from ...plugins.stern import scene_variants as SV
        who = self._theme_word(n)
        try:
            SV.set_clip((self._scan_dir or ""), n, rel, os.path.normpath(path))
        except SV.SceneVariantError as e:
            compat.messagebox.showinfo("Themes", str(e)[:1].upper() + str(e)[1:] + ".")
            return False
        self.log("Replace Video: %s: %s ← %s" % (who, rel, os.path.basename(path)), "info")
        self.on_image_set(n)
        self._native_notice({rel: path})
        return True

    def _theme_clear(self, rels, n):
        from ...plugins.stern import scene_variants as SV
        picks = self._theme_clips(n)
        gone = [r for r in rels if r in picks]
        for rel in gone:
            SV.set_clip((self._scan_dir or ""), n, rel, None)
        if gone:
            self.log("Replace Video: %s: %d clip(s) back to theme 1's." % (self._theme_word(n), len(gone)), "info")
            self.on_image_set(n)
        return len(gone)

    def _row(self, s):
        """One row's cells (MainWindow._refresh_video_list's insert)."""
        from ...core import staged_changes
        rel = s.rel_path
        rep = self._assign.get(rel)
        is_changed = rel in self._changed
        n = (self._video_theme() if hasattr(self, "_video_theme") else 1)
        theme = self._theme_clips(n).get(rel) if n > 1 else None
        if n > 1:                                       # Simon (2026-12-16): the theme's own clip, else theme 1's
            rep, is_changed = theme, False
        if n > 1 and not rep:
            rep_disp, cls = "Same as theme 1 · Choose…", ""
        elif rep:
            rep_disp = os.path.basename(rep)
            cls = "ondisk" if is_changed else "picked"
        elif self._missing.get(rel):
            rep_disp = "%s %s" % (os.path.basename(self._missing[rel]),
                                  staged_changes.MISSING_MARK)
            cls = "missing"
        elif rel in self._foreign:
            rep_disp, cls = vh.NOT_ON_CARD_MARK, "stray"
        elif is_changed:
            rep_disp, cls = self._changed_cell(rel), "ondisk"
        else:
            rep_disp, cls = "Choose…", ""
        if s.info is None and not s.probed:
            length, res, aud = "…", "…", "…"
        else:
            length, res = s.duration_str(), s.resolution_str()
            aud = s.info.audio_summary() if s.info else ""
        fmt = vh.fmt_cell(self._mfr_key(), s)
        waiting = self._is_waiting(rel)
        if waiting:                                     # PAD-2280
            length = s.duration_str() if s.duration else "…"
            res, aud, fmt = "…", "…", WAITING
        conv = self._conv_cell(rel, rep)
        d = os.path.dirname(rel)
        var = self._variants.get(rel) or []
        return {"rel": rel, "name": os.path.basename(rel), "w": waiting,
                # PAD-446: the slot's random clips, and the words for them
                "var": len(var), "var_tip": self._variants_words(rel), "var_paths": list(var),
                "dir": (d + "/") if d else "",
                "len": self._length_cell(rel, length), "res": res,
                "fmt": fmt, "fmt_bad": fmt.endswith("⚠"), "aud": aud,
                "rep": rep_disp, "rep_cls": cls, "conv": conv,
                "rep_tip": (staged_changes.missing_tip(self._missing[rel])
                            if cls == "missing" else ""),
                **self._fit_row(rel, rep),
                "conv_cls": self._conv_cls(conv),
                "col": self._color_state(rel), "col_own": rel in self._color,
                "col_lock": self._color_locked(rel),
                "col_stock": bool(self._color_stock
                                  and not self._assign.get(rel)),
                **self._scr_row(rel, s, rep, is_changed),
                **self._m_row(rel),
                **self._origin_row(rel),
                **self._ff_row(rel),
                **self._size_row(s, rep)}

    # Simon (2026-11-21): "Same as pictures" - the Images tab's Original / Imported / Current / Written for a
    # clip: the stock clip's size, your file's, the most the game shows the slot (its player's box times its
    # biggest zoom) and what the Write puts on the card (plugins/stern/video_sizes.py)
    def _players(self):
        """``{clip: (box w, box h, zoom)}`` of the project's scenes, or None where the machine keeps every clip at
        its slot's size; worked out once per list."""
        mfr = self.mfr
        fn = getattr(mfr, "video_players", None)
        if fn is None or not self._scan_dir:
            return None
        try:
            return fn(self._scan_dir)
        except Exception:                                   # noqa: BLE001 - the rows go out without them
            log.exception("video players")
            return None

    def _dims_of(self, path):
        key = self._file_key(path) if path else None
        return self._dims.get(key) if key is not None else None

    def _stock_dims(self, slot):
        snap = self._stock_path(slot.rel_path)
        if snap and os.path.isfile(snap):
            return self._dims_of(snap)
        info = slot.info
        return (int(info.width), int(info.height)) if info is not None and info.width and info.height else None

    def _size_facts(self, slot):
        """The machine's :class:`core.video_sizes.Facts` for *slot*."""
        from ...core import video_sizes
        return video_sizes.facts(self.mfr, self._scan_dir, slot.rel_path, slot,
                                 getattr(self, "_players_now", None))

    def _keep_for(self, rel, f):
        from ...core import video_sizes
        return video_sizes.keep_of(self._keep, rel, f.tested)

    def _sizes_of(self, slot, rep):
        """``(original, imported, current, written)``, each ``(w, h)`` or None; Current is None where the machine
        can't be measured."""
        from ...core import video_sizes
        orig = self._stock_dims(slot)
        mine = self._dims_of(rep) if rep else None
        f = self._size_facts(slot)
        cur = video_sizes.shown_size(orig, f.player) if orig else None
        if cur is None and orig and f.measured:
            cur = tuple(orig)                           # measured, and shown at its own size
        wri = None
        if rep and orig and mine:
            wri = video_sizes.verdict(orig, mine, f, self._keep_for(slot.rel_path, f))[0]
        return orig, mine, cur, wri

    def _size_row(self, slot, rep):
        from ...core import video_sizes
        orig, mine, cur, wri = self._sizes_of(slot, rep)
        f = self._size_facts(slot)

        def fmt(wh):
            return "%d×%d" % tuple(wh) if wh else ""
        out = {"ro": fmt(orig), "ri": fmt(mine), "rc": fmt(cur), "rw": fmt(wri)}
        if orig and cur is None:
            out["rc"], out["rcu"] = "unknown", True
        if rep and not mine and self._file_key(rep) is not None and self._file_key(rep) not in self._secs:
            out["ri"] = "…"
        # orange: written smaller than your file (the screen never shows more, or the decoder can't play more)
        if mine and wri and (wri[0] < mine[0] - 1 or wri[1] < mine[1] - 1):
            out["rd"] = True
        # Keep original size: its tick, greyed with the reason where the slot can't change size (and with no clip
        # picked: Simon looked for it on a project with none, and it wasn't there)
        out["kr"] = bool(rep)
        keep = self._keep_for(slot.rel_path, f)
        out["k"] = video_sizes.keeps_own(keep) if not f.why and f.limit else None
        out["kb"] = keep == video_sizes.KEEP_BEST        # PAD-2440: its best size
        if f.why:
            out["k_why"] = f.why
        elif not f.tested:
            out["k_risk"] = f.risk
        return out

    @rpc
    @undoable("Keep original size for %s")
    def set_keep(self, rel, value):
        """Simon (2026-11-21): a clip's Keep original size, as the Images tab's - on, the clip keeps its own size (at
        most what the machine shows and plays); off, it is converted to the slot's size."""
        slot = self._by_rel.get(rel)
        if slot is None:
            return False
        f = self._size_facts(slot)
        if f.why or not f.limit:
            return False
        if value and not f.tested and self._keep_bigger([rel]) and not self._keep_warned(f.risk):
            return False
        from ...core import video_sizes
        rest = {k: v for k, v in self._keep.items() if k != rel}
        if bool(value) == bool(video_sizes.keep_of(rest, rel, f.tested)):
            self._keep = rest                           # what every other clip does
        else:
            self._keep[rel] = bool(value)
        self.log("Replace Video: %s - Keep original size %s." % (rel, "on" if value else "off"), "info")
        self._save_staged()
        self._refresh_list()
        if rel == self._current:
            self._update_note(rel)
        return True

    #: "do not show this again", app-wide (settings.json)
    KEEP_WARN_PREF = "video_keep_size_warning_off"
    NATIVE_PREF = "video_bigger_notice_off"

    def _keep_files(self, rels):
        """``(rel, file)`` of every replacement *rels* have, the themes' own too."""
        picks = [self._assign]
        if self._mfr_key() == "stern":                  # parity: only Stern cards have themes
            from ...plugins.stern.scene_variants import MAX_SETS
            picks += [self._theme_clips(n) for n in range(2, MAX_SETS + 1)]
        for rel in rels:
            for p in picks:
                if p.get(rel):
                    yield rel, p[rel]

    def _keep_bigger(self, rels):
        """Whether a replacement of *rels* is larger than native (Simon, 2026-12-27: "if the user clicks keep original
        size but the replacement is the native size anyway - just accept it without any warning").  One whose size
        can't be read counts as larger."""
        from ...core import video_sizes
        for rel, path in self._keep_files(rels):
            slot = self._by_rel[rel]
            try:
                stock = (self._stock_dims(slot) or video_sizes.stock_size(self._scan_dir, rel, slot)
                         or video_sizes._probe(slot.abs_path))
                mine = self._dims_of(path) or video_sizes._probe(path)
            except Exception:                           # noqa: BLE001
                return True
            if not stock or not mine or video_sizes.bigger(mine, stock):
                return True
        return False

    @undoable("Keep original size for %s", "Keep original size for %d clips")
    def _keep_say(self, rels, risk):
        """Larger clips chosen while Keep original size is on: the same WARNING; No puts just these at native."""
        rels = [r for r in rels if r in self._by_rel]
        if not rels or self._keep_warned(risk):
            return
        self._keep.update(dict.fromkeys(rels, False))
        self.log("Replace Video: Keep original size off for %s."
                 % (rels[0] if len(rels) == 1 else "%d clips" % len(rels)), "info")
        self._save_staged()
        self._refresh_list()
        if self._current in rels:
            self._update_note(self._current)

    def _keep_warned(self, risk):
        """Simon (2026-12-27): "If a user checks keep original size pop a box up - Very clear" - and an "Option to
        never show the warning again too".  -> go on?"""
        if self._pref(self.KEEP_WARN_PREF, bool):
            return True
        text = getattr(self.mfr, "VIDEO_KEEP_WARNING", None) or (
            risk + "\n\nPAD recommends videos no larger than the original clip.")
        got, never = compat.ask_with_tick(
            "warning", "WARNING", text + "\n\nContinue?",
            [{"id": "yes", "label": "Yes"}, {"id": "no", "label": "No"}],
            "Do not show this warning again", default="no")
        if got != "yes":
            return False                                # a No is never remembered: it would switch the tick off for good
        if never:
            self._remember_pref(self.KEEP_WARN_PREF, True)
            self.set(size_warnings_off=True)
        return True

    def _keep_state(self):
        """The Keep original size tick over the list: ``{"on", "why"}`` (*why*: it can't be used, and the reason)."""
        from ...core import video_sizes
        why = "Open a project with videos first." if not self._slots else ""
        if self._slots:
            if not any(f.limit and not f.why for f in map(self._size_facts, self._slots)):
                why = "Not available: %s." % (self._size_facts(self._slots[0]).why
                                              or "this machine's videos can't change size")
        return {"on": self._keep.get(video_sizes.KEEP_ALL) is True, "why": why}

    @rpc
    @undoable("Keep original size")
    def set_keep_all(self, value):
        """Simon (2026-12-27): "keep original size needs putting back" - one tick for every clip, off by default.
        Either way every clip follows it from here; one clip can still be set in its row."""
        from ...core import video_sizes
        if self._is_running() or self._keep_state()["why"]:
            return False
        if value:
            facts = next(f for f in map(self._size_facts, self._slots) if f.limit and not f.why)
            rels = [s.rel_path for s in self._slots]
            if (not facts.tested and (self._keep_bigger(rels) or not any(self._keep_files(rels)))
                    and not self._keep_warned(facts.risk)):
                self.set(keep_all=self._keep_state())
                return False
            self._keep = {video_sizes.KEEP_ALL: True}
        else:
            self._keep = {rel: v for rel, v in self._keep.items() if v == video_sizes.KEEP_BEST}
        self.log("Replace Video: Keep original size %s for every clip." % ("on" if value else "off"), "info")
        self._save_staged()
        self._probe_conv_async()
        self._refresh_list()
        if self._current:
            self._update_note(self._current)
        return True

    @rpc
    def size_warnings_on(self):
        """Both size boxes show again."""
        self._remember_pref(self.KEEP_WARN_PREF, False)
        self._remember_pref(self.NATIVE_PREF, False)
        self.set(size_warnings_off=False)
        return True

    _notice_wait = 0                            # clip_cut._cc_land

    def _native_notice(self, picks):
        """Simon (2026-12-27): "If a user loads a video larger than the native resolution - warn them".  *picks*
        ``{rel: file}`` just chosen: read off the loop, then one box for the lot."""
        from ...core import video_sizes
        ask = []
        for rel, path in picks.items():
            slot = self._by_rel.get(rel)
            f = self._size_facts(slot) if slot is not None and path else None
            if f is None or f.why or not f.limit:
                continue
            keep = self._keep_for(rel, f)
            if not keep and not self._pref(self.NATIVE_PREF, bool):
                ask.append((rel, path, slot, None))
            elif keep is True and not f.tested and not self._pref(self.KEEP_WARN_PREF, bool):
                ask.append((rel, path, slot, f.risk))
        if not ask:
            return
        folder = self._scan_dir
        wait = self._notice_wait

        def _work():
            big, kept, risk = 0, [], None
            time.sleep(wait)
            for rel, path, slot, why in ask:
                try:
                    # the slot's own file is read where the scan has not come to it yet
                    stock = video_sizes.stock_size(folder, rel, slot) or video_sizes._probe(slot.abs_path)
                    if not video_sizes.bigger(video_sizes._probe(path), stock):
                        continue
                except Exception:                       # noqa: BLE001 - a file that can't be read is said elsewhere
                    continue
                if why is None:
                    big += 1
                else:
                    kept.append(rel)
                    risk = why
            if big:
                self.ctx.loop.post(self._native_say, big)
            if kept:
                self.ctx.loop.post(self._keep_say, kept, risk)
        threading.Thread(target=_work, daemon=True, name="video-native").start()

    def _native_say(self, n):
        if self._pref(self.NATIVE_PREF, bool):
            return
        _got, never = compat.ask_with_tick(
            "warning", "Larger than native",
            "%s larger than native. PAD will automatically resize %s to native when writing the file to a playable "
            "image (can be overridden)." % (("Your video is", "the video") if n == 1 else
                                            ("%d of your videos are" % n, "them")),
            [{"id": "ok", "label": "OK", "style": "primary"}], "Do not show this pop-up again")
        if never:
            self._remember_pref(self.NATIVE_PREF, True)
            self.set(size_warnings_off=True)

    @rpc
    @undoable("the best size for %s", "the best size for %d clips")
    def best_sizes(self):
        """PAD-2440 (DoomWalrus666: "best size for every clip"): every assigned clip goes on at the biggest size that
        needs no more of the machine's video memory than its slot's own clip (core/video_sizes.best_size)."""
        from ...core import video_sizes
        if self._is_running():
            return False
        picks, smaller, bigger, same = [], 0, 0, 0
        for rel, path in sorted(self._assign.items()):
            slot = self._by_rel.get(rel)
            f = self._size_facts(slot) if slot is not None and path else None
            if f is None or f.why or not f.limit or f.cost is None:
                continue
            picks.append(rel)
            stock, mine = self._stock_dims(slot), self._dims_of(path)
            if not (stock and mine):
                continue
            now = video_sizes.verdict(stock, mine, f, self._keep_for(rel, f))[0]
            new = video_sizes.verdict(stock, mine, f, video_sizes.KEEP_BEST)[0]
            if tuple(new) == tuple(now):
                same += 1
            elif new[0] * new[1] < now[0] * now[1]:
                smaller += 1
            else:
                bigger += 1
        title = "Best size for every clip"
        if not picks:
            compat.messagebox.showinfo(title, "Pick a replacement clip first.")
            return False
        if same == len(picks):
            compat.messagebox.showinfo(title, "Every replacement clip already goes on at its best size.")
            return False
        lines = [("Gets smaller: %d", smaller), ("Gets bigger: %d", bigger), ("Stays the same: %d", same),
                 ("Size not read yet: %d", len(picks) - smaller - bigger - same)]
        if not compat.messagebox.askyesno(
                title, "The best size is the biggest one that needs no more video memory than the original clip. "
                       "For most clips that is the original's size.\n\n"
                       + "\n".join(t % n for t, n in lines if n)
                       + "\n\nUse the best size for all replacement clips?"):
            return False
        for rel in picks:
            self._keep[rel] = video_sizes.KEEP_BEST
        self.log("Replace Video: best size set for %d clip%s (%d smaller, %d bigger than before)."
                 % (len(picks), "" if len(picks) == 1 else "s", smaller, bigger), "info")
        self._save_staged()
        self._probe_conv_async()
        self._refresh_list()
        if self._current:
            self._update_note(self._current)
        return True

    # Simon (2026-11-21): Origin - the official card's clip, or custom (core/asset_origin.py)
    def _origins(self):
        """The project's Origin record (cached in asset_origin), worked out once per list."""
        try:
            from ...core import asset_origin
            self._origin_info = asset_origin.origins(self._scan_dir) if self._scan_dir else None
        except Exception:                                   # noqa: BLE001 - the rows go out without it
            log.exception("video origin")
            self._origin_info = None
        return self._origin_info

    def _origin_word(self, rel):
        info = getattr(self, "_origin_info", None)
        # PAD-444: a follower with no file of its own has no origin
        if not info or rel in (getattr(self, "_m_virtual", None) or {}):
            return None
        from ...core import asset_origin
        return asset_origin.origin_of(info, rel)

    def _origin_row(self, rel):
        og = self._origin_word(rel)
        out = {"og": og} if og else {}
        mk = self._mark_of(rel)
        if mk:
            out["mk"] = mk
        return out

    # -- a list opened from the Retheme map (PAD-2288) ------------------
    PICK_VARS = (("video_search_var", ""), ("video_change_filter_var", "All"), ("video_hide_unused_var", False))

    def _pick_extra(self, back=None):
        """The Played in filter."""
        was = self._m_filter
        self._m_filter = back["extra"] if back else ""
        self.set(modes=dict(self.get("modes") or {}, filter=self._m_filter))
        return was

    def _pick_landed(self):
        view = self.get("view") or []
        rel = next((r for r, i in self._index.items() if view and i == view[0]), None)
        if rel in self._by_rel:
            self._reselect([rel])
            self._load_track(rel)

    # -- Vs stock: the replacement's length against the stock clip's -----
    @staticmethod
    def _file_key(path):
        try:
            st = os.stat(path)
        except (OSError, TypeError, ValueError):
            return None
        return (path, st.st_size, st.st_mtime_ns)

    def _secs_of(self, path, probe=False):
        """How long *path* runs, from the cache (None while unknown), or
        probed now with *probe*.  0.0 for a file ffprobe can't read."""
        key = self._file_key(path) if path else None
        if key is None:
            return None
        secs = self._secs.get(key)
        if secs is None and probe:
            from ...core.video import probe_duration
            try:
                secs = float(probe_duration(path) or 0.0)
            except Exception:                           # noqa: BLE001
                secs = 0.0
            self._secs[key] = secs
        return secs

    def _stock_secs(self, rel, probe=False):
        """How long the game's own clip in *rel* runs: its ``.orig/``
        snapshot once a build has staged over it (the slot then holds the
        replacement), else the slot's own probe."""
        snap = self._stock_path(rel)
        if snap and os.path.isfile(snap):
            return self._secs_of(snap, probe=probe)
        slot = self._by_rel.get(rel)
        if slot is None or (slot.info is None and not slot.probed):
            return None
        return slot.duration or 0.0

    def _fit_secs(self, rel, rep):
        """``(mine, stock)`` seconds of *rel*'s replacement *rep* and its
        stock clip, from what is known already; None until both are."""
        if not rep:
            return None
        mine = self._secs_of(rep)
        stock = self._stock_secs(rel)
        if not mine or not stock:
            return None
        return mine, stock

    def _fit_row(self, rel, rep):
        """PAD-1232 (DoomWalrus666): the Vs stock column, how much shorter
        or longer the chosen file runs than the clip it replaces and the
        speed change that would make it run exactly as long."""
        if not rep:
            return {"fit": "", "fit_tip": None, "fit_cls": ""}
        got = self._fit_secs(rel, rep)
        if got is None:
            key = self._file_key(rep)
            unread = key is not None and self._secs.get(key) == 0.0
            return {"fit": "" if unread else "…", "fit_tip": None,
                    "fit_cls": ""}
        from ...core.video import speed_words
        mine, stock = got
        text = _gap_words(mine, stock)
        same = text == "same length"
        lines = ["Your file runs %.2f s and the stock clip %.2f s."
                 % (mine, stock)]
        on = self._length.get(rel) == LENGTH_STRETCH
        if not same:
            lines.append(
                "To run exactly as long it would play %s. Right-click "
                "→ This clip's length → Speed my file to the stock "
                "clip's length does that." % speed_words(mine, stock))
            if on:
                lines.append("This clip is set to do that.")
        return {"fit": text,
                "fit_tip": {"head": "Your file against the stock clip",
                            "lines": lines},
                "fit_cls": ("on" if on and not same else
                            "short" if mine < stock - 0.05 else "")}

    def _fit_key(self, rel):
        """Vs stock's sort: by how much longer the replacement runs (the
        most short first ascending), rows with nothing to compare last."""
        got = self._fit_secs(rel, self._assign.get(rel))
        return (0, got[0] - got[1]) if got else (1, 0.0)

    def _probe_secs_async(self):
        """Read the lengths Vs stock needs off the loop: each chosen file's
        and each staged slot's ``.orig/`` snapshot's, once per file."""
        want = []
        for rel, rep in sorted(self._assign.items()):
            for path in (rep, self._stock_path(rel)):
                if not path or path in self._secs_busy:
                    continue
                key = self._file_key(path)
                # Simon (2026-11-21): the size too - a length read elsewhere (the preview) left Imported blank
                if key is not None and (key not in self._secs or key not in self._dims):
                    want.append((rel, path))
        if not want:
            return
        self._secs_busy.update(p for _r, p in want)

        def _work():
            from ...core.video import detect_video_info, probe_duration
            got = []
            for rel, path in want:
                key = self._file_key(path)
                dims = None
                try:
                    info = detect_video_info(path)
                    if info is not None and info.width and info.height:
                        dims = (int(info.width), int(info.height))
                    secs = float((info.duration if info is not None else 0.0)
                                 or probe_duration(path) or 0.0)
                except Exception:                       # noqa: BLE001
                    secs = 0.0
                got.append((rel, path, key, secs, dims))
            self.ctx.loop.post(self._apply_secs, got)

        threading.Thread(target=_work, daemon=True,
                         name="video-lengths").start()

    def _apply_secs(self, got):
        rels = set()
        for rel, path, key, secs, *dims in got:
            self._secs_busy.discard(path)
            if key is not None:
                self._secs[key] = secs
                self._dims[key] = dims[0] if dims else None
            rels.add(rel)
        if self._sort and self._sort[0] == "fit":
            self._refresh_list()
            return
        with self.row_batch("rows"):
            for rel in rels:
                i = self._index.get(rel)
                slot = self._by_rel.get(rel)
                if i is not None and slot is not None:
                    self._put_row(i, self._row(slot))

    # -- the chosen-files colour profile (PAD-312) ------------------------
    def _per_file_colour(self):
        """Offered only where the display-wide profile does not correct the
        files itself (Spike 2)."""
        mfr = self.mfr
        try:
            return bool(mfr is not None and mfr.colour_profile_on_display())
        except Exception:                               # noqa: BLE001
            return False

    def _color_state(self, rel):
        if not (rel and self._per_file_colour()):
            return None
        if not self._assign.get(rel):
            # the game's own clip: a switch only with Advanced ticked
            # (PAD-336), and only its own (the tab-wide box never reaches it)
            return (rel in self._stock_on) if self._color_stock else None
        own = self._color.get(rel)
        return bool(self._color_all if own is None else own)

    def _color_locked(self, rel):
        """The game's own clip (PAD-334): no switch, shown as a lock, the
        way Scenes shows a stock picture, until Advanced unlocks it."""
        return bool(rel and not self._assign.get(rel)
                    and not self._color_stock and self._per_file_colour())

    @rpc
    @undoable("Advanced")
    def set_color_stock(self, on):
        """The Advanced box (PAD-336): unlock the Color switch on the game's
        own clips.  Unticked, they lock again and any of them already built
        with the profile get their original file back."""
        on = bool(on)
        if on == self._color_stock or not self._per_file_colour():
            return False
        self._color_stock = on
        back = []
        if not on:
            was = sorted(self._stock_on)
            self._stock_on = set()
            back = [] if self._is_running() else self._put_back(was)
        if on:
            msg = ("the game's own clips are unlocked: each one's Color "
                   "switch can bake the individual files profile into it")
        else:
            msg = "the game's own clips are locked again" + (
                " (%d put back to the original)" % len(back) if back else "")
        self.log("Replace Video: %s." % msg, "info")
        self._save_staged()
        self._refresh_list()
        if self._current:
            self._reload_rep_pane(self._current)
        self._color_changed()
        self.publish_look()
        return True

    def color_all_changed(self):
        """The Color profile tab moved its "every replaced video" box."""
        from ...core import staged_changes
        folder = self._assets_path()
        was = self._color_all
        self._color_all = bool(folder and staged_changes.peek(folder).get(
            "color_all_videos"))
        if self._color_all != was:
            # PAD-464: only the box moving changes the rows (the Colors bar
            # tells every change, a slider's too)
            self._refresh_list()
        self.publish_look()

    def _color_changed(self):
        for ns, name in (("color", "asset_switches_changed"),
                         ("write", "_maybe_rescan_write_preview")):
            try:
                fn = getattr(self.window.service(ns), name, None)
            except Exception:                           # noqa: BLE001
                fn = None
            if fn is not None:
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    log.exception("video color %s.%s", ns, name)

    @rpc
    @undoable("the colors of %s")
    def set_color(self, rel, value):
        """This clip's own colour switch (PAD-312): True / False, or None
        to follow the Color profile tab's box again."""
        if (rel in self._by_rel and not self._assign.get(rel)
                and self._color_stock and self._per_file_colour()):
            return self._set_stock_color(rel, bool(value))
        if not (rel in self._by_rel and self._assign.get(rel)
                and self._per_file_colour()):
            return False
        if value is None:
            self._color.pop(rel, None)
            self.log("Replace Video: %s follows the Color profile tab's box "
                     "again (%s)." % (rel, "color profile attached" if self._color_all
                                      else "no color profile attached"), "info")
        else:
            self._color[rel] = bool(value)
            self.log("Replace Video: %s %s." % (
                rel, "has the color profile attached" if value
                else "has no color profile attached"), "info")
        self._save_staged()
        self._refresh_list()
        self._color_changed()
        self.publish_look()
        return True

    def _set_stock_color(self, rel, on):
        """A game's own clip's switch, with Advanced ticked (PAD-336): on,
        the next build re-encodes it from its original with the individual
        files profile; off, a clip already built that way gets its original
        file back."""
        if on == (rel in self._stock_on):
            return True
        if on:
            self._stock_on.add(rel)
            self.log("Replace Video: %s (the game's own clip) gets the "
                     "individual files color profile at the next build; it "
                     "is re-encoded for that." % rel, "info")
        else:
            self._stock_on.discard(rel)
            back = [] if self._is_running() else self._put_back([rel])
            self.log("Replace Video: %s stays as the game shipped it%s." % (
                rel, " (its original file is back)" if back else ""), "info")
        self._save_staged()
        self._refresh_list()
        self._reload_rep_pane(rel)
        self._color_changed()
        self.publish_look()
        return True

    def color_targets(self, scope="profiled"):
        """The clips the Colors bar's Apply to all gives its profile,
        ``{rel: attached}`` (PAD-439).  *scope* (PAD-462): "profiled", the
        clips with a color profile attached, replaced or (Advanced) the
        game's own; "all", every clip that is not locked: each replaced one,
        and with Advanced ticked every game's own clip."""
        if not self._per_file_colour():
            return {}
        rels = (self._by_rel if scope == "all" and self._color_stock
                else set(self._assign) | self._stock_on)
        out = {}
        for rel in rels:
            on = self._color_state(rel) if rel in self._by_rel else None
            if on is not None and (on or scope == "all"):
                out[rel] = on
        return out

    def targets_pending(self):
        """Simon (2026-11-19): the Colors bar's Copy count read 0 until a tab had been opened - this one knows no
        clips until it has scanned the project. True while it has not read the project yet; the scan is started
        here (once), and the Colors bar told when it lands (color.targets_ready)."""
        if not (self._per_file_colour() and self._tab_present()):
            return False
        path = self._assets_path()
        if not path or not os.path.isdir(path) or path == self._scan_dir:
            return False
        if self._scan_t0 is None:
            self._scan_async()
        return True

    def _targets_read(self):
        fn = getattr(self.window.service("color"), "targets_ready", None)
        if fn is not None:
            try:
                fn()
            except Exception:                           # noqa: BLE001
                log.exception("video color targets_ready")

    # ---- Save with color profile (PAD-604) -----------------------------
    _cs_kind = "videos"
    _cs_noun = ("clip", "clips")

    def _cs_project(self):
        return self._assets_path()

    def _cs_profiled(self):
        return self.color_targets("profiled")

    def _cs_source(self, rel):
        """The clip *rel*'s profile goes on: its replacement, else the
        game's own (its snapshot where a build changed the slot)."""
        rep = self._assign.get(rel)
        if rep:
            return rep if isinstance(rep, str) else None
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        return self._stock_path(rel) or slot.abs_path

    def put_color_switches(self, switches):
        """PAD-439: clips' own switches set at once (``True`` / ``False``,
        ``None`` = follow the box again), one save and one redraw.  Returns
        what each was, the same way (Apply to all's Undo).  PAD-462: a game's
        own clip with Advanced ticked too (``True`` / ``False``); one turned
        off that a build already gave the profile gets its original back."""
        before, back = {}, []
        for rel, value in (switches or {}).items():
            if rel not in self._by_rel:
                continue
            if not self._assign.get(rel):
                if not (self._color_stock and self._per_file_colour()):
                    continue
                was = rel in self._stock_on
                before[rel] = was
                if value and not was:
                    self._stock_on.add(rel)
                elif not value and was:
                    self._stock_on.discard(rel)
                    back.append(rel)
                continue
            before[rel] = self._color.get(rel)
            if value is None:
                self._color.pop(rel, None)
            else:
                self._color[rel] = bool(value)
        if back and not self._is_running():
            self._put_back(back)
        if before:
            self._save_staged()
            self._refresh_list()
            self._color_changed()
            self.publish_look()
        return before

    def _put_row(self, i, row):
        if 0 <= i < len(self._rows) and self._rows[i] != row:
            self._rows[i] = row
            self.set_item("rows", i, row)

    def _publish_rows(self, rows):
        """Send the rows: whole list when the slots changed, else only the
        rows whose cells did (a 6000-clip card must not resend them all
        for one pick)."""
        same = (len(rows) == len(self._rows)
                and all(a["rel"] == b["rel"]
                        for a, b in zip(rows, self._rows)))
        if not same:
            self._rows = rows
            self._index = {r["rel"]: i for i, r in enumerate(rows)}
            self.set(rows=rows)
            return
        with self.row_batch("rows"):
            for i, row in enumerate(rows):
                self._put_row(i, row)

    def _change_pred(self):
        """MainWindow._change_filter_pred("video")."""
        mode = self.video_change_filter_var.get()
        if mode not in ("Changed", "Unchanged"):
            return None
        # PAD-446: a slot given random clips is a change a build makes too
        touched = set(self._assign) | self._changed | set(self._variants)
        want = mode == "Changed"
        return lambda rel: (rel in touched) == want

    def _sort_key(self, col):
        changed = self._changed

        def _key(s):
            if col == "len":
                return (s.duration,)
            if col == "res":
                # width first, then height: every 1920-wide row together (PAD-207)
                return ((s.info.width, s.info.height) if s.info else (-1, -1),)
            if col == "fmt":
                return (s.format_summary().lower(), s.rel_path.lower())
            if col == "aud":
                a = s.info.audio_summary() if s.info else ""
                return (a.lower(), s.rel_path.lower())
            if col == "org":
                return (self._origin_word(s.rel_path) or "", s.rel_path.lower())
            if col == "mark":
                return (self._mark_sort(s.rel_path), s.rel_path.lower())
            if col in ("imp", "cur", "wri"):            # Simon (2026-11-21): the resolution columns
                got = self._sizes_of(s, self._assign.get(s.rel_path))[("imp", "cur", "wri").index(col) + 1]
                return (tuple(got) if got else (-1, -1), s.rel_path.lower())
            if col == "seen":                   # PAD-827: the seen clips first
                c = self._m_seen_row(s.rel_path)["seen"]
                return ((0, c.lower()) if c else (1, ""), s.rel_path.lower())
            if col == "modes":                  # PAD-1524: the named modes A-Z, then the rest
                return self._m_sort_key(s.rel_path)
            if col == "rep":
                rep = self._assign.get(s.rel_path)
                if rep:
                    return (0, os.path.basename(rep).lower())
                return (1, "") if s.rel_path in changed else (2, "")
            if col == "fit":                    # PAD-1232
                return self._fit_key(s.rel_path) + (s.rel_path.lower(),)
            if col == "conv":
                mode = self._conv_cached(s.rel_path,
                                         self._assign.get(s.rel_path))
                return ((0, mode) if mode else (1, ""), s.rel_path.lower())
            return (s.rel_path.lower(),)
        return _key

    def _refresh_list(self):
        """MainWindow._refresh_video_list: filter + sort, the rows, the
        count line, the empty state, the Clear button, the Convert pass and
        the callout under the preview."""
        if self._restoring or self._pick_gate():
            return
        listed = self._m_slots()            # PAD-444: + the followers' rows
        self._origins()
        self._players_now = self._players()
        self._publish_rows([self._row(s) for s in listed])
        query = (self.video_search_var.get() or "").strip().lower()
        listed = [s for s in listed if self._pick_ok(s.rel_path)]
        slots, hits, rank = self._ci_order(
            query, listed, lambda s: not query or query in s.rel_path.lower()
            or query in self._m_of.get(s.rel_path, "").lower())
        ok = self._change_pred()
        if ok is not None:
            slots = [s for s in slots if ok(s.rel_path)]
        slots = [s for s in slots if self._m_keep(s.rel_path)]
        hide_unused = self._m_hiding_unused()
        if hide_unused:
            slots = [s for s in slots if not self._m_unused(s.rel_path)]
        col, desc = self._sort
        if col == "modes":
            # PAD-1524: rows that share a Played in stay in file name order either way
            # (a reversed sort keeps equal rows in the order they came in)
            slots.sort(key=lambda s: s.rel_path.lower())
        slots.sort(key=rank or self._sort_key(col), reverse=desc)
        view = [self._index[s.rel_path] for s in slots
                if s.rel_path in self._index]
        total = len(self._slots)
        changed_total = len(set(self._assign) | self._changed
                            | set(self._variants))
        values = {"view": view,
                  "sort": {"key": "" if rank else col, "desc": bool(desc)}}
        if total == 0:
            values["status"] = ""
            if not self.get("scanning"):
                values["empty"] = ("No replaceable video found in this "
                                   "folder." if self._scan_dir
                                   else NO_PROJECT_TEXT)
        else:
            shown = len(view)
            extra = self._ci_shown(slots, hits) if hits else \
                "  (%d shown)" % shown if shown != total else ""
            values["status"] = ("%d of %d slots changed%s"
                                % (changed_total, total, extra)
                                + (vh.CHANGE_SCAN_NOTE if self._change_running
                                   else ""))
            values["empty"] = "" if shown else (
                "No slots match the search, the Show filter and the mode%s."
                % (" or Show unused" if hide_unused else "")
                if self._m_filter else
                "No slots match the search and the Show filter%s."
                % (" or Show unused" if hide_unused else ""))
        values["counts"] = {"changed": changed_total, "total": total,
                            "shown": len(view)}
        values["color_offered"] = bool(total and self._per_file_colour())
        values["color_stock"] = self._color_stock
        values["keep_all"] = self._keep_state()
        values["size_warnings_off"] = bool(self._pref(self.KEEP_WARN_PREF, bool) or self._pref(self.NATIVE_PREF, bool))
        self.set(**values)
        # the rail's count beside "Video" (the designs' rail: "Video 1")
        try:
            self.window.set_tab_badge(self.ns, changed_total or None)
        except Exception:                                   # noqa: BLE001
            pass
        self._update_clear_all()
        self._probe_conv_async()
        self._probe_secs_async()
        self._update_note()
        self._cmp_sync()

    # ---- Convert column (MainWindow._video_probe_conv_async) -----------
    def _probe_conv_async(self):
        self._conv_pass += 1
        pass_id = self._conv_pass
        pending = [(self._conv_key(rel, path), rel, path)
                   for rel, path in sorted(self._assign.items())
                   if not self._is_waiting(rel)]        # (asked as it lands)
        pending = [p for p in pending if p[0] not in self._conv_cache]
        if not pending:
            return
        slots = {rel: self._by_rel.get(rel) for _k, rel, _p in pending}
        stock = {rel: self._stock_path(rel) for _k, rel, _p in pending}
        asis = {rel: self._goes_asis(rel, path) for _k, rel, path in pending}
        trims = {rel: self._trim_for(rel) for _k, rel, _p in pending}

        def _work():
            out = []
            for key, rel, path in pending:
                if self._conv_pass != pass_id:
                    return
                out.append((key, vh.conv_mode(slots.get(rel), path,
                                              asis.get(rel, False),
                                              trims.get(rel, False),
                                              stock.get(rel))))
            self.ctx.loop.post(self._apply_conv, pass_id, out)

        threading.Thread(target=_work, daemon=True,
                         name="video-convert").start()

    def _apply_conv(self, pass_id, results):
        """MainWindow._apply_video_conv."""
        if self._conv_pass != pass_id:
            return
        for key, mode in results:
            self._conv_cache[key] = mode
            rel = key[0]
            if rel == self._current:
                self._update_note(rel)
            i = self._index.get(rel)
            slot = self._by_rel.get(rel)
            if i is not None and slot is not None:
                self._put_row(i, self._row(slot))

    # ---- toolbar ------------------------------------------------------
    @rpc
    def sort(self, col):
        """Header click (MainWindow._sort_click)."""
        default = {c: d for c, _t, d in vh.SORT_CFG}
        if col not in default:
            return False
        cur = self._sort
        if self._ci_click(col, (self.video_search_var.get() or "").strip().lower()):
            cur = None
        self._sort = ((col, not cur[1]) if cur and cur[0] == col
                      else (col, default[col]))
        self._refresh_list()
        return True

    _gpu_ok = None              # what gpu_check found; None until then

    def _gpu_default(self):
        """Whether "Use graphics card" starts ticked for the open game."""
        # parity: only a Spike 2 machine's own video chip has been tested with
        # the card's clips (PAD-2279, docs/plans/gpu-build-encode.md)
        return (getattr(self.mfr, "key", "") == "stern"
                and getattr(self.mfr, "_era", "") == "spike2")

    def _gpu_on(self):
        """What was ticked or unticked on this PC, else the game's default."""
        kept = self._pref("video_gpu_encode", bool)
        return self._gpu_default() if kept is None else kept

    def _gpu_tip(self):
        if self._gpu_ok is False:
            return NO_GPU_TIP
        return GPU_TIP_ON if self._gpu_default() else GPU_TIP

    @rpc
    def set_gpu(self, on):
        """PAD-2279: convert clips on the graphics card, where it can."""
        on = bool(on)
        build_encoder.set_enabled(on)
        self._remember_pref("video_gpu_encode", on)
        self.set(gpu=on)
        self.log("Replace Video: " + (
            "replacements are converted on the graphics card where it can "
            "match the clip." if on else
            "replacements are converted on the processor. Clips the graphics "
            "card made are converted again on the next Write."), "info")
        return True

    @rpc
    def gpu_check(self):
        """The page shows the tick box: test the card, once a run."""
        if self._gpu_checked:
            return False
        self._gpu_checked = True

        def _work():
            self._gpu_ok = build_encoder.available(find_ffmpeg())
            self.set(gpu_ok=self._gpu_ok, gpu_tip=self._gpu_tip())
        threading.Thread(target=_work, daemon=True,
                         name="video-gpu-check").start()
        return True

    @rpc
    def set_hide_unused(self, on):
        """PAD-1532: leave out the clips the game never plays (the "Show
        unused" tick, which sends the opposite of what it shows, as the Audio
        tab's does; remembered between sessions)."""
        self.video_hide_unused_var.set(bool(on))
        self._remember_pref("video_hide_unused", bool(on))
        self._save_staged()
        return True

    @rpc
    def set_change_filter(self, value):
        """The Show: All / Changed / Unchanged picker (persisted with the
        folder's staged changes, as the Tk combobox did)."""
        if value not in vh.CHANGE_FILTER_VALUES:
            return False
        self.video_change_filter_var.set(value)
        self._save_staged()
        return True

    @rpc
    @undoable("Trim / pad")
    def set_trim(self, value):
        """MainWindow._on_video_trim_toggle."""
        self.video_trim_var.set(bool(value))
        self._save_staged()
        self._refresh_list()
        return True

    @rpc
    @undoable("Use my files as-is")
    def set_no_conversion(self, value):
        """MainWindow._video_on_no_conversion_toggle."""
        self.video_no_conversion_var.set(bool(value))
        self._update_trim_enabled()
        self._save_staged()
        if self.video_no_conversion_var.get():
            bad = [w for w in (
                vh.noconv_conflict(self._by_rel.get(rel), rel, p, deep=False)
                for rel, p in sorted(self._assign.items())
                if self._asis_for(rel))
                if w is not None]
            if bad:
                compat.messagebox.showwarning(
                    "Using your files as-is",
                    "These assigned replacements can't be used as-is and "
                    "would be rejected at build time:\n\n%s\n\nUntick \"Use "
                    "my files as-is\" to have them all converted, or "
                    "right-click just these rows and set them to be "
                    "converted." % "\n".join("  • %s" % w for w in bad))
        self._refresh_list()
        return True

    def _on_option_var(self):
        if not self._restoring:
            self._update_trim_enabled()

    def _update_trim_enabled(self):
        """MainWindow._update_video_trim_enabled."""
        any_converted = (not self.video_no_conversion_var.get()
                         or any(v is False for v in self._asis.values()))
        self.set(trim_enabled=bool(any_converted))

    # ==================================================================
    # staged changes (the video part of MainWindow._save_staged_changes)
    # ==================================================================
    def _save_staged(self):
        from ...core import history_log, staged_changes
        assets_dir = self._assets_path()
        if not assets_dir or not os.path.isdir(assets_dir):
            return
        if not (self._scan_dir and vh.same_dir(self._scan_dir, assets_dir)):
            return
        data = staged_changes.load(assets_dir)
        # Simon (2026-12-21): a pick whose file can't be reached stays recorded
        for rel in [r for r in self._missing if r in self._assign]:
            del self._missing[rel]
        picks = staged_changes.with_missing(self._assign, self._missing)
        hist = history_log.diff_assignments(
            "video", data.get("video"), picks)
        hist.append(history_log.diff_scalar(
            'video  option "Trim / pad to the original clip length"',
            data.get("video_trim"), bool(self.video_trim_var.get())))
        hist.append(history_log.diff_scalar(
            'video  option "Use my files as-is — never re-encode"',
            data.get("video_no_conversion"),
            bool(self.video_no_conversion_var.get())))
        hist.append(history_log.diff_scalar(
            'video  option "Best quality"',
            data.get("video_best_quality"),
            bool(self.video_best_quality_var.get())))
        data["video"] = picks
        data["video_trim"] = bool(self.video_trim_var.get())
        data["video_no_conversion"] = bool(
            self.video_no_conversion_var.get())
        data["video_best_quality"] = bool(self.video_best_quality_var.get())
        data["video_asis_slots"] = {rel: bool(v)
                                    for rel, v in self._asis.items()}
        data["video_length_slots"] = dict(self._length)
        hist.append(history_log.diff_scalar(
            'video  option "Use my clips\' own sound"',
            bool(data.get("video_own_sound")), bool(self.video_own_sound_var.get())))
        self._os_save(data)                 # PAD-2661
        from ...core.video_sizes import KEEP_KEY, saved_keep
        if self._keep:
            data[KEEP_KEY] = {rel: saved_keep(v) for rel, v in self._keep.items()}
        else:
            data.pop(KEEP_KEY, None)
        self._ff_save(data)
        self._sh_write(data, "video_sharpen", picks, self._theme_clips)
        # PAD-446: the slots' random clips, and one history line per slot
        old_var = data.get("video_variants")
        old_var = old_var if isinstance(old_var, dict) else {}
        for rel in sorted(set(old_var) | set(self._variants)):
            o, n = old_var.get(rel) or [], self._variants.get(rel) or []
            if list(o) != list(n):
                hist.append("video  %s  random clips: %s" % (
                    rel, ", ".join(n) if n else "none"))
        if self._variants:
            data["video_variants"] = {rel: list(v) for rel, v
                                      in self._variants.items() if v}
        else:
            data.pop("video_variants", None)
        slots = {rel: v for rel, v in self._color.items() if rel in picks}
        if self._color_stock:
            slots.update((rel, True) for rel in self._stock_on
                         if not self._assign.get(rel))
            data["video_color_stock"] = True
        else:
            data.pop("video_color_stock", None)
        if slots:
            data["video_color_slots"] = slots
        else:
            data.pop("video_color_slots", None)
        data["video_change_filter"] = self.video_change_filter_var.get()
        if self.video_hide_unused_var.get():
            data["video_hide_unused"] = True
        else:
            data.pop("video_hide_unused", None)
        names = dict(data.get("replacement_names") or {})
        for rel, path in self._assign.items():
            if isinstance(path, str) and path.strip():
                names[rel] = os.path.basename(path)
        if names:
            data["replacement_names"] = names
        staged_changes.save(assets_dir, data)
        self._sh_kick()                     # PAD-2290
        history_log.record(assets_dir, [h for h in hist if h])
        cb = self.window.cb.get("on_folder_state_written")
        if cb is not None:
            cb(assets_dir)
        self._os_sync()                     # PAD-2661: the Audio tab follows the clips

    # ==================================================================
    # picking a replacement
    # ==================================================================
    @rpc
    @undoable("the pick for %s")
    def choose(self, rel):
        """MainWindow._video_assign_rel: the picker, the as-is gate, the
        pick, its log line."""
        if not rel or rel not in self._by_rel:
            return False
        # The row the picker is for is the row the panes show, whether a
        # file is picked or not (Tk: a Replacement-cell click, a
        # double-click and Enter all select the row, and <<TreeviewSelect>>
        # loads it), so the pick lands in the panes on screen.
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        n = (self._video_theme() if hasattr(self, "_video_theme") else 1)
        if n > 1:
            return self._theme_choose(rel, n)
        path = self.window.ask_open("video_replacement",
                                    "Choose a replacement for %s" % rel,
                                    vh.PICK_OR_PICTURE_FILETYPES)
        if not path:
            return False
        path = os.path.normpath(path)
        # PAD-2551: a picture opens the window that makes a clip of it
        return self._still_take(rel, path) or self._assign_path(rel, path)

    def _assign_path(self, rel, path):
        """*path* is *rel*'s replacement from here on, whoever picked it: the as-is gate, the pick, its log line."""
        if not self._read_first(rel, path):
            return False
        if self._asis_for(rel):
            why = vh.noconv_conflict(self._by_rel.get(rel), rel, path,
                                     self._stock_path(rel))
            if why is not None:
                refused = asis_conflict(
                    pristine_slot(self._by_rel[rel], self._stock_path(rel)),
                    path) is not None
                if compat.messagebox.askyesno(
                        "Using your files as-is",
                        "%s.\n\n%s\n\nConvert just this clip to "
                        "suit the slot? Every other clip keeps whatever it is "
                        "set to." % (why, (
                            "It can't go on the card as it is, so the build "
                            "would refuse it."
                            if refused else
                            "As things stand this file goes onto the card "
                            "exactly as it is, and the machine plays its "
                            "sound over a black picture.")), icon="warning"):
                    self._asis[rel] = False
                    self.log("Replace Video: %s is set to be converted, "
                             "whatever the box below says." % rel, "info")
                else:
                    self.log(
                        "Replace Video: %s — %s; %s. Right-click the row → "
                        "This clip's conversion to change just this one."
                        % (rel, why, "the build will refuse it" if refused
                           else "it goes on the card as it is"), "error")
        if rel in self._m_follow:
            # PAD-444: a mode that played its shared clip gets a clip of its own
            if not self._m_materialize(rel):
                return False
            self._m_publish()
        self._assign[rel] = path
        self._native_notice({rel: path})
        self._offer_loop(rel, path)
        self._save_staged()
        note = vh.conversion_note(self._by_rel.get(rel), rel, path,
                                  self._asis_for(rel),
                                  bool(self.video_trim_var.get()),
                                  self._stock_path(rel))
        self.log("Replace Video: %s ← %s%s"
                 % (rel, os.path.basename(path),
                    ("  (%s)" % note) if note else ""), "info")
        self._update_trim_enabled()
        self._refresh_list()
        if rel == self._current:
            self._reload_rep_pane(rel)
            self._update_note(rel)
        self._reselect([rel])
        return True

    @rpc
    @undoable("the conversion of %s")
    def set_asis(self, rel, value):
        """MainWindow._video_set_asis: this clip's own conversion setting
        (None = follow the box)."""
        if rel not in self._by_rel:
            return False
        if value is None:
            self._asis.pop(rel, None)
            word = ("as-is" if self.video_no_conversion_var.get()
                    else "converted")
            self.log("Replace Video: %s follows the box below again (%s)."
                     % (rel, word), "info")
        else:
            self._asis[rel] = bool(value)
            self.log("Replace Video: %s is set to %s, whatever the box "
                     "below says." % (rel, "go on as-is" if value
                                      else "be converted"), "info")
        self._save_staged()
        self._update_trim_enabled()
        self._probe_conv_async()
        self._refresh_list()
        if rel == self._current:
            self._update_note(rel)
        return True

    def _stock_seconds(self, rel):
        """How long the game's own clip in *rel* runs: its ``.orig/``
        snapshot once a build has staged over it, else the slot's probe."""
        return self._stock_secs(rel, probe=True) or 0.0

    def _read_first(self, rel, path):
        """PAD-2638: read what a pick needs to know of *path* and the stock clip on a thread of its own, with the loop
        turning.  The answers are kept, so the questions below find them; asked on the loop, ffprobe held every tab
        still until it was done (up to 30 s a file on a slow drive).  False when the project changed meanwhile."""
        from ...core.video import detect_video_info
        folder, stock = self._scan_dir, self._stock_path(rel)
        done = threading.Event()

        def work():
            try:
                for p in (path, stock):
                    if p and os.path.isfile(p):
                        detect_video_info(p)
                        self._secs_of(p, probe=True)
            except Exception:                           # noqa: BLE001 - asked again below, where it is handled
                pass
            finally:
                done.set()

        threading.Thread(target=work, daemon=True, name="video-pick").start()
        with self._u_apart():
            self.ctx.loop.pump_until(done)
        return self._scan_dir == folder and rel in self._by_rel

    def _offer_loop(self, rel, path):
        """PAD-1226: a replacement shorter than the clip it replaces is
        offered a loop to the stock clip's length, rather than holding its
        last frame (or ending early).  Asked only when the clip has no
        length of its own picked yet (or "match the stock clip"), and not
        for a clip going on as-is, whose length can't be changed.  Not asked
        for a file within a second of the stock clip either (Ben, both
        3:20): looping that would only flash its opening at the end."""
        choice = self._length.get(rel)
        if choice not in (None, LENGTH_STOCK) or self._asis_for(rel):
            return
        mine = self._secs_of(path, probe=True) or 0.0
        stock = self._stock_seconds(rel)
        # A file only a few frames short (both read 3:20) would loop just a
        # flash of its opening: ask only when it is a second or more short
        # and the two lengths read differently.
        if (not mine or not stock or stock - mine < 1.0
                or _clock(mine) == _clock(stock)):
            return
        held = choice == LENGTH_STOCK or bool(self.video_trim_var.get())
        if compat.messagebox.askyesno(
                "Shorter than the clip it replaces",
                "%s runs %s and the clip it replaces (%s) runs %s.\n\n"
                "Loop your file so it plays over and over until it fills "
                "the %s?\n\nNo: %s.  You can change this later: right-click "
                "the clip → This clip's length."
                % (os.path.basename(path), _clock(mine),
                   os.path.basename(rel), _clock(stock), _clock(stock),
                   "it plays once and holds its last frame to the end"
                   if held else "it plays once, %s long" % _clock(mine))):
            self._length[rel] = LENGTH_LOOP
            self.log("Replace Video: %s will loop %s to fill the stock "
                     "clip's %s." % (rel, os.path.basename(path),
                                     _clock(stock)), "info")

    @rpc
    @undoable("the length of %s")
    def set_length(self, rel, value):
        """This clip's own length (PAD-215): None follows the Trim / pad
        box, "stock" cuts or pads to the stock clip, "loop" cuts a longer
        replacement to it and plays a shorter one over and over to fill it
        (PAD-1226), "stretch" slows the replacement down or speeds it up to
        run exactly the stock clip's length (PAD-1232), "full" keeps the replacement's own length, "custom"
        asks for a number of seconds."""
        slot = self._by_rel.get(rel)
        if slot is None:
            return False
        if value == "custom":
            now = length_seconds(self._length.get(rel)) or slot.duration
            secs = compat.simpledialog.askfloat(
                "Clip length",
                "How many seconds should %s run?\n\nA longer replacement "
                "is cut to this; a shorter one holds its last frame to "
                "fill it." % os.path.basename(rel),
                initialvalue=("%g" % round(now, 2)) if now else "",
                minvalue=0.1, maxvalue=3600)
            if secs is None:
                return False
            value = round(float(secs), 3)
        if value is None:
            self._length.pop(rel, None)
            self.log("Replace Video: %s follows the Trim / pad box again."
                     % rel, "info")
        elif _length_ok(value):
            self._length[rel] = value
            what = ("%g s" % value if length_seconds(value) else
                    "the stock clip's length" if value == LENGTH_STOCK
                    else "the stock clip's length, your file looped to fill "
                    "it" if value == LENGTH_LOOP
                    else "the stock clip's length, your file %s to fit it"
                    % self._speed_note(rel) if value == LENGTH_STRETCH
                    else "your file's own length")
            self.log("Replace Video: %s will run %s, whatever the Trim / "
                     "pad box says." % (rel, what), "info")
            if self._asis_for(rel):
                self.log("Replace Video: %s goes on as-is, so its length "
                         "can't be changed until it is converted (right-"
                         "click → This clip's conversion)." % rel, "warning")
        else:
            return False
        self._save_staged()
        self._probe_conv_async()
        self._refresh_list()
        if rel == self._current:
            self._update_note(rel)
            self._reload_rep_pane(rel)  # PAD-1232: its player's speed
        return True

    def _speed_note(self, rel):
        """"played 2.5% slower" for a clip set to fit by speed (PAD-1232),
        "slowed down or sped up" while its lengths aren't known."""
        from ...core.video import speed_words
        mine = self._secs_of(self._assign.get(rel), probe=True)
        stock = self._stock_seconds(rel)
        words = speed_words(mine, stock) if mine and stock else ""
        return ("played " + words) if words else "slowed down or sped up"

    # ---- clearing (the shared Replace-tab clear, kind "video") ---------
    def _applied_rels(self, rels=None):
        """MainWindow._applied_replacement_rels("video", rels)."""
        from ...core import staged_originals
        snaps = staged_originals.snapshot_rels(self._scan_dir or None)
        if rels is None:
            return sorted(rel for rel in snaps if rel in self._by_rel)
        return [rel for rel in dict.fromkeys(rels)
                if rel in snaps and rel in self._by_rel]

    def _targets(self, rels=None):
        """MainWindow._replacement_targets("video", rels)."""
        if rels is None:
            rels = list(self._assign) + list(self._missing) + self._applied_rels()
        applied = set(self._applied_rels(rels))
        return [rel for rel in dict.fromkeys(rels)
                if self._assign.get(rel) or rel in applied or rel in self._missing]

    def _put_back(self, rels):
        """MainWindow._put_back_originals("video", rels)."""
        from ...core import history_log, staged_changes, staged_originals
        scan_dir = self._scan_dir
        done = [rel for rel in rels if staged_originals.revert(scan_dir, rel)]
        if not done:
            return []
        self._changed.difference_update(done)
        data = staged_changes.load(scan_dir)
        names = data.get("replacement_names") or {}
        if any(rel in names for rel in done):
            for rel in done:
                names.pop(rel, None)
            data["replacement_names"] = names
            staged_changes.save(scan_dir, data)
        for rel in done:
            self._rep_names.pop(rel, None)
        history_log.record(scan_dir, [
            "%s  %s  put back to the extract's original (its replacement "
            "was cleared)" % ("video", rel) for rel in done])
        return done

    def _clear_picks(self, rels, reselect=True):
        """MainWindow._clear_replacement_picks("video", rels)."""
        rels = list(dict.fromkeys(rels))
        picks = [rel for rel in rels if rel in self._assign or rel in self._missing]
        applied = [] if self._is_running() else self._applied_rels(rels)
        if not picks and not applied:
            return 0
        for rel in picks:
            self._assign.pop(rel, None)
            self._missing.pop(rel, None)
            self._color.pop(rel, None)
        restored = self._put_back(applied)
        self._stock_on.difference_update(rels)
        self._save_staged()
        gone = list(dict.fromkeys(picks + restored))
        if len(gone) == 1:
            msg = "%s: cleared replacement for %s" % (_LABEL, gone[0])
            if restored:
                msg += (" and put the card's original file back in the "
                        "project folder")
        else:
            msg = ("%s: cleared %d replacements (the folder's history log "
                   "names each one)" % (_LABEL, len(gone)))
            if restored:
                msg += ("; %d of them had already been applied to the "
                        "project folder and have the card's original file "
                        "back" % len(restored))
        self.log(msg, "info")
        stuck = [rel for rel in applied if rel not in restored]
        if stuck:
            self.log(
                "%s: could not put the card's original file back in %s — is "
                "it open in another program? Clear it again once it is "
                "closed." % (_LABEL, ", ".join(stuck[:3])
                             + (" and %d more" % (len(stuck) - 3)
                                if len(stuck) > 3 else "")), "warning")
        self._update_trim_enabled()
        self._refresh_list()
        if self._current in set(gone):
            self._reload_rep_pane(self._current)
            self._update_note(self._current)
        if reselect:
            alive = [rel for rel in gone
                     if rel in self._index
                     and self._index[rel] in set(self.get("view") or [])]
            if alive:
                self._reselect(alive)
        self._update_clear_all()
        self._m_after_clear(gone)
        return len(gone)

    def _clear_confirm_text(self, targets, question):
        """MainWindow._clear_confirm_text("video", ...)."""
        applied = len(self._applied_rels(targets))
        if not applied:
            return ("%s\n\nThis only drops the picks: none of your own files "
                    "are touched." % question)
        one = applied == 1
        return ("%s\n\n%d of these %s already applied to the project folder "
                "(by a build, or by Start on the Emulate tab), and %s back "
                "to the card's original file. None of your own files are "
                "touched."
                % (question, applied, "is" if one else "are",
                   "it goes" if one else "they go"))

    @rpc
    @undoable("clearing %s", "clearing %d replacements")
    def clear(self, rels):
        """The row menu's "Clear replacement(s)": one row, or the selected
        rows (MainWindow._video_clear_selected /
        _clear_selected_replacements)."""
        rels = [r for r in (rels or []) if r in self._by_rel]
        if not rels:
            return 0
        n = (self._video_theme() if hasattr(self, "_video_theme") else 1)
        if n > 1:                                       # Simon (2026-12-16): the theme's own clips back to theme 1's
            return self._theme_clear(rels, n)
        if len(rels) == 1:
            return self._clear_picks(rels)
        targets = self._targets(rels)
        if len(targets) > 1 and not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear the replacements for these %d "
                             "slots?" % len(targets))):
            return 0
        return self._clear_picks(rels)

    @rpc
    @undoable("Clear replacements")
    def clear_all(self):
        """The Clear replacements… button (MainWindow._clear_all_
        replacements("video"))."""
        if self._is_running():
            return 0
        targets = self._targets()
        n = len(targets)
        if not n:
            compat.messagebox.showinfo(
                "Clear replacements",
                "Nothing is picked on this tab, so there is nothing to "
                "clear.")
            return 0
        if not compat.messagebox.askyesno(
                "Clear replacements",
                self._clear_confirm_text(
                    targets, "Clear all %d replacement%s on this tab?"
                             % (n, "" if n == 1 else "s"))):
            return 0
        return self._clear_picks(targets, reselect=False)

    def _update_clear_all(self):
        """MainWindow._update_clear_all_btn("video")."""
        live = (not self._is_running()) and bool(self._targets()) \
            if self._slots else False
        self.set(can_clear=bool(live))

    # ---- Replace from folder… (MainWindow._replace_from_folder) --------
    @rpc
    @undoable("Replace from folder")
    def replace_from_folder(self):
        from ...core import folder_match
        if self._is_running():
            return False
        slot_rels = [rel for rel in self._by_rel if rel not in self._foreign
                     and rel not in self._m_virtual]
        if not slot_rels:
            compat.messagebox.showinfo(
                "Replace from folder",
                "There are no slots on this tab to match files to yet. Set "
                "the project folder on the Extract tab and Scan first.")
            return False
        folder = self.window.ask_folder(
            "video_replacement", "Choose a folder of replacement files")
        if not folder:
            return False
        folder = os.path.normpath(folder)
        project = self._assets_path()
        if project:
            a = os.path.normcase(os.path.abspath(folder))
            b = os.path.normcase(os.path.abspath(project))
            if a == b or a.startswith(b.rstrip(os.sep) + os.sep) \
                    or b.startswith(a.rstrip(os.sep) + os.sep):
                compat.messagebox.showwarning(
                    "Replace from folder",
                    "That folder is part of the project folder, and the "
                    "files in the project folder are the card's own. Keep "
                    "your replacement files in a folder of their own, "
                    "outside the project, and choose that one.")
                return False
        found = folder_match.match_folder(folder, slot_rels,
                                          vh.FOLDER_MATCH_EXTS)
        pairs = found["pairs"]
        fingerprinted = [f for f in found["unmatched"]
                         if folder_match.FINGERPRINT_RE.search(f)]
        fingerprint_note = (
            "\n\nScene pictures and font glyphs are named with a fingerprint "
            "of the card they were extracted from (the 8 letters and digits "
            "at the end, like _bba78124), so the same picture from a "
            "different card, or from a card that was already built with "
            "changes, has a different name. To carry those over, use "
            "\"Transfer Mods to New Version\" on the Mod Pack tab with that "
            "extract's whole folder as the old extract."
            if fingerprinted else "")
        if not pairs:
            compat.messagebox.showinfo(
                "Replace from folder",
                "None of the %d file(s) in that folder is named like a slot "
                "on this tab. Files pair by name: the file type and capital "
                "letters don't matter, and subfolders are fine.%s"
                % (found["files"], fingerprint_note))
            return False
        n = len(pairs)
        lines = ["Use %d file(s) from\n%s\nas replacements, each for the slot "
                 "with its name?" % (n, folder)]
        # As-is goes by what a file IS: an .mp4 for a .mov slot stays as-is
        asis = [rel for rel in found["retyped"] if self._asis_for(rel)]
        to_convert = [rel for rel, why in zip(asis, asis_conflicts(
            (pristine_slot(self._by_rel[rel], self._stock_path(rel)),
             pairs[rel]) for rel in asis)) if why]
        kept = len(asis) - len(to_convert)
        converted = len(found["retyped"]) - kept
        if found["retyped"]:
            slot = found["retyped"][0]
            lines.append(
                "%d of them are a different file type from their slot (%s "
                "for %s). That's fine: %s%s"
                % (len(found["retyped"]),
                   os.path.basename(pairs[slot]), os.path.basename(slot),
                   "each is converted to suit its slot, like any other pick."
                   if not kept else
                   "the ones that suit their slot go on as they are (%d)%s."
                   % (kept, ", and the rest are converted (%d)" % converted
                      if converted else ""),
                   (" %d of those clips were set to go on as-is, but their "
                    "files don't suit the slot, so just those are set "
                    "to be converted." % len(to_convert))
                   if to_convert else ""))
        already = [rel for rel in pairs if self._assign.get(rel)]
        if already:
            lines.append("%d of those slots already have a replacement "
                         "picked; it is swapped for the file from this "
                         "folder." % len(already))
        left = (len(found["unmatched"]) + len(found["ambiguous"])
                + len(found["duplicates"]))
        if left:
            lines.append("%d file(s) in the folder are left out; the log "
                         "names them." % left)
        if not compat.messagebox.askyesno("Replace from folder",
                                          "\n\n".join(lines)
                                          + fingerprint_note):
            return False
        self._assign.update(pairs)
        self._native_notice(pairs)
        for rel in to_convert:
            self._asis[rel] = False
        self._save_staged()
        self.log(
            "%s: picked %d replacement(s) by name from %s%s."
            % (_LABEL, n, folder,
               (" (%d of a different file type, converted to suit their "
                "slot)" % converted) if converted else ""),
            "info")
        if to_convert:
            self.log(
                "%s: %s set to be converted, whatever the box below says — "
                "their files don't suit the slot as they are."
                % (_LABEL, vh.folder_match_list(to_convert)), "info")
        if found["unmatched"]:
            self.log("%s: %d file(s) named like no slot on this tab: %s"
                     % (_LABEL, len(found["unmatched"]),
                        vh.folder_match_list(found["unmatched"])), "warning")
        if found["ambiguous"]:
            self.log(
                "%s: %d file(s) named like more than one slot, so left out "
                "(put each in a subfolder named like its slot's to say "
                "which): %s"
                % (_LABEL, len(found["ambiguous"]),
                   vh.folder_match_list(found["ambiguous"])), "warning")
        if found["duplicates"]:
            self.log(
                "%s: %d file(s) left out because another file in the folder "
                "has the same name: %s"
                % (_LABEL, len(found["duplicates"]),
                   vh.folder_match_list(found["duplicates"])), "warning")
        if fingerprinted:
            self.log(
                "%s: %d of the left-out files are scene pictures or glyphs "
                "named for a different card's contents; \"Transfer Mods to "
                "New Version\" carries those over by content."
                % (_LABEL, len(fingerprinted)), "warning")
        self._update_trim_enabled()
        self._refresh_list()
        if self._current in pairs:
            self._reload_rep_pane(self._current)
            self._update_note(self._current)
        self._update_clear_all()
        return True

    # ------------------------------------------------------------------
    # Save settings to a file / Load settings from a file (PAD-300)
    # ------------------------------------------------------------------
    def _settings_dir(self):
        folder = self._assets_path()
        if self._scan_dir and folder and vh.same_dir(self._scan_dir, folder):
            return self._scan_dir
        return ""

    @rpc
    def settings_save(self):
        """More > Save settings to a file...: this tab's picks and options
        (not the files) in one small file.  Returns its path, or None."""
        from .. import tab_settings_ui
        folder = self._settings_dir()
        return tab_settings_ui.save_media(self, "video", folder, bool(folder),
                                          self._save_staged)

    @rpc
    def settings_load(self, path=None):
        """More > Load settings from a file...: merge a saved settings file
        into this project and re-scan."""
        from .. import tab_settings_ui
        return tab_settings_ui.load_media(
            self, "video", self._settings_dir(),
            set(self._by_rel) - set(self._m_virtual),
            self._is_running(), self._save_staged,
            self._scan_async, path)

    # ---- Export CSV (MainWindow._video_export_csv) ----------------------
    @rpc
    def export_csv(self):
        if not self._slots:
            compat.messagebox.showinfo("Export CSV",
                                       "Scan an assets folder first — the "
                                       "video table is empty.")
            return False
        path = self.window.ask_save(
            "video_csv", "Save video table as CSV",
            initialfile="video_slots.csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
            defaultextension=".csv")
        if not path:
            return False
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Original Video", "Length", "Resolution",
                            "Format", "Audio", "Replacement", "Convert",
                            "Changed On Disk", "Color Profile"])
                for s in sorted(self._slots, key=lambda q: q.rel_path):
                    rel = s.rel_path
                    rep = self._assign.get(rel, "")
                    w.writerow([
                        rel, s.duration_str(), s.resolution_str(),
                        vh.fmt_cell(self._mfr_key(), s),
                        s.info.audio_summary() if s.info else "",
                        rep,
                        self._conv_cache.get(self._conv_key(rel, rep), "")
                        if rep else "",
                        "yes" if rel in self._changed else "",
                        "yes" if self._color_state(rel) else "",
                    ])
        except OSError as e:
            compat.messagebox.showerror("Export CSV",
                                        "Couldn't write the CSV:\n%s" % e)
            return False
        self.log("Video table exported: %d slot(s) → %s"
                 % (len(self._slots), os.path.normpath(path)), "success")
        return True

    # ---- Export compare report (PAD-812) ----------------------------------
    def _report_stock(self, rel):
        """The game's own clip *rel* stands in for: its pristine snapshot,
        the shared clip's for a mode's own clip new to the card (PAD-444:
        its file is a copy of that one, and a Write puts the replacement
        over it), else the slot's file as the extract left it."""
        snap = self._stock_path(rel)
        if snap:
            return rel, snap, None
        of = self._m_of.get(rel)
        on_card = rel in ((self._m_clips.name_of if self._m_clips else {})
                          or {})
        if of and (rel in self._m_virtual
                   or (rel in self._m_copy and not on_card)):
            snap = self._stock_path(of)
            slot = self._by_rel.get(of)
            if snap:
                return of, snap, None
            if slot is not None:
                return of, slot.abs_path, slot.info
        slot = self._by_rel.get(rel)
        if slot is None:
            return rel, "", None
        return rel, slot.abs_path, slot.info

    def compare_entries(self):
        """Every clip the project plays in a slot's place, as
        :class:`core.video_compare_report.Entry` items in list order: each
        replacement, each random clip, and each mode's row of a shared clip
        that plays another mode's replacement (PAD-444)."""
        from ...core import video_compare_report as VR
        by_rel, follow = {}, []
        for s in sorted(self._m_slots(), key=lambda q: q.rel_path.lower()):
            rel = s.rel_path
            modes = ", ".join(self._m_label(m)
                              for m in self._m_modes.get(rel) or ())
            rep = self._assign.get(rel) or ""
            if not rep and self._m_follow.get(rel):
                follow.append((rel, modes))
                continue
            files = self._variants.get(rel) or []
            if not rep and not files:
                continue
            stock_rel, stock_path, stock_info = self._report_stock(rel)
            asis = self._goes_asis(rel, rep) if rep else self._asis_for(rel)
            choice = self._length.get(rel)
            if asis:
                after = VR.AFTER_OWN
            elif length_seconds(choice):
                after = length_seconds(choice)
            else:
                after = VR.AFTER_STOCK if self._trim_for(rel) else VR.AFTER_OWN
            base = dict(slot=rel, stock_rel=stock_rel, stock_path=stock_path,
                        stock_info=stock_info, played_in=modes, after=after,
                        asis=asis)
            n = 1 + len(files)
            got = []
            if rep:
                got.append(VR.Entry(
                    what=("Replacement (%s's own clip)"
                          % self._m_label(self._m_copy[rel]["mode"])
                          if rel in self._m_copy else "Replacement")
                    + (", random clip 1 of %d" % n if files else ""),
                    file=rep, **base))
            else:
                got.append(VR.Entry(what="Game's own clip, random clip 1 of %d"
                                    % n, file="", **base))
            for k, f in enumerate(files, 2):
                got.append(VR.Entry(what="Random clip %d of %d" % (k, n),
                                    file=f, **base))
            by_rel[rel] = got
        # a mode's row of a shared clip with no replacement of its own plays
        # whatever the lead mode's row plays (PAD-444): the same rows, its own
        for rel, modes in follow:
            lead = self._m_follow[rel]
            words = self._m_moment_words((self._m_modes.get(rel) or [""])[0])
            head = (words[2][:1].upper() + words[2][1:] if words
                    else "Same clip as %s" % self._m_label(lead))
            for e in by_rel.get(self._m_of.get(rel) or "", ()):
                by_rel.setdefault(rel, []).append(replace(
                    e, slot=rel, played_in=modes,
                    what="%s: %s" % (head, e.what[0].lower() + e.what[1:])))
        out = []
        for rel in sorted(by_rel, key=str.lower):
            out.extend(by_rel[rel])
        return out

    @rpc
    def export_compare(self, path=None):
        """More > Export compare report (CSV)...: every replacement, random
        clip and mode's shared-clip row beside the stock clip it stands in
        for, its length to the hundredth of a second first (PAD-812). The
        files are probed and the CSV written off the loop."""
        from ...core import video_compare_report as VR
        if not self._slots:
            compat.messagebox.showinfo("Export compare report",
                                       "Scan an assets folder first — the "
                                       "video table is empty.")
            return False
        entries = self.compare_entries()
        if not entries:
            compat.messagebox.showinfo(
                "Export compare report",
                "No clip has a replacement or random clips yet, so there is "
                "nothing to compare with the game's own clips.")
            return False
        if not path:
            path = self.window.ask_save(
                "video_csv", "Save the video compare report as CSV",
                initialfile="video_compare.csv",
                filetypes=[("CSV files", "*.csv"), ("All files", "*.*")],
                defaultextension=".csv")
        if not path:
            return False
        if self._report_busy:
            self.log("Replace Video: the compare report is still being "
                     "made.", "warning")
            return False
        self._report_busy = True
        self.set(report_busy=True)
        self.log("Replace Video: reading %d clip(s) for the compare report…"
                 % len(entries), "info")

        def _work():
            try:
                n, err = VR.write(path, entries), None
            except OSError as e:
                n, err = 0, e
            self.ctx.loop.post(self._compare_done, path, n, err)

        threading.Thread(target=_work, daemon=True,
                         name="video-compare-report").start()
        return True

    def _compare_done(self, path, n, err):
        self._report_busy = False
        self.set(report_busy=False)
        if err is not None:
            compat.messagebox.showerror(
                "Export compare report", "Couldn't write the CSV:\n%s" % err)
            return
        self.log("Video compare report exported: %d clip(s) → %s"
                 % (n, os.path.normpath(path)), "success")

    # ==================================================================
    # the row menu
    # ==================================================================
    @rpc
    def row_menu(self, rels):
        """What the right-click menu offers for *rels* (one row, or a
        multi-row selection: MainWindow._video_on_tree_right /
        _add_multi_row_clear)."""
        rows = [rel for rel in (rels or []) if rel in self._by_rel]
        if len(rows) >= 2:
            return {"multi": True, "rows": len(rows),
                    "targets": len(self._targets(rows)),
                    "sharp": self._sh_menu(rows),
                    "ff": self._ff_menu(rows),
                    "csave": (self._cs_menu_label(len(rows))
                              if self._per_file_colour() else None)}
        if not rows:
            return None
        rel = rows[0]
        flag = self._asis.get(rel)
        return {
            "multi": False, "rel": rel,
            "has_pick": bool(self._assign.get(rel)),
            "show_rep": reveal_menu_label("replacement") if self._assign.get(rel) else "",
            "open_rep": bool(self._open_target(rel, "rep")),
            "cut": self._cc_offered(),                       # PAD-2344
            "still": still_clip.offered(self.mfr),           # PAD-2551
            "make": clip_maker.offered(self.mfr),            # PAD-2719
            "cutout": self._cut_offered(rel),                # PAD-2462
            "can_clear": bool(self._targets([rel])),
            "sharp": self._sh_menu([rel]),
            "ff": self._ff_menu([rel]),
            # parity: Video extras (scenes, modes, themes) read the Stern game program
            "stern": self._mfr_key() == "stern",
            "scenes": self._scene_browser() is not None,
            "asis": {None: "box", True: "asis", False: "convert"}[flag],
            "follow": ("as-is" if self.video_no_conversion_var.get()
                       else "convert"),
            "length": _length_key(self._length.get(rel)),
            "length_secs": length_seconds(self._length.get(rel)),
            "length_follow": ("stock length" if self.video_trim_var.get()
                              else "full length"),
            "color": (None if (self._color_state(rel) is None
                               or not self._assign.get(rel)) else
                      {None: "box", True: "on", False: "off"}[
                          self._color.get(rel)]),
            "color_follow": "corrected" if self._color_all else "own colors",
            "reveal": vh.reveal_menu_label(),
            "variants": self._variant_menu(rel),
            "partition": bool(self.mfr is not None
                              and self.mfr.finds_partition_files()
                              and self.window.tab_visible("Partition Explorer")
                              and getattr(self.window, "find_in_partition",
                                          None) is not None),
            "see": see_in_game.menu_entry(self.window),       # PAD-2289
            # PAD-444: a mode's own clip an earlier build made plays the shared one again
            "back": (self._m_preview(rel) or {}).get("back") or "",
            "back_label": (self._m_preview(rel) or {}).get("back_label") or "",
            "csave": (self._cs_menu_label(1) if self._per_file_colour()
                      else None),
        }

    @rpc
    def see_game(self, rel):
        """PAD-2289: the row menu's "See it in the game"."""
        if rel not in self._by_rel:
            return False
        return see_in_game.go(self.window, "video", rel, self._scan_dir,
                              bool(self._assign.get(rel)) or self._slot_changed_on_disk(rel))

    # -- random clips (PAD-446) ---------------------------------------------
    def _variant_menu(self, rel):
        """The row menu's "Random clips" part: ``{why, n, max, files}``, or
        None where the plugin offers no random clips."""
        offer = self._var_offer
        files = self._variants.get(rel) or []
        if offer is None and not files:
            return None
        offer = offer or {}
        why = offer.get("why") or (offer.get("slots") or {}).get(rel, "")
        if not why and rel in self._m_follow and not self._assign.get(rel):
            # PAD-444: a mode's row that plays another mode's clip has no clip of its own
            # to vary until it is given one; the clip it plays varies in that mode's row
            words = self._m_moment_words((self._m_modes.get(rel) or [""])[0])
            why = ("this row plays %s; give it a replacement first" % words[2] if words else
                   "this row plays the same clip as %s's; give it a replacement first, or "
                   "add the random clips in that row" % self._m_label(self._m_follow[rel]))
        elif rel in self._m_copy and rel not in ((self._m_clips.name_of if self._m_clips
                                                   else {}) or {}):
            why = ("this is %s's own clip, new to the card: random clips go on a clip the card "
                   "already has, so build it onto the card first"
                   % self._m_label(self._m_copy[rel]["mode"]))
        return {"why": why or "", "n": len(files),
                "max": int(offer.get("max") or 0),
                "files": [{"i": i, "name": os.path.basename(f),
                           "show": reveal_menu_label(os.path.basename(f))}   # PAD-2430
                          for i, f in enumerate(files)]}

    # -- where the picked files are (PAD-2430) ------------------------------
    @rpc
    def reveal_pick(self, rel, i=None):
        """Show the row's replacement in the file browser, or its random clip *i*."""
        files = self._variants.get(rel) or []
        if i is None:
            return reveal_picked(self.ctx, self._assign.get(rel))
        return 0 <= int(i) < len(files) and reveal_picked(self.ctx, files[int(i)])

    def _variants_words(self, rel):
        """What the row and the preview say of a slot's random clips, or
        "" for a slot that has none."""
        files = self._variants.get(rel) or []
        if not files:
            return ""
        own = (os.path.basename(self._assign[rel]) if self._assign.get(rel)
               else "the game's own clip")
        return ("Plays one of %d clips at random each time, and none of them "
                "again in the same game until all have played: %s, %s." % (
                    1 + len(files), own,
                    ", ".join(os.path.basename(f) for f in files)))

    def _variants_changed(self, rel):
        self._save_staged()
        self._refresh_list()
        if rel == self._current:
            self._update_note(rel)
        self._reselect([rel])

    @rpc
    @undoable("the random clips of %s")
    def add_variants(self, rel):
        """PAD-446: more clips the game may play in this slot's place, one
        of them at random each time (the file picker takes several)."""
        menu = self._variant_menu(rel) if rel in self._by_rel else None
        if not menu or menu["why"]:
            return False
        files = list(self._variants.get(rel) or [])
        room = menu["max"] - len(files)
        if room <= 0:
            self.log("Replace Video: %s already has %d random clips, the most "
                     "a slot can have." % (rel, len(files)), "warning")
            return False
        if rel != self._current:
            self._load_track(rel)
        self.stop_all_preview_playback()
        picked = self.window.ask_open(
            "video_replacement",
            "Choose clips the game can play at random in place of %s" % rel,
            vh.PICK_FILETYPES, multiple=True)
        if isinstance(picked, str):
            picked = [picked] if picked else []
        picked = [os.path.normpath(p) for p in (picked or ()) if p]
        if not picked:
            return False
        if len(picked) > room:
            self.log("Replace Video: %s can take %d more random clip(s); the "
                     "first %d were added." % (rel, room, room), "warning")
            picked = picked[:room]
        files += picked
        self._variants[rel] = files
        self.log("Replace Video: %s ← %s, played at random (%d clips: the "
                 "slot's own and %d more)."
                 % (rel, ", ".join(os.path.basename(p) for p in picked),
                    1 + len(files), len(files)), "info")
        self._variants_changed(rel)
        return True

    @rpc
    def variants_why(self, rel):
        """PAD-446: why this slot cannot play other clips at random."""
        menu = self._variant_menu(rel)
        if not menu or not menu["why"]:
            return False
        compat.messagebox.showinfo("Random clips", menu["why"])
        return True

    @rpc
    @undoable("the random clips of %s")
    def remove_variant(self, rel, index):
        """PAD-446: take one random clip off the slot."""
        files = list(self._variants.get(rel) or [])
        try:
            gone = files.pop(int(index))
        except (TypeError, ValueError, IndexError):
            return False
        if files:
            self._variants[rel] = files
        else:
            self._variants.pop(rel, None)
        self.log("Replace Video: %s no longer plays %s at random."
                 % (rel, os.path.basename(gone)), "info")
        self._variants_changed(rel)
        return True

    @rpc
    @undoable("the random clips of %s")
    def clear_variants(self, rel):
        """PAD-446: the slot plays its one clip again."""
        if not self._variants.pop(rel, None):
            return False
        self.log("Replace Video: %s plays one clip again (its random clips "
                 "were taken off)." % rel, "info")
        self._variants_changed(rel)
        return True

    # -- random clips as a file of their own (PAD-553) -----------------------
    @rpc
    def variants_save(self):
        """More > Save the random clips to a file...: every slot's random clips, the clips
        themselves too, in one file another project loads. Returns its path, or None."""
        from ...plugins.stern import media_share as MS
        project = self._assets_path()
        if not project or not self._variants:
            compat.messagebox.showinfo(
                "Save the random clips",
                "This project has no random clips to save: no clip plays one of several yet "
                "(right-click a clip > Random clips).")
            return None
        self._save_staged()
        path = self.window.ask_save(
            "random_clips_file", "Save the random clips to a file",
            initialfile="%s random clips.zip" % (os.path.basename(os.path.normpath(project))
                                                 or "project"),
            filetypes=[("PAD random clips", "*.zip")], defaultextension=".zip")
        if not path:
            return None
        try:
            got = MS.save_random_clips(project, path)
        except (MS.ShareError, OSError) as e:
            compat.messagebox.showinfo("Save the random clips", str(e))
            return None
        self.log("Replace Video: saved the random clips of %d clip(s) (%d file(s)) to %s."
                 % (got["slots"], got["files"], path), "success")
        if got["gone"]:
            compat.messagebox.showinfo(
                "Save the random clips", "Saved to %s.\n\nLeft out, no longer on this PC: %s."
                % (os.path.basename(path), ", ".join(os.path.basename(f) for _r, f in got["gone"])))
        return path

    @rpc
    @undoable("Load random clips")
    def variants_load(self, path=None):
        """More > Load random clips from a file...: a file Save the random clips to a file
        wrote, here or on another PC, onto this project's clips (the same clip found by what it
        is or where the card keeps it when this card names it otherwise). A clip's random clips
        replace the ones it has (asked first). Returns the report, or None."""
        from ...plugins.stern import media_share as MS
        project = self._assets_path()
        if not project or self._is_running():
            return None
        if not path:
            path = self.window.ask_open("random_clips_file", "Load random clips from a file",
                                        [("PAD random clips", "*.zip"), ("All files", "*.*")])
            if isinstance(path, (list, tuple)):
                path = path[0] if path else ""
        if not path:
            return None
        try:
            got = MS.load_random_clips(project, path)
        except (MS.ShareError, OSError) as e:
            compat.messagebox.showinfo("Load random clips", str(e))
            return None
        found = {rel: files for rel, files in got["variants"].items() if rel in self._by_rel}
        left = list(got["left"]) + [(rel, "this project's scan does not list it")
                                    for rel in got["variants"] if rel not in found]
        if not found:
            compat.messagebox.showinfo(
                "Load random clips", "Nothing in %s could be loaded here:\n\n%s" % (
                    os.path.basename(path), "\n".join("%s: %s" % (os.path.basename(r), w)
                                                      for r, w in left[:12])))
            return None
        clash = sorted(rel for rel in found if self._variants.get(rel))
        if clash and not compat.messagebox.askyesno(
                "Load random clips",
                "%d of the clips in %s already play other clips at random here (%s). Loading "
                "replaces those.\n\nLoad the file?" % (
                    len(clash), os.path.basename(path),
                    ", ".join(os.path.basename(r) for r in clash[:6])
                    + (", ..." if len(clash) > 6 else ""))):
            return None
        for rel, files in found.items():
            self._variants[rel] = list(files)
        self.set(var_share=True)
        self._save_staged()
        self._refresh_list()
        if self._current in found:
            self._update_note(self._current)
        self._reselect(sorted(found)[:1])
        self.log("Replace Video: loaded the random clips of %s: %d clip(s), the files in the "
                 "\"%s\" folder." % (os.path.basename(path), len(found), MS.CLIPS_DIR), "success")
        lines = ["%d clip(s) play one of several at random: %s." % (
            len(found), ", ".join(os.path.basename(r) for r in sorted(found)[:6])
            + (", ..." if len(found) > 6 else ""))]
        made = (got["about"] or {}).get("label")
        if made:
            lines.append("The file was saved from a project of %s." % made)
        for r, to, how in got["found"]:
            self.log("Replace Video: %s from the file is %s here (%s)." % (
                os.path.basename(r), os.path.basename(to), how), "info")
        if got["found"]:
            lines.append("%d clip(s) have another name on this card and were found by what "
                         "they are (the log names them)." % len(got["found"]))
        for r, why in left:
            self.log("Replace Video: %s from the file is left out: %s." % (r, why), "warning")
        if left:
            more = len(left) - 6
            lines.append("Left out: %s%s." % ("; ".join(
                "%s (%s)" % (os.path.basename(r), w) for r, w in left[:6]),
                " and %d more (the log names them)" % more if more > 0 else ""))
        compat.messagebox.showinfo("Load random clips", "\n\n".join(lines))
        return {"loaded": len(found), "found": len(got["found"]), "left": len(left)}

    def _scene_browser(self):
        for name in ("_open_scene_browser", "open_scene_browser"):
            try:
                fn = getattr(self.window, name)
            except AttributeError:
                continue
            if callable(fn):
                return fn
        return None

    @rpc
    def scene_contents(self, rel):
        """"Show scene contents…" (Stern): the Scenes window on this clip."""
        fn = self._scene_browser()
        if fn is None or rel not in self._by_rel:
            return False
        fn(preselect_video=rel)
        return True

    def _open_target(self, rel, which):
        """The file "Open in default app" hands the OS (PAD-208): the
        slot's own clip, or its assigned replacement when that is a file."""
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        if which == "orig":
            return slot.abs_path
        rep = self._assign.get(rel)
        return rep if isinstance(rep, str) and os.path.isfile(rep) else None

    @rpc
    def open_default(self, rel, which="orig"):
        """"Open in default app": the clip in the OS's own player."""
        path = self._open_target(rel, which)
        if path is None:
            return False
        from ..shellx_common import open_in_default_app_or_warn
        return open_in_default_app_or_warn(path)

    @rpc
    def reveal(self, rel):
        slot = self._by_rel.get(rel)
        if slot is None:
            return False
        err = vh.reveal_in_file_manager(slot.abs_path)
        if err:
            compat.messagebox.showwarning(
                "Couldn't open file manager",
                "Couldn't reveal this file:\n%s\n\n%s"
                % (os.path.abspath(slot.abs_path), err))
            return False
        return True

    @rpc
    def find_in_partition(self, rel):
        """"Find in Partition Explorer" (the Partition Explorer's own
        find, handed this clip)."""
        try:
            fn = self.window.find_in_partition
        except AttributeError:
            return False
        fn("video", rel, self._scan_dir)
        return True

    @rpc
    def open_project_folder(self):
        """The project-folder link (MainWindow._open_folder_link)."""
        path = self._assets_path()
        if not path:
            compat.messagebox.showinfo(
                "Open folder",
                "No project folder yet — set it on the Extract tab.")
            return False
        if not os.path.exists(path):
            compat.messagebox.showinfo(
                "Open folder", "This folder doesn't exist yet:\n%s" % path)
            return False
        err = vh.reveal_in_file_manager(path)
        if err:
            compat.messagebox.showwarning(
                "Couldn't open file manager",
                "Couldn't reveal this file:\n%s\n\n%s" % (path, err))
        return True

    @rpc
    def target_spec(self, rel):
        """"What this slot needs…" (MainWindow._video_show_target_spec):
        the data the page's dialog shows, or None after the not-probed
        message."""
        from ...core import video as _video
        slot = self._by_rel.get(rel)
        if slot is None:
            return None
        info = slot.info
        if info is None:
            compat.messagebox.showinfo(
                "What this slot needs",
                "This clip hasn't been probed yet — its Length / Resolution / "
                "Format cells still read \"…\".\n\nGive the scan a moment and "
                "try again. (Without ffmpeg on this machine the app can't "
                "read the clip's format at all.)")
            return None
        spec = _video.dropin_spec(info, slot.ext) or []
        cmd = _video.dropin_ffmpeg_command(info, slot.ext) or ""
        return {"rel": rel, "spec": [list(p) for p in spec], "cmd": cmd,
                "silent": not info.has_audio}

    @rpc
    def copied_command(self, rel):
        self.log("Copied the ffmpeg command for %s." % rel, "info")
        return True

    # ==================================================================
    # the preview panes
    # ==================================================================
    @staticmethod
    def _pane(side, title, path=None, label="", hint=""):
        return {"side": side, "title": title, "path": path or None,
                "label": label, "hint": hint, "facts": None,
                "poster": None, "poster_note": "", "proxy": None,
                "proxy_err": "", "seq": 0}

    def _empty_preview(self):
        return {"rel": None,
                "orig": self._pane("orig", "Original"),
                "rep": self._pane("rep", "Replacement",
                                  hint="no replacement assigned"),
                "pick": None,
                "note": None, "can_clear": False, "has_pick": False}

    def _clear_preview(self):
        """MainWindow._video_clear_preview."""
        self._current = None
        self._pane_seq += 1
        self.set(preview=self._empty_preview())
        self._cmp_reset()

    @rpc
    def select(self, rel, autoplay=None):
        """A row was selected (MainWindow._video_preview_selected; the page
        debounces like the Tk 250 ms job): a different row loads into both
        panes, resuming playback on *autoplay*'s pane; the row already on
        show is left alone, so a playing clip keeps playing."""
        if rel not in self._by_rel:
            return False
        if rel == self._current:
            return True
        self._load_track(rel, autoplay)
        return True

    @rpc
    def activate_pane(self, rel, side):
        """MainWindow._video_activate_pane: ▶ on an empty pane loads the
        selected row, then plays the pane that asked."""
        if rel not in self._by_rel:
            return False
        self._load_track(rel, side if side in ("orig", "rep") else None)
        return True

    @rpc
    def play(self, rel, side="orig"):
        """"▶ Play original" / "▶ Play replacement" (and a row's ▶)."""
        if side == "rep" and not self._assign.get(rel):
            compat.messagebox.showinfo(
                "No Replacement", "Assign a replacement to this slot first.")
            return False
        if rel not in self._by_rel:
            compat.messagebox.showinfo("No Slot Selected",
                                       "Select a clip to preview.")
            return False
        self._load_track(rel, side)
        return True

    def _orig_file(self, rel):
        """The file *rel*'s Original player shows and the player's title: the
        stock clip (its snapshot when a build already changed the slot on
        disk)."""
        from ...core import staged_originals
        slot = self._by_rel.get(rel)
        opath = slot.abs_path if slot else None
        snap_used = False
        changed = self._slot_changed_on_disk(rel)
        if changed:
            snap = staged_originals.snapshot_path(self._scan_dir, rel)
            if snap:
                opath = snap
                snap_used = True
        title = ("Current file (already modified)"
                 if changed and not snap_used
                 else "Original (stock)" if snap_used else "Original")
        return (opath if opath and os.path.isfile(opath) else None), title

    def _orig_pane(self, rel):
        """The Original pane of *rel*."""
        opath, title = self._orig_file(rel)
        self._pane_seq += 1
        if self._is_waiting(rel):               # PAD-2280
            opath = None
            title = ("Original (extracting it next)" if self._live_play == (rel, "orig")
                     else "Original (not extracted yet)")
        if opath:
            orig = self._pane("orig", title, opath,
                              label=os.path.basename(opath))
        else:
            orig = self._pane("orig", title)
        orig["seq"] = self._pane_seq
        return orig

    def _load_track(self, rel, autoplay=None):
        """MainWindow._video_load_track.  Any row loading (a click, ▶, a
        pick) drops a queued "Play sequentially" step (PAD-1527)."""
        if rel not in self._by_rel:
            return
        self._cancel_advance()
        self._current = rel
        self._live_ask(rel, autoplay)           # PAD-2280
        orig = self._orig_pane(rel)
        pv = dict(self.get("preview") or self._empty_preview())
        pv["rel"] = rel
        pv["orig"] = orig
        pv["rep"] = self._rep_pane(rel)
        pv["pick"] = self._picked_pane(pv["rep"])
        pv.update(self._pick_state(rel))
        self.set(preview=pv)
        for pane in (pv["orig"], pv["rep"], pv["pick"]):
            if pane:
                self._load_pane_async(pane)
        if autoplay in ("orig", "rep"):
            self._play_seq += 1
            self.set(play={"side": autoplay, "seq": self._play_seq})
        self._update_note(rel)
        self.publish_look()

    # -- "Play sequentially" (PAD-1527) ------------------------------------
    def _cancel_advance(self):
        job, self._advance_job = self._advance_job, None
        if job:
            self.ctx.loop.after_cancel(job)

    @rpc
    def stopped(self):
        """■ on a pane: drop a queued "Play sequentially" step."""
        self._cancel_advance()
        return True

    def on_tab_changed(self, ns):
        """Another tab was picked: the next clip does not start behind it."""
        if ns != self.ns:
            self._cancel_advance()
            self._hover_stop()

    def _visible_rels(self):
        """The rows as the list shows them: its sort, search, Show and mode
        filter."""
        rows = self._rows
        return [rows[i].get("rel") for i in (self.get("view") or [])
                if 0 <= i < len(rows)]

    @rpc
    def clip_finished(self, side, path=None):
        """A pane's clip played to its end on its own: with "Play
        sequentially" ticked, select the next row the list shows and play it
        on the same pane (Original when that row has no replacement).  It
        stops at the end of the list."""
        pane = (self.get("preview") or {}).get(side)
        if not isinstance(pane, dict) or (path and pane.get("path") != path):
            return False
        if not self.video_play_through_var.get():
            return False
        rel = self._current
        rels = self._visible_rels()
        if rel not in rels:
            return False
        i = rels.index(rel)
        if i + 1 >= len(rels):
            self.log("Replace Video: played through to the end of the list.",
                     "info")
            return False
        nxt = rels[i + 1]
        if side != "orig" and not (self._assign.get(nxt)
                                   or self._stock_coloured(nxt)):
            side = "orig"

        def _advance():
            self._advance_job = None
            if self._current != rel or not self.video_play_through_var.get():
                return
            self._reselect([nxt])
            self._load_track(nxt, side)

        self._cancel_advance()
        self._advance_job = self.ctx.loop.after(120, _advance)
        return True

    def _pick_state(self, rel):
        return {"can_clear": bool(rel and self._targets([rel])),
                "has_pick": bool(rel and self._assign.get(rel)),
                "cut": self._cc_offered(), "cutout": self._cut_offered(rel),
                "still": still_clip.offered(self.mfr), "still_made": bool(self._st_made(rel))}

    def _stock_coloured(self, rel):
        """A game's own clip with its color profile attached (Advanced,
        PAD-336): the card gets its original through the profile."""
        return bool(rel and not self._assign.get(rel)
                    and self._color_state(rel))

    def _rep_file(self, rel):
        """``(file, pick)`` of *rel*'s Replacement player: the pick (*file* is
        its sharpened copy when there is one), else, with no pick, the clip a
        build put in the slot.  ``(None, None)``: nothing to show."""
        from ...core import staged_originals
        rpath = self._assign.get(rel) if rel else None
        n = (self._video_theme() if hasattr(self, "_video_theme") else 1) if rel else 1
        if n > 1:                                       # Simon (2026-12-16): the theme's own clip, else theme 1's
            rpath = self._theme_clips(n).get(rel) or rpath
        if rpath and os.path.isfile(rpath):
            return self._sh_shown(rel, rpath), rpath    # PAD-2290
        if self._stock_coloured(rel):
            return None, None                           # built with its profile or not, it is the game's own clip
        if rel and staged_originals.snapshot_path(self._scan_dir, rel):
            slot = self._by_rel.get(rel)
            cur = slot.abs_path if slot else None
            if cur and os.path.isfile(cur):
                return cur, None
        return None, None

    def _hover_looks(self, rel):
        """The colour steps of the pictures a row shows under the pointer
        (clip_hover.py): the players', each as it opens (PAD-462: a game's
        own clip with its profile attached is drawn through it)."""
        look, folder = self.get("look") or {}, self._assets_path()
        if not (look.get("offered") and look.get("on") and folder and os.path.isdir(folder)):
            return {}
        from ...core import colour_profile
        switch, sw = self._color_state(rel), self._lsw
        steps = colour_profile.video_look(folder, switch, self._own_colours(), overlay_on=sw["overlay"],
                                          files_on=sw["files"], screen_on=sw["screen"], rel=rel)
        return {"orig": steps["rep" if self._stock_coloured(rel) else "orig"], "rep": steps["rep"]}

    def _rep_pane(self, rel):
        """MainWindow._video_load_rep_pane.  PAD-462 (DragonRR): a game's own
        clip with its color profile attached has no replacement, and this
        player says so; its Original player shows it with its profile
        (``_pane_views``), where PAD-448 put a second copy of it here."""
        self._pane_seq += 1
        shown, rpath = self._rep_file(rel)
        if rpath:
            pane = self._pane("rep", "Replacement" if shown == rpath else "Replacement (sharpened)",
                              shown, label=os.path.basename(rpath))
            pane["pick"] = None if shown == rpath else rpath
            # PAD-1232: a clip set to fit by speed plays at that speed here,
            # the page working the rate out from its own length
            if self._length.get(rel) == LENGTH_STRETCH:
                pane["fit_to"] = self._stock_seconds(rel) or None
        elif self._stock_coloured(rel):
            pane = self._pane("rep", "Replacement", hint=STOCK_ON_ORIG)
        elif shown:
            pane = self._pane("rep", "Replacement (your file)", shown,
                              label=self._remembered_rep_name(rel)
                              or os.path.basename(shown))
        else:
            pane = self._pane("rep", "Replacement",
                              hint=self._rep_pane_empty_text(
                                  rel, "no replacement assigned"))
        pane["seq"] = self._pane_seq
        return pane

    def _picked_pane(self, rep, *known):
        """PAD-2766: the clip as picked, while the Replacement pane shows
        its sharpened copy, or None.  *known*: panes that may have shown
        it already; what they worked out is kept, so it is there at once."""
        path = rep.get("pick")
        if not path:
            return None
        pane = self._pane("pick", "As picked", path)
        pane["seq"] = rep["seq"]
        for old in known:
            if old and old.get("path") == path:
                for k in ("facts", "poster", "poster_note", "proxy", "proxy_err"):
                    pane[k] = old.get(k)
                break
        return pane

    # -- PAD-2290: "Sharpen with AI" (webui/sharpen_ui.py) -------------------
    _sh_word = "clip"

    def _sh_save(self):
        self._save_staged()

    def _sh_refresh(self, rel):
        self._reload_rep_pane(rel)

    def _sh_current(self):
        return self._current

    def _sh_pick(self, rel):
        if rel in self._m_virtual:
            return None
        n = self._video_theme()
        return (self._theme_clips(n).get(rel) if n > 1 else None) or self._assign.get(rel)

    def _sh_how(self, rel):
        slot = self._by_rel.get(rel)
        from ...core import video_sizes
        return (self._length.get(rel), bool(self.video_trim_var.get()), video_sizes.keep_of(self._keep, rel, False),
                # a clip still to be extracted has details but no size
                bool(slot is not None and slot.info is not None
                     and slot.info.width))

    def _sh_make_job(self, rel, pick):
        from ...core import sharpen, video_slots
        slot, folder = self._by_rel[rel], self._scan_dir
        size = self.mfr.video_sizes(folder, {rel: slot}, {rel: pick}).get(rel)
        job = video_slots.sharpen_job(folder, slot, pick, self._length.get(rel),
                                      bool(self.video_trim_var.get()), size)
        if job is None:
            return None, None, None
        mine = sharpen._clip_info(pick)
        return job, (int(mine.width), int(mine.height)), job.target

    def _sh_blocked(self, rel):
        return ("This clip goes on as-is, so it can't be sharpened."
                if self._asis_for(rel) else "")

    def _sh_ticked(self, rels):
        pass

    _sh_put = undoable("the AI sharpening of %s")(SharpenMixin._sh_put)

    def _reload_rep_pane(self, rel):
        if rel != self._current:
            return
        pv = dict(self.get("preview") or self._empty_preview())
        old = pv.get("rep") or {}
        new = self._rep_pane(rel)
        if old.get("path") == new.get("path") and old.get("path"):
            # same file: keep what was already worked out for it
            for k in ("facts", "poster", "poster_note", "proxy",
                      "proxy_err"):
                new[k] = old.get(k)
        pick = self._picked_pane(new, old, pv.get("pick"))
        pv["rep"] = new
        pv["pick"] = pick
        pv.update(self._pick_state(rel))
        self.set(preview=pv)
        # (a still that was on its way went to the pane this one replaces)
        if not (new["poster"] or new["poster_note"]):
            self._load_pane_async(new)
        if pick and not (pick["poster"] or pick["poster_note"]):
            self._load_pane_async(pick)
        # PAD-454: its Original / With its color profile switch follows it
        self.publish_look()

    def _load_pane_async(self, pane):
        """_VideoPreviewPane.load: probe the clip and render its
        representative still on a worker, then hand both to the page."""
        path, side, seq = pane.get("path"), pane["side"], pane["seq"]
        if path:
            self._probe_async(path, lambda fields: self.ctx.loop.post(
                self._pane_update, side, seq, fields))

    @staticmethod
    def _probe_async(path, post):
        """Probe *path* and render its representative still on a worker,
        handing each to *post(fields)* (called on the worker)."""
        def _work():
            try:
                info, facts = vh.media_facts(path)
            except Exception:                               # noqa: BLE001
                info, facts = None, {"dur": 0.0}
            post({"facts": facts})
            try:
                poster, note = vh.representative_poster(
                    path, info, facts.get("dur") or 0.0)
            except Exception as e:                          # noqa: BLE001
                poster, note = None, "Couldn't show this frame: %s" % e
            post({"poster": poster, "poster_note": note})

        threading.Thread(target=_work, daemon=True,
                         name="video-pane").start()

    def _pane_update(self, side, seq, fields):
        pv = self.get("preview") or {}
        pane = pv.get(side)
        if not pane or pane.get("seq") != seq:
            return
        pane = dict(pane)
        pane.update(fields)
        pv = dict(pv)
        pv[side] = pane
        self.set(preview=pv)
        if side == "rep" and "facts" in fields:
            self._update_note()                     # the size note needs the replacement's facts

    @rpc
    def make_proxy(self, side, seq, fmt="mp4"):
        """The page's engine can't play this pane's clip as it is: make a
        copy it can (video_helpers.browser_proxy) and hand it over."""
        pv = self.get("preview") or {}
        pane = pv.get(side)
        if not pane or pane.get("seq") != seq or not pane.get("path"):
            return False
        if pane.get("proxy") or pane.get("proxy_busy"):
            return True
        self._pane_update(side, seq, {"proxy_busy": True, "proxy_err": ""})
        self._proxy_async(pane["path"], fmt, lambda fields: self.ctx.loop.post(
            self._pane_update, side, seq, fields))
        return True

    @staticmethod
    def _proxy_async(path, fmt, post):
        """Make a copy of *path* the page's engine can play, on a worker;
        *post(fields)* gets ``proxy`` / ``proxy_err``."""
        def _work():
            try:
                out, err = vh.browser_proxy(path, fmt), ""
            except Exception as e:                          # noqa: BLE001
                out, err = None, str(e) or e.__class__.__name__
            post({"proxy": out, "proxy_err": err, "proxy_busy": False})

        threading.Thread(target=_work, daemon=True,
                         name="video-proxy").start()

    # ==================================================================
    # Compare (PAD-440, DragonRR): several clips side by side, big, each
    # drawn through its own colors beside the Color profiles bar, so a
    # profile picked or a slider moved for one is seen against the others
    # ==================================================================
    def _cmp_sides(self, rel):
        """What a Compare player can show of *rel*: ``[[side, label]]``."""
        if self._stock_coloured(rel):
            return [["orig", "Original"], ["rep", STOCK_COLOURED]]
        if self._rep_pane(rel).get("path"):
            return [["orig", "Original"], ["rep", "Replacement"]]
        return [["orig", "Original"]]

    def _cmp_pane(self, rel, side):
        if side == "rep" and self._stock_coloured(rel):
            # PAD-448: a game's own clip with its color profile attached:
            # Compare's other side is its original through the profile
            pane = self._orig_pane(rel)
            pane.update(side="rep", title=STOCK_COLOURED)
            return pane
        return self._rep_pane(rel) if side == "rep" else self._orig_pane(rel)

    def _cmp_tile(self, tid):
        return next((t for t in self._cmp if t["id"] == tid), None)

    def _cmp_add(self, rel, side):
        self._cmp_ids += 1
        tile = {"id": self._cmp_ids, "rel": rel, "side": side,
                "sides": self._cmp_sides(rel),
                "pane": self._cmp_pane(rel, side), "look": [], "lut": None}
        self._cmp.append(tile)
        self._cmp_load(tile)

    def _cmp_load(self, tile):
        pane = tile["pane"]
        if pane.get("path"):
            tid, seq = tile["id"], pane["seq"]
            self._probe_async(pane["path"], lambda fields: self.ctx.loop.post(
                self._cmp_update, tid, seq, fields))

    def _cmp_update(self, tid, seq, fields):
        tile = self._cmp_tile(tid)
        if tile is None or tile["pane"].get("seq") != seq:
            return
        tile["pane"] = dict(tile["pane"], **fields)
        self._cmp_publish()

    def _cmp_steps(self):
        """Each tile's colour steps: the players' (publish_look), worked
        out for the tile's own clip and side."""
        look = self.get("look") or {}
        folder = self._assets_path()
        if not (look.get("offered") and look.get("on") and folder
                and os.path.isdir(folder)):
            for t in self._cmp:
                t["look"] = []
                t["lut"] = None
            return
        from ...core import colour_profile
        sw, own, done = self._lsw, self._own_colours(), {}
        for t in self._cmp:
            rel = t["rel"]
            if rel not in done:
                try:
                    kw = dict(overlay_on=sw["overlay"], files_on=sw["files"],
                              screen_on=sw["screen"], rel=rel)
                    switch = self._color_state(rel)
                    done[rel] = (
                        colour_profile.video_look(folder, switch, own, **kw),
                        colour_profile.video_look_exact(folder, switch, own,
                                                        **kw))
                except Exception:                       # noqa: BLE001
                    log.exception("video compare look")
                    done[rel] = ({}, {})
            steps, exact = done[rel]
            t["look"] = steps.get(t["side"]) or []
            t["lut"] = self._lut(exact.get(t["side"]), t.get("lut"))

    def _cmp_publish(self):
        st = {"open": self._cmp_open, "max": COMPARE_MAX, "tiles": [
            {k: t[k] for k in ("id", "rel", "side", "sides", "pane", "look",
                               "lut")}
            for t in self._cmp] if self._cmp_open else []}
        if st != self.get("compare"):
            self.set(compare=st)

    def _cmp_sync(self):
        """The list changed (a pick, a clear, a switch, a scan): each tile
        follows its clip, and a clip no longer listed leaves."""
        if not self._cmp_open:
            return
        keep = []
        moved = False
        for t in self._cmp:
            rel = t["rel"]
            if rel not in self._by_rel:
                moved = True
                continue
            sides = self._cmp_sides(rel)
            side = t["side"] if any(k == t["side"] for k, _l in sides) \
                else "orig"
            if len(t["sides"]) == 1 and len(sides) > 1:
                # PAD-448: a profile just attached to a game's own clip (or
                # a replacement just picked) is what the player was put up
                # to show
                side = sides[-1][0]
            pane = self._cmp_pane(rel, side)
            moved = moved or side != t["side"] or sides != t["sides"]
            t["sides"] = sides
            t["side"] = side
            if pane.get("path") != t["pane"].get("path"):
                moved = True
                t["pane"] = pane
                self._cmp_load(t)
            else:
                t["pane"] = dict(t["pane"], **{k: pane[k] for k in (
                    "side", "title", "label", "hint")})
            keep.append(t)
        self._cmp = keep
        if not keep:
            self._cmp_open = False
        if moved:
            self._cmp_steps()
        self._cmp_publish()

    def _cmp_reset(self):
        self._cmp_open = False
        self._cmp = []
        self._cmp_publish()

    @rpc
    def compare_open(self, rels):
        """Compare: the clips selected, side by side.  One clip: its
        Original beside its Replacement.  Several: each one's Replacement
        where it has one, else its Original, the first COMPARE_MAX of them.
        Returns how many players it opened with."""
        seen = set()
        rels = [r for r in (rels or []) if r in self._by_rel
                and not (r in seen or seen.add(r))]
        if not rels:
            return 0
        if len(rels) > COMPARE_MAX:
            self.toast("Compare shows %d clips at a time: the first %d "
                       "selected are in it." % (COMPARE_MAX, COMPARE_MAX))
            rels = rels[:COMPARE_MAX]
        sides = self._cmp_sides(rels[0])
        if len(rels) == 1 and len(sides) > 1:
            want = [(rels[0], "orig"), (rels[0], "rep")]
        else:
            want = [(r, self._cmp_sides(r)[-1][0]) for r in rels]
        self._cmp = []
        for rel, side in want:
            self._cmp_add(rel, side)
        self._cmp_open = True
        self.stop_all_preview_playback()
        self._cmp_steps()
        self._cmp_publish()
        return len(self._cmp)

    @rpc
    def compare_close(self):
        if not self._cmp_open:
            return False
        self._cmp_reset()
        return True

    @rpc
    def compare_side(self, tid, side):
        """One player shows the other side of its clip (Original /
        Replacement)."""
        tile = self._cmp_tile(tid)
        if tile is None or side == tile["side"] or not any(
                k == side for k, _l in tile["sides"]):
            return False
        tile["side"] = side
        tile["pane"] = self._cmp_pane(tile["rel"], side)
        self._cmp_load(tile)
        self._cmp_steps()
        self._cmp_publish()
        return True

    @rpc
    def compare_remove(self, tid):
        """A player's ×: the clip leaves Compare (the last one stays)."""
        tile = self._cmp_tile(tid)
        if tile is None or len(self._cmp) < 2:
            return False
        self._cmp.remove(tile)
        self._cmp_publish()
        return True

    @rpc
    def compare_make_proxy(self, tid, seq, fmt="mp4"):
        """make_proxy for a Compare player."""
        tile = self._cmp_tile(tid)
        pane = tile["pane"] if tile else {}
        if pane.get("seq") != seq or not pane.get("path"):
            return False
        if pane.get("proxy") or pane.get("proxy_busy"):
            return True
        self._cmp_update(tid, seq, {"proxy_busy": True, "proxy_err": ""})
        self._proxy_async(pane["path"], fmt, lambda fields: self.ctx.loop.post(
            self._cmp_update, tid, seq, fields))
        return True

    def _update_note(self, rel=None):
        """MainWindow._video_update_preview_note: the big callout under the
        panes (nothing here probes a file)."""
        self._sh_publish()
        if rel is None:
            rel = self._current
        slot = self._by_rel.get(rel) if rel else None
        note = None
        if slot is not None:
            why = vh.slot_unplayable(self._mfr_key(), slot)
            rep = self._assign.get(rel)
            mode = self._conv_cached(rel, rep) if rep else ""
            if why:
                if mode in vh.CONV_GOOD:
                    note = {"kind": "warn", "text": (
                        "⚠  The clip in this slot right now %s — the "
                        "Format and Audio columns describe that clip "
                        "until you build. Your replacement goes on at "
                        "the next build and fixes it." % why)}
                else:
                    note = {"kind": "err", "text": (
                        "⚠  WRONG FORMAT — the clip in this slot %s. On "
                        "the machine it will play its sound over a black "
                        "picture. Assign a good replacement (or "
                        "right-click → revert the slot) before building."
                        % why)}
            elif rep and (mode in (vh.CONV_REJECT, vh.CONV_ASIS_NOISY)
                          or mode == vh.CONV_WRONG_TYPE % slot.ext):
                refused = (None if mode == vh.CONV_ASIS_NOISY
                           else asis_conflict(pristine_slot(
                               slot, self._stock_path(rel)), rep))
                if refused:
                    note = {"kind": "err", "text": (
                        "✗  WRONG FORMAT — %s. The build will refuse it "
                        "as-is. Right-click the row → This clip's "
                        "conversion → Always convert this clip, or untick "
                        "\"Use my files as-is\" to convert them all."
                        % refused)}
                elif mode == vh.CONV_ASIS_NOISY:
                    # parity: PAD-2661 checked the Spike 2 and Spike 3 players (no sound path for a clip); others are not checked
                    if self._mfr_key() == "stern" and getattr(self.mfr, "_era", "") in ("spike2", "spike3"):
                        note = {"kind": "info", "text": (
                            "%s has a sound of its own. The machine plays the "
                            "game's sound with a clip, not the one inside "
                            "it, unless \"Use my clips' own sound\" is "
                            "ticked." % os.path.basename(rep))}
                    else:
                        note = {"kind": "warn", "text": (
                            "⚠  %s brings its own audio track and this "
                            "slot's clip has none — the machine may play it "
                            "over the game's sound." % os.path.basename(rep))}
                else:
                    conflict = vh.noconv_conflict(slot, rel, rep, deep=False)
                    note = {"kind": "err", "text": (
                        "✗  WRONG FORMAT — %s. As-is it will play its "
                        "sound over a black picture on the machine. "
                        "Right-click the row → This clip's conversion → "
                        "Always convert this clip, untick \"Use my files "
                        "as-is\" for the lot, or pick a game-ready file."
                        % (conflict or ("%s can't play on the machine "
                                        "as it is" % os.path.basename(rep))))}
            if note is None and rep:
                note = self._size_note(slot, rel)
            if note is None and self._variants.get(rel):
                # PAD-446: the slot's random clips, where nothing is wrong
                note = {"kind": "info", "text": self._variants_words(rel)}
        pv = self.get("preview") or {}
        modes = self._m_preview(rel)
        sounds = self._m_sounds(rel)
        seen = self._m_seen_preview(rel)        # PAD-827
        if (pv.get("note") != note or pv.get("modes") != modes or pv.get("sounds") != sounds
                or pv.get("seen") != seen):
            pv = dict(pv)
            pv["note"] = note
            pv["modes"] = modes
            pv["sounds"] = sounds
            pv["seen"] = seen
            self.set(preview=pv)

    def _size_note(self, slot, rel):
        """Simon (2026-11-21): "Your image/video is nnnn x nnnn. The original image size is nnnn x nnnn. PAD will
        limit your image to nnnn x nnnn" - a replacement of another size or frame rate is converted to the slot's
        (core/video_slots.stage_replacement), once its file has been read (the Replacement player's facts)."""
        pane = (self.get("preview") or {}).get("rep") or {}
        facts = pane.get("facts") or {}
        if pane.get("pick"):                            # PAD-2290: the words are about the clip as picked
            from ...core import sharpen
            own = sharpen._clip_info(pane["pick"])
            facts = {"width": own.width, "height": own.height, "fps": own.fps} if own else {}
        info = slot.info
        if not (facts.get("width") and info and info.width and info.height):
            return None
        from ...core import video_sizes
        stock = self._stock_dims(slot) or (int(info.width), int(info.height))
        mine = (int(facts["width"]), int(facts["height"]))
        mfps, fps = float(facts.get("fps") or 0.0), float(info.fps or 0.0)
        same_fps = not (mfps and fps) or abs(mfps - fps) < 0.5
        f = self._size_facts(slot)
        text = video_sizes.words(stock, mine, f, self._keep_for(rel, f),
                                 "" if same_fps else " at %g fps" % round(fps, 2))
        if not text:
            return None
        return {"kind": "warn" if "WARNING" in text else "info", "text": text}

    def _reselect(self, rels):
        self._sel_seq += 1
        self.set(select={"rels": list(rels), "seq": self._sel_seq})

    # ==================================================================
    # "Check card…" (gui/video_quality_dialog.py)
    # ==================================================================
    def _quality_state(self, open_=True, **kw):
        st = {"open": bool(open_), "card": self._q_card if hasattr(
            self, "_q_card") else "", "busy": False,
              "summary": "Pick %s and press Check." % (
                  "a card image" if self._words()["stern"]
                  else "a game image"),
              "rows": [], "only_bad": True, "can_copy": False}
        st.update(kw)
        return st

    def _quality_default_card(self):
        """MainWindow._video_quality_default_card."""
        from ...core.extract_source import read_extract_source
        rec = read_extract_source(self._assets_path())
        recorded = (rec or {}).get("input_path") or ""
        if recorded and os.path.isfile(recorded):
            return recorded
        try:
            picked = (self.window.extract_input_var.get() or "").strip()
        except Exception:                                   # noqa: BLE001
            picked = ""
        return picked if os.path.isfile(picked) else ""

    def _quality_set(self, **kw):
        q = dict(self.get("quality") or self._quality_state())
        q.update(kw)
        self.set(quality=q)

    @rpc
    def quality_open(self):
        """MainWindow._open_video_quality_report: open the report (an open
        one keeps its results)."""
        if self.mfr is None:
            return False
        q = self.get("quality") or {}
        if q.get("rows") or q.get("busy"):
            self._quality_set(open=True)
            return True
        self._q_card = self._quality_default_card()
        self._q_clips = []
        self.set(quality=self._quality_state(open_=True, card=self._q_card))
        return True

    @rpc
    def quality_close(self):
        """VideoQualityDialog._close (Close, the window's ×, Escape): stop a
        running check and drop the report, so the next Check card… starts
        a fresh one.  A click elsewhere on the tab never closes it: it is
        a non-modal window, as the Tk Toplevel was."""
        self._q_cancel = True
        self._q_scan += 1
        self._q_clips = []
        self.set(quality=self._quality_state(open_=False))
        return True

    @rpc
    def quality_set_card(self, path):
        self._q_card = path or ""
        self._quality_set(card=self._q_card)
        return True

    @rpc
    def quality_browse(self):
        """VideoQualityDialog._browse."""
        card = (self.get("quality") or {}).get("card") or ""
        path = self.window.ask_open(
            "video_quality_card", "Pick %s to check" % (
                "a card image" if self._words()["stern"] else "a game image"),
            self._words()["filter"] + [("All files", "*.*")],
            initialdir=self.window._initialdir_for(card))
        if path:
            self._q_card = os.path.normpath(path)
            self._quality_set(card=self._q_card)
        return path

    @rpc
    def quality_check(self, path=None):
        """VideoQualityDialog._start: Check, or Stop while one runs."""
        q = self.get("quality") or {}
        if q.get("busy"):
            self._q_cancel = True
            self._quality_set(summary="Stopping…")
            return True
        if path is not None:
            self._q_card = path
        path = (self._q_card or q.get("card") or "").strip().strip('"')
        if not os.path.isfile(path):
            stern = self._words()["stern"]
            compat.messagebox.showwarning(
                "Pick a card image" if stern else "Pick a game image",
                "Pick the .raw / .img card image you want to check." if stern
                else "Pick the game image you want to check.")
            return False
        self._q_scan += 1
        scan_id = self._q_scan
        self._q_cancel = False
        self._q_clips = []
        mfr = self.mfr
        self._quality_set(card=path, busy=True, rows=[], can_copy=False,
                          summary="Reading %s…" % os.path.basename(path))

        def on_log(msg, level="info"):
            self.ctx.loop.post(self.log, msg, level)

        def work():
            clips, err = [], ""
            try:
                clips = mfr.video_quality(
                    path, log=on_log, progress=None,
                    cancel=lambda: self._q_cancel) or []
            except Exception as e:                          # noqa: BLE001
                err = str(e) or e.__class__.__name__
            self.ctx.loop.post(self._quality_done, scan_id, clips, err)

        threading.Thread(target=work, daemon=True,
                         name="video-quality").start()
        return True

    def _quality_done(self, scan_id, clips, err):
        """VideoQualityDialog._poll's landing."""
        from ...core import video_quality
        if scan_id != self._q_scan:
            return
        if err:
            self._quality_set(busy=False, summary="Could not read that %s: %s"
                              % ("card image" if self._words()["stern"]
                                 else "image", err))
            return
        if self._q_cancel and not clips:
            self._quality_set(busy=False, summary="Stopped.")
            return
        self._q_clips = video_quality.sort_worst_first(clips)
        self._quality_set(
            busy=False,
            summary=" ".join(video_quality.summary_lines(
                self._q_clips, **self._quality_wording())),
            can_copy=bool(self._q_clips))
        self._quality_repaint()

    def _quality_repaint(self):
        """VideoQualityDialog._repaint."""
        only_bad = bool((self.get("quality") or {}).get("only_bad", True))
        rows = []
        for c in self._q_clips:
            if only_bad and c.verdict == "ok":
                continue
            rows.append({"name": c.name, "len": c.length_str(),
                         "res": c.resolution_str(), "rate": c.bitrate_str(),
                         "quality": c.quality_str(), "verdict": c.verdict})
        if self._q_clips and not rows:
            rows.append({"name": "Nothing below the bar %s."
                         % self._words()["on"].replace("the ", "this "),
                         "len": "", "res": "", "rate": "", "quality": "",
                         "verdict": "unknown"})
        self._quality_set(rows=rows)

    @rpc
    def quality_only_bad(self, value):
        self._quality_set(only_bad=bool(value))
        self._quality_repaint()
        return True

    @rpc
    def quality_report_text(self):
        """VideoQualityDialog._copy: the text the page puts on the
        clipboard."""
        from ...core import video_quality
        if not self._q_clips:
            return ""
        title = "Video quality — %s" % os.path.basename(
            (self._q_card or "").strip())
        return video_quality.as_text(self._q_clips, title=title,
                                     **self._quality_wording())

    def _quality_wording(self):
        """summary_lines' card / best_offered for this maker (PAD-2127)."""
        w = self._words()
        return {"card": w["stern"],
                "best_offered": bool(w["best_tick"] and getattr(
                    getattr(self.mfr, "capabilities", None),
                    "video_source_search", False))}

    @rpc
    def quality_copied(self):
        self.log("Copied the video-quality report (%d clip(s)) to the "
                 "clipboard." % len(self._q_clips), "info")
        return True

    # ==================================================================
    # column widths (MainWindow._persist_tree_columns "video": the ones
    # the user drags are kept in settings.json and stop fitting to their
    # content; the page fits the others, as _autosize_tree_columns did)
    # ==================================================================
    _WIDTHS_KEY = "video_cols"
    #: Where earlier builds saved them.  Dropped on the next save; until then
    #: it counts unless it holds every one of _ZOOMED_WIDTHS (away from 100 %
    #: app zoom each drag saved every column, wider or narrower each time:
    #: PAD-2442).
    _OLD_WIDTHS_KEY = "video_web"
    _ZOOMED_WIDTHS = {"rel", "len", "res", "fmt", "aud", "org", "rep"}
    _WIDTH_COLS = ("rel", "len", "res", "imp", "cur", "wri", "keep", "fmt", "aud", "org", "mark", "rep", "fit",
                   "col", "conv", "modes", "seen")

    def _all_widths(self):
        s = getattr(self.app, "_settings", None) if self.app else None
        widths = (s or {}).get("column_widths")
        if not isinstance(widths, dict):
            widths = dict(self.window.cb.get("initial_column_widths") or {})
        return widths

    def _kept_widths(self, allw):
        got = allw.get(self._WIDTHS_KEY)
        if isinstance(got, dict):
            return dict(got)
        old = allw.get(self._OLD_WIDTHS_KEY)
        if not isinstance(old, dict) or self._ZOOMED_WIDTHS <= set(old):
            return {}
        return dict(old)

    def _saved_widths(self):
        try:
            got = self._kept_widths(self._all_widths())
        except Exception:                                   # noqa: BLE001
            got = {}
        return {k: int(v) for k, v in got.items()
                if k in self._WIDTH_COLS and isinstance(v, (int, float))
                and not isinstance(v, bool) and v > 0}

    @rpc
    def save_widths(self, widths):
        """The columns a drag just changed (MainWindow._save_tree_columns:
        only those, added to the ones dragged before)."""
        changed = {str(k): int(round(v)) for k, v in (widths or {}).items()
                   if str(k) in self._WIDTH_COLS
                   and isinstance(v, (int, float))
                   and not isinstance(v, bool) and 20 <= v <= 4000}
        if not changed:
            return False
        tuned = self._saved_widths()
        tuned.update(changed)
        allw = dict(self._all_widths())
        allw[self._WIDTHS_KEY] = tuned
        allw.pop(self._OLD_WIDTHS_KEY, None)
        self.set(widths=tuned)
        cb = self.window.cb.get("on_column_widths_change")
        if cb is not None:
            cb(allw)
        return True

    # ==================================================================
    # PAD-2280: the list while the Extract still runs (live_extract.py)
    # ==================================================================
    LIVE_KIND = "video"
    LIVE_COUNTS = True

    def _live_path(self):
        return self._assets_path()

    def _live_pick(self, rel):
        return self._assign.get(rel)

    def _live_slot(self, row):
        from ...core.video import VideoInfo
        from ...core.video_slots import VideoSlot
        path = os.path.join(self._assets_path(), *row.rel.split("/"))
        return VideoSlot(rel_path=row.rel, abs_path=path,
                         ext=os.path.splitext(row.rel)[1].lower(),
                         info=VideoInfo(path, duration=row.duration or 0.0),
                         size=row.size or 0)

    def _live_filled(self, slot):
        super()._live_filled(slot)
        slot.probed = False

    def _live_info(self, path):
        from ...core.video import detect_video_info
        return detect_video_info(path)

    def _live_fill(self, rel, size, info, side):
        slot = self._by_rel.get(rel)
        if slot is None:
            return
        slot.planned, slot.size = False, size
        self._apply_meta(self._scan_id, rel, info)
        if rel == self._current:
            pane = self._orig_pane(rel)
            self.set(preview=dict(self.get("preview") or self._empty_preview(), orig=pane))
            self._load_pane_async(pane)
            if side == "orig":
                self._play_seq += 1
                self.set(play={"side": side, "seq": self._play_seq})


TAB = VideoTab
