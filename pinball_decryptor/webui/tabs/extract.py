"""Extract tab: turn a game's shipped media (a card image, an install ISO,
an update file, or the physical card in a reader) into a project folder.

The Python half of ``static/js/tabs/extract.js``.  A port of the Tk Extract
tab (``gui/main_window.py``: ``_build_extract_tab`` and every method it
wires) with the same behaviour per manufacturer / era / capability:

* the source toggle (file vs the physical SD card / SSD) with the drive
  list, Refresh, "Save card as image…" (``gui/read_card_dialog.py``), the
  card identity line, the red safety line and the ADMINISTRATOR / macOS
  Full Disk Access panels;
* the input row with recent paths and the detect badge (Not recognised /
  Looks like … click to switch / Extract only), the era auto-switch and
  ``on_detected_game_change``; the Image Info window;
* the Project Folder row ("Use parent folder?", anchored-project
  auto-load) and the Project Info stats;
* Dutch Pinball's deltas, JJP's asset filters and dongle, the PinMAME
  capture rows, the live DMD frames and switch matrix, Decode DMD, the
  categories, the auto-name options and the Extract / Cancel button with
  its disabled reasons.

Detection, drive enumeration, card identity, Image Info and the project
stats run on worker threads (they read big files or devices); each result
comes back through the UI loop and a bump counter drops stale answers.
"""

import inspect
import json
import logging
import os
import sys
import threading

from .. import compat
from .. import extract_helpers as H
from ..shellx_games import look as look_for_game
from .base import TabService, rpc
from ...core import project_vcs
from ...core.checksums import CHECKSUMS_FILE

log = logging.getLogger(__name__)

#: PAD-2126: the Auto-name music tooltip for makers whose Write needs the
#: game's own file names (the stock one, which renames, is in extract.js)
MUSIC_COMMENT_TIP = (
    "Finds each full song online (AcoustID) and puts its artist and title in "
    "the sound's comment on the Audio tab, e.g. \u201cRob Zombie - Living "
    "Dead Girl\u201d. The file keeps its own name. Needs internet.")

#: PAD-2360: the same for Auto-name call-outs
TRANSCRIBE_COMMENT_TIP = (
    "Listens to each spoken sound and puts the words in its comment on the "
    "Audio tab, e.g. \u201cSuper jackpot!\u201d. The file keeps its own name. "
    "Also writes callouts.csv.")

_EXPORTS = (
    "extract_input_var", "extract_output_var", "extract_input_source_var",
    "extract_drive_var", "extract_drive_display_var",
    "extract_partition_override_var", "extract_dongle_var",
    "extract_graphics_var", "extract_sounds_var", "extract_filesystem_var",
    "extract_deltas_display_var", "static_extract_var",
    "capture_mode_var", "capture_duration_var", "capture_gameplay_var",
    "decode_dmd_var", "transcribe_var", "music_id_var",
    "duration_names_var", "vcs_var", "extract_delta_paths", "_extract_category_vars",
    "get_extract_options", "set_extract_options",
    "_refresh_extract_phases", "acknowledge_macos_fda",
    "reset_dmd_preview", "on_dmd_frame", "on_capture_ready",
    "_on_input_source_change", "note_extract_done",
    # shared with the Write tab's copies of the card-mode panels
    "_fda_acknowledged", "_dismiss_macos_fda_banner", "_admin_body_text",
    "_admin_warning_collapsed", "_toggle_admin_warning",
)


def _card_rel(card, folder, details):
    """``card_relation``'s kind for the card and the extract in *folder* ("source", "build",
    "other", "other_build"), ``""`` when there is nothing to compare."""
    if not card or not details.get("baseline") or not details.get("source_name"):
        return ""
    from ...core.extract_source import card_relation
    try:
        rel = card_relation(card, folder, measure=True)
    except Exception:                                   # noqa: BLE001
        return ""
    return (rel or {}).get("kind") or ""


def _card_project(card, folder, candidates):
    """The project folder *card* belongs to when it is not *folder*: the one a build
    record beside it names (a card PAD built), else a recent project extracted from it or
    built into it; ``""`` when there is none on disk.  PAD-421: DragonRR picked a card that
    already had a project of its own, and the page kept showing the folder that was open,
    never offering his."""
    from ...core.extract_source import _build_project, card_relation, _same_dir
    if not card or not os.path.isfile(card):
        return ""
    built = _build_project(card)
    if built and os.path.isdir(built) and not _same_dir(built, folder):
        return os.path.normpath(built)
    for cand in candidates:
        if not cand or _same_dir(cand, folder) or not os.path.isdir(cand):
            continue
        try:
            rel = card_relation(card, cand, measure=True)
        except Exception:                               # noqa: BLE001
            continue
        if rel and rel.get("kind") in ("source", "build"):
            return os.path.normpath(cand)
    return ""


def _same(path):
    """*path* the way two spellings of one file compare equal."""
    return os.path.normcase(os.path.normpath(path)) if path else ""


def _project_name_for(caption, card, parent, maker=""):
    """The folder name New project suggests for *card* (PAD-435): the game the title bar
    names for it ("James Bond 007 v1.06.0 LE"), else the card file's own name, never one
    already in *parent*.  PAD-1319 (DragonRR): with the manufacturer in front and
    " - Extracted" after it ("Stern Pinball, Godzilla - Extracted"), so the folder says
    what it holds next to the card it came from."""
    from ..shellx_projects import _BAD_NAME_CHARS

    def clean(text):
        return "".join("-" if ch in _BAD_NAME_CHARS else ch
                       for ch in (text or "")).strip().rstrip(". ")
    name = clean(caption)
    if not name:
        name = os.path.splitext(os.path.basename(card or ""))[0].rstrip(". ") or "New project"
    maker = clean(maker)
    if maker:
        name = "%s, %s" % (maker, name)
    name += " - Extracted"
    base, n = name, 2
    while parent and os.path.exists(os.path.join(parent, name)) and n < 100:
        name, n = "%s (%d)" % (base, n), n + 1
    return name


def _mac_read_declined(device_path):
    from ...core.rawdevice import mac_card_read_declined
    try:
        return bool(device_path and mac_card_read_declined(device_path))
    except Exception:                                   # noqa: BLE001
        return False


def _is_admin():
    from ...core.admin import is_admin
    try:
        return bool(is_admin())
    except Exception:                                   # noqa: BLE001
        return False



def _logs_noun(mfr):
    """What Save machine logs reads for this maker: "SD card", "SSD"…"""
    return (getattr(mfr, "logs_medium_noun", "")
            or getattr(mfr, "direct_medium_noun", "") or "SD card")

class ExtractTab(TabService):
    ns = "extract"
    key = "Extract"
    label = "Extract"
    group = "Card"
    icon = "extract"
    exports = _EXPORTS

    #: milliseconds between live-DMD repaints while a capture runs (the
    #: capture callback is throttled to ~20 fps upstream)
    DMD_PUMP_MS = 50

    def __init__(self, window):
        super().__init__(window)
        v = self.var
        self.extract_input_var = v("input")
        self.extract_output_var = v("output")
        # "iso" = the file row, "ssd" = the physical card / SSD (Tk values)
        self.extract_input_source_var = v("source", value="iso")
        self.extract_drive_var = v("drive")                 # device path
        self.extract_drive_display_var = v("drive_display")
        # no widget (it spooked users) but the SSD extract still reads it
        self.extract_partition_override_var = v("partition_override")
        self.extract_dongle_var = v("dongle", "bool", False)
        self.extract_graphics_var = v("graphics", "bool", True)
        self.extract_sounds_var = v("sounds", "bool", True)
        self.extract_filesystem_var = v("filesystem", "bool", False)
        self.extract_deltas_display_var = v("deltas_summary",
                                            value="No updates added")
        self.static_extract_var = v("static", "bool", True)
        self.capture_mode_var = v("capture", "bool", False)
        self.capture_duration_var = v("capture_duration", "str", "180")
        self.capture_gameplay_var = v("capture_gameplay", "bool", True)
        self.decode_dmd_var = v("decode_dmd", "bool", False)
        self.transcribe_var = v("transcribe", "bool", False)
        self.music_id_var = v("music_id", "bool", False)
        self.duration_names_var = v("duration_names", "bool", False)
        # PAD-2108: which source control the project folder is set up for
        self.vcs_var = v("vcs", "str", project_vcs.DEFAULT)
        self._vcs_quiet = False
        self._vcs_thread = None
        self._rc_image_var = v("rc_image")
        self.extract_delta_paths = []
        self._extract_category_vars = {}
        self._saved_extract_options = {}

        self._audio_supported = True
        self._suggested_mfr = None
        self._probe_seq = 0
        self._probe_thread = None
        self._card_seq = 0
        self._card_thread = None
        self._enum_seq = 0
        self._drives_thread = None
        self._drives_cache = []
        self._stats_seq = 0
        self._followed_card = ""      # PAD-421: the last card whose project was opened
        self._stats_pair = None       # PAD-435: (folder, card) the last stats described
        self._offered = set()         # PAD-435: the (folder, card) pairs already offered
        self._existing_seq = 0        # the "Existing extraction" box's last check (Simon)
        self._stats_after = None
        self._stats_thread = None
        self._info_seq = 0
        self._info_thread = None
        self._info_path = ""
        self._info_sections = []
        self._info_shown_key = None
        self._dmd_latest = None
        self._dmd_shown = None
        self._dmd_pump_id = None
        self._manual_press_fn = None
        self._rc = None
        self._rc_seq = 0
        self._rc_thread = None
        # what the last successful extract ran (PAD-206): the button greys
        # out while the same card, folder and options would only redo it
        self._done_key = None

        cb = window.cb
        self._fda_ack = bool(cb.get("initial_fda_acknowledged"))
        self._admin_collapsed = bool(
            cb.get("initial_admin_warning_collapsed"))

        self.extract_input_var.trace_add(
            "write", lambda *_a: self._on_input_changed())
        self.extract_output_var.trace_add(
            "write", lambda *_a: self._on_output_changed())
        self.extract_input_source_var.trace_add(
            "write", lambda *_a: self._apply_source())
        self.extract_drive_var.trace_add(
            "write", lambda *_a: self._refresh_gate())
        for var in (self.static_extract_var, self.capture_mode_var):
            var.trace_add("write", lambda *_a: self._on_extract_mode_toggle())
        self.extract_dongle_var.trace_add(
            "write", lambda *_a: self._refresh_extract_phases())
        self._rc_image_var.trace_add(
            "write", lambda *_a: self._rc_update_readout())
        self.vcs_var.trace_add("write", lambda *_a: self._on_vcs_change())
        for var in (self.extract_dongle_var, self.extract_graphics_var,
                    self.extract_sounds_var, self.extract_filesystem_var,
                    self.decode_dmd_var, self.transcribe_var,
                    self.music_id_var, self.duration_names_var):
            var.trace_add("write", lambda *_a: self._refresh_gate())

        self.set(categories=[], mfr_key="", input_label="Input",
                 direct=False, ssd=False, iso_label="From ISO",
                 ssd_label="From SSD", drive_label="Game SSD",
                 identify=False, read_card=False,
                 image_ext=".raw", read_card_help="", compare_cap=False, drives=[],
                 drives_state="idle", card_line="",
                 safety=H.DEFAULT_SAFETY_TEXT, admin_panel=False,
                 admin_body=H.admin_body_text(None),
                 admin_collapsed=self._admin_collapsed,
                 fda_panel=False, fda_body=H.FDA_BODY,
                 fda_ack=self._fda_ack,
                 badge=None, detected=None, extensions=[],
                 asset_filters=False, dongle_cap=False,
                 capture_cap=False, capture_primary=False,
                 basic_label="", gameplay_cap=True,
                 capture_help="", capture_help_kind="",
                 decode_show=False, decode_label="",
                 deltas_show=False, deltas_help=H.DEFAULT_DELTAS_HELP,
                 deltas=[], opt_transcribe=False, opt_music=False, music_tip="",
                 transcribe_tip="",
                 opt_duration=False, autoname_enabled=True,
                 vcs_choices=[{"value": k, "label": l} for k, l in project_vcs.CHOICES],
                 autoname_reason="",
                 block_reason="", dmd=None, matrix=None,
                 project=None, recents=[], info=None, pinfo=False,
                 rc=None, platform=sys.platform)

    # ------------------------------------------------------------------
    # shared panel state (the Write tab shows the same two panels)
    # ------------------------------------------------------------------
    @property
    def _fda_acknowledged(self):
        return self._fda_ack

    @property
    def _admin_warning_collapsed(self):
        return self._admin_collapsed

    @staticmethod
    def _admin_body_text(mfr):
        return H.admin_body_text(mfr)

    # ------------------------------------------------------------------
    # manufacturer (Tk apply_manufacturer, the Extract part)
    # ------------------------------------------------------------------
    def on_manufacturer(self, mfr):
        caps = mfr.capabilities
        self._audio_supported = True
        self._suggested_mfr = None
        self._info_reset()
        direct = bool(getattr(caps, "direct_ssd", False))
        medium = getattr(mfr, "direct_medium_noun", "SSD") or "SSD"
        spec = getattr(mfr, "input_spec", None)
        self.set(
            mfr_key=mfr.key, input_label=H.input_label(mfr),
            extensions=list(spec.extensions) if spec is not None else [],
            direct=direct,
            iso_label=getattr(mfr, "extract_iso_label", "From ISO"),
            ssd_label=getattr(mfr, "extract_ssd_label", "From SSD"),
            drive_label=("Game SSD" if medium == "SSD"
                         else medium[:1].upper() + medium[1:]),
            safety=(getattr(mfr, "direct_safety_text", None)
                    or H.DEFAULT_SAFETY_TEXT),
            admin_body=H.admin_body_text(mfr),
            identify=bool(direct and getattr(caps, "identify_card", False)),
            read_card=bool(getattr(caps, "read_card_image", False)
                           and self.window.cb.get("on_read_card")),
            card_logs=bool(getattr(caps, "card_logs", False)
                           and self.window.cb.get("on_read_card")),
            logs_noun=_logs_noun(mfr),
            card_logs_help=getattr(mfr, "card_logs_help", "") or "",
            image_ext=getattr(mfr, "card_image_ext", ".raw"),
            read_card_help=getattr(mfr, "read_card_help", "") or "",
            compare_cap=bool(getattr(caps, "compare", False)),
            asset_filters=bool(getattr(caps, "asset_filters", False)),
            dongle_cap=bool(getattr(caps, "dongle_extract", False)),
            capture_cap=bool(getattr(caps, "capture", False)),
            capture_primary=bool(getattr(caps, "capture", False)
                                 and not getattr(caps, "extract", False)),
            basic_label=getattr(mfr, "capture_basic_label", "") or "",
            gameplay_cap=bool(getattr(mfr, "capture_simulates_gameplay",
                                      True)),
            badge=None, detected=None, card_line="",
            # game-aware rows wait for the input probe below
            decode_show=False, deltas_show=False,
            deltas_help=(getattr(mfr, "chain_deltas_help", None)
                         or H.DEFAULT_DELTAS_HELP),
            rc=None)
        self._rc = None

        if direct:
            self._apply_source()
        else:
            # the var trace re-lays the source rows out (file only)
            self.extract_input_source_var.set("iso")

        if not getattr(caps, "dongle_extract", False):
            self.extract_dongle_var.set(False)
        self._show_dongle_where()

        # the per-type categories, rebuilt default-on, then the saved state
        self._extract_category_vars = {}
        self._extract_category_defaults = {}
        rows = []
        for entry in tuple(getattr(caps, "extract_categories", ()) or ()):
            key, label = entry[0], entry[1]
            # a third field is the box's default (PAD-2125: a Godot project
            # of a BoF or Looney Tunes pack is slow, so it starts off)
            on = bool(entry[2]) if len(entry) > 2 else True
            self._extract_category_defaults[key] = on
            var = self.var("cat_" + key, "bool", on)
            var.trace_add("write",
                          lambda *_a: self._update_autoname_state())
            var.trace_add("write", lambda *_a: self._refresh_gate())
            self._extract_category_vars[key] = var
            rows.append({"key": key, "label": label,
                         "tip": H.EXTRACT_CATEGORY_TIPS.get(
                             key, f"Include {label.lower()} when "
                                  "extracting.")})
        self.set(categories=rows)
        self._apply_saved_extract_options()

        if getattr(caps, "capture", False):
            if not getattr(caps, "extract", False):
                self.static_extract_var.set(False)
                self.capture_mode_var.set(True)
        else:
            self.capture_mode_var.set(False)
            self.static_extract_var.set(True)
            self._stop_dmd_pump()
            self._dmd_latest = None
            self._manual_press_fn = None
            self.set(dmd=None, matrix=None)
        self._update_capture_help()
        self._update_option_visibility()
        self._refresh_extract_phases()
        self._refresh_gate()
        self._start_probe()
        self._refresh_recents()
        self._schedule_stats(0)

    # ------------------------------------------------------------------
    # options (persisted per manufacturer by the run logic)
    # ------------------------------------------------------------------
    def set_extract_options(self, opts):
        self._saved_extract_options = dict(opts or {})
        self._apply_saved_extract_options()

    def get_extract_options(self):
        opts = {
            "auto_name_callouts": bool(self.transcribe_var.get()),
            "auto_name_music": bool(self.music_id_var.get()),
            "duration_names": bool(self.duration_names_var.get()),
            "vcs": project_vcs.normalise(self.vcs_var.get()),
        }
        if self._extract_category_vars:
            opts["categories"] = {k: bool(v.get()) for k, v in
                                  self._extract_category_vars.items()}
        if self.cap("asset_filters"):
            opts["asset_filters"] = {
                "graphics": bool(self.extract_graphics_var.get()),
                "sounds": bool(self.extract_sounds_var.get()),
                "filesystem": bool(self.extract_filesystem_var.get()),
            }
        return opts

    def _apply_saved_extract_options(self):
        opts = self._saved_extract_options
        self.transcribe_var.set(bool(opts.get("auto_name_callouts", False)))
        self.music_id_var.set(bool(opts.get("auto_name_music", False)))
        self.duration_names_var.set(bool(opts.get("duration_names", False)))
        # opening a project only shows its pick; the folder changes on a pick or an extract
        self._vcs_quiet = True
        try:
            self.vcs_var.set(project_vcs.normalise(opts.get("vcs")))
        finally:
            self._vcs_quiet = False
        cats = opts.get("categories", {})
        for key, var in self._extract_category_vars.items():
            var.set(bool(cats.get(
                key, getattr(self, "_extract_category_defaults", {}).get(key, True))))
        filt = opts.get("asset_filters", {})
        self.extract_graphics_var.set(bool(filt.get("graphics", True)))
        self.extract_sounds_var.set(bool(filt.get("sounds", True)))
        self.extract_filesystem_var.set(bool(filt.get("filesystem", False)))
        self._update_autoname_state()

    def _update_autoname_state(self):
        """The auto-name options grey out while Audio is unticked (they
        rename extracted audio)."""
        audio = self._extract_category_vars.get("audio")
        self.set(autoname_enabled=audio is None or bool(audio.get()))

    def _on_extract_mode_toggle(self):
        """Basic extract / PinMAME capture toggled."""
        if self.mfr is None:
            return
        self._update_capture_help()
        self._refresh_extract_phases()
        self._update_option_visibility()
        self._refresh_gate()

    def _update_capture_help(self):
        caps = self.caps
        if caps is None or not getattr(caps, "capture", False):
            self.set(capture_help="", capture_help_kind="")
            return
        text, kind = H.capture_help(caps, self.static_extract_var.get(),
                                    self.capture_mode_var.get(), self.mfr)
        self.set(capture_help=text, capture_help_kind=kind)

    def _update_option_visibility(self):
        """Auto-name call-outs / music and Length-prefix names show only
        when the plugin has them, the game's audio exports and (for capture
        plugins) Basic extract is ticked; hidden means off."""
        caps = self.caps
        if caps is None:
            return
        base = self._audio_supported and (
            not getattr(caps, "capture", False)
            or bool(self.static_extract_var.get()))
        show = {
            "opt_transcribe": bool(getattr(caps, "transcribe", False)
                                   and base),
            "opt_music": bool(getattr(caps, "music_id", False) and base),
            "opt_duration": bool(getattr(caps, "audio_duration_names", False)
                                 and base),
            # PAD-2126: where Write needs the game's own file names, the song
            # name goes in the sound's comment instead of its file name
            "transcribe_tip": (
                "" if getattr(self.mfr, "transcribe_renames", False)
                else TRANSCRIBE_COMMENT_TIP),
            "music_tip": ("" if getattr(self.mfr, "music_id_renames", False)
                          else MUSIC_COMMENT_TIP),
        }
        for key, var in (("opt_transcribe", self.transcribe_var),
                         ("opt_music", self.music_id_var),
                         ("opt_duration", self.duration_names_var)):
            if not show[key] and var.get():
                var.set(False)
        self.set(**show)

    # ------------------------------------------------------------------
    # the phase ladder
    # ------------------------------------------------------------------
    def _refresh_extract_phases(self):
        mfr = self.mfr
        if mfr is None:
            return
        caps = mfr.capabilities
        extract_ssd = bool(caps.direct_ssd
                           and self.extract_input_source_var.get() == "ssd")
        write_src = getattr(self.window, "write_input_source_var", None)
        write_ssd = bool(caps.direct_ssd and write_src is not None
                         and write_src.get() == "ssd")
        extract_dongle = (getattr(caps, "dongle_extract", False)
                          and not extract_ssd
                          and self.extract_dongle_var.get())
        if extract_dongle and getattr(mfr, "dongle_extract_phases", None):
            phases = mfr.dongle_extract_phases
        elif extract_ssd and mfr.direct_ssd_extract_phases:
            phases = mfr.direct_ssd_extract_phases
        else:
            basic = self.static_extract_var.get()
            capture = self.capture_mode_var.get() and caps.capture
            if basic and capture:
                phases = mfr.combined_phases or mfr.extract_phases
            elif capture and not basic:
                phases = mfr.capture_phases or mfr.extract_phases
            else:
                phases = mfr.extract_phases
            if not self._audio_supported:
                phases = tuple(p for p in phases if p != "Extract audio")
        if write_ssd and getattr(mfr, "direct_ssd_write_phases", None):
            write_phases = mfr.direct_ssd_write_phases
        else:
            write_phases = mfr.write_phases
        self.window._rebuild_phase_steps(phases, write_phases)

    # ------------------------------------------------------------------
    # input / output
    # ------------------------------------------------------------------
    def _on_input_changed(self):
        # the Write tab's Original follows this box (one-way mirror)
        self._mirror("write_upd_var", self.extract_input_var.get())
        self._refresh_gate()
        self._start_probe()
        # "This project" says when the folder holds another card's extract (PAD-421)
        self._schedule_stats()

    def _on_output_changed(self):
        # PAD-2606: the Extract button first. Opening the project on every other tab takes a moment, and until then the
        # button said "Choose an output folder first." beside the folder just picked.
        if self.mfr is not None:
            self.set(block_reason=self._block_reason())
        # the shared assets folder every other tab reads follows this box
        self._mirror("write_assets_var", self.extract_output_var.get())
        self._refresh_gate()
        self._schedule_stats()
        # which recent project is the current one follows the box too
        self._refresh_recents()

    def _on_vcs_change(self):
        """A new source-control pick on a project already extracted applies at
        once (a fresh folder gets it when its extract finishes, PAD-2108)."""
        if self._vcs_quiet:
            return
        # the stored options are what a rebuild of the ticks (on_manufacturer) puts back
        self._saved_extract_options["vcs"] = project_vcs.normalise(self.vcs_var.get())
        folder = (self.extract_output_var.get() or "").strip()
        if not folder or not os.path.isfile(os.path.join(folder, CHECKSUMS_FILE)):
            return
        kind = self.vcs_var.get()
        log = self.window.append_log
        t = threading.Thread(target=project_vcs.apply, args=(folder, kind, log),
                             daemon=True, name="extract-vcs")
        self._vcs_thread = t
        t.start()

    def _mirror(self, name, val):
        """Set another tab's var when it differs (a failing trace on it is
        logged by compat and does not stop the others, as in Tk)."""
        wvar = getattr(self.window, name, None)
        if wvar is not None and wvar.get() != val:
            wvar.set(val)

    # ------------------------------------------------------------------
    # detection (the badge, the era, the title caption)
    # ------------------------------------------------------------------
    def _start_probe(self):
        self._probe_seq += 1
        seq = self._probe_seq
        mfr = self.mfr
        if mfr is None:
            return
        path = self.extract_input_var.get()
        look_for_game(self.window, path)
        mfrs = list(self.window.manufacturers)

        def _work():
            try:
                res = H.probe_input(mfr, mfrs, path)
            except Exception:                           # noqa: BLE001
                res = None
            self.ctx.loop.post(self._apply_probe, seq, mfr, res)

        t = threading.Thread(target=_work, daemon=True,
                             name="extract-probe")
        self._probe_thread = t
        t.start()

    def _notify_detected_game(self, caption):
        cb = self.window.cb.get("on_detected_game_change")
        if cb is not None:
            cb(caption)

    def _apply_probe(self, seq, mfr, res):
        if seq != self._probe_seq or self.mfr is not mfr or res is None:
            return
        caps = mfr.capabilities
        # game-aware rows (_on_extract_input_changed)
        if res["decode_applies"]:
            self.set(decode_show=True, decode_label=res["decode_label"])
        else:
            self.decode_dmd_var.set(False)
            self.set(decode_show=False)
        if res["chain_applies"]:
            self.set(deltas_show=True)
        else:
            if self.extract_delta_paths:
                self.extract_delta_paths = []
            self._refresh_deltas()
            self.set(deltas_show=False)

        # the badge (_set_badge)
        self._suggested_mfr = None
        badge = None
        detected = None
        if not res["exists"]:
            self._notify_detected_game(None)
        elif res["game"]:
            era = res["era"]
            if (era and hasattr(mfr, "set_era")
                    and getattr(mfr, "_era", "") != era):
                mfr.set_era(era)
                self.window.apply_manufacturer(mfr, reset_era=False)
                recheck = self.window.cb.get("on_recheck_prereqs")
                if recheck is not None:
                    recheck()
                # the era just became spike3 here on first detection; show the
                # self-extractor panel now instead of waiting for a re-probe
                self._refresh_spike3_unlock(res)
                return
            self._notify_detected_game(res["caption"])
            if hasattr(mfr, "set_era") and not caps.write and not (
                    caps.replace_audio or caps.replace_video
                    or caps.replace_image or caps.replace_text):
                badge = {"text": "Extract only — this format has no "
                                 "Write/Replace support.",
                         "kind": "info", "switch": False}
            era_label = ""
            for entry in tuple(getattr(mfr, "eras", ()) or ()):
                if entry[0] == era:
                    era_label = entry[1]
            detected = {"caption": res["caption"] or "",
                        "era": era_label, "size": res["size"]}
        else:
            self._notify_detected_game(None)
            others = res["others"]
            if len(others) == 1:
                m, g = others[0]
                self._suggested_mfr = m
                badge = {"text": f"Looks like {g.display} ({m.display}) — "
                                 "click to switch",
                         "kind": "warn", "switch": True}
            elif len(others) > 1:
                names = ", ".join(m.display for m, _ in others)
                badge = {"text": f"Matches multiple manufacturers: {names}",
                         "kind": "warn", "switch": False}
            elif res.get("backup"):
                badge = {"text": res["backup"], "kind": "warn",
                         "switch": False}
            else:
                badge = {"text": f"Not recognized as {mfr.display}",
                         "kind": "warn", "switch": False}
        self.set(badge=badge, detected=detected)
        self._refresh_spike3_unlock(res)

        # audio-export support (_refresh_extract_audio_support)
        supported = bool(res["audio_supported"])
        if supported != self._audio_supported:
            self._audio_supported = supported
            self._refresh_extract_phases()
            self._update_option_visibility()

    @rpc
    def switch_suggested(self):
        """The "Looks like … — click to switch" badge: switch manufacturer
        and keep the path (the new one's saved settings would blank it)."""
        m = self._suggested_mfr
        if m is None:
            return False
        path = self.extract_input_var.get()
        cb = self.window.cb.get("on_manufacturer_change")
        if cb is not None:
            cb(m)
        self.extract_input_var.set(path)
        return True

    # ------------------------------------------------------------------
    # Spike 3: read the OTP key on your own board (self-extractor, PAD-1086)
    # ------------------------------------------------------------------
    def _spike3_key_present(self, path):
        """True if a Spike 3 key is already discoverable for *path* (env
        $PAD_SPIKE3_KEYFILE or a padkeys.json sidecar)."""
        try:
            from ...plugins.stern.spike3_keys import Spike3KeySource
            src = Spike3KeySource.discover(image_path=path)
            return bool(src and src.has_any())
        except Exception:                               # noqa: BLE001
            return False

    @staticmethod
    def _spike3_is_spk(path):
        try:
            from ...plugins.stern.spike3_spk import is_spk_input
            return bool(path) and is_spk_input(path)
        except Exception:                               # noqa: BLE001
            return False

    def _refresh_spike3_unlock(self, res):
        """Show the self-extractor panel when a locked Spike 3 card is the
        input (detected Spike 3, no key yet); hide it otherwise.  Never for
        a ``.spk`` package (PAD-1077): that is unlocked by the fleet update
        key, not a board's OTP key, so an extractor card can't help it."""
        path = self.extract_input_var.get()
        refresh = getattr(self.window, "refresh_spike3_key", None)
        if refresh:                     # the other Spike 3 tabs' key gate
            refresh()
        # parity: Spike 3 cards are encrypted, so they stay locked without the OTP key
        locked = (res and res.get("era") == "spike3" and res.get("game")
                  and res.get("exists")
                  and not self._spike3_is_spk(path)
                  and not self._spike3_key_present(path))
        if not locked:
            if self.get("spike3_unlock"):
                self.set(spike3_unlock=None)
            return
        cur = self.get("spike3_unlock") or {}
        # keep any build instructions / status already shown for this card
        same = cur.get("path") == path
        self.set(spike3_unlock={
            "path": path,
            "caption": res.get("caption") or "",
            "busy": False,
            "status": cur.get("status", "") if same else "",
            "instructions": cur.get("instructions", "") if same else "",
            "verified": False,
        })

    def _set_spike3(self, **kw):
        """Merge fields into the Spike 3 unlock panel state (UI thread)."""
        cur = dict(self.get("spike3_unlock") or {})
        cur.update(kw)
        self.set(spike3_unlock=cur)

    @rpc
    def spike3_build_card(self):
        """Build the OTP-key extractor card from the selected Spike 3 image
        into a folder the user picks; show the deploy/read-back steps."""
        path = (self.extract_input_var.get() or "").strip()
        if not path or not os.path.exists(path):
            return False
        outdir = self.window.ask_folder(
            "spike3_card_out", "Where to write the extractor card files",
            initialdir=self.window._initialdir_for(
                self.extract_output_var.get(), path))
        if not outdir:
            return False
        self._set_spike3(busy=True, status="Building the extractor card…",
                         instructions="")

        def _work():
            from ...plugins.stern import spike3_selfextract as SX
            try:
                res = SX.build_extractor_card(path, outdir)
                msg = ("Extractor card written to %s. Follow the steps below "
                       "on a board that does NOT enforce secure boot; if the "
                       "card will not boot, that board is locked - see the "
                       "note." % outdir)
                steps = res.instructions
                self.ctx.loop.post(lambda: self._set_spike3(
                    busy=False, status=msg, instructions=steps))
            except Exception as e:                      # noqa: BLE001
                self.ctx.loop.post(lambda e=e: self._set_spike3(
                    busy=False, status="Could not build the card: %s" % e,
                    instructions=""))

        threading.Thread(target=_work, daemon=True,
                         name="spike3-build-card").start()
        return True

    @rpc
    def spike3_ingest_key(self):
        """Take the OTP_KEY.TXT read back from the card, verify it against
        the selected image, and - if good - save a padkeys.json and unlock
        the card for extraction."""
        path = (self.extract_input_var.get() or "").strip()
        if not path or not os.path.exists(path):
            return False
        keyfile = self.window.ask_open(
            "spike3_otp_key", "Select OTP_KEY.TXT read back from the card",
            [("Key files", "*.txt *.bin"), ("All files", "*.*")],
            initialdir=self.window._initialdir_for(
                self.extract_output_var.get(), path))
        if isinstance(keyfile, (list, tuple)):
            keyfile = keyfile[0] if keyfile else ""
        if not keyfile:
            return False
        self._set_spike3(busy=True, status="Verifying the key against this "
                         "card…")

        def _work():
            from .. import spike3_key
            try:
                # the same check and the same words as the key field
                ok, msg, _kept = spike3_key.save_key(keyfile, path)
                if ok:
                    self.ctx.loop.post(self._spike3_unlocked, msg)
                else:
                    self.ctx.loop.post(lambda: self._set_spike3(
                        busy=False, status=msg))
            except Exception as e:                      # noqa: BLE001
                self.ctx.loop.post(lambda e=e: self._set_spike3(
                    busy=False, status="Could not read that key: %s" % e))

        threading.Thread(target=_work, daemon=True,
                         name="spike3-ingest-key").start()
        return True

    def _spike3_padkeys_path(self):
        """Where a verified key is kept: the ONE per-user padkeys.json every
        Spike 3 tab looks in (webui/spike3_key.py) - not the project folder,
        which forgot it for every other project and tab (PAD-1090); never
        next to the image, which may be on read-only media."""
        from ..spike3_key import user_keyfile
        out = user_keyfile()
        os.makedirs(os.path.dirname(out), exist_ok=True)
        return out

    def _spike3_unlocked(self, message):
        """A verified key: mark the panel unlocked. The key is now discoverable
        ($PAD_SPIKE3_KEYFILE), so Extract will use it; the confirmation stays
        until the input changes rather than being wiped by an immediate
        re-probe."""
        self._set_spike3(busy=False, verified=True,
                         status=message or "Key verified. This card is "
                         "unlocked - you can Extract now.")
        # every other Spike 3 tab waits on the same key (PAD-1090)
        refresh = getattr(self.window, "refresh_spike3_key", None)
        if refresh:
            refresh()

    # ------------------------------------------------------------------
    # the source toggle and the card row
    # ------------------------------------------------------------------
    def _ssd_mode(self):
        caps = self.caps
        return bool(caps is not None and getattr(caps, "direct_ssd", False)
                    and self.extract_input_source_var.get() == "ssd")

    def _apply_source(self):
        """Swap the file row for the drive row (``_on_input_source_change``
        for "extract")."""
        if self.mfr is None:
            return
        ssd = self._ssd_mode()
        self.set(ssd=ssd,
                 admin_panel=bool(ssd and sys.platform == "win32"
                                  and not _is_admin()),
                 fda_panel=bool(ssd and sys.platform == "darwin"
                                and not self._fda_ack))
        if ssd:
            if self.get("identify"):
                self.set(card_line="")
            self._refresh_drives_async()
        self._refresh_extract_phases()
        self._refresh_gate()

    def _on_input_source_change(self, mode):
        """app.py calls this after setting a source var: "extract" re-lays
        this tab out; "write" belongs to the Write tab's service."""
        if mode == "write":
            svc = self.window.service("write")
            for name in ("_on_input_source_change",
                         "on_input_source_change"):
                fn = getattr(svc, name, None) if svc is not None else None
                if fn is not None and getattr(fn, "__self__", None) \
                        is not self:
                    try:
                        takes_mode = bool(inspect.signature(fn).parameters)
                    except (TypeError, ValueError):
                        takes_mode = True
                    if takes_mode:
                        fn(mode)
                    else:
                        fn()
                    break
            self._refresh_extract_phases()
            return
        self._apply_source()

    @rpc
    def set_source(self, source):
        self.extract_input_source_var.set(
            "ssd" if source == "ssd" else "iso")
        return True

    @rpc
    def refresh_drives(self):
        self._refresh_drives_async()
        return True

    def _refresh_drives_async(self):
        self._enum_seq += 1
        seq = self._enum_seq
        mfr = self.mfr
        prefer = getattr(mfr, "direct_target_kind", "ssd")
        self._drives_cache = []
        self.extract_drive_display_var.set("Detecting drives…")
        self.extract_drive_var.set("")
        self.set(drives=[], drives_state="detecting")

        def _work():
            try:
                from ...core.drives import (list_physical_drives,
                                            pick_best_game_ssd)
                drives = list_physical_drives()
                pick = pick_best_game_ssd(drives, prefer=prefer)
            except Exception:                           # noqa: BLE001
                drives, pick = [], (None, None, None)
            self.ctx.loop.post(self._apply_drives, seq, mfr, drives, pick)

        t = threading.Thread(target=_work, daemon=True,
                             name="extract-drives")
        self._drives_thread = t
        t.start()

    def _apply_drives(self, seq, mfr, drives, pick):
        if seq != self._enum_seq or self.mfr is not mfr:
            return
        if not drives:
            self._drives_cache = []
            self.extract_drive_display_var.set(
                "(no drives found — click Refresh)")
            self.extract_drive_var.set("")
            self.set(drives=[], drives_state="none", card_line="")
            self.log("No physical drives detected.  Check that the SSD "
                     "is connected and click Refresh.", "error")
            return
        best, confidence, reason = pick
        from ...core.drives import visible_drives
        prefer = getattr(mfr, "direct_target_kind", "ssd")
        keep = (best,) if best is not None else ()
        shown = visible_drives(drives, prefer=prefer, keep=keep)
        hidden = len(drives) - len(shown)
        self._drives_cache = list(shown)
        self.set(drives=[{"display": d.display, "device": d.device_path}
                         for d in shown], drives_state="ok")
        keep_dev, self._keep_device = getattr(self, "_keep_device", ""), ""
        kept = next((d for d in shown if keep_dev and d.device_path == keep_dev),
                    None)
        if kept is not None:
            self.extract_drive_display_var.set(kept.display)
            self._on_drive_selected()
        elif best is not None:
            self.extract_drive_display_var.set(best.display)
            self._on_drive_selected()
            self.log("Selected SSD: %s" % best.display,
                     "success" if confidence == "high" else "info")
            if reason:
                self.log("  (%s)" % reason, "info")
            if confidence != "high":
                noun = getattr(mfr, "direct_medium_noun", "SSD")
                self.log("  If this isn't the %s, pick it manually from the "
                         "dropdown." % noun, "info")
        elif shown:
            self.extract_drive_display_var.set(shown[0].display)
            self._on_drive_selected()
        if hidden > 0:
            self.log("  (hid %d drive(s) too large to be a game SD card; "
                     "connect the card and click Refresh if you don't see "
                     "it)" % hidden, "info")

    @rpc
    def select_drive(self, display):
        self.extract_drive_display_var.set(display or "")
        self._on_drive_selected()
        return True

    def _on_drive_selected(self):
        label = self.extract_drive_display_var.get()
        match = next((d for d in self._drives_cache if d.display == label),
                     None)
        self.extract_drive_var.set(match.device_path if match else "")
        self._identify_card_async(self.extract_drive_var.get())

    def _identify_card_async(self, device_path):
        """Name the game on the card in the reader, read in place (nothing
        copied); a bump counter drops a late answer for a swapped card."""
        if not self.get("identify"):
            return
        self._card_seq += 1
        seq = self._card_seq
        if not device_path:
            self.set(card_line="")
            return
        mfr = self.mfr
        self.set(card_line="Reading the card…")

        def _work():
            # PAD-2176: on a Mac, reading the card asks for the password once
            from ...core.rawdevice import card_read_may_ask
            with card_read_may_ask():
                _identify()

        def _identify():
            # PAD-1998: the card's era first, so a Spike 3 card picked while
            # the app is on Spike 2 (or the other way) switches it over
            era = ""
            try:
                era = getattr(mfr, "card_era", lambda p: "")(device_path) or ""
            except Exception:                           # noqa: BLE001
                era = ""
            try:
                caption = mfr.identify_card(device_path) or ""
            except Exception:                           # noqa: BLE001
                caption = ""
            self.ctx.loop.post(self._apply_card_identity, seq, mfr, caption,
                               era, device_path)

        t = threading.Thread(target=_work, daemon=True,
                             name="extract-card-id")
        self._card_thread = t
        t.start()

    def _apply_card_identity(self, seq, mfr, caption, era="", device_path=""):
        if seq != self._card_seq or self.mfr is not mfr \
                or not self.get("identify"):
            return
        if (era and hasattr(mfr, "set_era")
                and getattr(mfr, "_era", "") != era):
            mfr.set_era(era)
            self.window.apply_manufacturer(mfr, reset_era=False)
            recheck = self.window.cb.get("on_recheck_prereqs")
            if recheck is not None:
                recheck()
            # the new era's tabs are up and its drive list is being read
            # again: keep the card the user picked, not the list's best guess
            self._keep_device = device_path
            return
        if caption:
            self.set(card_line="Card: %s" % caption)
        elif sys.platform == "win32" and not _is_admin():
            # PAD-2232: the window cannot read the card itself; the extract asks Windows as it starts
            self.set(card_line="Card: read when the extract starts.")
        elif sys.platform == "darwin" and _mac_read_declined(device_path):
            self.set(card_line="Card: macOS needs your password to read "
                               "it. Pick the card again to enter it.")
        else:
            self.set(card_line="Card: not recognized as a %s card"
                               % mfr.display)

    # -- the red panels -------------------------------------------------
    @rpc
    def toggle_admin_warning(self):
        self._toggle_admin_warning()
        return self._admin_collapsed

    def _toggle_admin_warning(self):
        self._admin_collapsed = not self._admin_collapsed
        self.set(admin_collapsed=self._admin_collapsed)
        cb = self.window.cb.get("on_admin_warning_collapsed_change")
        if cb is not None:
            cb(self._admin_collapsed)

    @rpc
    def dismiss_fda(self):
        self._dismiss_macos_fda_banner()
        return True

    def _dismiss_macos_fda_banner(self):
        self._fda_ack = True
        self.set(fda_ack=True)
        cb = self.window.cb.get("on_fda_acknowledge")
        if cb is not None:
            try:
                cb(True)
            except Exception:                           # noqa: BLE001
                pass
        self.set(fda_panel=False)

    def acknowledge_macos_fda(self):
        if not self._fda_ack:
            self._dismiss_macos_fda_banner()

    # ------------------------------------------------------------------
    # the Extract button's gate
    # ------------------------------------------------------------------
    def _block_reason(self):
        mfr = self.mfr
        ssd_mode = self._ssd_mode()
        medium = getattr(mfr, "direct_medium_noun", "SSD") if mfr else "SSD"
        have = (bool(self.extract_drive_var.get().strip()) if ssd_mode
                else bool(self.extract_input_var.get().strip()))
        if not have:
            if ssd_mode:
                return (f"Select the {medium} to read from on the Select "
                        "card tab first.")
            noun = getattr(mfr, "extract_input_label", None) if mfr else None
            article = "an" if noun and noun[:1].lower() in "aeiou" else "a"
            thing = f"{article} {noun}" if noun else "a file"
            return f"Pick {thing} on the Select card tab first."
        if not self.extract_output_var.get().strip():
            return "Choose an output folder first."
        if (not ssd_mode and self._done_key is not None
                and self._run_key() == self._done_key):
            return ("Already extracted into this project folder. Pick the "
                    "card again on the Select card tab (or change an "
                    "option) to extract again.")
        return ""

    def _run_key(self, in_path=None, out_path=None):
        """What an Extract of the file row would run: the card (path, size,
        modified time), the project folder and every option.  None when
        there is no such file or folder (nothing to compare)."""
        in_path = (self.extract_input_var.get() if in_path is None
                   else in_path).strip()
        out_path = (self.extract_output_var.get() if out_path is None
                    else out_path).strip()
        if not in_path or not out_path:
            return None
        try:
            st = os.stat(in_path)
        except OSError:
            return None
        if not os.path.isdir(out_path):
            return None
        opts = self.get_extract_options()
        opts.update(static=bool(self.static_extract_var.get()),
                    capture=bool(self.capture_mode_var.get()),
                    dongle=bool(self.extract_dongle_var.get()),
                    decode_dmd=bool(self.decode_dmd_var.get()),
                    deltas=list(self.extract_delta_paths))
        norm = lambda p: os.path.normcase(os.path.abspath(p))  # noqa: E731
        return (norm(in_path), norm(out_path), st.st_size, st.st_mtime_ns,
                json.dumps(opts, sort_keys=True))

    def note_extract_done(self, in_path, out_path):
        """From the run logic after a successful file extract: grey the
        button out until something would make a new run differ."""
        self._done_key = None if self._ssd_mode() else self._run_key(
            in_path, out_path)
        self._refresh_gate()

    def _forget_done(self):
        """The user picked a card or folder again, even the same one: that
        is the way to ask for a fresh extract."""
        if self._done_key is not None:
            self._done_key = None
            self._refresh_gate()

    def _autoname_reason(self):
        """Why Auto-name now can't run on the project folder's sounds ("" when
        it can; PAD-460).  It names what an earlier extract left there, so it
        needs that extract and one of the naming options ticked."""
        if not (self.transcribe_var.get() or self.music_id_var.get()):
            return "Tick Auto-name call-outs or Auto-name music first."
        state = H.extract_state(self.extract_output_var.get())
        if state is None:
            return "Choose a project folder first."
        if state["archived"]:
            return ("This project is archived. Extract it again before "
                    "naming its sounds.")
        if not state["extracted"]:
            return "This project folder holds no extract yet."
        return ""

    def _refresh_gate(self):
        if self.mfr is None:
            return
        self.set(block_reason=self._block_reason(),
                 autoname_reason=self._autoname_reason())

    def on_running(self, running, mode):
        if not running:
            self._refresh_gate()
            self._refresh_recents()
            self._schedule_stats(200)
            if self._dmd_pump_id is not None:
                self._dmd_tick(rearm=False)
                self._stop_dmd_pump()

    def _show_dongle_where(self):
        """Where a dongle decrypt takes the key from (PAD-529): the PC it is
        plugged into, or a key server set on the Emulate tab."""
        if not self.cap("dongle_extract"):
            self.set(dongle_where="")
            return
        from ...plugins.jjp import remote_key
        remote = remote_key.current()
        problem = remote_key.problem()
        if problem:
            self.set(dongle_where=(
                "Key: set to be on another PC, but its key server is not "
                "filled in. Fill it in under Security key on the Emulate "
                "tab, or pick this PC there."))
            return
        self.set(dongle_where=(
            "Key: plugged into this PC. A key in another PC can be used "
            "over the network instead: set it under Security key on the "
            "Emulate tab." if remote is None else
            "Key: %s, attached over the network for the extract and handed "
            "back after. Change it under Security key on the Emulate tab."
            % remote_key.describe(remote)))

    def on_show(self):
        self._refresh_recents()
        self._show_dongle_where()
        # the card may have been replaced on disk while away
        self._refresh_gate()

    # ------------------------------------------------------------------
    # the page's calls: paths
    # ------------------------------------------------------------------
    @rpc
    def browse_input(self):
        path = self.window.ask_open(
            "extract_input", "Select input file",
            H.input_filetypes(self.mfr),
            initialdir=self.window._initialdir_for(
                self.extract_input_var.get()))
        if path:
            self._forget_done()
            self.extract_input_var.set(os.path.normpath(path))
        return bool(path)

    @rpc
    def browse_output(self):
        path = self.window.ask_folder(
            "extract_output", "Select project folder",
            initialdir=self.window._initialdir_for(
                self.extract_output_var.get(), self.extract_input_var.get()))
        if not path:
            return False
        self._pick_output(path)
        return True

    def _pick_output(self, path):
        """A picked project folder: offer the extract's real folder when a
        subfolder was picked, then auto-load an anchored project."""
        if not os.path.isfile(os.path.join(path, ".checksums.md5")):
            parent = H.find_checksums_ancestor(path)
            if parent and compat.messagebox.askyesno(
                    "Use parent folder?",
                    "The folder you picked doesn't contain a "
                    "`.checksums.md5` baseline, but its parent "
                    f"`{parent}` does — that's the folder Extract "
                    "produced.\n\nUse the parent folder instead?"):
                path = parent
        path = os.path.normpath(path)
        self._forget_done()
        self.extract_output_var.set(path)
        cb = self.window.cb.get("on_project_folder_picked")
        if cb is not None:
            cb(path)

    @rpc
    def unmap(self, key, value=None):
        """A path box was left: a mapped drive letter this (elevated)
        session can't see becomes its UNC target."""
        var = {"input": self.extract_input_var,
               "output": self.extract_output_var}.get(key)
        if var is None:
            return False
        from ...core.admin import resolve_mapped_drive
        cur = var.get() if value is None else str(value)
        fixed = resolve_mapped_drive(cur)
        if fixed != var.get():
            var.set(fixed)
        return True

    @rpc
    def use_recent(self, key, path):
        """A path picked from a box's recent-paths list."""
        var = {"input": self.extract_input_var,
               "output": self.extract_output_var}.get(key)
        if var is None or not path:
            return False
        from ...core.admin import resolve_mapped_drive
        self._forget_done()
        var.set(resolve_mapped_drive(path))
        return True

    # -- deltas (Dutch Pinball) ----------------------------------------
    @rpc
    def add_deltas(self):
        paths = self.window.ask_open(
            "extract_deltas", "Select delta update(s) to merge on top",
            H.input_filetypes(self.mfr), multiple=True,
            initialdir=self.window._initialdir_for(
                self.extract_input_var.get(), self.extract_output_var.get()))
        if isinstance(paths, str):
            paths = [paths] if paths else []
        for p in paths or ():
            p = os.path.normpath(p) if p else p
            if p and p not in self.extract_delta_paths:
                self.extract_delta_paths.append(p)
        self._refresh_deltas()
        return len(self.extract_delta_paths)

    @rpc
    def clear_deltas(self):
        self.extract_delta_paths = []
        self._refresh_deltas()
        return True

    def _refresh_deltas(self):
        self.extract_deltas_display_var.set(
            H.deltas_summary(self.extract_delta_paths))
        self.set(deltas=[os.path.basename(p)
                         for p in self.extract_delta_paths])
        self._refresh_gate()

    # ------------------------------------------------------------------
    # run
    # ------------------------------------------------------------------
    @rpc
    def start(self):
        if self.window._is_running():
            return False
        cb = self.window.cb.get("on_extract")
        if cb is not None:
            cb()
        return True

    @rpc
    def autoname_now(self):
        """Auto-name now (PAD-460): the ticked naming options run over the
        sounds already in the project folder, with no new extract."""
        if self.window._is_running() or self._autoname_reason():
            return False
        cb = self.window.cb.get("on_autoname")
        if cb is not None:
            cb()
        return True

    @rpc
    def cancel(self):
        """The Extract button while this tab's run is in flight."""
        if not self.window._is_running():
            return False
        cb = self.window.cb.get("on_extract_cancel")
        if cb is not None:
            cb()
        return True

    # ------------------------------------------------------------------
    # live DMD + switch matrix (PinMAME capture)
    # ------------------------------------------------------------------
    def on_dmd_frame(self, data, width, height, depth):
        """From libpinmame's display thread: stash the latest frame only
        (the loop's pump renders it)."""
        try:
            n = int(width) * int(height)
            frame = bytes(data[:n])
        except Exception:                               # noqa: BLE001
            return
        self._dmd_latest = (frame, int(width), int(height), int(depth))

    def reset_dmd_preview(self):
        """Before a new capture run: forget the last frame, start the
        pump."""
        self._dmd_latest = None
        self._dmd_shown = None
        self.set(dmd=None)
        if self.ctx.loop.in_loop():
            self._start_dmd_pump()
        else:
            self.ctx.loop.post(self._start_dmd_pump)

    def _start_dmd_pump(self):
        if self._dmd_pump_id is None:
            self._dmd_pump_id = self.ctx.loop.after(self.DMD_PUMP_MS,
                                                    self._dmd_tick)

    def _stop_dmd_pump(self):
        if self._dmd_pump_id is not None:
            try:
                self.ctx.loop.after_cancel(self._dmd_pump_id)
            except Exception:                           # noqa: BLE001
                pass
            self._dmd_pump_id = None

    def _dmd_tick(self, rearm=True):
        latest = self._dmd_latest
        if latest is not None and latest is not self._dmd_shown:
            frame, w, h, depth = latest
            src = H.render_dmd_png(frame, w, h, depth)
            if src:
                self._dmd_shown = latest
                self.set(dmd={"src": src, "w": w, "h": h})
        if rearm:
            self._dmd_pump_id = self.ctx.loop.after(self.DMD_PUMP_MS,
                                                    self._dmd_tick)

    def on_capture_ready(self, manual_press_fn, active_script):
        """From the capture thread once PinMAME booted: the manual-press
        function and the game's switch map."""
        self._manual_press_fn = manual_press_fn
        self.ctx.loop.post(self._build_switch_matrix, active_script)

    def _build_switch_matrix(self, script):
        try:
            self.set(matrix=H.switch_matrix(script))
        except Exception:                               # noqa: BLE001
            self.set(matrix={"title": "Switch matrix (no switches defined)",
                             "named": [], "unknown": []})

    @rpc
    def press_switch(self, sw_no, label=""):
        fn = self._manual_press_fn
        if fn is None:
            return False
        try:
            fn(int(sw_no), 120)
        except Exception as e:                          # noqa: BLE001
            self.log(f"manual press sw#{sw_no} ({label}) failed: {e}",
                     "warning")
            return False
        return True

    # ------------------------------------------------------------------
    # Image Info (the i badge beside the input / the drive)
    # ------------------------------------------------------------------
    def _info_lives_on_the_card_tab(self, path):
        """Is the Select card tab the place this image's details already
        are? (PAD-173)

        THE ⓘ PREDATES THAT SECTION.  Select card reads the same
        ``image_info.collect`` when a card is picked and shows it under the
        card tile, keeping it for as long as the card is the one on the page
        - so for the picked card the window was a second copy of the same
        report, collected again from scratch, which is exactly how the
        reporter found it: "redundant and slower than the Information
        section" (Sam, PAD-173).  A drive, or an image that is not the one
        picked, still has nowhere else to be shown, so it keeps the window.
        """
        if not path or not os.path.isfile(path):
            # A path that is not there has no section on Select card either
            # (look() drops it), and the window's "File not found" is the
            # answer the person needs - keep it.
            return False
        if not self.window.tab_visible("Select Card"):
            return False
        picked = (self.extract_input_var.get() or "").strip()
        if not picked:
            return False
        return os.path.normcase(os.path.abspath(picked)) == \
            os.path.normcase(os.path.abspath(path))

    @rpc
    def open_image_info(self, which="input"):
        from ...core.rawdevice import is_device_path
        var = (self.extract_drive_var if which == "drive"
               else self.extract_input_var)
        path = (var.get() or "").strip()
        if which != "drive" and self._info_lives_on_the_card_tab(path):
            self.window.select_tab("card")
            return True
        if not path:
            compat.messagebox.showinfo(
                "No image selected",
                "Pick an image in the box next to the Info button first.")
            return False
        if is_device_path(path):
            self._info_path = path
        elif not os.path.isfile(path):
            compat.messagebox.showerror("File not found",
                                        "No file at:\n\n%s" % path)
            return False
        else:
            self._info_path = os.path.normpath(path)
        self._info_refresh()
        return True

    def _info_assets_dir(self):
        wvar = getattr(self.window, "write_assets_var", None)
        assets = ((wvar.get() if wvar is not None else "") or "").strip() \
            or (self.extract_output_var.get() or "").strip()
        return assets if assets and os.path.isdir(assets) else None

    def _info_state(self, **kw):
        info = dict(self.get("info") or {})
        info.update(kw)
        self.set(info=info)

    @rpc
    def info_refresh(self):
        self._info_refresh(force=True)
        return True

    def _info_refresh(self, force=False):
        from ...core import image_info as _info_mod
        path = self._info_path
        if not path:
            return
        assets = self._info_assets_dir()
        key = (os.path.normcase(path), assets)
        if not force and key == self._info_shown_key and self.get("info"):
            self._info_state(open=True, path=path)
            return
        mfr = self.mfr
        self._info_seq += 1
        seq = self._info_seq
        self._info_shown_key = None
        self._info_sections = []
        self.set(info={"open": True, "path": path, "sections": [],
                       "loading": True, "status": "Reading image…"})

        def _early(sections):
            # the report but the video count (PAD-626)
            self.ctx.loop.post(self._apply_info, seq, key, sections, True)

        def _work():
            try:
                sections = _info_mod.collect(mfr, path, assets,
                                             partial=_early)
            except Exception as e:                      # noqa: BLE001
                sections = [("Error", [("Could not read", str(e))])]
            self.ctx.loop.post(self._apply_info, seq, key, sections)

        t = threading.Thread(target=_work, daemon=True, name="extract-info")
        self._info_thread = t
        t.start()

    def _apply_info(self, seq, key, sections, early=False):
        if seq != self._info_seq:
            return
        if early and self._info_shown_key == key:
            return                  # the full report beat it to the loop
        if not early:
            self._info_shown_key = key
        self._info_sections = list(sections or [])
        out = []
        for title, rows in self._info_sections:
            out.append({"title": str(title),
                        "rows": [[str(r[0]), str(r[1])] for r in rows]})
        self._info_state(sections=out, loading=early,
                         status="Counting the videos…" if early else "")

    @rpc
    def info_copy(self):
        from ...core import image_info as _info_mod
        if not self._info_sections or (self.get("info") or {}).get(
                "loading"):                     # not while it is half read
            return ""
        text = _info_mod.as_text(self._info_sections)
        self.ctx.bus.publish("clipboard", text=text)
        self._info_state(status="Report copied to clipboard.")
        return text

    @rpc
    def info_close(self):
        self._info_reset()
        return True

    def _info_reset(self):
        self._info_seq += 1
        self._info_sections = []
        self._info_shown_key = None
        self._info_path = ""
        self.set(info=None)

    # ------------------------------------------------------------------
    # This project: stats (the Project Info popup) + recent projects
    # ------------------------------------------------------------------
    def _project_folder(self):
        folder = (self.extract_output_var.get() or "").strip()
        if not folder:
            wvar = getattr(self.window, "write_assets_var", None)
            folder = ((wvar.get() if wvar is not None else "") or "").strip()
        return folder

    def _schedule_stats(self, delay=500):
        if self._stats_after is not None:
            try:
                self.ctx.loop.after_cancel(self._stats_after)
            except Exception:                           # noqa: BLE001
                pass
        self._stats_after = self.ctx.loop.after(delay, self._start_stats)

    @rpc
    def refresh_project(self):
        self._start_stats()
        return True

    def _start_stats(self):
        self._stats_after = None
        self._stats_seq += 1
        seq = self._stats_seq
        folder = self._project_folder()
        self._publish_extract_state(folder)
        if not folder:
            self.set(project=None)
            return
        folder = os.path.normpath(folder)
        name = os.path.basename(folder.rstrip("\\/")) or folder
        if not os.path.isdir(folder):
            self.set(project={"folder": folder, "name": name,
                              "exists": False, "loading": False,
                              "rows": [], "details": None})
            return
        prev = self.get("project") or {}
        same = prev.get("folder") == folder
        self.set(project={"folder": folder, "name": name, "exists": True,
                          "loading": True,
                          "rows": prev.get("rows", []) if same else [],
                          "details": prev.get("details") if same else None})
        # the project's game is detected by the project's own manufacturer
        # (its anchor) from its own image, never read off the input box
        mfrs = list(self.window.manufacturers)
        mfr = self.mfr
        card = (self.extract_input_var.get() or "").strip()
        candidates = self._recent_folders()

        def _work():
            try:
                rows = H.collect_project_stats(folder)
            except Exception as e:                      # noqa: BLE001
                rows = [("Error", str(e))]
            try:
                details = H.project_details(folder, mfrs, mfr)
            except Exception:                           # noqa: BLE001
                details = None
            if details is not None:
                details["card_rel"] = _card_rel(card, folder, details)
                details["card_kind"] = ("other" if details["card_rel"]
                                        in ("other", "other_build") else "")
                try:
                    details["card_project"] = _card_project(card, folder, candidates)
                except Exception:                       # noqa: BLE001
                    details["card_project"] = ""
                # the picked card's own game, to name it beside the project's (PAD-435)
                details["card_game"] = ""
                if details["card_kind"] == "other":
                    try:
                        details["card_game"] = H.project_game(mfr, [card])
                    except Exception:                   # noqa: BLE001
                        pass
            self.ctx.loop.post(self._apply_stats, seq, folder, name, rows,
                               details, card)

        t = threading.Thread(target=_work, daemon=True,
                             name="extract-stats")
        self._stats_thread = t
        t.start()

    def on_extract_progress(self, feed, fresh):
        """PAD-2280: open each Replace tab as soon as the running Extract
        has something to list on it."""
        told = (feed.finished, tuple(feed.open_kinds()))
        if told != getattr(self, "_feed_told", None):
            self._feed_told = told
            self._publish_extract_state(self._project_folder())

    def _publish_extract_state(self, folder):
        """The shell's ``project_state``: the rail greys out (and says why)
        the tabs that need an extract while this project has none."""
        try:
            state = H.extract_state(folder)
        except Exception:                               # noqa: BLE001
            state = None
        self.store.set("shell", project_state=state)

    def _apply_stats(self, seq, folder, name, rows, details, card=""):
        if seq != self._stats_seq:
            return
        self.set(project={"folder": folder, "name": name, "exists": True,
                          "loading": False,
                          "rows": [[str(a), str(b)] for a, b in rows],
                          "details": details})
        prev, self._stats_pair = self._stats_pair, (_same(folder), _same(card))
        self._existing_follow(folder, card, details)
        self._follow_card_project(details)
        self._offer_card_project(prev, details)

    def _offer_card_project(self, prev, details):
        """PAD-435 (David): "If I'm in Godzilla and have a Godzilla project, then select a
        James Bond card, there's no way we should stay in the Godzilla project."  A card
        picked while the open project holds another card's extract, when the card has no
        project of its own to open (PAD-421 opens that one), brings up New project filled
        in for it.  Only for a pick (the card changed and the folder did not, so never at
        startup or on opening a project) and once per card and folder: staying is allowed,
        and the tabs keep offering it."""
        d = details or {}
        here = self._stats_pair
        card = (self.extract_input_var.get() or "").strip()
        if (d.get("card_kind") != "other" or d.get("card_project")
                or prev is None or prev[0] != here[0] or prev[1] == here[1]
                or here in self._offered or not os.path.isfile(card)
                or (_same(self._project_folder()), _same(card)) != here
                or self.window._is_running()):
            return False
        self._offered.add(here)
        return self._open_card_project_form(d)

    @rpc
    def new_card_project(self):
        """The tabs' "New project for this card…" button (PAD-435)."""
        if self.window._is_running():
            return False
        return self._open_card_project_form(
            (self.get("project") or {}).get("details") or {})

    def _open_card_project_form(self, d):
        """The New project window, filled in for the picked card: the card as its stock
        image, the card's game as its name, the card's own folder as where it goes, and a
        line saying why it came up.  PAD-1319 (DragonRR): the folder the card sits in,
        not where New project last made one ("I always organise the folder before I run
        PAD"); that one, else beside the open project, only when the card's folder is
        gone.  The line names the card by its whole file name."""
        card = (self.extract_input_var.get() or "").strip()
        if not card:
            return False
        folder = os.path.normpath(self._project_folder()) if self._project_folder() else ""
        settings = getattr(self.app, "_settings", None) or {}
        parent = os.path.dirname(os.path.abspath(card))
        if not os.path.isdir(parent):
            parent = settings.get("project_dir") or (os.path.dirname(folder) if folder else "")
        game = d.get("card_game") or ""
        self.ctx.bus.publish("open_dialog", name="project_new", props={
            "stock": card,
            "name": _project_name_for(game, card, parent,
                                      getattr(self.mfr, "display", "") or ""),
            "parent": parent,
            "mfr": getattr(self.mfr, "key", ""),
            "why": {"card": os.path.basename(card),
                    "project": os.path.basename(folder) if folder else "",
                    "project_card": d.get("game") or d.get("source_name") or ""}})
        return True

    def _follow_card_project(self, details):
        """PAD-421 (DragonRR): a card picked that has a project folder of its own
        loads that project, once per pick, the way a folder holding a project loads
        it.  He went back to his 1.96a card after extracting the stock card elsewhere,
        and the tab kept the stock card's folder open with no obvious way out.  Only
        when the open folder holds another card's extract; switching back by hand
        afterwards sticks (the same pick is not followed twice)."""
        d = details or {}
        card = (self.extract_input_var.get() or "").strip()
        target = d.get("card_project") or ""
        if (not card or not target or d.get("card_kind") != "other"
                or self._followed_card == card or self.window._is_running()):
            return
        self._followed_card = card
        if self._open_folder(target):
            # opening a project picks the card its anchor names (for a card PAD built,
            # the stock card it started from); the card the user picked stays picked
            if (self.extract_input_var.get() or "").strip() != card:
                self.extract_input_var.set(card)
            self.window.append_log(
                "Opened %s, the project folder of %s." % (target, os.path.basename(card)),
                "info")

    @rpc
    def open_project_info(self):
        """The i badge on the project row: the Project Info stats."""
        folder = self._project_folder()
        if not folder or not os.path.isdir(folder):
            compat.messagebox.showinfo(
                "No project folder",
                "Pick (or extract into) a project folder first — the stats "
                "describe that folder.")
            return False
        self.set(pinfo=True)
        self._start_stats()
        return True

    @rpc
    def close_project_info(self):
        self.set(pinfo=False)
        return True

    @rpc
    def open_project_folder(self):
        folder = self._project_folder()
        if not folder or not os.path.isdir(folder):
            return False
        from ...core import desktop
        desktop.open_path(folder)
        return True

    def _recent_folders(self, n=20):
        from ...core import project_registry
        settings = getattr(self.app, "_settings", None) or {}
        try:
            return [e.get("folder") or "" for e in project_registry.recent(settings, n)]
        except Exception:                               # noqa: BLE001
            return []

    @rpc
    def use_card_project(self):
        """The Extract tab's "Open its project": the picked card's own project folder
        (PAD-421), opened the way a recent project is."""
        d = (self.get("project") or {}).get("details") or {}
        folder = d.get("card_project") or ""
        if not folder or not os.path.isdir(folder):
            return False
        return self._open_folder(folder)

    # ------------------------------------------------------------------
    # The Select card tab's "Existing extraction" box.  Simon (DragonRR), 2026-11-28:
    # "Below the path for the selected card there should be another path box ... Already
    # have this card extracted? Select the folder and PAD will use it if it is viable", and
    # "Make it clear - if the user has a viable extraction that it is viable after he is
    # returned to the select card tab."  A viable folder is opened as the project; any other
    # leaves the open project alone and says why (core/existing_extract.py).
    # ------------------------------------------------------------------
    def _card_path(self):
        card = (self.extract_input_var.get() or "").strip()
        return card if card and os.path.isfile(card) else ""

    @rpc
    def browse_existing(self):
        card = self._card_path()
        if not card or self.window._is_running():
            return False
        path = self.window.ask_folder(
            "extract_existing", "Select the folder holding this card's extraction",
            initialdir=self.window._initialdir_for(self._project_folder(), card))
        if not path:
            return False
        return self.check_existing(path)

    @rpc
    def check_existing(self, folder):
        """Check *folder* against the picked card on a worker; a viable one is opened."""
        folder = (folder or "").strip().strip('"')
        card = self._card_path()
        if not folder or not card or self.window._is_running():
            return False
        self._start_existing_check(card, os.path.normpath(folder))
        return True

    def _start_existing_check(self, card, folder):
        """Check *folder* against *card* on a worker (:func:`existing_extract.check`); the
        box says what it is doing meanwhile (reading a card takes a while: card_hash)."""
        self._existing_seq += 1
        seq = self._existing_seq
        self.set(existing={"card": card, "folder": folder, "state": "checking",
                           "text": "Checking the folder…", "changes": ""})
        mfrs = list(self.window.manufacturers)
        mfr = self.mfr
        caption = (self.get("detected") or {}).get("caption") or ""

        def _game_of(f):
            return (H.project_details(f, mfrs, mfr) or {}).get("game") or ""

        def _say(text):
            self.ctx.loop.post(self._existing_saying, seq, text)

        def _work():
            from ...core import existing_extract as EE
            try:
                verdict = EE.check(card, folder, _game_of, _say)
            except Exception:                           # noqa: BLE001
                log.exception("existing extraction: check")
                verdict = {"kind": EE.NONE, "folder": folder}
            self.ctx.loop.post(self._existing_checked, seq, card, folder, verdict,
                               EE.message(verdict, caption))

        threading.Thread(target=_work, daemon=True, name="extract-existing").start()

    def _existing_saying(self, seq, text):
        cur = self.get("existing") or {}
        if seq == self._existing_seq and cur.get("state") == "checking":
            self.set(existing=dict(cur, text=text))

    def _existing_checked(self, seq, card, picked, verdict, text):
        from ...core import existing_extract as EE
        if seq != self._existing_seq or _same(self._card_path()) != _same(card):
            return
        if verdict.get("kind") not in EE.VIABLE:
            # "open": the folder is the project already open (Project > Open, PAD-421's
            # follow), so the box cannot say PAD is not using it
            self.set(existing={"card": card, "folder": picked, "state": "bad",
                               "text": text, "changes": "",
                               "open": _same(self._project_folder()) == _same(
                                   verdict.get("folder") or picked)})
            return
        folder = verdict.get("folder") or picked
        if _same(self._project_folder()) != _same(folder):
            self._followed_card = card            # PAD-421's follow is answered
            if not self._open_folder(folder):
                self.set(existing={"card": card, "folder": folder, "state": "bad",
                                   "text": "PAD is busy; try again when it has finished.",
                                   "changes": ""})
                return
            if (self.extract_input_var.get() or "").strip() != card:
                self.extract_input_var.set(card)
            self.window.append_log("Using the extraction in %s for %s."
                                   % (folder, os.path.basename(card)), "info")
        self._existing_viable(card, folder, text)

    def _existing_viable(self, card, folder, text):
        prev = self.get("existing") or {}
        keep = (prev.get("state") == "viable" and _same(prev.get("folder")) == _same(folder)
                and _same(prev.get("card")) == _same(card))
        self.set(existing={"card": card, "folder": folder, "state": "viable", "text": text,
                           "changes": prev.get("changes") if keep and prev.get("changes")
                           else "Counting changes…"})
        self._existing_seq += 1
        seq = self._existing_seq

        def _work():
            from ...core import existing_extract as EE
            try:
                line = EE.changes_line(EE.changes(folder))
            except Exception:                           # noqa: BLE001
                log.exception("existing extraction: changes")
                line = ""
            self.ctx.loop.post(self._existing_counted, seq, folder, line)

        threading.Thread(target=_work, daemon=True, name="extract-existing-count").start()

    def _existing_counted(self, seq, folder, line):
        cur = self.get("existing") or {}
        if seq != self._existing_seq or _same(cur.get("folder")) != _same(folder):
            return
        self.set(existing=dict(cur, changes=line))

    def _existing_follow(self, folder, card, details):
        """The project's stats came in: the box says the open project is this card's
        extraction whichever way it was opened (the box, Project > Open, PAD-421's follow),
        and forgets an answer about another card or another project."""
        from ...core import existing_extract as EE
        d = details or {}
        cur = self.get("existing") or {}
        if card and d.get("card_rel") in EE.VIABLE:
            same = (_same(cur.get("card")) == _same(card)
                    and _same(cur.get("folder")) == _same(folder))
            if same and cur.get("state") == "viable":
                self._existing_viable(card, folder, cur.get("text") or "")   # recount
            elif not (same and cur.get("state") in ("checking", "bad"))                     and not self.window._is_running():
                # never while a job runs: the check may read the whole card (card_hash)
                # the same checks as a folder picked in the box (Simon: "Yes, tighten it"):
                # a name-and-size match is read by content before the box says viable
                self._start_existing_check(card, os.path.normpath(folder))
            return
        if not cur:
            return
        if (_same(cur.get("card")) != _same(card)
                or (cur.get("state") == "viable" and _same(cur.get("folder")) != _same(folder))):
            self._existing_seq += 1
            self.set(existing=None)

    def _open_folder(self, folder):
        """Switch to the project in *folder*: opened as a recent project when it has its
        project file, else picked as the project folder (a folder without one could not
        be opened at all - "Couldn't read the project in this folder")."""
        from ...core import project_file
        if self.window._is_running():
            return False
        if project_file.has_anchor(folder):
            return self.open_recent(folder)
        # as Browse… picks one
        self._forget_done()
        self.extract_output_var.set(folder)
        cb = self.window.cb.get("on_project_folder_picked")
        if cb is not None:
            cb(folder)
        return True

    def _refresh_recents(self):
        from ...core import project_registry
        settings = getattr(self.app, "_settings", None) or {}
        try:
            entries = project_registry.recent(settings, 8)
        except Exception:                               # noqa: BLE001
            entries = []
        names = {m.key: m.display for m in self.window.manufacturers}
        here = self._project_folder()
        cur = os.path.normcase(os.path.normpath(here)) if here else ""
        rows = []
        for e in entries:
            folder = e.get("folder") or ""
            if not folder:
                continue
            stamp = str(e.get("last_opened") or "")
            rows.append({
                "folder": folder,
                "name": os.path.basename(os.path.normpath(folder)) or folder,
                "mfr": names.get(e.get("manufacturer") or "", ""),
                "date": stamp[:10],
                "current": bool(cur) and os.path.normcase(
                    os.path.normpath(folder)) == cur,
            })
        self.set(recents=rows)

    @rpc
    def open_recent(self, folder):
        if self.window._is_running():
            return False
        cb = self.window.cb.get("on_open_recent_project")
        if cb is not None:
            cb(folder)
        self._refresh_recents()
        return True

    # ------------------------------------------------------------------
    # Save card as image (gui/read_card_dialog.py, as a page dialog)
    # ------------------------------------------------------------------
    @rpc
    def open_read_card(self, logs=False):
        """The dialog that reads a card in a reader: the whole card into an
        image file, or with *logs* (PAD-2689) its machine logs into a zip."""
        on_read = self.window.cb.get("on_read_card")
        mfr = self.mfr
        if on_read is None or mfr is None:
            return False
        if self.window._is_running():
            compat.messagebox.showinfo(
                "Busy", "Finish or cancel the current operation before "
                        "reading a card.")
            return False
        initial_dir = (self.extract_output_var.get() or "").strip()
        if not (initial_dir and os.path.isdir(initial_dir)):
            card = (self.extract_input_var.get() or "").strip()
            initial_dir = os.path.dirname(card) if card else ""
        noun = _logs_noun(mfr) if logs else getattr(mfr, "direct_medium_noun", "SD card")
        if _is_admin():
            admin_note = ""
        else:
            from ...core.elevated_flash import can_self_elevate
            try:
                elevates = bool(can_self_elevate())
            except Exception:                           # noqa: BLE001
                elevates = False
            admin_note = ("You may be asked to approve administrator access "
                          "when the read starts." if elevates
                          else "Reading a drive needs administrator access. "
                               "Re-launch the app as an administrator, then "
                               "reopen this dialog." if logs
                          else "Reading a card needs administrator access. "
                               "Re-launch the app as an administrator, then "
                               "reopen this dialog.")
        self._rc = {"initial_dir": initial_dir if (
                        initial_dir and os.path.isdir(initial_dir)) else None,
                    "noun": noun,
                    "logs": bool(logs),
                    "ext": ("-machine-logs.zip" if logs
                            else getattr(mfr, "card_image_ext", ".raw")),
                    "kind": ((logs and getattr(mfr, "logs_target_kind", ""))
                             or getattr(mfr, "direct_target_kind", "sd_card")),
                    "drives": [], "selected": None, "named_for": None}
        self.set(rc={"open": True, "logs": bool(logs), "noun": noun, "drives": [],
                     "drive": "", "detecting": True, "readout": "",
                     "readout_kind": "", "admin_note": admin_note})
        self._rc_image_var.set("")
        self._rc_refresh()
        return True

    def _rc_state(self, **kw):
        rc = dict(self.get("rc") or {})
        rc.update(kw)
        self.set(rc=rc)

    @rpc
    def rc_refresh(self):
        self._rc_refresh()
        return True

    def _rc_refresh(self):
        rc = self._rc
        if rc is None:
            return
        self._rc_seq += 1
        seq = self._rc_seq
        kind = rc["kind"]
        self._rc_state(drives=[], drive="Detecting drives…", detecting=True)

        def _work():
            try:
                from ...core.drives import (list_physical_drives,
                                            pick_best_game_ssd)
                drives = list_physical_drives()
                pick = pick_best_game_ssd(drives, prefer=kind)
            except Exception:                           # noqa: BLE001
                drives, pick = [], (None, None, None)
            self.ctx.loop.post(self._rc_apply_drives, seq, drives, pick)

        t = threading.Thread(target=_work, daemon=True, name="extract-rc")
        self._rc_thread = t
        t.start()

    def _rc_apply_drives(self, seq, drives, pick):
        rc = self._rc
        if rc is None or seq != self._rc_seq:
            return
        from ...core.drives import visible_drives
        best = pick[0] if pick else None
        drives = visible_drives(drives, prefer=rc["kind"],
                                keep=[best] if best else ())
        rc["drives"] = list(drives)
        if not drives:
            rc["selected"] = None
            self._rc_state(drives=[], detecting=False,
                           drive="(no drives found — click Refresh)")
            self._rc_update_readout()
            return
        chosen = best if (best and best in drives) else drives[0]
        rc["selected"] = chosen
        self._rc_state(drives=[d.display for d in drives], detecting=False,
                       drive=chosen.display)
        self._rc_suggest_name()
        self._rc_update_readout()

    @rpc
    def rc_select(self, display):
        rc = self._rc
        if rc is None:
            return False
        rc["selected"] = next((d for d in rc["drives"]
                               if d.display == display), None)
        self._rc_state(drive=display or "")
        self._rc_suggest_name()
        self._rc_update_readout()
        return True

    def _rc_suggest_name(self):
        rc = self._rc
        if rc is None or rc["selected"] is None:
            return
        cur = self._rc_image_var.get().strip()
        if cur and cur != rc["named_for"]:
            return
        folder = rc["initial_dir"] or os.path.expanduser("~")
        path = os.path.normpath(os.path.join(
            folder, H.default_image_name(rc["selected"], rc["noun"],
                                         rc["ext"])))
        rc["named_for"] = path
        self._rc_image_var.set(path)

    def _rc_update_readout(self):
        rc = self._rc
        if rc is None:
            return
        if rc["logs"]:                   # a small zip: it fits anywhere
            self._rc_state(readout="", readout_kind="")
            return
        text, kind = H.read_card_readout(rc["selected"],
                                         self._rc_image_var.get(),
                                         rc["noun"])
        self._rc_state(readout=text, readout_kind=kind)

    @rpc
    def rc_browse(self):
        rc = self._rc
        if rc is None:
            return False
        cur = self._rc_image_var.get().strip()
        initial_dir = os.path.dirname(cur) if cur else None
        if not (initial_dir and os.path.isdir(initial_dir)):
            initial_dir = rc["initial_dir"]
        path = compat.filedialog.asksaveasfilename(
            title=("Save the machine logs as…" if rc["logs"]
                   else "Save the card image as…"), initialdir=initial_dir,
            initialfile=(os.path.basename(cur) if cur
                         else H.default_image_name(rc["selected"],
                                                   rc["noun"], rc["ext"])),
            defaultextension=".zip" if rc["logs"] else rc["ext"],
            filetypes=[("Zip file", "*.zip") if rc["logs"]
                       else ("SD-card image", "*.raw *.img *.bin"),
                       ("All files", "*.*")])
        if path and self._rc is rc:
            rc["named_for"] = None          # the user named it; stop retitling
            self._rc_image_var.set(os.path.normpath(path))
        return bool(path)

    @rpc
    def rc_start(self):
        rc = self._rc
        if rc is None:
            return False
        noun = rc["noun"]
        card = rc["selected"]
        mb = compat.messagebox
        if card is None:
            mb.showwarning("No card picked",
                           "Pick the %s to read from." % noun)
            return False
        path = self._rc_image_var.get().strip()
        if not path:
            if self._rc["logs"]:
                mb.showwarning("No zip file",
                               "Pick where the logs should be saved (Save to:).")
            else:
                mb.showwarning("No image file",
                               "Pick where the image should be saved (Save to:).")
            return False
        path = os.path.normpath(path)
        folder = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(folder):
            mb.showwarning("Folder not found",
                           "This folder doesn't exist:\n%s" % folder)
            return False
        if os.path.exists(path) and not mb.askyesno(
                "Replace file?",
                ("%s already exists.\n\nReplace it?" if self._rc["logs"] else
                 "%s already exists.\n\nReplace it with a fresh image of the "
                 "card?") % path):
            return False
        if H.destination_is_on(card, folder):
            mb.showwarning(
                "Same drive",
                "That folder is on the very drive you are reading, so the "
                "file would be written into its own source. Pick a folder on "
                "a different drive.")
            return False
        self._rc_close()
        on_read = self.window.cb.get("on_read_card")
        if on_read is not None:
            on_read(card.device_path, path,
                    **({"logs": True} if rc["logs"] else {}))
        return True

    @rpc
    def rc_cancel(self):
        self._rc_close()
        return True

    def _rc_close(self):
        self._rc = None
        self._rc_seq += 1
        self.set(rc=None)

    # ------------------------------------------------------------------
    def _workers(self):
        """The worker threads this tab may have in flight (tests wait on
        them)."""
        return [t for t in (self._probe_thread, self._drives_thread,
                            self._card_thread, self._stats_thread,
                            self._info_thread, self._rc_thread,
                            self._vcs_thread)
                if t is not None]

    def on_close(self):
        self._stop_dmd_pump()


TAB = ExtractTab
